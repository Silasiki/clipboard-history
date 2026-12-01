"""数据目录配置、占用统计与迁移测试。"""
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from app import datadir, paths
from app.store import Store


class DataDirConfigTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.location = os.path.join(self.root, "cfg", "location.json")
        self.default = os.path.join(self.root, "default-data")

    def tearDown(self):
        self.tmp.cleanup()

    def test_no_pointer_returns_default(self):
        with patch.object(paths, "default_data_dir", return_value=self.default):
            self.assertIsNone(paths.configured_data_dir(self.location))
            self.assertEqual(paths.data_dir(self.location), self.default)

    def test_set_and_read_custom_dir(self):
        target = os.path.join(self.root, "D盘数据")
        with patch.object(paths, "default_data_dir", return_value=self.default):
            stored = paths.set_data_dir(target, self.location)
            self.assertEqual(stored, os.path.abspath(target))
            self.assertEqual(paths.data_dir(self.location), os.path.abspath(target))
            with open(self.location, "r", encoding="utf-8") as f:
                self.assertEqual(json.load(f)["dataDir"], os.path.abspath(target))

    def test_set_default_clears_pointer(self):
        target = os.path.join(self.root, "other")
        with patch.object(paths, "default_data_dir", return_value=self.default):
            paths.set_data_dir(target, self.location)
            self.assertTrue(os.path.exists(self.location))
            stored = paths.set_data_dir(self.default, self.location)
            self.assertIsNone(stored)
            self.assertFalse(os.path.exists(self.location))
            self.assertEqual(paths.data_dir(self.location), self.default)

    def test_corrupt_pointer_falls_back(self):
        os.makedirs(os.path.dirname(self.location), exist_ok=True)
        with open(self.location, "w", encoding="utf-8") as f:
            f.write("{not json")
        with patch.object(paths, "default_data_dir", return_value=self.default):
            self.assertIsNone(paths.configured_data_dir(self.location))
            self.assertEqual(paths.data_dir(self.location), self.default)


class UsageTest(unittest.TestCase):
    def test_usage_counts_files_images_backups(self):
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "images"))
            os.makedirs(os.path.join(root, "backups"))
            for rel, size in (
                ("history.json", 100),
                ("settings.json", 20),
                ("images/a.png", 30),
                ("images/b.png", 40),
                ("backups/history-1.json", 50),
            ):
                with open(os.path.join(root, rel), "wb") as f:
                    f.write(b"x" * size)
            u = datadir.usage(root)
            self.assertEqual(u["files"], 5)
            self.assertEqual(u["bytes"], 240)
            self.assertEqual(u["images"], 2)
            self.assertEqual(u["imageBytes"], 70)
            self.assertEqual(u["backups"], 1)
            text = datadir.describe_usage(root)
            self.assertIn("当前占用", text)
            self.assertIn("2 张图片", text)
            self.assertIn("1 份备份", text)

    def test_format_size(self):
        self.assertEqual(datadir.format_size(0), "0 B")
        self.assertEqual(datadir.format_size(512), "512 B")
        self.assertEqual(datadir.format_size(1536), "1.5 KB")
        self.assertEqual(datadir.format_size(5 * 1024 * 1024), "5.0 MB")


class MigrateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.src = os.path.join(self.root, "old")
        self.dst = os.path.join(self.root, "new")
        os.makedirs(os.path.join(self.src, "images"))
        os.makedirs(os.path.join(self.src, "backups"))
        with open(os.path.join(self.src, "history.json"), "w", encoding="utf-8") as f:
            f.write('{"version": 1, "items": []}')
        with open(os.path.join(self.src, "images", "a.png"), "wb") as f:
            f.write(b"png-data")
        with open(os.path.join(self.src, "backups", "history-old.json"), "w", encoding="utf-8") as f:
            f.write("{}")

    def tearDown(self):
        self.tmp.cleanup()

    def test_migrate_copies_everything(self):
        result = datadir.migrate(self.src, self.dst)
        self.assertEqual(result["files"], 3)
        self.assertTrue(os.path.isfile(os.path.join(self.dst, "history.json")))
        self.assertTrue(os.path.isfile(os.path.join(self.dst, "images", "a.png")))
        self.assertTrue(os.path.isfile(os.path.join(self.dst, "backups", "history-old.json")))
        # 源目录保留
        self.assertTrue(os.path.isfile(os.path.join(self.src, "history.json")))

    def test_migrate_refuses_existing_without_overwrite(self):
        os.makedirs(self.dst)
        with open(os.path.join(self.dst, "history.json"), "w", encoding="utf-8") as f:
            f.write("{}")
        with self.assertRaises(datadir.TargetNotEmptyError):
            datadir.migrate(self.src, self.dst)
        result = datadir.migrate(self.src, self.dst, overwrite=True)
        self.assertGreaterEqual(result["files"], 3)
        with open(os.path.join(self.dst, "history.json"), "r", encoding="utf-8") as f:
            self.assertIn("items", f.read())

    def test_migrate_rejects_same_or_nested_dirs(self):
        with self.assertRaises(ValueError):
            datadir.migrate(self.src, self.src)
        with self.assertRaises(ValueError):
            datadir.migrate(self.src, os.path.join(self.src, "sub"))
        with self.assertRaises(ValueError):
            datadir.migrate(self.src, self.root)


class StoreFallbackTest(unittest.TestCase):
    def test_unusable_data_dir_falls_back_to_default(self):
        with tempfile.TemporaryDirectory() as root:
            bad = os.path.join(root, "not-a-dir")
            with open(bad, "w", encoding="utf-8") as f:
                f.write("x")
            fallback = os.path.join(root, "fallback")
            with patch("app.store.default_data_dir", return_value=fallback):
                store = Store(bad)
            self.assertEqual(store.data_dir, fallback)
            self.assertTrue(
                any("无法使用数据目录" in w for w in store.startup_warnings)
            )


class TwinPageTest(unittest.TestCase):
    """数字分身页面：资源存在、首次复制、不覆盖已编辑副本（M23）。"""

    def test_resource_file_exists(self):
        self.assertTrue(os.path.isfile(paths.resource_path("twin/index.html")))

    def test_first_call_copies_to_dst(self):
        with tempfile.TemporaryDirectory() as root:
            dst_dir = os.path.join(root, "data")
            page = paths.twin_page_path(dst_dir)
            self.assertEqual(page, os.path.join(dst_dir, "twin.html"))
            self.assertTrue(os.path.isfile(page))
            # 副本内容与资源一致
            with open(paths.resource_path("twin/index.html"), "rb") as f:
                src = f.read()
            with open(page, "rb") as f:
                self.assertEqual(f.read(), src)

    def test_existing_copy_refreshed_to_match_source(self):
        # 副本存在也要覆盖成内置版本（防止打开到旧版残留，2026-11-12 实际踩坑）
        with tempfile.TemporaryDirectory() as root:
            dst_dir = os.path.join(root, "data")
            os.makedirs(dst_dir)
            page = os.path.join(dst_dir, "twin.html")
            with open(page, "w", encoding="utf-8") as f:
                f.write("旧版残留内容")
            result = paths.twin_page_path(dst_dir)
            self.assertEqual(result, page)
            with open(paths.resource_path("twin/index.html"), "rb") as f:
                src = f.read()
            with open(page, "rb") as f:
                self.assertEqual(f.read(), src)


if __name__ == "__main__":
    unittest.main()
