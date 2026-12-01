"""自绘毛玻璃背景。

Windows 的 DWM 亚克力/云母在部分机器或设置下会退化为不透明纯色（实测本机
Win11 上 SetWindowCompositionAttribute 与 DWMWA_SYSTEMBACKDROP_TYPE 均不采样背景），
因此改为自己截屏 + 模糊作为窗口底色：效果稳定，不依赖系统材质是否可用。

做法：截取窗口所在屏幕的整屏图，缩小到 1/14 再放大得到廉价模糊，
窗口绘制时按自身位置从这张模糊图里裁出对应区域，叠加主题色薄层。
主窗口已通过 WDA_EXCLUDEFROMCAPTURE 排除出截屏，所以窗口可见时也能重新截图。
"""
import ctypes.wintypes

from PySide6.QtCore import QAbstractNativeEventFilter, QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import QWidget

BLUR_DIVISOR = 14  # 缩小倍数：越大越糊、越省内存

WM_SETTINGCHANGE = 0x001A
SPI_SETDESKWALLPAPER = 0x0014


class WallpaperWatcher(QAbstractNativeEventFilter):
    """监听系统壁纸变化（Windows 切换壁纸时不会给 Qt 发信号）。

    收到 WM_SETTINGCHANGE(SPI_SETDESKWALLPAPER) 就回调；解析失败静默忽略。
    """

    def __init__(self, callback):
        super().__init__()
        self._callback = callback

    def nativeEventFilter(self, eventType, message):
        try:
            if eventType == b"windows_generic_MSG":
                msg = ctypes.wintypes.MSG.from_address(int(message))
                if msg.message == WM_SETTINGCHANGE and msg.wParam == SPI_SETDESKWALLPAPER:
                    self._callback()
        except Exception:
            pass
        return False


def capture_screen(screen):
    """截取整块屏幕，返回（原始 QPixmap, 屏幕左上角的全局坐标）。"""
    geo = screen.geometry()
    pm = screen.grabWindow(0, 0, 0, geo.width(), geo.height())
    if pm.isNull():
        return pm, geo.topLeft()
    pm.setDevicePixelRatio(1.0)
    return pm, geo.topLeft()


def capture_region(screen, x, y, w, h):
    """截取屏幕上的一个区域（逻辑像素坐标）。比整屏截取快 4~5 倍，适合实时刷新。"""
    pm = screen.grabWindow(0, x, y, w, h)
    if not pm.isNull():
        pm.setDevicePixelRatio(1.0)
    return pm


def blur_pixmap(pm, divisor=BLUR_DIVISOR):
    """缩小后再放大即近似高斯模糊；这里只做缩小，绘制时由 QPainter 平滑放大。"""
    if pm.isNull():
        return pm
    small = pm.scaled(
        max(1, pm.width() // divisor),
        max(1, pm.height() // divisor),
        Qt.IgnoreAspectRatio,
        Qt.SmoothTransformation,
    )
    small.setDevicePixelRatio(1.0)
    return small


class FrostedRoot(QWidget):
    """主窗口底色：模糊桌面截图 + 主题色半透明层。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._backdrop = None  # 缩小后的整屏模糊图
        self._origin = QPoint(0, 0)  # 截图左上角的全局坐标
        self._dpr = 1.0
        self._tint = QColor(255, 255, 255, 175)
        self._fallback = QColor(255, 255, 255)  # 没有底图时的不透明兜底色
        self._enabled = True  # 设置里可关闭毛玻璃：关闭后只铺不透明主题底色

    def set_enabled(self, enabled):
        """开关毛玻璃。关闭时顺手丢掉底图，释放内存。"""
        self._enabled = bool(enabled)
        if not self._enabled:
            self._backdrop = None
        self.update()

    def is_enabled(self):
        return self._enabled

    def set_backdrop(self, small_pixmap, origin, dpr):
        self._backdrop = small_pixmap
        self._origin = origin
        self._dpr = dpr
        self.update()

    def set_tint(self, color):
        self._tint = color
        self.update()

    def set_fallback(self, color):
        """没有底图/裁取越界时垫在最下面的不透明主题底色。"""
        self._fallback = color
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        pm = self._backdrop
        if not self._enabled:
            # 毛玻璃已关闭：直接用不透明主题底色（不叠加薄层，保持与普通窗口一致）
            p.fillRect(self.rect(), self._fallback)
            return
        if pm is None or pm.isNull():
            # 截屏失败或还没来得及截图：铺不透明主题底色，不出现空白/黑块
            p.fillRect(self.rect(), self._fallback)
            return
        top_left = self.mapToGlobal(QPoint(0, 0))
        k = self._dpr / BLUR_DIVISOR
        src = QRectF(
            (top_left.x() - self._origin.x()) * k,
            (top_left.y() - self._origin.y()) * k,
            self.width() * k,
            self.height() * k,
        )
        # 跨屏拖动的瞬间裁取区域可能超出底图：先铺兜底色再叠模糊层
        if not QRectF(pm.rect()).contains(src):
            p.fillRect(self.rect(), self._fallback)
        p.drawPixmap(QRectF(self.rect()), pm, src)
        p.fillRect(self.rect(), self._tint)
