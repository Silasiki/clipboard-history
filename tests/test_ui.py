"""UI 辅助逻辑单元测试：主题、时间格式化、搜索匹配。"""
import os
import shutil
import tempfile
import time
import unittest
from unittest.mock import patch

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox

from app.store import Store
from app.ui import (
    DEFAULT_THEME,
    THEMES,
    Card,
    MainWindow,
    SettingsDialog,
    build_style,
    format_time,
    get_palette,
)

_app = QApplication.instance() or QApplication([])


class ThemeTest(unittest.TestCase):
    def test_build_style_all_themes(self):
        # 表面色（bg/bg_soft/hover/accent）在毛玻璃下转 rgba，前景色保持 hex
        fg_slots = ("card_border", "accent_strong", "text", "text_muted", "danger")
        for key in THEMES:
            p = get_palette(key)
            s = build_style(p)
            self.assertTrue(s.strip())
            self.assertIn("rgba(", s, key)
            for slot in fg_slots:
                self.assertIn(p[slot], s, key)

    def test_get_palette_fallback(self):
        self.assertIs(get_palette("nope"), THEMES[DEFAULT_THEME])


class FormatTimeTest(unittest.TestCase):
    def test_today(self):
        self.assertIn("今天", format_time(int(time.time() * 1000)))

    def test_past(self):
        old_ms = int((time.time() - 10 * 24 * 3600) * 1000)
        self.assertNotIn("今天", format_time(old_ms))


class MatchesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.win = MainWindow(Store(data_dir=cls.tmp))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_text_match_case_insensitive(self):
        self.assertTrue(self.win._matches({"type": "text", "text": "Hello World"}, "hello"))
        self.assertFalse(self.win._matches({"type": "text", "text": "Hello World"}, "xyz"))

    def test_image_match_by_ocr(self):
        self.assertTrue(self.win._matches({"type": "image", "ocrText": "身份证"}, "身份"))
        self.assertFalse(self.win._matches({"type": "image", "ocrText": "身份证"}, "不存在"))

    def test_multiple_keywords_require_all(self):
        item = {"type": "text", "text": "Hello World 示例"}
        self.assertTrue(self.win._matches(item, "hello world"))
        self.assertTrue(self.win._matches(item, "示例 hello"))
        self.assertFalse(self.win._matches(item, "hello python"))
        self.assertFalse(self.win._matches(item, "world 不存在"))


class StatsIntegrationTest(unittest.TestCase):
    """新增条目时统计模块被调用，且不影响原有加载/筛选。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.win = MainWindow(Store(data_dir=self.tmp))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_add_item_records_stats(self):
        self.win.add_item({
            "id": "t1", "type": "text", "text": "hello",
            "createdAt": int(time.time() * 1000), "pinned": False,
        })
        self.assertEqual(self.win.stats.today_counts(), {"text": 1, "image": 0})
        self.assertEqual(len(self.win.cards), 1)


class _FakeSettingsDialog:
    """替身：只实现 _apply_settings 会用到的取值方法。"""

    def __init__(self, days=30, auto=False, paste="copy", theme="pink", frosted=True, history_changed=False):
        self.days, self.auto, self.paste = days, auto, paste
        self.theme, self.frosted = theme, frosted
        self.history_changed = history_changed

    def selected_days(self):
        return self.days

    def selected_auto_start(self):
        return self.auto

    def selected_paste_mode(self):
        return self.paste

    def selected_theme(self):
        return self.theme

    def selected_frosted(self):
        return self.frosted


class SettingsApplyTest(unittest.TestCase):
    """关闭设置面板只在有变化时刷新，避免每次重建列表导致卡顿。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.win = MainWindow(Store(data_dir=self.tmp))
        self.before = {
            "retentionDays": 30,
            "autoStart": False,
            "pasteMode": "copy",
            "theme": "pink",
            "frosted": True,
        }

    def tearDown(self):
        self.win.hide()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _apply(self, dlg, accepted=True):
        with patch.object(self.win, "apply_theme") as theme_mock, \
                patch.object(self.win, "reload") as reload_mock, \
                patch.object(self.win, "_apply_frosted_setting") as frost_mock:
            self.win._apply_settings(dlg, accepted, dict(self.before))
            return theme_mock.called, reload_mock.called, frost_mock.called

    def test_unchanged_settings_do_no_work(self):
        theme, reloaded, frost = self._apply(_FakeSettingsDialog())
        self.assertFalse(theme)
        self.assertFalse(reloaded)
        self.assertFalse(frost)

    def test_theme_change_only_restyles(self):
        theme, reloaded, _ = self._apply(_FakeSettingsDialog(theme="dark"))
        self.assertTrue(theme)
        self.assertFalse(reloaded)

    def test_frosted_change_only_toggles_backdrop(self):
        theme, reloaded, frost = self._apply(_FakeSettingsDialog(frosted=False))
        self.assertFalse(theme)  # 不重设整窗 QSS
        self.assertFalse(reloaded)
        self.assertTrue(frost)

    def test_retention_change_reloads(self):
        theme, reloaded, _ = self._apply(_FakeSettingsDialog(days=7))
        self.assertFalse(theme)
        self.assertTrue(reloaded)

    def test_imported_history_reloads_even_on_cancel(self):
        theme, reloaded, _ = self._apply(_FakeSettingsDialog(history_changed=True), accepted=False)
        self.assertFalse(theme)
        self.assertTrue(reloaded)


class FrostedToggleTest(unittest.TestCase):
    """设置里关闭毛玻璃后：不截屏、停实时刷新、绘制走不透明底色。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.store = Store(data_dir=self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_disabled_skips_capture_and_live_timer(self):
        self.store.settings["frosted"] = False
        win = MainWindow(self.store)
        try:
            self.assertFalse(win.frosted.is_enabled())
            self.assertFalse(win._live_timer.isActive())
            with patch("app.ui.capture_region", side_effect=AssertionError("不应截屏")), \
                    patch("app.ui.capture_screen", side_effect=AssertionError("不应截屏")):
                win._capture_backdrop()
                win._capture_backdrop_full()
                win._begin_drag()
            self.assertFalse(win._dragging)
        finally:
            win.deleteLater()

    def test_reenable_applies_immediately(self):
        self.store.settings["frosted"] = False
        win = MainWindow(self.store)
        try:
            self.assertFalse(win.frosted.is_enabled())
            self.store.settings["frosted"] = True
            win.apply_theme()
            self.assertTrue(win.frosted.is_enabled())
        finally:
            win.deleteLater()


class FrostedRefreshTest(unittest.TestCase):
    """窗口激活 / 壁纸变化时重截底图（本机单屏，验证触发逻辑本身）。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.win = MainWindow(Store(data_dir=self.tmp))
        self.calls = []
        self.win._capture_backdrop = lambda: self.calls.append(time.time())
        self.win._capture_backdrop_full = lambda: self.calls.append(time.time())

    def tearDown(self):
        self.win.hide()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_window_activate_recaptures(self):
        self.win._backdrop_time = 0
        self.win.event(QEvent(QEvent.WindowActivate))
        self.assertEqual(len(self.calls), 1)

    def test_window_activate_throttled(self):
        self.win._backdrop_time = time.time()
        self.win.event(QEvent(QEvent.WindowActivate))
        self.assertEqual(self.calls, [])

    def test_wallpaper_change_recaptures(self):
        self.win._backdrop_time = 0
        self.win._on_wallpaper_changed()
        self.assertEqual(len(self.calls), 1)

    def test_live_tick_skips_when_hidden(self):
        self.assertFalse(self.win.isVisible())
        self.win._live_tick()
        self.assertEqual(self.calls, [])

    def test_live_timer_interval(self):
        self.assertEqual(self.win._live_timer.interval(), 200)

    def test_drag_starts_full_capture_and_skips_region(self):
        self.win._live_timer.start()
        self.win._begin_drag()
        self.assertTrue(self.win._dragging)
        self.assertFalse(self.win._live_timer.isActive())
        self.assertEqual(len(self.calls), 1)  # 整屏底图截了一次
        self.win._end_drag()
        self.assertFalse(self.win._dragging)
        self.assertEqual(len(self.calls), 2)


class _FakeWatcher:
    """记录副本调用的替身，用来验证回车/点击确实去复制了。"""

    def __init__(self):
        self.copied = []

    def copy_text(self, text):
        self.copied.append(text)
        return True

    def copy_image(self, path):
        self.copied.append(path)
        return True


class KeyboardNavigationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.store = Store(data_dir=self.tmp)
        self.win = MainWindow(self.store)
        now = int(time.time() * 1000)
        self.store.items = [
            {"id": "k1", "type": "text", "text": "第一条", "createdAt": now, "pinned": False},
            {"id": "k2", "type": "text", "text": "第二条", "createdAt": now - 1000, "pinned": False},
        ]
        self.win.load_items(self.store.items)

    def tearDown(self):
        self.win.hide()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _visible(self):
        return self.win._visible_cards()

    def test_down_up_moves_and_clamps(self):
        cards = self._visible()
        self.assertEqual(len(cards), 2)
        self.win._move_selection(1)  # 无选中时选中第一条
        self.assertIs(self.win._selected_card, cards[0])
        self.assertTrue(cards[0].property("selected"))
        self.win._move_selection(1)
        self.assertIs(self.win._selected_card, cards[1])
        self.assertFalse(cards[0].property("selected"))
        self.win._move_selection(1)  # 到底不再移动
        self.assertIs(self.win._selected_card, cards[1])
        self.win._move_selection(-1)
        self.assertIs(self.win._selected_card, cards[0])
        self.win._move_selection(-1)  # 到顶不再移动
        self.assertIs(self.win._selected_card, cards[0])

    def test_selection_cleared_when_filtered_out(self):
        self.win._move_selection(1)
        self.assertIsNotNone(self.win._selected_card)
        self.win.search_box.setText("匹配不到的内容")
        self.assertIsNone(self.win._selected_card)

    def test_enter_uses_selected(self):
        fake = _FakeWatcher()
        self.win.watcher = fake
        self.win._move_selection(1)
        QTest.keyClick(self.win, Qt.Key_Return)
        self.assertEqual(fake.copied, ["第一条"])

    def test_enter_without_selection_uses_first(self):
        fake = _FakeWatcher()
        self.win.watcher = fake
        QTest.keyClick(self.win, Qt.Key_Return)
        self.assertEqual(fake.copied, ["第一条"])

    def test_delete_key_removes_selected(self):
        self.win._move_selection(1)
        QTest.keyClick(self.win, Qt.Key_Delete)
        self.assertEqual(len(self.store.items), 1)
        self.assertEqual(len(self.win.cards), 1)
        self.assertIsNone(self.win._selected_card)

    def test_search_box_down_enters_list(self):
        QTest.keyClick(self.win.search_box, Qt.Key_Down)
        self.assertIs(self.win._selected_card, self._visible()[0])

    def test_escape_hides_window(self):
        self.win.show()
        QTest.keyClick(self.win, Qt.Key_Escape)
        self.assertFalse(self.win.isVisible())


class CardTextTest(unittest.TestCase):
    def test_html_content_rendered_as_plain_text(self):
        card = Card({
            "id": "c1", "type": "text", "text": "<b>加粗</b> <a href='x'>链接</a>",
            "createdAt": int(time.time() * 1000), "pinned": False,
        })
        label = card.findChild(QLabel, "cardText")
        self.assertIsNotNone(label)
        self.assertEqual(label.textFormat(), Qt.PlainText)


class UndoDeleteTest(unittest.TestCase):
    """删除后 5 秒内可撤销；图片文件延迟删除（M21）。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.store = Store(data_dir=self.tmp)
        self.win = MainWindow(self.store)

    def tearDown(self):
        self.win._finalize_pending_delete()
        self.win.hide()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_delete_then_undo_restores_item(self):
        item, _ = self.store.add_text("待恢复")
        self.win.add_item(item)
        self.win._on_delete(item)
        self.assertEqual(len(self.store.items), 0)
        self.assertEqual(len(self.win.cards), 0)
        self.assertFalse(self.win.undo_btn.isHidden())

        self.win._undo_delete()
        self.assertEqual(len(self.store.items), 1)
        self.assertEqual(self.store.items[0]["id"], item["id"])
        self.assertEqual(len(self.win.cards), 1)
        self.assertTrue(self.win.undo_btn.isHidden())

    def test_undo_does_not_rebuild_whole_list(self):
        item, _ = self.store.add_text("待恢复")
        self.win.add_item(item)
        self.win._on_delete(item)
        with patch.object(self.win, "reload") as reload_mock:
            self.win._undo_delete()
        self.assertFalse(reload_mock.called)  # 只补回卡片，不重建列表

    def test_undo_restores_card_in_correct_position(self):
        items = []
        for text in ("a", "b", "c"):
            item, _ = self.store.add_text(text)
            items.append(item)
            self.win.add_item(item)
            time.sleep(0.003)  # 保证 createdAt 不同（毫秒）
        b = [it for it in items if it["text"] == "b"][0]
        self.win._on_delete(b)
        self.assertEqual([c.item["text"] for c in self.win.cards], ["c", "a"])
        self.win._undo_delete()
        self.assertEqual([c.item["text"] for c in self.win.cards], ["c", "b", "a"])

    def test_countdown_shows_remaining_seconds(self):
        item, _ = self.store.add_text("倒计时")
        self.win.add_item(item)
        self.win._on_delete(item)
        self.assertEqual(self.win.undo_btn.text(), "撤销删除 (5s)")
        self.assertIn("5 秒内可撤销", self.win.statusBar().currentMessage())

        self.win._pending_delete["deadline"] = time.monotonic() + 2.5
        self.win._update_undo_countdown()
        self.assertEqual(self.win.undo_btn.text(), "撤销删除 (3s)")
        self.assertIn("3 秒内可撤销", self.win.statusBar().currentMessage())

        self.win._finalize_pending_delete()
        self.assertEqual(self.win.statusBar().currentMessage(), "")

    def test_finalize_deletes_image_file(self):
        item, _ = self.store.add_image(self._image())
        item["ocrDone"] = True  # 避免测试里触发 OCR 引擎
        self.win.add_item(item)
        path = self.store.image_abs_path(item)
        self.win._on_delete(item)
        self.assertTrue(os.path.exists(path))  # 撤销窗口内保留图片

        self.win._finalize_pending_delete()
        self.assertFalse(os.path.exists(path))

    def test_clear_all_can_be_undone(self):
        item, _ = self.store.add_image(self._image())
        item["ocrDone"] = True
        self.win.add_item(item)
        path = self.store.image_abs_path(item)
        with patch("app.ui.QMessageBox.question", return_value=QMessageBox.Yes):
            self.win._clear_all()
        self.assertEqual(len(self.store.items), 0)
        self.assertTrue(os.path.exists(path))
        self.win._undo_delete()
        self.assertEqual(len(self.store.items), 1)
        self.assertTrue(os.path.exists(path))

    @staticmethod
    def _image():
        img = QImage(8, 8, QImage.Format_RGB32)
        img.fill(0x00FF00)
        return img


class SettingsStorageTest(unittest.TestCase):
    """设置面板显示数据目录与占用。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.store = Store(data_dir=self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_dialog_shows_data_dir_and_usage(self):
        dlg = SettingsDialog(30, store=self.store)
        try:
            self.assertEqual(dlg.data_dir_path_label.text(), self.store.data_dir)
            self.assertIn("当前占用", dlg.data_dir_hint.text())
            self.assertIsNone(dlg.selected_data_dir())
        finally:
            dlg.deleteLater()


if __name__ == "__main__":
    unittest.main()
