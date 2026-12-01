"""ClipboardWatcher 暂停记录（M20）。"""
import shutil
import tempfile
import unittest

from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app.clipboard_watcher import IGNORE_TIMEOUT_MS, ClipboardWatcher
from app.store import Store

_app = QApplication.instance() or QApplication([])


class PauseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.store = Store(data_dir=self.tmp)
        self.watcher = ClipboardWatcher(self.store)
        self.clipboard = QGuiApplication.clipboard()

    def tearDown(self):
        self.clipboard.clear()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_paused_ignores_clipboard(self):
        self.watcher.set_paused(True)
        self.assertTrue(self.watcher.is_paused())
        self.clipboard.setText("paused-content")
        self.watcher._on_data_changed()
        self.assertEqual(len(self.store.items), 0)

    def test_resume_records_again(self):
        self.watcher.set_paused(True)
        self.clipboard.setText("ignored")
        self.watcher._on_data_changed()
        self.assertEqual(len(self.store.items), 0)

        self.watcher.set_paused(False)
        self.assertFalse(self.watcher.is_paused())
        self.clipboard.setText("recorded-after-resume")
        self.watcher._on_data_changed()
        texts = [it.get("text") for it in self.store.items]
        self.assertIn("recorded-after-resume", texts)

    def test_pause_clears_pending_ignore_flag(self):
        # 暂停前若有「忽略下一次」遗留，暂停时应作废，恢复后第一次复制能记录
        self.watcher._ignore_next = True
        self.watcher.set_paused(True)
        self.assertFalse(self.watcher._ignore_next)

    def test_self_copy_is_not_recorded_and_does_not_swallow_next(self):
        # 屏蔽信号，手工驱动 _on_data_changed，避免平台同步/异步差异影响断言
        self.clipboard.blockSignals(True)
        try:
            self.watcher._arm_ignore()
            self.clipboard.setText("self-copy")
            self.watcher._on_data_changed()  # 模拟自己写回剪贴板触发的信号
            self.assertEqual(len(self.store.items), 0)
            self.assertFalse(self.watcher._ignore_next)

            self.clipboard.setText("user-copy")
            self.watcher._on_data_changed()  # 用户下一次真实复制
        finally:
            self.clipboard.blockSignals(False)
        self.assertEqual(len(self.store.items), 1)
        self.assertEqual(self.store.items[0]["text"], "user-copy")

    def test_ignore_flag_expires_if_system_sends_no_signal(self):
        self.watcher._arm_ignore()
        self.assertTrue(self.watcher._ignore_next)
        QTest.qWait(IGNORE_TIMEOUT_MS + 200)  # 系统没发 dataChanged → 定时器兜底清除
        self.assertFalse(self.watcher._ignore_next)


if __name__ == "__main__":
    unittest.main()
