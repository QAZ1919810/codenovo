"""本程序可以在哪些平台上运行，只在这一处声明。

冻结的平台矩阵（docs/v02-decisions.md, 8.5）是：macOS arm64 稳定，
Linux 服务端/浏览器 beta，**Windows 不受支持，且失败即关闭（fails closed）**。

"失败即关闭"是承重的那一半，而这恰恰不是代码原先的行为。原生 Windows 安装
在引导阶段只打印一行 —— "Native Windows kernels are unsupported; run Codenovo
under WSL2" —— 然后照样去启动内核。一个"警告后继续"的程序，和一个"拒绝"的
程序，作出的是两种不同的承诺：前者把问题留给科研人员，让他们从一份跑了一半的
分析里才发现；而这个产品的全部主张，就是它的结果值得信任。

所以拒绝放在每个内核都必须经过的那一处，平台词汇也集中在这里，而不是散落成
各处的 `sys.platform` 字符串比较 —— 这样"我们支持什么"有一个测试能读到的答案。

本模块刻意不做通用能力框架。它只回答一个问题 —— 在当前平台上，内核是否允许
启动 —— 因为冻结的决策问的正是这个；而更大的抽象只会诱使人去"改一张表"
来新增平台，而不是去做真正让平台被支持的那些工作。
"""

from __future__ import annotations

import sys

#: 内核允许启动的平台。以 `sys.platform` 前缀为键，因为那才是解释器实际报告
#: 的值；`platform.system()` 是另一套词汇，混用两者正是检查悄悄失效的方式。
SUPPORTED_PREFIXES = ("darwin", "linux")

#: Windows 被单独点名，而不是留给默认分支，这样消息才能说清"该怎么做"。
#: WSL2 报告为 `linux`，所以照这条建议做的用户会落进受支持集合。
WINDOWS_PREFIX = "win"

_WINDOWS_GUIDANCE = (
    "Native Windows is not supported: the kernel spawns POSIX subprocesses and "
    "the sandbox has no Windows backend, so a kernel started here would run "
    "unisolated and behave differently from every other install. Run Codenovo "
    "under WSL2, which reports as Linux and is supported. "
    "（原生 Windows 不受支持：内核要拉起 POSIX 子进程，而沙箱没有 Windows 后端，"
    "在这里启动的内核会在无隔离状态下运行、行为与其他安装方式不同。请改在 WSL2 "
    "下运行 Codenovo，它报告为 Linux，属于受支持平台。）"
)


class UnsupportedPlatform(RuntimeError):
    """在不支持的平台上，用它替代"启动内核"。"""


def platform_name(value: str | None = None) -> str:
    """返回平台标签，未传入时取自 `sys.platform`。"""
    return (value if value is not None else sys.platform).lower()


def is_supported(value: str | None = None) -> bool:
    """该平台是否受支持。"""
    return platform_name(value).startswith(SUPPORTED_PREFIXES)


def support_status(value: str | None = None) -> str:
    """按冻结矩阵返回 `stable`、`beta` 或 `unsupported`。

    macOS 为 stable、Linux 为 beta，原因在 Linux 这一档的门槛是"强制
    bubblewrap 冒烟测试"是否通过，而不是代码本身有差异。
    """
    name = platform_name(value)
    if name.startswith("darwin"):
        return "stable"
    if name.startswith("linux"):
        return "beta"
    return "unsupported"


def require_supported(value: str | None = None) -> None:
    """在不支持的平台上拒绝继续。

    该函数在内核 spawn 路径上调用，每个 Python 与 R 内核都必须经过它，
    因此不存在任何绕过它而抵达子进程的路径。
    """
    name = platform_name(value)
    if is_supported(name):
        return
    if name.startswith(WINDOWS_PREFIX):
        raise UnsupportedPlatform(_WINDOWS_GUIDANCE)
    raise UnsupportedPlatform(
        f"platform {name!r} is not supported: kernels require a POSIX platform "
        "with a sandbox backend. Supported: macOS (stable), Linux (beta). "
        f"（平台 {name!r} 不受支持：内核需要带沙箱后端的 POSIX 平台。"
        "受支持：macOS（stable）、Linux（beta）。）"
    )


__all__ = [
    "SUPPORTED_PREFIXES",
    "UnsupportedPlatform",
    "is_supported",
    "platform_name",
    "require_supported",
    "support_status",
]
