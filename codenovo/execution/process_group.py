"""终止一个已启动的*进程组*，并确认它确实停了。

本模块从 ``codenovo/jobs.py`` 抽出：内核侧的 ``host.bash`` 执行器需要同一套
逐级升级的终止流程，而它原先没有——它给 ``subprocess.run`` 传
``timeout=`` 并带 ``shell=True``，结果只杀掉了 shell，shell 拉起的活儿继续跑。
如果"停掉这个作业"存在两份实现，它们必然会在最关键的那个场景上给出不同答案：
组长进程退出了，而它派生的工作没有。

本模块只用标准库（``os``/``signal``/``subprocess``/``time``），这样 worker 进程
可以导入它，而不必把 daemon 的依赖图一并拖进来。
"""

from __future__ import annotations

import os
import signal
import subprocess
import time

#: 进程组收到 SIGTERM 后，最多等多久才升级为 SIGKILL。
TERM_GRACE_S = 5.0


def group_alive(pgid: int | None) -> bool:
    """进程组里是否还有任何活着的进程？

    ``killpg(pgid, 0)`` 只在组内已无进程时抛 ESRCH，因此这里回答的是整棵
    进程树的状态，而不是我们恰好持有句柄的那一个 pid。没有权限向该组发信号
    时，按"仍在运行"处理：对"我无法判断"最诚实的解读不是"它已经没了"。
    """
    if pgid is None:
        return False
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def signal_group(proc: subprocess.Popen, pgid: int | None, sig: int) -> None:
    """把一个信号发给整个进程组；没有进程组时退化为发给组长。

    单独包一层而不是直接内联调用，是为了让测试能模拟"信号被接受、却哪儿也
    没去到"这种情形——即"无权限发信号"——而不必伸手改动进程内其他人共用的
    ``os`` 模块。
    """
    if pgid is not None:
        os.killpg(pgid, sig)
    else:  # 没有进程组（Windows，或子进程已被回收）
        proc.send_signal(sig)


def await_group_exit(proc: subprocess.Popen, pgid: int | None, timeout: float) -> bool:
    """等*整个进程组*清空，而不是等组长被回收。

    ``proc.wait()`` 只回答一个进程的状态。一个 shell 收到 SIGTERM 就退出、
    而它拉起的工作忽略该信号时，``wait()`` 会立刻满足，作业却还在跑。这里的
    等待同时承担回收组长的职责，避免僵尸进程让进程组看起来仍有人。
    """
    deadline = time.monotonic() + timeout
    while True:
        try:
            proc.wait(timeout=0)
        except subprocess.TimeoutExpired:
            pass
        except Exception:  # noqa: BLE001 - 别的等待者已经先回收了
            pass
        if pgid is None:
            if proc.poll() is not None:
                return True
        elif not group_alive(pgid):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.05)


def stop_process_group(
    proc: subprocess.Popen, pgid: int | None = None
) -> tuple[bool, str]:
    """先对进程组发 TERM，再升级到 KILL，最后确认结果。

    返回 ``(stopped, detail)``。**确认**才是重点：一个不做检查就报告成功的
    停止操作，与真正停止成功的操作无法区分，而活儿会继续占着它占的资源。

    作用于组，而不是单个进程——作业是个 shell，真正干活的是它的子进程。
    只给 shell 发信号，工作进程会继续跑；*相信* shell 也一样：``proc.poll()``
    和 ``proc.wait()`` 都只回答组长自己的状态。

    ``pgid`` 由调用方传入，因为它必须在 spawn 那一刻读取。等到这里再查会失败
    于组长已被回收的情形——而那恰恰是残留进程组最需要被发信号的时候。

    明确的局限：组长一旦被回收，pgid 这个编号可能被操作系统复用，所以组探测
    无法百分之百确定问的是同一个作业。除了 pidfd 没有别的办法填补这个窗口。
    该窗口是"回收组长"到"本次调用"之间的间隔，很短；而"向可能已消失的组发
    信号"比"报告一次并未发生的停止"更安全。
    """
    if pgid is None:
        try:
            pgid = os.getpgid(proc.pid)
        except (OSError, AttributeError):
            pgid = None

    if proc.poll() is not None and not group_alive(pgid):
        # 组长没了，*并且*组也空了。同时检查组，是为了避免把 `work & exit 0`
        # 报成"作业已退出"：shell 立刻就结束了，而它留下的活儿一直占着作业的
        # stdout 管道，却从没有人给它发过信号。
        return True, "already exited"

    def _signal(sig: int) -> None:
        signal_group(proc, pgid, sig)

    try:
        _signal(signal.SIGTERM)
    except ProcessLookupError:
        return True, "already exited"
    except OSError as e:
        return False, f"could not signal the job ({e})"

    if await_group_exit(proc, pgid, TERM_GRACE_S):
        return True, "exited on SIGTERM"

    try:
        _signal(signal.SIGKILL)
    except ProcessLookupError:
        return True, "already exited"
    except OSError as e:
        return False, f"ignored SIGTERM and could not be killed ({e})"

    if await_group_exit(proc, pgid, TERM_GRACE_S):
        return True, "killed"
    # 杀不掉意味着进程处于不可中断睡眠，几乎总是卡在 I/O 上。
    # 把这一点说出来，远比报告一次并未发生的停止有用。
    return False, "did not die after SIGKILL (likely blocked in the kernel)"


__all__ = [
    "TERM_GRACE_S",
    "await_group_exit",
    "group_alive",
    "signal_group",
    "stop_process_group",
]
