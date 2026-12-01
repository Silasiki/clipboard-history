"""单实例保护 + 二次启动唤起（Windows 命名互斥量 + 命名事件）。

用命名互斥量（CreateMutexW）判断是否已有实例在运行——这是 Windows 上最可靠
的单实例手段（QLocalServer 命名管道在 Windows 上同名可多开，不可靠）。
二次启动时通过命名事件通知首个实例「显示窗口」，然后立即退出。
"""
import ctypes

ERROR_ALREADY_EXISTS = 183
WAIT_OBJECT_0 = 0
EVENT_MODIFY_STATE = 0x0002

MUTEX_NAME = "Local\\ClipboardHistory_Mutex"
SHOW_EVENT_NAME = "Local\\ClipboardHistory_ShowEvent"

_mutex = None
_show_event = None


def is_first_instance():
    """尝试创建命名互斥量。

    返回 True 表示本进程是首个实例，应继续运行；
    返回 False 表示已有实例在运行，本进程应立即退出（并已通知对方显示窗口）。
    """
    global _mutex, _show_event
    kernel32 = ctypes.windll.kernel32

    _mutex = kernel32.CreateMutexW(None, False, MUTEX_NAME)
    if not _mutex:
        # 创建失败：保守放行，避免因系统异常导致应用无法启动
        return True

    if kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
        # 已有实例：通知它显示窗口，然后释放本进程句柄
        _notify_show()
        kernel32.CloseHandle(_mutex)
        _mutex = None
        return False

    # 首个实例：创建「显示窗口」手动重置事件
    _show_event = kernel32.CreateEventW(None, True, False, SHOW_EVENT_NAME)
    return True


def _notify_show():
    """向首个实例发送「显示窗口」信号。"""
    kernel32 = ctypes.windll.kernel32
    ev = kernel32.OpenEventW(EVENT_MODIFY_STATE, False, SHOW_EVENT_NAME)
    if ev:
        kernel32.SetEvent(ev)
        kernel32.CloseHandle(ev)


def is_show_requested():
    """首个实例轮询：有二次启动请求显示窗口时返回 True（并自动清除信号）。"""
    global _show_event
    if not _show_event:
        return False
    kernel32 = ctypes.windll.kernel32
    if kernel32.WaitForSingleObject(_show_event, 0) == WAIT_OBJECT_0:
        kernel32.ResetEvent(_show_event)
        return True
    return False
