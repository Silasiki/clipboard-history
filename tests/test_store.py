"""Store 单元测试：去重、清理、条数上限、导入导出、设置持久化。"""
import os
import shutil
import tempfile
import time
import unittest
from unittest import mock

from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from app.store import (
    BACKUP_KEEP,
    MAX_ITEMS,
    RETENTION_MAX_DAYS,
    Store,
)

_app = QApplication.instance() or QApplication([])


def _make_image(color=0xFF0000):
    img = QImage(16, 16, QImage.Format_RGB32)
    img.fill(color)
    return img


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.store = Store(data_dir=self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_add_text_new_and_dedup(self):
        item, added = self.store.add_text("hello")
        self.assertTrue(added)
        self.assertEqual(len(self.store.items), 1)
        self.assertEqual(item["type"], "text")
        self.assertEqual(item["text"], "hello")
        # 连续复制相同内容 → 去重，不新增
        _, added2 = self.store.add_text("hello")
        self.assertFalse(added2)
        self.assertEqual(len(self.store.items), 1)

    def test_add_image_dedup_by_hash(self):
        item, added = self.store.add_image(_make_image())
        self.assertTrue(added)
        self.assertEqual(item["type"], "image")
        self.assertFalse(item["ocrDone"])
        self.assertEqual(item["ocrText"], "")
        # 相同图片内容 → 去重
        _, added2 = self.store.add_image(_make_image())
        self.assertFalse(added2)
        self.assertEqual(len(self.store.items), 1)

    def test_set_pinned(self):
        item, _ = self.store.add_text("a")
        self.store.set_pinned(item["id"], True)
        self.assertTrue(self.store.items[0]["pinned"])

    def test_set_ocr_text(self):
        item, _ = self.store.add_image(_make_image())
        self.store.set_ocr_text(item["id"], "识别文字")
        self.assertEqual(self.store.items[0]["ocrText"], "识别文字")
        self.assertTrue(self.store.items[0]["ocrDone"])

    def test_remove_item_deletes_image_file(self):
        item, _ = self.store.add_image(_make_image())
        img_path = self.store.image_abs_path(item)
        self.assertTrue(os.path.exists(img_path))
        self.store.remove_item(item["id"])
        self.assertFalse(os.path.exists(img_path))
        self.assertEqual(len(self.store.items), 0)

    def test_remove_items_batch(self):
        ids = []
        for i in range(3):
            item, _ = self.store.add_text(f"t{i}")
            ids.append(item["id"])
        self.store.remove_items(ids[:2])
        self.assertEqual(len(self.store.items), 1)

    def test_clear(self):
        self.store.add_text("a")
        item, _ = self.store.add_image(_make_image())
        img_path = self.store.image_abs_path(item)
        self.store.clear()
        self.assertEqual(len(self.store.items), 0)
        self.assertFalse(os.path.exists(img_path))

    def test_cleanup_retention_pinned_exempt(self):
        # 未置顶的旧条目 → 被清理
        item, _ = self.store.add_text("old")
        item["createdAt"] = int((time.time() - 32 * 24 * 3600) * 1000)
        self.store._save()
        self.assertEqual(self.store.cleanup(), 1)
        self.assertEqual(len(self.store.items), 0)
        # 置顶的旧条目 → 豁免
        item2, _ = self.store.add_text("old2")
        item2["createdAt"] = int((time.time() - 32 * 24 * 3600) * 1000)
        self.store.set_pinned(item2["id"], True)
        self.store._save()
        self.assertEqual(self.store.cleanup(), 0)
        self.assertEqual(len(self.store.items), 1)

    def test_max_items_cap(self):
        for i in range(MAX_ITEMS + 5):
            self.store.add_text(f"item-{i}")
        self.assertEqual(len(self.store.items), MAX_ITEMS)
        self.assertEqual(self.store.items[0]["text"], f"item-{MAX_ITEMS + 4}")

    def test_export_import_roundtrip(self):
        self.store.add_text("hello")
        self.store.add_text("你好")
        item, _ = self.store.add_image(_make_image())
        self.store.set_ocr_text(item["id"], "绿色")
        path = os.path.join(self.tmp, "backup.json")
        self.assertEqual(self.store.export_to_file(path), 3)

        store2 = Store(data_dir=tempfile.mkdtemp())
        items, err = store2.read_backup(path)
        self.assertIsNone(err)
        self.assertEqual(len(items), 3)
        self.assertEqual(store2.apply_import(items, replace=False), 3)
        self.assertEqual(len(store2.items), 3)
        img = [it for it in store2.items if it["type"] == "image"][0]
        self.assertEqual(img["ocrText"], "绿色")
        self.assertTrue(os.path.exists(store2.image_abs_path(img)))
        shutil.rmtree(store2.data_dir, ignore_errors=True)

    def test_import_merge_dedup_and_replace(self):
        self.store.add_text("a")
        path = os.path.join(self.tmp, "b.json")
        self.store.export_to_file(path)

        store2 = Store(data_dir=tempfile.mkdtemp())
        store2.add_text("a")  # 已存在相同内容
        items, _ = store2.read_backup(path)
        self.assertEqual(store2.apply_import(items, replace=False), 0)  # 合并去重
        self.assertEqual(store2.apply_import(items, replace=True), 1)  # 覆盖
        self.assertEqual(len(store2.items), 1)
        shutil.rmtree(store2.data_dir, ignore_errors=True)

    def test_read_backup_bad_file(self):
        path = os.path.join(self.tmp, "bad.json")
        with open(path, "w", encoding="utf-8") as f:
            f.write("not json")
        _, err = self.store.read_backup(path)
        self.assertIsNotNone(err)

    def test_settings_persistence(self):
        self.store.set_retention_days(7)
        self.store.set_theme("dark")
        self.store.set_paste_mode("autopaste")
        store2 = Store(data_dir=self.tmp)
        self.assertEqual(store2.settings["retentionDays"], 7)
        self.assertEqual(store2.settings["theme"], "dark")
        self.assertEqual(store2.settings["pasteMode"], "autopaste")

    def test_frosted_setting_default_and_persistence(self):
        self.assertTrue(Store(data_dir=self.tmp).settings["frosted"])  # 默认开启
        self.store.set_frosted(False)
        self.assertFalse(Store(data_dir=self.tmp).settings["frosted"])
        self.store.set_frosted(True)
        self.assertTrue(Store(data_dir=self.tmp).settings["frosted"])

    def test_retention_forever_keeps_old_items(self):
        item, _ = self.store.add_text("old")
        item["createdAt"] = int((time.time() - 400 * 24 * 3600) * 1000)
        self.store._save()
        self.store.set_retention_days(0)  # 永久保留，set 内含 cleanup
        self.assertEqual(len(self.store.items), 1)
        self.assertEqual(self.store.cleanup(), 0)
        self.assertTrue(os.path.exists(self.store.history_file))

    def test_retention_custom_clamped(self):
        self.store.set_retention_days(99999)
        self.assertEqual(self.store.settings["retentionDays"], RETENTION_MAX_DAYS)
        self.store.set_retention_days(-5)
        self.assertEqual(self.store.settings["retentionDays"], 0)

    def test_take_restore_purge_keeps_image_until_finalized(self):
        item, _ = self.store.add_image(_make_image())
        path = self.store.image_abs_path(item)
        taken = self.store.take_items([item["id"]])
        self.assertEqual(len(taken), 1)
        self.assertEqual(len(self.store.items), 0)
        self.assertTrue(os.path.exists(path))  # 撤销窗口内不删图片

        self.assertEqual(self.store.restore_items(taken), 1)
        self.assertEqual(self.store.items[0]["id"], item["id"])
        self.assertTrue(os.path.exists(path))

        taken = self.store.take_items([item["id"]])
        self.store.purge_items(taken)
        self.assertFalse(os.path.exists(path))  # 落定后才删文件

    def test_restore_dedups_by_id(self):
        item, _ = self.store.add_text("a")
        taken = self.store.take_items([item["id"]])
        self.assertEqual(self.store.restore_items(taken), 1)
        self.assertEqual(self.store.restore_items(taken), 0)
        self.assertEqual(len(self.store.items), 1)


class StoreSafetyTest(unittest.TestCase):
    """M20：损坏留档、每日备份、孤儿图片清理、写盘失败兜底。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.history = os.path.join(self.tmp, "history.json")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write(self, path, content):
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)

    def test_corrupt_history_archived_not_silently_lost(self):
        self._write(self.history, "{broken json")
        store = Store(data_dir=self.tmp)
        self.assertEqual(store.items, [])
        self.assertFalse(store.load_ok)
        self.assertTrue(store.startup_warnings)
        broken = [n for n in os.listdir(self.tmp) if n.startswith("history.broken-")]
        self.assertEqual(len(broken), 1)
        # 原文件已被移走，后续写盘不会覆盖原始损坏数据
        self.assertFalse(os.path.exists(self.history))

    def test_wrong_structure_also_archived(self):
        self._write(self.history, '{"items": "not-a-list"}')
        store = Store(data_dir=self.tmp)
        self.assertEqual(store.items, [])
        self.assertTrue(store.startup_warnings)

    def test_corrupt_settings_archived_and_defaults_used(self):
        self._write(os.path.join(self.tmp, "settings.json"), "{bad")
        store = Store(data_dir=self.tmp)
        self.assertEqual(store.settings["retentionDays"], 30)
        broken = [n for n in os.listdir(self.tmp) if n.startswith("settings.broken-")]
        self.assertEqual(len(broken), 1)

    def test_corrupt_history_keeps_images_for_recovery(self):
        store1 = Store(data_dir=self.tmp)
        item, _ = store1.add_image(_make_image())
        img_path = store1.image_abs_path(item)
        # 清掉启动时可能生成的备份，避免干扰判断
        self.assertTrue(os.path.exists(img_path))
        self._write(self.history, "{bad")
        store2 = Store(data_dir=self.tmp)
        self.assertEqual(store2.items, [])
        self.assertEqual(store2.orphans_removed, 0)
        self.assertTrue(os.path.exists(img_path))  # 历史损坏时不清理图片

    def test_orphan_images_removed_on_startup(self):
        store1 = Store(data_dir=self.tmp)
        item, _ = store1.add_image(_make_image())
        keep = store1.image_abs_path(item)
        stray = os.path.join(self.tmp, "images", "stray.png")
        with open(stray, "wb") as f:
            f.write(b"not-a-real-png")
        store2 = Store(data_dir=self.tmp)
        self.assertEqual(store2.orphans_removed, 1)
        self.assertFalse(os.path.exists(stray))
        self.assertTrue(os.path.exists(keep))

    def test_daily_backup_created_and_pruned(self):
        store1 = Store(data_dir=self.tmp)
        store1.add_text("hello")
        backup_dir = os.path.join(self.tmp, "backups")
        os.makedirs(backup_dir, exist_ok=True)
        for i in range(9):
            self._write(
                os.path.join(backup_dir, f"history-2020-01-{i + 1:02d}.json"), "{}"
            )
        Store(data_dir=self.tmp)  # 再次启动 → 备份今天 + 清理旧备份
        names = sorted(
            n for n in os.listdir(backup_dir)
            if n.startswith("history-") and n.endswith(".json")
        )
        self.assertEqual(len(names), BACKUP_KEEP)
        self.assertIn(time.strftime("history-%Y-%m-%d.json"), names)
        self.assertNotIn("history-2020-01-01.json", names)

    def test_save_failure_does_not_raise_and_notifies(self):
        store = Store(data_dir=self.tmp)
        notified = []
        store.on_error = notified.append
        with mock.patch("app.store.os.replace", side_effect=OSError("disk full")):
            item, added = store.add_text("x")
        self.assertTrue(added)  # 内存里仍然可用，不崩溃
        self.assertIn("保存历史失败", store.last_error)
        self.assertEqual(len(notified), 1)
        self.assertFalse(os.path.exists(store.history_file + ".tmp"))

    def test_error_notification_throttled(self):
        store = Store(data_dir=self.tmp)
        notified = []
        store.on_error = notified.append
        with mock.patch("app.store.os.replace", side_effect=OSError("disk full")):
            store.add_text("a")
            store.add_text("b")
        self.assertEqual(len(notified), 1)  # 同一错误 60 秒内只提示一次


if __name__ == "__main__":
    unittest.main()
