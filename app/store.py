"""数据存储：history.json / settings.json 的读写、去重、过期清理。"""
import base64
import hashlib
import json
import os
import shutil
import time
import uuid

from PySide6.QtCore import QBuffer, QIODevice

from app.paths import data_dir, default_data_dir

DATA_DIR = data_dir()

DEFAULT_SETTINGS = {
    "retentionDays": 30,
    "autoStart": False,
    "pasteMode": "copy",
    "theme": "pink",
    "frosted": True,  # 毛玻璃背景（截屏 + 模糊）；关闭更省资源
}
RETENTION_OPTIONS = (7, 15, 30)
RETENTION_FOREVER = 0  # retentionDays=0 → 不按时间过期
RETENTION_MAX_DAYS = 3650
MAX_ITEMS = 500  # 历史条数上限（置顶项豁免）
BACKUP_KEEP = 7  # 自动备份保留份数
ERROR_NOTIFY_INTERVAL_S = 60  # 同一错误 60 秒内只通知一次


def _now_ms():
    return int(time.time() * 1000)


class Store:
    def __init__(self, data_dir=DATA_DIR):
        # 启动时给用户看的提示（文件损坏、无法留档等），由 main.py 展示
        self.startup_warnings = []
        self.data_dir = data_dir
        try:
            os.makedirs(data_dir, exist_ok=True)
        except OSError as e:
            # 用户配置的目录所在磁盘可能已拔出/无权限：临时退回默认目录
            fallback = default_data_dir()
            os.makedirs(fallback, exist_ok=True)
            self.data_dir = fallback
            self.startup_warnings.append(
                f"无法使用数据目录 {data_dir}（{e}），本次临时使用 {fallback}。"
            )
        data_dir = self.data_dir
        self.history_file = os.path.join(data_dir, "history.json")
        self.settings_file = os.path.join(data_dir, "settings.json")
        self.backup_dir = os.path.join(data_dir, "backups")
        self.last_error = None
        self.on_error = None  # 可选回调：保存失败时通知用户
        self._last_notify = (None, 0.0)
        self.orphans_removed = 0
        self._backup_daily()  # 先备份，再加载（备份失败不影响启动）
        self.settings = self._load_settings()
        self.items = self._load()
        if self.load_ok:
            self.orphans_removed = self._remove_orphan_images()
        self.cleanup()

    # —— 错误通知 ——
    def _report(self, msg):
        """记录错误并（节流地）通知界面；回调异常不影响主流程。"""
        self.last_error = msg
        now = time.time()
        last_msg, last_at = self._last_notify
        if msg == last_msg and now - last_at < ERROR_NOTIFY_INTERVAL_S:
            return
        self._last_notify = (msg, now)
        if self.on_error is not None:
            try:
                self.on_error(msg)
            except Exception:
                pass

    def _archive_broken(self, path, reason):
        """把损坏的文件改名留档，返回留档路径（失败返回 None）。"""
        stamp = time.strftime("%Y%m%d-%H%M%S")
        base = os.path.splitext(os.path.basename(path))[0]
        dest = os.path.join(self.data_dir, f"{base}.broken-{stamp}.json")
        try:
            os.replace(path, dest)
            self.startup_warnings.append(
                f"{reason}，原文件已另存为 {os.path.basename(dest)}。"
            )
            return dest
        except OSError as e:
            self.startup_warnings.append(f"{reason}，且无法另存原文件：{e}")
            return None

    # —— 自动备份 ——
    def _backup_daily(self):
        """每天首次启动备份一份 history.json，只保留最近 BACKUP_KEEP 份。

        损坏的文件不备份（会另存为 .broken），避免挤掉正常备份。
        """
        if not os.path.exists(self.history_file):
            return None
        try:
            with open(self.history_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict) or not isinstance(data.get("items"), list):
                return None
        except (OSError, json.JSONDecodeError):
            return None  # 损坏文件留给 _load 处理

        try:
            os.makedirs(self.backup_dir, exist_ok=True)
            dest = os.path.join(self.backup_dir, time.strftime("history-%Y-%m-%d.json"))
            if not os.path.exists(dest):
                shutil.copy2(self.history_file, dest)
            backups = sorted(
                name for name in os.listdir(self.backup_dir)
                if name.startswith("history-") and name.endswith(".json")
            )
            for old in backups[:-BACKUP_KEEP]:
                try:
                    os.remove(os.path.join(self.backup_dir, old))
                except OSError:
                    pass
            return dest
        except OSError as e:
            self._report(f"自动备份失败：{e}")
            return None

    # —— 设置 ——
    def _load_settings(self):
        settings = dict(DEFAULT_SETTINGS)
        if os.path.exists(self.settings_file):
            try:
                with open(self.settings_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    settings.update(data)
            except (json.JSONDecodeError, OSError) as e:
                self._archive_broken(self.settings_file, f"设置文件损坏（{e}）")
        return settings

    def _save_settings(self):
        tmp = self.settings_file + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.settings, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.settings_file)
            return True
        except (OSError, TypeError, ValueError) as e:
            self._discard_tmp(tmp)
            self._report(f"保存设置失败：{e}")
            return False

    @staticmethod
    def _discard_tmp(path):
        try:
            if os.path.exists(path):
                os.remove(path)
        except OSError:
            pass

    def set_retention_days(self, days):
        days = max(RETENTION_FOREVER, min(int(days), RETENTION_MAX_DAYS))
        self.settings["retentionDays"] = days
        self._save_settings()
        self.cleanup()

    def set_auto_start(self, enabled):
        self.settings["autoStart"] = bool(enabled)
        self._save_settings()

    def set_paste_mode(self, mode):
        self.settings["pasteMode"] = mode if mode in ("copy", "autopaste") else "copy"
        self._save_settings()

    def set_theme(self, theme):
        self.settings["theme"] = theme
        self._save_settings()

    def set_frosted(self, enabled):
        self.settings["frosted"] = bool(enabled)
        self._save_settings()

    # —— 历史 ——
    def _load(self):
        """读取历史；文件损坏时留档并返回空列表（不静默丢弃）。

        load_ok 为 True 表示「历史文件不存在或成功解析」；仅在这种情况下
        才允许做孤儿图片清理，避免把损坏历史对应的图片误删。
        """
        self.load_ok = False
        if not os.path.exists(self.history_file):
            # 没有历史文件（首次启动，或 history.json 被手工移走）：
            # 不做孤儿清理，避免误删可能还需要恢复的图片。
            return []
        try:
            with open(self.history_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict) or not isinstance(data.get("items"), list):
                raise ValueError("结构不是 {items: [...]}")
            self.load_ok = True
            return data["items"]
        except (json.JSONDecodeError, OSError, ValueError) as e:
            self._archive_broken(self.history_file, f"历史文件损坏（{e}）")
            return []

    def _save(self):
        payload = {"version": 1, "items": self.items}
        tmp = self.history_file + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.history_file)
            return True
        except (OSError, TypeError, ValueError) as e:
            self._discard_tmp(tmp)
            self._report(f"保存历史失败：{e}")
            return False

    def _remove_orphan_images(self):
        """删除 images/ 下没有任何记录引用的 PNG，返回删除数量。

        只在历史成功加载后执行（见 _load）；单实例保护下启动时无并发写入。
        """
        images_dir = os.path.join(self.data_dir, "images")
        if not os.path.isdir(images_dir):
            return 0
        referenced = set()
        for item in self.items:
            rel = item.get("imageFile")
            if rel:
                referenced.add(os.path.normcase(os.path.normpath(rel)))
        removed = 0
        try:
            names = os.listdir(images_dir)
        except OSError as e:
            self._report(f"清理无引用图片失败：{e}")
            return 0
        for name in names:
            if not name.lower().endswith(".png"):
                continue
            rel = os.path.normcase(os.path.normpath(os.path.join("images", name)))
            if rel in referenced:
                continue
            try:
                os.remove(os.path.join(images_dir, name))
                removed += 1
            except OSError:
                pass
        return removed

    def add_text(self, text):
        """新增一条文字；若与最新一条相同则仅更新时间（去重）。返回 (item, 是否新增)。"""
        now = _now_ms()
        if self.items and self.items[0].get("type") == "text" and self.items[0].get("text") == text:
            self.items[0]["createdAt"] = now
            self._save()
            return self.items[0], False
        item = {
            "id": f"{now}-{uuid.uuid4().hex[:8]}",
            "type": "text",
            "text": text,
            "imageFile": None,
            "createdAt": now,
            "pinned": False,
        }
        self.items.insert(0, item)
        self._trim_to_cap()
        self._save()
        return item, True

    @staticmethod
    def _image_hash(image):
        """把图片按 PNG 编码后取哈希，用于内容去重。"""
        buffer = QBuffer()
        buffer.open(QIODevice.WriteOnly)
        image.save(buffer, "PNG")
        return hashlib.sha256(bytes(buffer.data())).hexdigest()

    def add_image(self, image):
        """保存图片为 PNG 并新增一条；若与最新一张图片内容相同则仅更新时间（去重）。返回 (item, 是否新增)。"""
        now = _now_ms()
        digest = self._image_hash(image)

        # 去重：截图工具常把同一张图多次写入剪贴板，内容相同则只保留一条
        if self.items and self.items[0].get("type") == "image" and self.items[0].get("hash") == digest:
            self.items[0]["createdAt"] = now
            self._save()
            return self.items[0], False

        filename = f"{now}-{uuid.uuid4().hex[:8]}.png"
        rel_path = os.path.join("images", filename)
        abs_path = os.path.join(self.data_dir, rel_path)
        os.makedirs(os.path.dirname(abs_path), exist_ok=True)
        image.save(abs_path, "PNG")
        item = {
            "id": f"{now}-{uuid.uuid4().hex[:8]}",
            "type": "image",
            "text": None,
            "imageFile": rel_path.replace("\\", "/"),
            "hash": digest,
            "ocrText": "",
            "ocrDone": False,
            "createdAt": now,
            "pinned": False,
        }
        self.items.insert(0, item)
        self._trim_to_cap()
        self._save()
        return item, True

    def image_abs_path(self, item):
        return os.path.join(self.data_dir, item.get("imageFile") or "")

    def set_ocr_text(self, item_id, text):
        """写入图片的 OCR 识别文字并标记已完成（空文字也算完成，避免反复识别）。"""
        for item in self.items:
            if item["id"] == item_id:
                item["ocrText"] = text or ""
                item["ocrDone"] = True
                self._save()
                return True
        return False

    def set_pinned(self, item_id, pinned):
        for item in self.items:
            if item["id"] == item_id:
                item["pinned"] = bool(pinned)
                self._save()
                return True
        return False

    def remove_item(self, item_id):
        for i, item in enumerate(self.items):
            if item["id"] == item_id:
                del self.items[i]
                self._delete_image_file(item)
                self._save()
                return True
        return False

    def remove_items(self, ids):
        """批量删除 id 在 ids 中的条目（含图片文件），只落盘一次，返回删除数量。"""
        ids = set(ids)
        kept = []
        removed = 0
        for item in self.items:
            if item["id"] in ids:
                self._delete_image_file(item)
                removed += 1
            else:
                kept.append(item)
        if removed:
            self.items = kept
            self._save()
        return removed

    def take_items(self, ids):
        """从历史移除并返回条目，**暂不删除图片文件**（供删除撤销使用）。

        5 秒撤销窗口结束后由 `purge_items()` 真正删除图片；撤销则用
        `restore_items()` 放回。返回被移除的条目列表。
        """
        ids = set(ids)
        taken, kept = [], []
        for item in self.items:
            (taken if item["id"] in ids else kept).append(item)
        if taken:
            self.items = kept
            self._save()
        return taken

    def purge_items(self, items):
        """真正删除 take_items() 取出的条目对应的图片文件。"""
        for item in items:
            self._delete_image_file(item)

    def restore_items(self, items):
        """把 take_items() 取出的条目放回历史（按 id 去重），返回恢复数量。"""
        existing = {it["id"] for it in self.items}
        add = [it for it in items if it.get("id") not in existing]
        if add:
            self.items.extend(add)
            self.items.sort(key=lambda x: x.get("createdAt", 0), reverse=True)
            self._trim_to_cap()
            self._save()
        return len(add)

    def clear(self):
        for item in self.items:
            self._delete_image_file(item)
        self.items = []
        self._save()

    # —— 导出 / 导入 ——
    def export_to_file(self, path):
        """导出全部历史到单个 JSON 文件（图片 base64 内嵌）。返回导出条数。"""
        items_out = []
        for item in self.items:
            d = dict(item)
            if item.get("type") == "image":
                try:
                    with open(self.image_abs_path(item), "rb") as f:
                        d["imageData"] = base64.b64encode(f.read()).decode("ascii")
                except OSError:
                    d["imageData"] = None  # 图片文件丢失：仍导出条目，但无图
            items_out.append(d)
        payload = {"app": "ClipboardHistory", "version": 1, "exportedAt": _now_ms(), "items": items_out}
        with open(path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        return len(items_out)

    def read_backup(self, path):
        """读取备份文件，返回 (items, error)。不改 store。"""
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, json.JSONDecodeError) as e:
            return None, f"读取失败：{e}"
        items = data.get("items") if isinstance(data, dict) else None
        if not isinstance(items, list):
            return None, "文件格式不正确（缺少 items 列表）。"
        cleaned = [it for it in items if isinstance(it, dict) and it.get("type") in ("text", "image")]
        if not cleaned:
            return None, "文件里没有可导入的记录。"
        return cleaned, None

    @staticmethod
    def _dedup_key(item):
        """合并导入的去重键：文字按内容、图片按 hash。"""
        if item.get("type") == "image":
            return ("image", item.get("hash"))
        return ("text", item.get("text"))

    def _item_from_backup(self, it):
        """把一条备份条目转成可入库的 item；图片数据缺失/损坏返回 None。"""
        t = it.get("type")
        if t == "text":
            text = it.get("text")
            if not isinstance(text, str):
                return None
            return {
                "id": f"{_now_ms()}-{uuid.uuid4().hex[:8]}",
                "type": "text",
                "text": text,
                "imageFile": None,
                "createdAt": int(it.get("createdAt") or 0) or _now_ms(),
                "pinned": bool(it.get("pinned")),
            }
        if t == "image":
            b64 = it.get("imageData")
            if not b64:
                return None
            try:
                raw = base64.b64decode(b64)
            except Exception:
                return None
            if not raw:
                return None
            digest = it.get("hash") or hashlib.sha256(raw).hexdigest()
            filename = f"{_now_ms()}-{uuid.uuid4().hex[:8]}.png"
            rel = os.path.join("images", filename)
            abs_p = os.path.join(self.data_dir, rel)
            os.makedirs(os.path.dirname(abs_p), exist_ok=True)
            try:
                with open(abs_p, "wb") as f:
                    f.write(raw)
            except OSError:
                return None
            return {
                "id": f"{_now_ms()}-{uuid.uuid4().hex[:8]}",
                "type": "image",
                "text": None,
                "imageFile": rel.replace("\\", "/"),
                "hash": digest,
                "ocrText": it.get("ocrText") or "",
                "ocrDone": bool(it.get("ocrDone")),
                "createdAt": int(it.get("createdAt") or 0) or _now_ms(),
                "pinned": bool(it.get("pinned")),
            }
        return None

    def apply_import(self, items, replace):
        """把备份条目写入 store。replace=True 先清空现有；合并时按内容去重。返回导入条数。"""
        if replace:
            self.clear()
        existing_keys = set() if replace else {self._dedup_key(it) for it in self.items}
        imported = []
        for it in items:
            item = self._item_from_backup(it)
            if item is None:
                continue
            key = self._dedup_key(item)
            if not replace and key in existing_keys:
                continue
            imported.append(item)
            if not replace:
                existing_keys.add(key)
        if imported:
            self.items = imported + self.items
            self.items.sort(key=lambda x: x.get("createdAt", 0), reverse=True)
            self._trim_to_cap()
            self._save()
        return len(imported)

    def _delete_image_file(self, item):
        if item.get("type") == "image" and item.get("imageFile"):
            path = os.path.join(self.data_dir, item["imageFile"])
            if os.path.exists(path):
                try:
                    os.remove(path)
                except OSError:
                    pass

    def _trim_to_cap(self):
        """超上限时删最旧的非置顶条目（含图片文件），只改内存不落盘。"""
        if len(self.items) <= MAX_ITEMS:
            return
        drop = len(self.items) - MAX_ITEMS
        kept = []
        for item in reversed(self.items):  # 最旧 → 最新
            if drop > 0 and not item.get("pinned"):
                self._delete_image_file(item)
                drop -= 1
            else:
                kept.append(item)
        self.items = kept[::-1]  # 还原为最新在前

    def cleanup(self):
        """删除过期且未置顶的条目，返回删除数量；retentionDays<=0 表示永久保留。"""
        if not self.items:
            return 0
        days = self.settings.get("retentionDays", 30)
        if days is None or days <= RETENTION_FOREVER:
            return 0  # 永久保留：不按时间清理（条数上限仍由 _trim_to_cap 负责）
        now = _now_ms()
        retention_ms = days * 24 * 3600 * 1000
        kept = []
        removed = 0
        for item in self.items:
            if not item.get("pinned") and (now - item.get("createdAt", 0)) > retention_ms:
                self._delete_image_file(item)
                removed += 1
            else:
                kept.append(item)
        if removed:
            self.items = kept
            self._save()
        return removed
