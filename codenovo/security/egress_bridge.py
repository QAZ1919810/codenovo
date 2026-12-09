"""把私有网络命名空间的 loopback 端口转发到出口代理（G-76）。

Linux 内核跑在 bubblewrap 下并带 ``--unshare-net``：它的网络命名空间是私有的，
loopback 是它自己的，daemon 的 127.0.0.1 从里面够不到。这就是边界，边界保持不变。
穿过这条边界的是一个*文件*：出口代理同时监听一个 unix socket
（``EgressProxy.unix_socket``），沙箱可以透过它对宿主机的只读视图看到这个 socket。
本脚本就是 Cell 里普通的 HTTP 客户端抵达该 socket 的方式。

它运行在沙箱内部、worker 命令的前面::

    python -I -S egress_bridge.py <unix-socket> <port> -- <worker argv...>

它在命名空间内绑定 ``127.0.0.1:<port>``，fork 出一个转发进程，把每个被接受的
连接逐字节中继到 unix socket，然后**在自己的进程里 exec worker**，这样 worker
就保留了 bubblewrap 启动时给的那个 PID，单用户中断路径（它钉住 bubblewrap 唯一
的直接子进程）也仍然能找到它。转发进程是 worker 的子进程：它关闭所有继承来的
描述符（包括协议管道），随 worker 一起死（``PR_SET_PDEATHSIG``，并以父 PID 监视
作为兜底），并与 worker 共用一个进程组，所以停掉内核时它也会被停掉。

它自己不做任何决定。每个连接仍然必须把内核的 token 交给代理，由代理执行白名单
校验。它也绝不挡在 worker 与它的启动之间：如果端口绑不上或 fork 失败，worker
照样会被 exec，只是没有网络——这与当前姿态一致。

以 ``-I -S`` 方式作为脚本运行：只用标准库，不导入包，不加载 site。
"""

from __future__ import annotations

import os
import selectors
import signal
import socket
import sys
import threading
import time

_CHUNK = 64 * 1024
_IDLE_TIMEOUT_S = 300.0
_MAX_CONNECTIONS = 64


def _set_parent_death_signal() -> None:
    """让内核在父进程死亡时向本进程发 SIGKILL。非 Linux 平台直接跳过。"""
    if not sys.platform.startswith("linux"):
        return
    try:
        import ctypes

        libc = ctypes.CDLL(None, use_errno=True)
        PR_SET_PDEATHSIG = 1
        libc.prctl(PR_SET_PDEATHSIG, int(signal.SIGKILL), 0, 0, 0)
    except Exception:  # noqa: BLE001 - 下面的父进程监视仍然生效
        pass


def _watch_parent(parent: int) -> None:
    """父进程变化就退出：兜住 prctl 设置失败的情形。"""
    while True:
        if os.getppid() != parent:
            os._exit(0)
        time.sleep(1.0)


def _relay(client: socket.socket, upstream: socket.socket) -> None:
    """在两条连接之间做双向中继，直到任意一端关闭或空闲超时。"""
    peer = {client: upstream, upstream: client}
    reading = {client: True, upstream: True}
    selector = selectors.DefaultSelector()
    try:
        for sock in (client, upstream):
            sock.settimeout(_IDLE_TIMEOUT_S)
            selector.register(sock, selectors.EVENT_READ)
        while reading[client] or reading[upstream]:
            events = selector.select(timeout=_IDLE_TIMEOUT_S)
            if not events:
                return
            for key, _mask in events:
                sock = key.fileobj
                try:
                    data = sock.recv(_CHUNK)  # type: ignore[union-attr]
                except OSError:
                    return
                if not data:
                    # 一端读到 EOF：注销它，并向另一端发半关闭，另一边继续把
                    # 剩余数据读完，不会被提前截断。
                    reading[sock] = False  # type: ignore[index]
                    selector.unregister(sock)
                    try:
                        peer[sock].shutdown(socket.SHUT_WR)  # type: ignore[index]
                    except OSError:
                        pass
                    continue
                try:
                    peer[sock].sendall(data)  # type: ignore[index]
                except OSError:
                    return
    finally:
        selector.close()


def _serve_one(client: socket.socket, socket_path: str, slots) -> None:
    """处理一个连接：连上 unix socket，中继，最后释放并发槽位。"""
    upstream = None
    try:
        upstream = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        upstream.settimeout(15.0)
        upstream.connect(socket_path)
        _relay(client, upstream)
    except OSError:
        pass
    finally:
        for sock in (upstream, client):
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
        slots.release()


def serve(listener: socket.socket, socket_path: str) -> None:
    """一直 accept，每个连接一个线程，同时最多 64 个。"""

    slots = threading.BoundedSemaphore(_MAX_CONNECTIONS)
    while True:
        try:
            client, _addr = listener.accept()
        except OSError:
            return
        if not slots.acquire(blocking=False):
            # 超过并发上限：直接关掉新连接，不排队，避免沙箱内堆积。
            client.close()
            continue
        threading.Thread(
            target=_serve_one, args=(client, socket_path, slots), daemon=True
        ).start()


def _forwarder(listener: socket.socket, socket_path: str, parent: int) -> None:
    """fork 出来的转发进程主体：先断开与 worker 的一切共享，再开始服务。"""
    _set_parent_death_signal()
    if os.getppid() != parent:  # worker 已经不在了
        os._exit(0)
    # 不持有 worker 的任何描述符：这里若留着协议管道，Host 的读取端就看不到
    # worker 的退出。
    devnull = os.open(os.devnull, os.O_RDWR)
    for fd in (0, 1, 2):
        os.dup2(devnull, fd)
    kept = listener.fileno()
    os.closerange(3, kept)
    os.closerange(kept + 1, 1 << 16)
    threading.Thread(target=_watch_parent, args=(parent,), daemon=True).start()
    serve(listener, socket_path)
    os._exit(0)


def _exec_worker(command: list[str]) -> None:
    """用 exec 替换当前进程，接管 worker 的启动。"""
    # 本解释器在启动时会忽略 SIGPIPE 与 SIGXFSZ，而被忽略的信号处置会跨 exec
    # 保留。worker 必须以"直接从 bubblewrap 启动"时应有的默认处置开始运行
    # （比如 R 的 `system()` 子进程）。
    for name in ("SIGPIPE", "SIGXFSZ"):
        number = getattr(signal, name, None)
        if number is not None:
            try:
                signal.signal(number, signal.SIG_DFL)
            except (OSError, ValueError):
                pass
    os.execvp(command[0], command)


def main(argv: list[str]) -> None:
    try:
        separator = argv.index("--")
    except ValueError:
        sys.stderr.write("egress_bridge: usage: <socket> <port> -- <command...>\n")
        raise SystemExit(64)
    head, command = argv[:separator], argv[separator + 1 :]
    if len(head) != 2 or not command:
        sys.stderr.write("egress_bridge: usage: <socket> <port> -- <command...>\n")
        raise SystemExit(64)
    socket_path, port_text = head
    try:
        port = int(port_text)
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", port))
        listener.listen(64)
        parent = os.getpid()
        child = os.fork()
    except (OSError, ValueError) as exc:
        # 桥不可用时不是失败退出，而是照常启动 worker（只是没有网络）。
        sys.stderr.write(
            f"[codenovo] egress bridge unavailable ({exc}); cells have no network\n"
        )
        _exec_worker(command)
    if child == 0:
        _forwarder(listener, socket_path, parent)
    listener.close()
    _exec_worker(command)


if __name__ == "__main__":
    main(sys.argv[1:])
