"""全局快捷键 Ctrl+Shift+V（GetAsyncKeyState 轮询，零第三方依赖，稳定可靠）。"""
import ctypes

from PySide6.QtCore import QObject, QTimer

VK_CONTROL = 0x11
VK_SHIFT = 0x10
VK_V = 0x56

POLL_INTERVAL_MS = 50


class GlobalHotkey(QObject):
    def __init__(self, on_trigger, parent=None):
        super().__init__(parent)
        self._on_trigger = on_trigger
        self._was_down = False
        self._user32 = ctypes.windll.user32
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._check)
        self._timer.start(POLL_INTERVAL_MS)

    def _check(self):
        ctrl = self._user32.GetAsyncKeyState(VK_CONTROL) & 0x8000
        shift = self._user32.GetAsyncKeyState(VK_SHIFT) & 0x8000
        v = self._user32.GetAsyncKeyState(VK_V) & 0x8000
        down = bool(ctrl and shift and v)
        # 边沿触发：只在按下瞬间触发一次
        if down and not self._was_down:
            self._on_trigger()
        self._was_down = down
