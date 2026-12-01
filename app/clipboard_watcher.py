"""剪贴板监听：连接 QClipboard.dataChanged，读取文字/图片并入库；提供复制回剪贴板（含忽略自触发）。"""
from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QImage

IGNORE_TIMEOUT_MS = 1000  # 「忽略下一次」的兜底寿命：系统未发 dataChanged 时自动作废


class ClipboardWatcher(QObject):
    # 新增一条文字/图片时发出（携带 item 字典）；去重/空内容不发出
    new_text = Signal(dict)
    new_image = Signal(dict)

    def __init__(self, store, parent=None):
        super().__init__(parent)
        self._store = store
        self._clipboard = QGuiApplication.clipboard()
        self._ignore_next = False
        # 复制回剪贴板若与现有内容相同，Windows 可能不发 dataChanged；
        # 用一次性定时器兜底，避免标志一直挂着、吞掉用户下一次真实复制。
        self._ignore_timer = QTimer(self)
        self._ignore_timer.setSingleShot(True)
        self._ignore_timer.setInterval(IGNORE_TIMEOUT_MS)
        self._ignore_timer.timeout.connect(self._clear_ignore)
        self._paused = False
        self._clipboard.dataChanged.connect(self._on_data_changed)

    def _arm_ignore(self):
        self._ignore_next = True
        self._ignore_timer.start()

    def _clear_ignore(self):
        self._ignore_next = False
        self._ignore_timer.stop()

    def set_paused(self, paused):
        """暂停/恢复记录。暂停期间剪贴板变化全部忽略（不写入历史）。"""
        self._paused = bool(paused)
        if self._paused:
            # 暂停前遗留的「忽略下一次」状态作废，恢复后第一次复制能正常记录
            self._clear_ignore()

    def is_paused(self):
        return self._paused

    def _on_data_changed(self):
        # 忽略由「复制回剪贴板」触发的这次变化
        if self._ignore_next:
            self._clear_ignore()
            return

        if self._paused:
            return

        image = self._clipboard.image()
        if not image.isNull():
            item, added = self._store.add_image(image)
            if added:
                self.new_image.emit(item)
            return

        text = self._clipboard.text()
        if not text or not text.strip():
            return
        item, added = self._store.add_text(text)
        if added:
            self.new_text.emit(item)

    def copy_text(self, text):
        self._arm_ignore()
        self._clipboard.setText(text)

    def copy_image(self, path):
        image = QImage(path)
        if image.isNull():
            return False
        self._arm_ignore()
        self._clipboard.setImage(image)
        return True
