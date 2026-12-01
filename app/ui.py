"""界面：主窗口、卡片列表、搜索、类型筛选、置顶/删除/复制（淡粉主题）。设计规范见 docs/design-spec.md。"""
import math
import os
import re
import time

from PySide6.QtCore import QEvent, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from app import datadir
from app.autostart import set_auto_start
from app.frosted import FrostedRoot, WallpaperWatcher, blur_pixmap, capture_region, capture_screen
from app.ocr import OcrService
from app.paste import send_ctrl_v
from app.paths import set_data_dir
from app.stats import Stats
from app.store import RETENTION_FOREVER, RETENTION_MAX_DAYS, RETENTION_OPTIONS
from app.win32 import bring_to_front, set_capture_exclusion, set_dark_titlebar

# —— 主题（与 docs/design-spec.md 保持一致）——
THEMES = {
    "pink": {
        "name": "粉色",
        "bg": "#FFFFFF", "bg_soft": "#FDF6F8", "card_border": "#F3D9E0",
        "hover": "#FCE4EC", "accent": "#F8BBD0", "accent_strong": "#EC407A",
        "text": "#4A4A4A", "text_muted": "#9E9E9E", "danger": "#EF5350",
    },
    "white": {
        "name": "纯白",
        "bg": "#FFFFFF", "bg_soft": "#F7F7F7", "card_border": "#E4E4E4",
        "hover": "#F0F0F0", "accent": "#DBDBDB", "accent_strong": "#555555",
        "text": "#333333", "text_muted": "#9E9E9E", "danger": "#EF5350",
    },
    "blue": {
        "name": "蓝色",
        "bg": "#FFFFFF", "bg_soft": "#F4F8FC", "card_border": "#D6E4F0",
        "hover": "#E3F2FD", "accent": "#BBDEFB", "accent_strong": "#1976D2",
        "text": "#3A3A3A", "text_muted": "#9E9E9E", "danger": "#EF5350",
    },
    "green": {
        "name": "绿色",
        "bg": "#FFFFFF", "bg_soft": "#F4FAF6", "card_border": "#D7EBDD",
        "hover": "#E8F5E9", "accent": "#C8E6C9", "accent_strong": "#2E7D32",
        "text": "#3A3A3A", "text_muted": "#9E9E9E", "danger": "#EF5350",
    },
    "dark": {
        "name": "深色",
        "bg": "#1E1E1E", "bg_soft": "#252526", "card_border": "#3A3A3A",
        "hover": "#333333", "accent": "#555555", "accent_strong": "#E0E0E0",
        "text": "#E0E0E0", "text_muted": "#9E9E9E", "danger": "#EF5350",
    },
}

DEFAULT_THEME = "pink"


def get_palette(key):
    """按 key 取主题色板，未知 key 回退粉色。"""
    return THEMES.get(key, THEMES[DEFAULT_THEME])


def _rgba(hex_color, alpha):
    """#RRGGBB → rgba(r, g, b, alpha)，用于毛玻璃半透明表面色。"""
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"rgba({r}, {g}, {b}, {alpha})"

FROST_ALPHA = 172  # 毛玻璃底色薄层的透明度（0-255，越大越不透明越好读）


def frost_tint(palette):
    """毛玻璃底色：主题背景色 + 半透明。"""
    c = QColor(palette["bg"])
    c.setAlpha(FROST_ALPHA)
    return c


def build_style(p):
    """用主题色板生成 QSS 字符串。

    底色由 FrostedRoot 自绘（模糊截图 + 半透明薄层），
    这里的部件背景都是「叠在毛玻璃上」的半透明色，不能再层层叠加不透明底。
    """
    return f"""
QWidget {{
    background: transparent;
    font-family: "Microsoft YaHei", "Segoe UI", sans-serif;
    color: {p["text"]};
}}
QMainWindow {{ background: {p["bg"]}; }}
QDialog, QMessageBox {{
    background: {p["bg"]};
    color: {p["text"]};
}}
QDialog QLabel, QDialog QRadioButton, QDialog QCheckBox,
QMessageBox QLabel {{ background: transparent; color: {p["text"]}; }}
QRadioButton::indicator {{
    width: 14px; height: 14px; border-radius: 7px;
    border: 1px solid {p["card_border"]};
    background: {p["bg_soft"]};
}}
QRadioButton::indicator:checked {{
    background: {p["accent_strong"]};
    border-color: {p["accent_strong"]};
}}
QCheckBox::indicator {{
    width: 13px; height: 13px; border-radius: 3px;
    border: 1px solid {p["card_border"]};
    background: {p["bg_soft"]};
}}
QCheckBox::indicator:checked {{
    background: {p["accent_strong"]};
    border-color: {p["accent_strong"]};
}}
QPushButton#okBtn {{
    background: {p["accent_strong"]};
    color: {p["bg"]};
    border: none;
    border-radius: 8px;
    padding: 6px 18px;
    font-size: 13px;
    font-weight: 600;
}}
QPushButton#okBtn:hover {{ background: {_rgba(p["accent_strong"], 220)}; }}
#topbar {{
    background: transparent;
    border-bottom: 1px solid {p["card_border"]};
}}
#brand {{
    color: {p["accent_strong"]};
    font-size: 15px;
    font-weight: 600;
}}
QLineEdit#searchBox {{
    background: {_rgba(p["bg_soft"], 215)};
    border: 1px solid {p["card_border"]};
    border-radius: 8px;
    padding: 6px 10px;
    font-size: 13px;
    color: {p["text"]};
}}
QLineEdit#searchBox:focus {{
    border: 1px solid {_rgba(p["accent"], 200)};
    background: {_rgba(p["bg"], 235)};
}}
QPushButton#filterBtn {{
    background: {_rgba(p["bg_soft"], 200)};
    border: 1px solid {p["card_border"]};
    border-radius: 14px;
    padding: 3px 12px;
    font-size: 12px;
    color: {p["text_muted"]};
}}
QPushButton#filterBtn:hover {{ background: {_rgba(p["bg_soft"], 225)}; }}
QPushButton#filterBtn:checked {{
    background: {_rgba(p["hover"], 240)};
    border-color: {_rgba(p["accent"], 200)};
    color: {p["accent_strong"]};
    font-weight: 600;
}}
QPushButton#clearBtn {{
    background: transparent;
    border: 1px solid {p["card_border"]};
    border-radius: 8px;
    padding: 6px 10px;
    font-size: 12px;
    color: {p["text_muted"]};
}}
QPushButton#clearBtn:hover {{ color: {p["danger"]}; border-color: {p["danger"]}; }}
QPushButton#toolBtn {{
    background: transparent;
    border: 1px solid {p["card_border"]};
    border-radius: 8px;
    padding: 6px 10px;
    font-size: 12px;
    color: {p["text_muted"]};
}}
QPushButton#toolBtn:hover {{ color: {p["accent_strong"]}; border-color: {_rgba(p["accent"], 200)}; }}
QScrollArea {{ border: none; background: transparent; }}
QWidget#listContainer {{ background: transparent; }}
QFrame#card {{
    background: {_rgba(p["bg"], 215)};
    border: 1px solid {p["card_border"]};
    border-radius: 10px;
}}
QFrame#card:hover {{
    border: 1px solid {_rgba(p["accent"], 200)};
    background: {_rgba(p["bg_soft"], 235)};
}}
QFrame#card[selected="true"] {{
    border: 1px solid {p["accent_strong"]};
    background: {_rgba(p["hover"], 240)};
}}
#cardText {{
    color: {p["text"]};
    font-size: 14px;
}}
#cardTime {{
    color: {p["text_muted"]};
    font-size: 11px;
}}
#pinBadge {{
    color: {p["accent_strong"]};
    font-size: 11px;
    font-weight: 600;
}}
QPushButton#cardBtn {{
    background: transparent;
    border: 1px solid {p["card_border"]};
    border-radius: 6px;
    padding: 2px 8px;
    font-size: 12px;
    color: {p["accent_strong"]};
}}
QPushButton#cardBtn:hover {{ background: {_rgba(p["hover"], 200)}; border-color: {_rgba(p["accent"], 180)}; }}
QPushButton#delBtn {{
    background: transparent;
    border: 1px solid {p["card_border"]};
    border-radius: 6px;
    padding: 2px 8px;
    font-size: 12px;
    color: {p["text_muted"]};
}}
QPushButton#delBtn:hover {{ color: {p["danger"]}; border-color: {p["danger"]}; }}
#emptyHint {{
    color: {p["text_muted"]};
    font-size: 14px;
}}
#statLine {{
    color: {p["text_muted"]};
    font-size: 12px;
}}
QStatusBar {{
    background: transparent;
    color: {p["accent_strong"]};
    font-size: 12px;
    border-top: 1px solid {p["card_border"]};
}}
QStatusBar::item {{ border: none; }}
"""


def format_time(ms):
    t = time.localtime(ms / 1000)
    now = time.localtime()
    if t.tm_year == now.tm_year and t.tm_yday == now.tm_yday:
        return time.strftime("今天 %H:%M", t)
    return time.strftime("%m-%d %H:%M", t)


UNDO_WINDOW_MS = 5000  # 删除后 5 秒内可撤销；图片文件到点才真正删除
UNDO_TICK_MS = 200     # 倒计时刷新间隔


class Card(QFrame):
    clicked = Signal(object)          # 点击卡片主体 → 复制
    pin_requested = Signal(object)    # 置顶/取消置顶
    delete_requested = Signal(object) # 删除

    MAX_W, MAX_H = 240, 200

    def __init__(self, item, image_path=None, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        self.setCursor(Qt.PointingHandCursor)
        self.item = item
        self._select_mode = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(6)

        # 置顶标识
        self.pin_badge = QLabel("已置顶")
        self.pin_badge.setObjectName("pinBadge")
        self.pin_badge.setAttribute(Qt.WA_TransparentForMouseEvents, True)

        # 内容
        content = self._build_image(image_path) if item.get("type") == "image" else self._build_text(item.get("text", ""))

        # 底部行：勾选框（多选模式用）+ 时间 + 置顶 + 删除
        bottom = QHBoxLayout()
        bottom.setSpacing(6)
        self.check = QCheckBox()
        self.check.setCursor(Qt.PointingHandCursor)
        self.check.hide()
        bottom.addWidget(self.check)
        time_label = QLabel(format_time(item.get("createdAt", 0)))
        time_label.setObjectName("cardTime")
        time_label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        bottom.addWidget(time_label)
        bottom.addStretch()

        self.pin_btn = QPushButton("置顶")
        self.pin_btn.setObjectName("cardBtn")
        self.pin_btn.setCursor(Qt.PointingHandCursor)
        self.del_btn = QPushButton("删除")
        self.del_btn.setObjectName("delBtn")
        self.del_btn.setCursor(Qt.PointingHandCursor)
        bottom.addWidget(self.pin_btn)
        bottom.addWidget(self.del_btn)

        layout.addWidget(self.pin_badge)
        layout.addWidget(content)
        layout.addLayout(bottom)

        self.pin_btn.clicked.connect(lambda: self.pin_requested.emit(self.item))
        self.del_btn.clicked.connect(lambda: self.delete_requested.emit(self.item))
        self._update_pin_button()

    def _build_text(self, text):
        display = text if len(text) <= 300 else text[:300] + "…"
        # 在长连续无空格的 ASCII 内容（API key、URL 等）中插入零宽空格，
        # 允许换行，避免把卡片撑得过宽、挤掉右侧的删除按钮。
        display = re.sub(r"([\x21-\x7e]{32})", r"\1​", display)
        label = QLabel(display)
        label.setObjectName("cardText")
        label.setWordWrap(True)
        # QLabel 默认 AutoText：复制来含 <b>/<a> 等标签的内容会被当富文本渲染
        label.setTextFormat(Qt.PlainText)
        label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        return label

    def _build_image(self, image_path):
        container = QWidget()
        container.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        v = QVBoxLayout(container)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)

        pixmap = QPixmap(image_path)
        if not pixmap.isNull() and (pixmap.width() > self.MAX_W or pixmap.height() > self.MAX_H):
            pixmap = pixmap.scaled(self.MAX_W, self.MAX_H, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        img_label = QLabel()
        img_label.setAlignment(Qt.AlignCenter)
        img_label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        if not pixmap.isNull():
            img_label.setPixmap(pixmap)
        else:
            img_label.setText("[图片加载失败]")
        v.addWidget(img_label)

        self.ocr_label = QLabel()
        self.ocr_label.setObjectName("cardTime")
        self.ocr_label.setWordWrap(True)
        self.ocr_label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.ocr_label.hide()
        v.addWidget(self.ocr_label)

        # 已有识别文字（如历史回填后重载）直接显示
        self.set_ocr_text(self.item.get("ocrText") or "")
        return container

    def set_ocr_text(self, text):
        """更新图片卡片下方显示的识别文字预览（截断，悬停看全文）。"""
        if not hasattr(self, "ocr_label"):
            return
        text = (text or "").strip()
        if not text:
            self.ocr_label.hide()
            return
        preview = text if len(text) <= 80 else text[:80] + "…"
        self.ocr_label.setText(preview)
        self.ocr_label.setToolTip(text)
        self.ocr_label.show()

    def _update_pin_button(self):
        pinned = bool(self.item.get("pinned"))
        self.pin_btn.setText("取消置顶" if pinned else "置顶")
        self.pin_badge.setVisible(pinned)

    def set_select_mode(self, on):
        self._select_mode = on
        self.check.setVisible(on)
        if not on:
            self.check.setChecked(False)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            if self._select_mode:
                self.check.setChecked(not self.check.isChecked())
            else:
                self.clicked.emit(self.item)
        super().mouseReleaseEvent(event)


class SettingsDialog(QDialog):
    def __init__(self, current_days, auto_start=False, paste_mode="copy", store=None, parent=None, stats=None, frosted=True):
        super().__init__(parent)
        self.store = store
        self.stats = stats
        self.history_changed = False  # 本面板内导入过历史 → 关闭后需要重建列表
        self.setWindowTitle("设置")
        self.setMinimumWidth(260)
        theme = store.settings.get("theme", DEFAULT_THEME) if store else DEFAULT_THEME
        self.setStyleSheet(build_style(get_palette(theme)))
        set_dark_titlebar(int(self.winId()), theme == "dark")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 16)
        layout.setSpacing(14)

        title = QLabel("保留天数")
        title.setObjectName("brand")
        layout.addWidget(title)

        self.group = QButtonGroup(self)
        self.radio_buttons = {}
        try:
            current = int(current_days)
        except (TypeError, ValueError):
            current = 30
        for days in RETENTION_OPTIONS:
            rb = QRadioButton(f"{days} 天")
            rb.setChecked(days == current)
            self.group.addButton(rb)
            self.radio_buttons[days] = rb
            layout.addWidget(rb)

        self.forever_rb = QRadioButton("永久保留")
        self.forever_rb.setChecked(current == RETENTION_FOREVER)
        self.group.addButton(self.forever_rb)
        layout.addWidget(self.forever_rb)

        custom_row = QHBoxLayout()
        custom_row.setSpacing(8)
        self.custom_rb = QRadioButton("自定义")
        self.group.addButton(self.custom_rb)
        self.custom_spin = QSpinBox()
        self.custom_spin.setRange(1, RETENTION_MAX_DAYS)
        self.custom_spin.setSuffix(" 天")
        is_custom = current not in RETENTION_OPTIONS and current != RETENTION_FOREVER
        self.custom_rb.setChecked(is_custom)
        self.custom_spin.setValue(current if is_custom else 30)
        self.custom_spin.setEnabled(is_custom)
        self.custom_rb.toggled.connect(self.custom_spin.setEnabled)
        custom_row.addWidget(self.custom_rb)
        custom_row.addWidget(self.custom_spin)
        custom_row.addStretch()
        layout.addLayout(custom_row)

        self.auto_start_cb = QCheckBox("开机自动启动")
        self.auto_start_cb.setChecked(auto_start)
        layout.addWidget(self.auto_start_cb)

        paste_title = QLabel("粘贴方式")
        paste_title.setObjectName("brand")
        layout.addWidget(paste_title)
        self.paste_group = QButtonGroup(self)
        self.paste_buttons = {}
        for key, label in (("copy", "复制回剪贴板"), ("autopaste", "自动粘贴")):
            rb = QRadioButton(label)
            rb.setChecked(paste_mode == key)
            self.paste_group.addButton(rb)
            self.paste_buttons[key] = rb
            layout.addWidget(rb)

        theme_title = QLabel("主题")
        theme_title.setObjectName("brand")
        layout.addWidget(theme_title)
        self.theme_group = QButtonGroup(self)
        self.theme_buttons = {}
        for key, palette in THEMES.items():
            rb = QRadioButton(palette["name"])
            rb.setChecked(key == theme)
            self.theme_group.addButton(rb)
            self.theme_buttons[key] = rb
            layout.addWidget(rb)

        self.frosted_cb = QCheckBox("启用毛玻璃背景（关闭更省资源）")
        self.frosted_cb.setChecked(frosted)
        layout.addWidget(self.frosted_cb)

        storage_title = QLabel("存储")
        storage_title.setObjectName("brand")
        layout.addWidget(storage_title)
        self._new_data_dir = None  # 用户选择的新目录；None 表示不迁移
        self.data_dir_path_label = QLabel(self.store.data_dir if self.store else "未初始化")
        self.data_dir_path_label.setObjectName("statLine")
        self.data_dir_path_label.setWordWrap(True)
        self.data_dir_path_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.data_dir_path_label)
        self.data_dir_hint = QLabel(
            datadir.describe_usage(self.store.data_dir) if self.store else "暂无数据"
        )
        self.data_dir_hint.setObjectName("statLine")
        self.data_dir_hint.setWordWrap(True)
        layout.addWidget(self.data_dir_hint)
        self.choose_dir_btn = QPushButton("更改数据目录…")
        self.choose_dir_btn.setObjectName("toolBtn")
        self.choose_dir_btn.setCursor(Qt.PointingHandCursor)
        self.choose_dir_btn.setEnabled(self.store is not None)
        self.choose_dir_btn.clicked.connect(self._choose_data_dir)
        layout.addWidget(self.choose_dir_btn)

        stats_title = QLabel("使用统计")
        stats_title.setObjectName("brand")
        layout.addWidget(stats_title)
        stat_line = QLabel(self.stats.summary() if self.stats else "暂无统计")
        stat_line.setObjectName("statLine")
        stat_line.setWordWrap(True)
        layout.addWidget(stat_line)

        backup_title = QLabel("备份与迁移")
        backup_title.setObjectName("brand")
        layout.addWidget(backup_title)
        self.export_btn = QPushButton("导出历史…")
        self.export_btn.setObjectName("toolBtn")
        self.export_btn.setCursor(Qt.PointingHandCursor)
        self.export_btn.clicked.connect(self._export_history)
        self.import_btn = QPushButton("导入历史…")
        self.import_btn.setObjectName("toolBtn")
        self.import_btn.setCursor(Qt.PointingHandCursor)
        self.import_btn.clicked.connect(self._import_history)
        layout.addWidget(self.export_btn)
        layout.addWidget(self.import_btn)

        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = QPushButton("取消")
        cancel.setObjectName("toolBtn")
        cancel.setCursor(Qt.PointingHandCursor)
        cancel.clicked.connect(self.reject)
        ok = QPushButton("确定")
        ok.setObjectName("okBtn")
        ok.setCursor(Qt.PointingHandCursor)
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        buttons.addWidget(cancel)
        buttons.addWidget(ok)
        layout.addLayout(buttons)

    def selected_days(self):
        if self.forever_rb.isChecked():
            return RETENTION_FOREVER
        if self.custom_rb.isChecked():
            return self.custom_spin.value()
        for days, rb in self.radio_buttons.items():
            if rb.isChecked():
                return days
        return RETENTION_OPTIONS[-1]

    def selected_auto_start(self):
        return self.auto_start_cb.isChecked()

    def selected_paste_mode(self):
        for key, rb in self.paste_buttons.items():
            if rb.isChecked():
                return key
        return "copy"

    def selected_theme(self):
        for key, rb in self.theme_buttons.items():
            if rb.isChecked():
                return key
        return DEFAULT_THEME

    def selected_frosted(self):
        return self.frosted_cb.isChecked()

    def selected_data_dir(self):
        """用户新选的数据目录；None 表示保持不变。"""
        return self._new_data_dir

    def _choose_data_dir(self):
        if not self.store:
            return
        start = self._new_data_dir or self.store.data_dir
        path = QFileDialog.getExistingDirectory(self, "选择数据目录", start)
        if not path:
            return
        path = os.path.abspath(path)
        if os.path.normcase(path) == os.path.normcase(os.path.abspath(self.store.data_dir)):
            self._new_data_dir = None
            self.data_dir_path_label.setText(self.store.data_dir)
            self.data_dir_hint.setText(datadir.describe_usage(self.store.data_dir))
            return
        # 选择时先确认可写，避免确认后才失败
        try:
            os.makedirs(path, exist_ok=True)
            probe = os.path.join(path, ".clipboard-history-write-test")
            with open(probe, "w", encoding="utf-8") as f:
                f.write("ok")
            os.remove(probe)
        except OSError as e:
            QMessageBox.warning(self, "数据目录", f"该文件夹不可写：{e}")
            return
        self._new_data_dir = path
        self.data_dir_path_label.setText(f"{path}\n（确定后迁移数据，程序将退出，需重新打开）")
        self.data_dir_hint.setText(datadir.describe_usage(path))

    def _export_history(self):
        if not self.store or not self.store.items:
            QMessageBox.information(self, "导出历史", "当前没有可导出的历史记录。")
            return
        default_path = os.path.join(os.path.expanduser("~"), "Desktop", f"剪贴板历史-{time.strftime('%Y%m%d')}.json")
        path, _ = QFileDialog.getSaveFileName(self, "导出历史", default_path, "JSON 文件 (*.json)")
        if not path:
            return
        try:
            n = self.store.export_to_file(path)
        except OSError as e:
            QMessageBox.warning(self, "导出失败", f"写入文件失败：{e}")
            return
        QMessageBox.information(self, "导出成功", f"已导出 {n} 条历史记录。")

    def _import_history(self):
        if not self.store:
            return
        path, _ = QFileDialog.getOpenFileName(self, "导入历史", "", "JSON 文件 (*.json)")
        if not path:
            return
        items, err = self.store.read_backup(path)
        if err:
            QMessageBox.warning(self, "导入失败", err)
            return
        box = QMessageBox(self)
        box.setWindowTitle("导入历史")
        box.setText(f"将从该文件导入 {len(items)} 条记录，如何处理现有历史？")
        merge_btn = box.addButton("合并导入", QMessageBox.AcceptRole)
        replace_btn = box.addButton("覆盖导入", QMessageBox.DestructiveRole)
        box.addButton("取消", QMessageBox.RejectRole)
        box.exec()
        clicked = box.clickedButton()
        if clicked is replace_btn:
            replace = True
        elif clicked is merge_btn:
            replace = False
        else:
            return
        try:
            n = self.store.apply_import(items, replace)
        except Exception as e:
            QMessageBox.warning(self, "导入失败", f"导入出错：{e}")
            return
        self.history_changed = True
        QMessageBox.information(self, "导入成功", f"已导入 {n} 条记录。")


class MainWindow(QMainWindow):
    def __init__(self, store, watcher=None):
        super().__init__()
        self.store = store
        self.watcher = watcher
        self.cards = []
        self.current_filter = "all"
        self.select_mode = False
        self._selected_card = None
        self._backdrop_screen = None
        self._backdrop_geometry = None
        self._backdrop_dpr = 1.0
        self._backdrop_time = 0.0
        self._capture_excluded = False
        self._live_timer = QTimer(self)
        self._live_timer.setInterval(200)  # 5 帧/秒；实测单次截取≈8ms
        self._live_timer.timeout.connect(self._live_tick)
        self._dragging = False
        self._drag_timer = QTimer(self)
        self._drag_timer.setSingleShot(True)
        self._drag_timer.setInterval(180)
        self._drag_timer.timeout.connect(self._end_drag)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setWindowTitle("历史剪贴板")
        self.resize(520, 640)
        self.setMinimumSize(400, 480)
        self.ocr = OcrService(self)
        self.ocr.result_ready.connect(self._on_ocr_ready)
        self.stats = Stats(getattr(store, "data_dir", None))
        self._build_ui()
        # 删除撤销：状态栏右侧按钮 + 5 秒待删除区（图片此时还没删）
        self._pending_delete = None
        self.undo_btn = QPushButton("撤销删除")
        self.undo_btn.setObjectName("toolBtn")
        self.undo_btn.setCursor(Qt.PointingHandCursor)
        self.undo_btn.clicked.connect(self._undo_delete)
        self.undo_btn.hide()
        self.statusBar().addPermanentWidget(self.undo_btn)
        # 毛玻璃开启时把窗口排除出屏幕截图（可见时重截底图不截到自己）；
        # 关闭时不排除，系统截图/录屏/屏幕共享能正常拍到本窗口（_build_ui 里
        # apply_theme 可能已按开启状态设过，这里补设一次并幂等）
        if self._frosted_enabled() and not self._capture_excluded:
            self._capture_excluded = set_capture_exclusion(int(self.winId()))
        # 壁纸变化（含 Windows 自动轮换壁纸）时刷新底图
        self._wallpaper_watcher = WallpaperWatcher(self._on_wallpaper_changed)
        QApplication.instance().installNativeEventFilter(self._wallpaper_watcher)

    def _build_ui(self):
        root = FrostedRoot()
        root.setObjectName("root")
        self.frosted = root
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # 顶部栏（两行：品牌+搜索+清空 / 类型筛选）
        topbar = QWidget()
        topbar.setObjectName("topbar")
        topbar_v = QVBoxLayout(topbar)
        topbar_v.setContentsMargins(16, 10, 16, 10)
        topbar_v.setSpacing(8)

        row_a = QHBoxLayout()
        row_a.setSpacing(8)
        brand = QLabel("历史剪贴板")
        brand.setObjectName("brand")
        self.search_box = QLineEdit()
        self.search_box.setObjectName("searchBox")
        self.search_box.setPlaceholderText("搜索文字 / 图片内容…")
        self.search_box.setClearButtonEnabled(True)
        self.search_box.textChanged.connect(self._apply_filter)
        self.search_box.installEventFilter(self)
        self.settings_btn = QPushButton("设置")
        self.settings_btn.setObjectName("toolBtn")
        self.settings_btn.setCursor(Qt.PointingHandCursor)
        self.settings_btn.clicked.connect(self._open_settings)

        self.clear_btn = QPushButton("清空")
        self.clear_btn.setObjectName("clearBtn")
        self.clear_btn.setCursor(Qt.PointingHandCursor)
        self.clear_btn.clicked.connect(self._clear_all)
        row_a.addWidget(brand)
        row_a.addWidget(self.search_box, 1)
        row_a.addWidget(self.settings_btn)
        row_a.addWidget(self.clear_btn)

        row_b = QHBoxLayout()
        row_b.setSpacing(8)
        self.filter_group = QButtonGroup(self)
        self.filter_group.setExclusive(True)
        for key, label in (("all", "全部"), ("text", "文字"), ("image", "图片")):
            btn = QPushButton(label)
            btn.setObjectName("filterBtn")
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda checked, k=key: self._set_filter(k))
            self.filter_group.addButton(btn)
            row_b.addWidget(btn)
            if key == "all":
                btn.setChecked(True)
        row_b.addStretch()

        self.multi_btn = QPushButton("多选")
        self.multi_btn.setObjectName("filterBtn")
        self.multi_btn.setCheckable(True)
        self.multi_btn.setCursor(Qt.PointingHandCursor)
        self.multi_btn.clicked.connect(self._toggle_select_mode)
        row_b.addWidget(self.multi_btn)

        # 多选操作条（默认隐藏）：全选 / 删除选中 / 取消
        self.select_bar = QWidget()
        select_layout = QHBoxLayout(self.select_bar)
        select_layout.setContentsMargins(0, 0, 0, 0)
        select_layout.setSpacing(8)
        self.select_all_btn = QPushButton("全选")
        self.select_all_btn.setObjectName("toolBtn")
        self.select_all_btn.setCursor(Qt.PointingHandCursor)
        self.select_all_btn.clicked.connect(self._select_all)
        self.delete_selected_btn = QPushButton("删除选中 (0)")
        self.delete_selected_btn.setObjectName("clearBtn")
        self.delete_selected_btn.setCursor(Qt.PointingHandCursor)
        self.delete_selected_btn.clicked.connect(self._delete_selected)
        self.cancel_select_btn = QPushButton("取消")
        self.cancel_select_btn.setObjectName("toolBtn")
        self.cancel_select_btn.setCursor(Qt.PointingHandCursor)
        self.cancel_select_btn.clicked.connect(lambda: self._set_select_mode(False))
        select_layout.addWidget(self.select_all_btn)
        select_layout.addWidget(self.delete_selected_btn)
        select_layout.addStretch()
        select_layout.addWidget(self.cancel_select_btn)
        self.select_bar.setVisible(False)

        topbar_v.addLayout(row_a)
        topbar_v.addLayout(row_b)
        topbar_v.addWidget(self.select_bar)

        # 空状态提示
        self.hint = QLabel("复制内容后，会显示在这里")
        self.hint.setObjectName("emptyHint")
        self.hint.setAlignment(Qt.AlignCenter)

        # 卡片滚动区
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        # 方向键留给主窗口做选中导航，不要被滚动区吃掉
        self.scroll.setFocusPolicy(Qt.NoFocus)
        self.container = QWidget()
        self.container.setObjectName("listContainer")
        self.container.setFocusPolicy(Qt.NoFocus)
        self.list_layout = QVBoxLayout(self.container)
        self.list_layout.setContentsMargins(12, 12, 12, 12)
        self.list_layout.setSpacing(10)
        self.list_layout.addStretch()
        self.scroll.setWidget(self.container)
        # 让滚动区视口不绘制不透明背景，毛玻璃模糊才能透出来
        self.scroll.viewport().setAttribute(Qt.WA_TranslucentBackground, True)

        layout.addWidget(topbar)
        layout.addWidget(self.hint, 1)
        layout.addWidget(self.scroll, 1)

        self.setCentralWidget(root)
        self.apply_theme()
        self._refresh_empty_state()

    def apply_theme(self):
        """按当前设置的主题重新应用 QSS，并同步毛玻璃底色。"""
        theme = self.store.settings.get("theme", DEFAULT_THEME)
        palette = get_palette(theme)
        self.setStyleSheet(build_style(palette))
        self.frosted.set_fallback(QColor(palette["bg"]))
        self.frosted.set_tint(frost_tint(palette))
        self._apply_frosted_setting()
        set_dark_titlebar(int(self.winId()), theme == "dark")

    def _frosted_enabled(self):
        return bool(self.store.settings.get("frosted", True))

    def _apply_frosted_setting(self):
        """按设置开关毛玻璃（不用重设整窗 QSS，切换主题时才走 apply_theme）。"""
        enabled = self._frosted_enabled()
        self.frosted.set_enabled(enabled)
        if enabled:
            # 开启毛玻璃：需要排除出截图，可见时重截底图才不会截到自己
            if not self._capture_excluded:
                self._capture_excluded = set_capture_exclusion(int(self.winId()))
            if self.isVisible() and self._capture_excluded:
                self._live_timer.start()
                self._capture_backdrop()
        else:  # 关闭毛玻璃：停掉实时刷新与拖动计时，不再截屏
            self._live_timer.stop()
            self._drag_timer.stop()
            self._dragging = False
            # 撤销截图排除，恢复系统截图/录屏；失败则保持现状（重启后彻底恢复）
            if self._capture_excluded:
                if set_capture_exclusion(int(self.winId()), exclude=False):
                    self._capture_excluded = False

    # —— 毛玻璃底色 ——
    def _on_wallpaper_changed(self):
        """系统换了壁纸：立即重截（窗口已销毁/节流期内/毛玻璃关闭则忽略）。"""
        try:
            if not self._frosted_enabled():
                return
            if time.time() - self._backdrop_time > 1.0:
                self._capture_backdrop()
        except RuntimeError:
            pass  # 窗口对象已销毁

    def _begin_drag(self):
        """拖动窗口：改用整屏底图，裁取区域始终在范围内，画面不会越界/跳动。"""
        if not hasattr(self, "frosted") or not self._frosted_enabled():
            return
        if not self._dragging:
            self._dragging = True
            self._live_timer.stop()
            self._capture_backdrop_full()
        self._drag_timer.start()

    def _end_drag(self):
        """拖动结束：切回只截窗口区域的实时刷新。"""
        self._dragging = False
        if not self._frosted_enabled():
            return
        self._capture_backdrop()
        if self.isVisible() and self._capture_excluded:
            self._live_timer.start()

    def _capture_backdrop_full(self):
        """截取整屏作为底图（拖动时用），绘制时按窗口全局位置裁取。"""
        if not self._frosted_enabled():
            return
        screen = QApplication.screenAt(self.frameGeometry().center())
        if screen is None:
            screen = self.screen() or QApplication.primaryScreen()
        if screen is None:
            return
        pm, origin = capture_screen(screen)
        if pm.isNull():
            return
        self.frosted.set_backdrop(blur_pixmap(pm), origin, screen.devicePixelRatio())
        self._backdrop_screen = screen
        self._backdrop_geometry = screen.geometry()
        self._backdrop_dpr = screen.devicePixelRatio()
        self._backdrop_time = time.time()

    def _capture_backdrop(self):
        """截取毛玻璃区域（窗口客户区）作为模糊底色；可见时需截图排除已生效，否则跳过。"""
        if not self._frosted_enabled():
            return  # 设置里关掉了毛玻璃：不截屏、不占资源
        if getattr(self, "_dragging", False):
            return  # 拖动中保持整屏底图，避免裁取越界
        if self.isVisible() and not self._capture_excluded:
            return  # 窗口可见且无法排除出截图 → 会把自身截进去，宁可用旧底图 + 兜底色
        root = self.frosted
        w, h = root.width(), root.height()
        if w <= 1 or h <= 1:
            return
        top = root.mapToGlobal(QPoint(0, 0))
        screen = QApplication.screenAt(top + QPoint(w // 2, h // 2))
        if screen is None:
            screen = self.screen() or QApplication.primaryScreen()
        if screen is None:
            return
        # 只截窗口区域：实测约 8ms（整屏约 39ms），足以支撑每 200ms 一次的实时刷新
        pm = capture_region(screen, top.x(), top.y(), w, h)
        if pm.isNull():
            return
        self.frosted.set_backdrop(blur_pixmap(pm), top, screen.devicePixelRatio())
        self._backdrop_screen = screen
        self._backdrop_geometry = screen.geometry()
        self._backdrop_dpr = screen.devicePixelRatio()
        self._backdrop_time = time.time()

    def _live_tick(self):
        """实时刷新：窗口开着时定期重截，背景动起来也跟得上。"""
        if not self._frosted_enabled():
            self._live_timer.stop()
            return
        if self.isVisible() and not self.isMinimized():
            self._capture_backdrop()

    def _maybe_recapture(self):
        """跨屏 / 分辨率或缩放变化时重截底图。"""
        screen = QApplication.screenAt(self.frameGeometry().center())
        if screen is None:
            return
        if (
            screen is not self._backdrop_screen
            or screen.geometry() != self._backdrop_geometry
            or screen.devicePixelRatio() != self._backdrop_dpr
        ):
            if self._dragging:
                self._capture_backdrop_full()  # 拖到另一块屏：换整屏底图
            else:
                self._capture_backdrop()

    def event(self, e):
        # QWidget 没有 windowActivateEvent 虚函数，只能在 event() 里拦激活事件。
        # 回到窗口时桌面壁纸可能换过：刷新底图（1.5 秒节流，避免频繁截屏）。
        if (
            e.type() == QEvent.WindowActivate
            and hasattr(self, "frosted")
            and self._frosted_enabled()
            and time.time() - getattr(self, "_backdrop_time", 0.0) > 1.5
        ):
            self._capture_backdrop()
        return super().event(e)

    def showEvent(self, event):
        super().showEvent(event)
        # 能排除出截图（窗口可见时也能安全重截）且毛玻璃开启才开实时刷新
        if self._capture_excluded and self._frosted_enabled():
            self._live_timer.start()

    def hideEvent(self, event):
        super().hideEvent(event)
        self._live_timer.stop()
        self._drag_timer.stop()
        self._dragging = False

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "frosted"):
            self.frosted.update()

    def moveEvent(self, event):
        super().moveEvent(event)
        if hasattr(self, "frosted"):
            self.frosted.update()
        self._maybe_recapture()
        if self.isVisible():  # 只有可见窗口才可能被拖动（隐藏时 move 多是程序设置位置）
            self._begin_drag()

    # —— 列表与状态 ——
    def _refresh_empty_state(self):
        if not self.cards:
            self.hint.setText("复制内容后，会显示在这里")
            self.hint.setVisible(True)
            self.scroll.setVisible(False)
            return
        visible = sum(1 for c in self.cards if not c.isHidden())
        if visible == 0:
            self.hint.setText("没有匹配的内容")
            self.hint.setVisible(True)
            self.scroll.setVisible(False)
        else:
            self.hint.setVisible(False)
            self.scroll.setVisible(True)

    def load_items(self, items):
        for item in reversed(items):
            self._add_card(item)
        self._reorder()
        self._refresh_empty_state()

    def add_item(self, item):
        # 只统计真正新增的条目（去重不会走到这里）
        self.stats.record(item.get("type"))
        self._add_card(item)
        self._reorder()
        self._refresh_empty_state()

    def _add_card(self, item):
        image_path = self.store.image_abs_path(item) if item.get("type") == "image" else None
        card = Card(item, image_path)
        card.clicked.connect(self._on_card_clicked)
        card.pin_requested.connect(self._on_pin)
        card.delete_requested.connect(self._on_delete)
        card.check.toggled.connect(self._update_select_bar)
        self.cards.append(card)
        self.list_layout.insertWidget(0, card)
        # 图片且尚未识别过 → 提交后台 OCR（新增与历史回填都走这里）
        if item.get("type") == "image" and not item.get("ocrDone"):
            self.ocr.submit(item["id"], image_path)

    def _reorder(self):
        self.cards.sort(key=lambda c: (not c.item.get("pinned", False), -c.item.get("createdAt", 0)))
        for i, card in enumerate(self.cards):
            self.list_layout.insertWidget(i, card)

    # —— 键盘导航 ——
    def _visible_cards(self):
        """按布局顺序返回当前可见的卡片（搜索/筛选后隐藏的不算）。"""
        out = []
        for i in range(self.list_layout.count()):
            w = self.list_layout.itemAt(i).widget()
            if isinstance(w, Card) and not w.isHidden():
                out.append(w)
        return out

    def _set_selected(self, card):
        """设置选中卡片（None 表示清除），用动态属性驱动 QSS 描边。"""
        if self._selected_card is card:
            return
        for c in (self._selected_card, card):
            if c is None:
                continue
            c.setProperty("selected", c is card)
            c.style().unpolish(c)
            c.style().polish(c)
            c.update()
        self._selected_card = card
        if card is not None:
            self.scroll.ensureWidgetVisible(card, 0, 12)

    def _clear_selection(self):
        self._set_selected(None)

    def _move_selection(self, delta):
        cards = self._visible_cards()
        if not cards:
            return
        if self._selected_card in cards:
            i = max(0, min(len(cards) - 1, cards.index(self._selected_card) + delta))
        else:
            i = 0 if delta > 0 else len(cards) - 1
        self._set_selected(cards[i])

    def _activate_selected(self):
        """回车：使用选中项；没有选中就用第一条可见卡片。"""
        cards = self._visible_cards()
        if not cards:
            return
        card = self._selected_card if self._selected_card in cards else cards[0]
        self._set_selected(card)
        self._on_card_clicked(card.item)

    def keyPressEvent(self, event):
        key = event.key()
        if key in (Qt.Key_Up, Qt.Key_Down):
            self._move_selection(-1 if key == Qt.Key_Up else 1)
            event.accept()
            return
        if key in (Qt.Key_Return, Qt.Key_Enter):
            self._activate_selected()
            event.accept()
            return
        if key == Qt.Key_Delete and self._selected_card is not None:
            self._on_delete(self._selected_card.item)
            event.accept()
            return
        if key == Qt.Key_Escape:
            self.hide()
            event.accept()
            return
        if key == Qt.Key_F and event.modifiers() & Qt.ControlModifier:
            self.search_box.setFocus()
            self.search_box.selectAll()
            event.accept()
            return
        super().keyPressEvent(event)

    def eventFilter(self, obj, event):
        """搜索框内 ↓ 进入列表、Enter 直接使用选中项。"""
        if obj is self.search_box and event.type() == QEvent.KeyPress:
            if event.key() == Qt.Key_Down:
                cards = self._visible_cards()
                if cards:
                    self.setFocus(Qt.OtherFocusReason)
                    self._set_selected(cards[0])
                return True
            if event.key() in (Qt.Key_Return, Qt.Key_Enter):
                self._activate_selected()
                return True
        return super().eventFilter(obj, event)

    # —— 操作 ——
    def _on_card_clicked(self, item):
        for card in self.cards:
            if card.item is item:
                self._set_selected(card)
                break
        if self.watcher is None:
            return
        if item.get("type") == "image":
            self.watcher.copy_image(self.store.image_abs_path(item))
        else:
            self.watcher.copy_text(item.get("text", ""))

        if self.store.settings.get("pasteMode") == "autopaste":
            # 隐藏窗口，稍后向上一个窗口模拟 Ctrl+V
            self.hide()
            QTimer.singleShot(250, send_ctrl_v)
        else:
            self.statusBar().showMessage("已复制到剪贴板", 1500)

    def _on_pin(self, item):
        new_pinned = not bool(item.get("pinned"))
        self.store.set_pinned(item["id"], new_pinned)
        for card in self.cards:
            if card.item is item:
                card._update_pin_button()
                break
        self._reorder()

    def _on_delete(self, item):
        taken = self.store.take_items([item["id"]])
        for card in self.cards:
            if card.item is item:
                if self._selected_card is card:
                    self._selected_card = None  # 卡片即将销毁，别再引用
                self.list_layout.removeWidget(card)
                card.deleteLater()
                self.cards.remove(card)
                break
        self._stage_delete(taken)
        self._refresh_empty_state()

    # —— 多选批量删除 ——
    def _set_select_mode(self, on):
        self.select_mode = on
        self.multi_btn.setChecked(on)
        self.select_bar.setVisible(on)
        for card in self.cards:
            card.set_select_mode(on)
        self._update_select_bar()

    def _toggle_select_mode(self):
        self._set_select_mode(not self.select_mode)

    def _update_select_bar(self):
        n = sum(1 for c in self.cards if c.check.isChecked())
        self.delete_selected_btn.setText(f"删除选中 ({n})")
        self.delete_selected_btn.setEnabled(n > 0)

    def _select_all(self):
        for card in self.cards:
            if card.isVisible():
                card.check.setChecked(True)
        self._update_select_bar()

    def _delete_selected(self):
        selected = [c for c in self.cards if c.check.isChecked()]
        if not selected:
            return
        ret = QMessageBox.question(
            self, "删除", f"确定删除选中的 {len(selected)} 条记录吗？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if ret != QMessageBox.Yes:
            return
        taken = self.store.take_items([c.item["id"] for c in selected])
        for card in selected:
            if self._selected_card is card:
                self._selected_card = None
            self.list_layout.removeWidget(card)
            card.deleteLater()
            self.cards.remove(card)
        self._stage_delete(taken)
        self._set_select_mode(False)
        self._refresh_empty_state()

    def _clear_all(self):
        if not self.cards:
            return
        ret = QMessageBox.question(
            self, "清空", "确定要清空全部历史吗？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if ret != QMessageBox.Yes:
            return
        taken = self.store.take_items([c.item["id"] for c in self.cards])
        self._selected_card = None
        for card in self.cards:
            self.list_layout.removeWidget(card)
            card.deleteLater()
        self.cards.clear()
        self._stage_delete(taken)
        self._refresh_empty_state()

    # —— 删除撤销 ——
    def _stage_delete(self, items):
        """删除后进入 5 秒撤销窗口；图片文件此时不删，到点才真正删除。"""
        if not items:
            return
        self._finalize_pending_delete()  # 若上一批还没到点，先把它落定
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.setInterval(UNDO_WINDOW_MS)
        timer.timeout.connect(self._finalize_pending_delete)
        timer.start()
        ticker = QTimer(self)
        ticker.setInterval(UNDO_TICK_MS)
        ticker.timeout.connect(self._update_undo_countdown)
        ticker.start()
        self._pending_delete = {
            "items": items,
            "timer": timer,
            "ticker": ticker,
            "deadline": time.monotonic() + UNDO_WINDOW_MS / 1000.0,
        }
        self.undo_btn.show()
        self._update_undo_countdown()

    def _update_undo_countdown(self):
        """按剩余时间刷新按钮与状态栏的倒计时（5s → 1s）。"""
        pending = self._pending_delete
        if not pending:
            return
        remaining = max(1, math.ceil(pending["deadline"] - time.monotonic()))
        self.undo_btn.setText(f"撤销删除 ({remaining}s)")
        self.statusBar().showMessage(
            f"已删除 {len(pending['items'])} 条，{remaining} 秒内可撤销"
        )

    def _finalize_pending_delete(self):
        pending = self._pending_delete
        self._pending_delete = None
        if pending:
            pending["timer"].stop()
            pending["timer"].deleteLater()
            pending["ticker"].stop()
            pending["ticker"].deleteLater()
            self.store.purge_items(pending["items"])
            self.statusBar().clearMessage()
        self.undo_btn.hide()

    def _undo_delete(self):
        pending = self._pending_delete
        if not pending:
            return
        self._pending_delete = None
        pending["timer"].stop()
        pending["timer"].deleteLater()
        pending["ticker"].stop()
        pending["ticker"].deleteLater()
        n = self.store.restore_items(pending["items"])
        self.undo_btn.hide()
        self.statusBar().showMessage(f"已恢复 {n} 条", 2000)
        # 只补回被恢复的卡片，不重建整个列表（reload 会重新解码所有图片，导致卡顿）
        restored_ids = {it.get("id") for it in self.store.items}
        card_ids = {c.item.get("id") for c in self.cards}
        for item in pending["items"]:
            item_id = item.get("id")
            if item_id in restored_ids and item_id not in card_ids:
                self._add_card(item)
                card_ids.add(item_id)
        self._reorder()
        self._apply_filter()
        self._refresh_empty_state()

    def _open_settings(self):
        before = {
            "retentionDays": self.store.settings.get("retentionDays", 30),
            "autoStart": self.store.settings.get("autoStart", False),
            "pasteMode": self.store.settings.get("pasteMode", "copy"),
            "theme": self.store.settings.get("theme", DEFAULT_THEME),
            "frosted": self._frosted_enabled(),
        }
        dlg = SettingsDialog(
            before["retentionDays"],
            before["autoStart"],
            before["pasteMode"],
            store=self.store,
            parent=self,
            stats=self.stats,
            frosted=before["frosted"],
        )
        accepted = dlg.exec() == QDialog.Accepted
        self._apply_settings(dlg, accepted, before)

    def _apply_settings(self, dlg, accepted, before):
        """关闭设置面板后只做真正有变化的刷新，避免每次关面板都重建全部卡片（会卡顿）。"""
        changes = set()
        if accepted:
            if dlg.selected_days() != before["retentionDays"]:
                self.store.set_retention_days(dlg.selected_days())  # 内含 cleanup()
                changes.add("days")
            if dlg.selected_auto_start() != before["autoStart"]:
                self.store.set_auto_start(dlg.selected_auto_start())
                set_auto_start(dlg.selected_auto_start())
                changes.add("autoStart")
            if dlg.selected_paste_mode() != before["pasteMode"]:
                self.store.set_paste_mode(dlg.selected_paste_mode())
                changes.add("pasteMode")
            if dlg.selected_theme() != before["theme"]:
                self.store.set_theme(dlg.selected_theme())
                changes.add("theme")
            if dlg.selected_frosted() != before["frosted"]:
                self.store.set_frosted(dlg.selected_frosted())
                changes.add("frosted")
            if changes:
                self.statusBar().showMessage("设置已保存", 1500)
        if "theme" in changes:
            self.apply_theme()  # 重设 QSS（约 0.5s/300 条，只在换主题时做）
        elif "frosted" in changes:
            self._apply_frosted_setting()  # 只开关底图，不重建卡片、不重设 QSS
        # 只有导入过历史、或保留期变化（可能清掉了过期项）才需要重建列表
        if getattr(dlg, "history_changed", False) or "days" in changes:
            self.reload()
        # 数据目录变更放最后：先把其它设置写进旧目录，再整体复制到新目录
        if accepted and hasattr(dlg, "selected_data_dir"):
            new_dir = dlg.selected_data_dir()
            if new_dir:
                self._change_data_dir(new_dir)

    def _change_data_dir(self, new_dir):
        """迁移当前数据到 new_dir，写指针后退出程序（重启才生效）。"""
        old_dir = self.store.data_dir
        overwrite = False
        if os.path.isfile(os.path.join(new_dir, "history.json")):
            ret = QMessageBox.question(
                self,
                "数据目录",
                f"目标文件夹已有历史数据：\n{new_dir}\n\n继续会覆盖同名文件，是否继续？",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if ret != QMessageBox.Yes:
                return
            overwrite = True
        try:
            result = datadir.migrate(old_dir, new_dir, overwrite=overwrite)
        except datadir.TargetNotEmptyError:
            QMessageBox.warning(self, "数据目录", "目标文件夹已有历史数据，已取消迁移。")
            return
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "数据目录", f"迁移失败，仍使用原目录：\n{e}")
            return
        try:
            set_data_dir(new_dir)
        except OSError as e:
            QMessageBox.warning(
                self,
                "数据目录",
                f"数据已复制到新目录，但保存目录设置失败，仍使用原目录：\n{e}",
            )
            return
        QMessageBox.information(
            self,
            "数据目录",
            f"已迁移 {result['files']} 个文件（{datadir.format_size(result['bytes'])}）到：\n"
            f"{new_dir}\n\n原目录数据保留未删除。程序将退出，请重新打开以使用新目录。",
        )
        QApplication.instance().quit()

    def toggle_visible(self):
        # 窗口当前获得焦点时隐藏；否则（隐藏或虽可见但被遮挡）都带到前台
        if self.isActiveWindow():
            self.hide()
        else:
            self.show_window()

    def show_window(self):
        # 隐藏时截图最稳妥；可见时只有「已排除出截屏」才安全重截。
        # 每次呼出都重截，壁纸换了也能立刻反映。
        if not self.isVisible() or self._capture_excluded:
            self._capture_backdrop()
        self.show()
        self.activateWindow()
        self.raise_()
        if self.isMinimized():
            self.showNormal()
        # Windows 限制后台进程抢焦点，用原生 API 强制带到前台
        bring_to_front(int(self.winId()))
        # 打开时若没有选中项，默认选中第一条，回车即可使用
        if self._selected_card is None:
            cards = self._visible_cards()
            if cards:
                self._set_selected(cards[0])

    def closeEvent(self, event):
        # 关闭窗口时最小化到托盘，不退出
        event.ignore()
        self.hide()

    def reload(self):
        self._selected_card = None
        for card in self.cards:
            self.list_layout.removeWidget(card)
            card.deleteLater()
        self.cards.clear()
        self.load_items(self.store.items)
        self._set_select_mode(False)
        self._apply_filter()

    # —— 筛选 ——
    def _set_filter(self, key):
        self.current_filter = key
        self._apply_filter()

    def _apply_filter(self):
        q = self.search_box.text().strip().lower()
        f = self.current_filter
        # 筛选/搜索变化时清空勾选，避免误删被隐藏的已勾选项
        if self.select_mode:
            for card in self.cards:
                if card.check.isChecked():
                    card.check.setChecked(False)
        for card in self.cards:
            want = self._matches_filter(card.item, q, f)
            # 只切换真正变化的卡片：对已可见的卡片重复 setVisible(True) 会触发整页重排
            if card.isHidden() == want:
                card.setVisible(want)
        # 选中项被搜掉了就取消选中，避免回车作用到看不见的卡片
        if self._selected_card is not None and self._selected_card.isHidden():
            self._clear_selection()
        self._refresh_empty_state()

    def _matches_filter(self, item, q, f):
        if f == "text" and item.get("type") != "text":
            return False
        if f == "image" and item.get("type") != "image":
            return False
        return not q or self._matches(item, q)

    def _matches(self, item, q):
        """文字按内容、图片按 OCR 识别文字做子串匹配（不区分大小写）。

        空格分隔的多个关键词需全部命中（AND）。
        """
        if item.get("type") == "image":
            haystack = (item.get("ocrText") or "").lower()
        else:
            haystack = (item.get("text") or "").lower()
        return all(term in haystack for term in q.split())

    def _on_ocr_ready(self, item_id, text):
        """OCR 结果回主线程：写回 store，刷新对应卡片预览并重跑搜索过滤。"""
        self.store.set_ocr_text(item_id, text)
        for card in self.cards:
            if card.item.get("id") == item_id and card.item.get("type") == "image":
                card.set_ocr_text(text)
                break
        self._apply_filter()
