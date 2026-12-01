"""毛玻璃底图单元测试：兜底填充、底图与薄层混色、裁取越界兜底、模糊缩小。"""
import unittest

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import QApplication

from app.frosted import FrostedRoot, blur_pixmap

_app = QApplication.instance() or QApplication([])


def _render(root):
    pm = QPixmap(root.width(), root.height())
    pm.fill(Qt.transparent)
    root.render(pm)
    return pm.toImage()


class FrostedPaintTest(unittest.TestCase):
    def _root(self):
        root = FrostedRoot()
        root.move(0, 0)
        root.resize(80, 60)
        root.set_tint(QColor(255, 255, 255, 172))
        return root

    def test_no_backdrop_fills_fallback_opaque(self):
        root = self._root()
        root.set_fallback(QColor("#123456"))
        c = QColor(_render(root).pixel(10, 10))
        self.assertEqual((c.red(), c.green(), c.blue()), (0x12, 0x34, 0x56))

    def test_backdrop_blended_with_tint(self):
        root = self._root()
        root.set_fallback(QColor("#00FF00"))
        pm = QPixmap(40, 40)
        pm.fill(QColor("#FF0000"))
        root.set_backdrop(pm, QPoint(0, 0), 1.0)
        c = QColor(_render(root).pixel(10, 10))
        # 红色底图 + 白色薄层(172/255)：红 255，绿蓝约 172
        self.assertEqual(c.red(), 255)
        self.assertAlmostEqual(c.green(), 172, delta=6)
        self.assertAlmostEqual(c.blue(), 172, delta=6)

    def test_out_of_range_backdrop_uses_fallback(self):
        root = self._root()
        root.set_fallback(QColor("#00AA00"))
        pm = QPixmap(4, 4)
        pm.fill(QColor("#FF0000"))
        root.set_backdrop(pm, QPoint(1000, 1000), 1.0)  # 底图在很远的屏幕位置
        c = QColor(_render(root).pixel(10, 10))
        # 红色底图完全在范围外，只剩不透明兜底色 + 白色薄层
        self.assertGreater(c.green(), c.red())

    def test_disabled_paints_opaque_fallback_without_backdrop(self):
        root = self._root()
        root.set_fallback(QColor("#123456"))
        pm = QPixmap(40, 40)
        pm.fill(QColor("#FF0000"))
        root.set_backdrop(pm, QPoint(0, 0), 1.0)
        root.set_enabled(False)
        self.assertIsNone(root._backdrop)  # 关闭时释放底图内存
        c = QColor(_render(root).pixel(10, 10))
        # 只铺不透明主题底色，既无底图也无白色薄层
        self.assertEqual((c.red(), c.green(), c.blue()), (0x12, 0x34, 0x56))

    def test_reenabled_uses_backdrop_again(self):
        root = self._root()
        root.set_fallback(QColor("#00FF00"))
        root.set_enabled(False)
        root.set_enabled(True)
        pm = QPixmap(40, 40)
        pm.fill(QColor("#FF0000"))
        root.set_backdrop(pm, QPoint(0, 0), 1.0)
        c = QColor(_render(root).pixel(10, 10))
        self.assertEqual(c.red(), 255)
        self.assertAlmostEqual(c.green(), 172, delta=6)

    def test_blur_pixmap_downscales(self):
        pm = QPixmap(140, 70)
        pm.fill(Qt.white)
        small = blur_pixmap(pm)
        self.assertEqual((small.width(), small.height()), (10, 5))


if __name__ == "__main__":
    unittest.main()
