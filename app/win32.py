"""Windows 原生辅助：把窗口强制带到前台（绕过后台进程抢焦点的限制）。"""
import ctypes

SW_RESTORE = 9
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
SWP_NOMOVE_NOSIZE = 0x0001 | 0x0002  # SWP_NOSIZE | SWP_NOMOVE
VK_MENU = 0x12
KEYEVENTF_KEYUP = 0x0002


DWMWA_USE_IMMERSIVE_DARK_MODE = 20
WDA_NONE = 0
WDA_EXCLUDEFROMCAPTURE = 0x00000011  # Win10 2004+


def set_capture_exclusion(hwnd, exclude=True):
    """设置/撤销「窗口不出现在屏幕截图里」，返回是否成功。

    exclude=True：毛玻璃底图在窗口可见时重截，不会把窗口本身截进去；
    exclude=False：撤销排除，系统截图/录屏/屏幕共享能正常拍到本窗口。
    老系统不支持时返回 False，调用方退回「只在窗口隐藏时截图」。
    实测（Win11）设置→撤销→再设置均可成功。
    """
    try:
        user32 = ctypes.windll.user32
        affinity = WDA_EXCLUDEFROMCAPTURE if exclude else WDA_NONE
        return bool(user32.SetWindowDisplayAffinity(ctypes.c_void_p(hwnd), affinity))
    except Exception:
        return False


def set_dark_titlebar(hwnd, dark):
    """让原生标题栏跟随深色主题（Win10 1809+ / Win11）。失败忽略。"""
    try:
        value = ctypes.c_int(1 if dark else 0)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd), DWMWA_USE_IMMERSIVE_DARK_MODE,
            ctypes.byref(value), ctypes.sizeof(value),
        )
    except Exception:
        pass


def bring_to_front(hwnd):
    user32 = ctypes.windll.user32
    # 若最小化则先还原
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    # 经典技巧：先置顶再取消置顶，让窗口回到 Z 序最上层且不永久置顶
    user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE_NOSIZE)
    user32.SetWindowPos(hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, SWP_NOMOVE_NOSIZE)
    # 模拟按一下 Alt：让本进程获得前台权限，SetForegroundWindow 才能生效
    user32.keybd_event(VK_MENU, 0, 0, 0)
    user32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)
    user32.SetForegroundWindow(hwnd)
    user32.BringWindowToTop(hwnd)
