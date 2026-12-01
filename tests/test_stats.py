"""使用统计模块单元测试：记录、持久化、容错、天数上限。"""
import json
import os
import shutil
import tempfile
import unittest

from app.stats import KEEP_DAYS, Stats


class StatsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.stats = Stats(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_record_counts_by_kind(self):
        self.stats.record("text")
        self.stats.record("text")
        self.stats.record("image")
        self.assertEqual(self.stats.today_counts(), {"text": 2, "image": 1})

    def test_record_ignores_unknown_kind(self):
        self.stats.record("file")
        self.stats.record(None)
        self.assertEqual(self.stats.today_counts(), {"text": 0, "image": 0})

    def test_persist_and_reload(self):
        self.stats.record("text")
        self.stats.record("image")
        again = Stats(self.tmp)
        self.assertEqual(again.today_counts(), {"text": 1, "image": 1})
        self.assertEqual(again.total_counts(), {"text": 1, "image": 1})

    def test_file_structure(self):
        self.stats.record("text")
        with open(os.path.join(self.tmp, "stats.json"), "r", encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(data["version"], 1)
        self.assertIsInstance(data["days"], dict)

    def test_corrupt_file_treated_as_empty(self):
        with open(os.path.join(self.tmp, "stats.json"), "w", encoding="utf-8") as f:
            f.write("{ not json")
        stats = Stats(self.tmp)
        self.assertEqual(stats.total_counts(), {"text": 0, "image": 0})
        stats.record("text")  # 损坏后仍能正常写入
        self.assertEqual(Stats(self.tmp).today_counts()["text"], 1)

    def test_trim_keeps_recent_days(self):
        for day in range(KEEP_DAYS + 10):
            self.stats.days[f"2000-01-{day:03d}" if day < 100 else f"2000-{day:04d}"] = {"text": 1}
        self.stats.record("text")
        self.assertEqual(len(self.stats.days), KEEP_DAYS)

    def test_summary_contains_today_and_total(self):
        self.stats.record("text")
        self.stats.record("image")
        text = self.stats.summary()
        self.assertIn("今日新增", text)
        self.assertIn("文字 1 条", text)
        self.assertIn("图片 1 条", text)
        self.assertIn("累计 2 条", text)


if __name__ == "__main__":
    unittest.main()
