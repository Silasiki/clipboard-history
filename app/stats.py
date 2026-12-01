"""使用统计：按天记录新增的剪贴板记录条数（文字 / 图片）。

独立模块：只读写自己的 stats.json，不改动历史记录与设置，也不依赖 Qt。
"""
import json
import os
import time

from app.paths import data_dir as _default_data_dir

KEEP_DAYS = 365  # 统计只保留最近一年
KINDS = ("text", "image")


class Stats:
    def __init__(self, directory=None):
        self.directory = directory or _default_data_dir()
        os.makedirs(self.directory, exist_ok=True)
        self.path = os.path.join(self.directory, "stats.json")
        self.days = self._load()

    @staticmethod
    def _today():
        return time.strftime("%Y-%m-%d")

    def _load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, json.JSONDecodeError):
            return {}
        days = data.get("days") if isinstance(data, dict) else None
        return days if isinstance(days, dict) else {}

    def _save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "days": self.days}, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)

    def record(self, kind):
        """记一次新增记录；kind 为 "text" 或 "image"，其他值忽略。"""
        if kind not in KINDS:
            return
        bucket = self.days.setdefault(self._today(), {})
        if not isinstance(bucket, dict):
            bucket = {}
            self.days[self._today()] = bucket
        bucket[kind] = int(bucket.get(kind, 0)) + 1
        self._trim()
        self._save()

    def _trim(self):
        """只保留最近 KEEP_DAYS 天。"""
        if len(self.days) <= KEEP_DAYS:
            return
        for day in sorted(self.days)[: len(self.days) - KEEP_DAYS]:
            del self.days[day]

    def today_counts(self):
        bucket = self.days.get(self._today()) or {}
        return {k: int(bucket.get(k, 0)) for k in KINDS}

    def total_counts(self):
        total = dict.fromkeys(KINDS, 0)
        for bucket in self.days.values():
            if not isinstance(bucket, dict):
                continue
            for k in KINDS:
                total[k] += int(bucket.get(k, 0))
        return total

    def summary(self):
        """给设置面板用的一行文字。"""
        today = self.today_counts()
        total = self.total_counts()
        return (
            f"今日新增：文字 {today['text']} 条 · 图片 {today['image']} 条；"
            f"累计 {total['text'] + total['image']} 条（{len(self.days)} 天）"
        )
