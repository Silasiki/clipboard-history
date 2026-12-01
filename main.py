"""历史剪贴板 —— 程序入口

设计规范见 docs/design-spec.md，技术方案见 docs/technical.md。
"""

import sys

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QIcon
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

from app.autostart import is_auto_start_enabled, set_auto_start
from app.clipboard_watcher import ClipboardWatcher
from app.hotkey import GlobalHotkey
from app.paths import resource_path, twin_page_path
from app.single_instance import is_first_instance, is_show_requested
from app.store import Store
from app.ui import MainWindow


def main():
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)

    # 单实例保护：已有实例在运行则通知它显示窗口，本进程退出
    if not is_first_instance():
        sys.exit(0)

    icon = QIcon(resource_path("assets/icon.png"))
    app.setWindowIcon(icon)

    store = Store()
    watcher = ClipboardWatcher(store)
    window = MainWindow(store, watcher)
    # 退出时把「删除待撤销」的图片落定，避免留下孤儿文件
    app.aboutToQuit.connect(window._finalize_pending_delete)

    # 若已开启开机自启，刷新启动命令，确保带上 --hidden 静默启动参数
    if is_auto_start_enabled():
        set_auto_start(True)

    watcher.new_text.connect(window.add_item)
    watcher.new_image.connect(window.add_item)

    # 系统托盘
    tray = QSystemTrayIcon(icon, app)
    tray.setToolTip("历史剪贴板")
    tray_menu = QMenu()
    show_action = QAction("显示 / 隐藏", tray_menu)
    show_action.triggered.connect(window.toggle_visible)
    quit_action = QAction("退出", tray_menu)
    quit_action.triggered.connect(app.quit)
    tray_menu.addAction(show_action)
    menu_sep = tray_menu.addSeparator()
    tray_menu.addAction(quit_action)
    tray.setContextMenu(tray_menu)

    # —— 暂停记录（不持久化，重启后自动恢复） ——
    pause_state = {"mode": None}
    pause_timer = QTimer(app)
    pause_timer.setSingleShot(True)

    pause_menu = QMenu("记录", tray_menu)
    tray_menu.insertMenu(menu_sep, pause_menu)  # insertMenu 返回 QAction，菜单要单独持有
    pause_30 = QAction("暂停记录 30 分钟", pause_menu)
    pause_30.setCheckable(True)
    pause_session = QAction("暂停记录（直到重启）", pause_menu)
    pause_session.setCheckable(True)
    pause_menu.addAction(pause_30)
    pause_menu.addAction(pause_session)

    def sync_pause_ui():
        paused = watcher.is_paused()
        # 代码设置勾选状态时不要再触发 toggled，避免递归
        pause_30.blockSignals(True)
        pause_session.blockSignals(True)
        pause_30.setChecked(paused and pause_state["mode"] == "30m")
        pause_session.setChecked(paused and pause_state["mode"] == "session")
        pause_30.blockSignals(False)
        pause_session.blockSignals(False)
        tray.setToolTip("历史剪贴板（已暂停记录）" if paused else "历史剪贴板")
        if paused:
            label = "30 分钟后自动恢复" if pause_state["mode"] == "30m" else "直到重启"
            window.statusBar().showMessage(f"已暂停记录（{label}）", 3000)
        else:
            window.statusBar().showMessage("已恢复记录", 3000)

    def resume_recording():
        pause_state["mode"] = None
        pause_timer.stop()
        watcher.set_paused(False)
        sync_pause_ui()

    def pause_recording(mode, minutes=None):
        pause_state["mode"] = mode
        watcher.set_paused(True)
        pause_timer.stop()
        if minutes:
            pause_timer.start(minutes * 60 * 1000)
        sync_pause_ui()

    def on_pause_30(checked):
        if checked:
            pause_recording("30m", 30)
        elif pause_state["mode"] == "30m":
            resume_recording()

    def on_pause_session(checked):
        if checked:
            pause_recording("session")
        elif pause_state["mode"] == "session":
            resume_recording()

    pause_30.toggled.connect(on_pause_30)
    pause_session.toggled.connect(on_pause_session)
    pause_timer.timeout.connect(resume_recording)

    # —— 数字分身：默认浏览器打开个人主页（首次复制到数据目录，可自行编辑） ——
    def open_twin_page():
        try:
            page = twin_page_path()
            QDesktopServices.openUrl(QUrl.fromLocalFile(page))
        except OSError as e:
            QMessageBox.warning(window, "数字分身", f"无法打开数字分身页面：{e}")

    twin_action = QAction("数字分身", tray_menu)
    twin_action.triggered.connect(open_twin_page)
    tray_menu.insertAction(menu_sep, twin_action)

    # 写盘失败等错误：状态栏 + 托盘气泡（store 内已做 60 秒节流）
    def report_store_error(msg):
        window.statusBar().showMessage(msg, 5000)
        tray.showMessage("历史剪贴板", msg, QSystemTrayIcon.Warning, 5000)

    store.on_error = report_store_error

    tray.activated.connect(
        lambda reason: window.toggle_visible() if reason == QSystemTrayIcon.Trigger else None
    )
    tray.show()

    # 全局快捷键 Ctrl+Shift+V（轮询检测）
    hotkey = GlobalHotkey(window.toggle_visible, parent=app)

    # 每小时清理一次过期内容
    def periodic_cleanup():
        if store.cleanup():
            window.reload()

    timer = QTimer()
    timer.timeout.connect(periodic_cleanup)
    timer.start(60 * 60 * 1000)

    # 轮询「二次启动」信号：收到就把窗口唤出到前台
    def poll_show():
        if is_show_requested():
            window.show_window()

    show_timer = QTimer()
    show_timer.timeout.connect(poll_show)
    show_timer.start(500)

    window.load_items(store.items)

    if store.orphans_removed:
        window.statusBar().showMessage(
            f"已清理 {store.orphans_removed} 个无引用的图片文件", 5000
        )

    # 开机自启时带 --hidden 参数：只进托盘，不弹窗口
    if "--hidden" not in sys.argv:
        window.show_window()
        if store.startup_warnings:
            # 等窗口显示后再弹，避免提示框先于主窗口出现
            QTimer.singleShot(0, lambda: QMessageBox.warning(
                window, "历史剪贴板", "\n".join(store.startup_warnings)
            ))
    elif store.startup_warnings:
        tray.showMessage(
            "历史剪贴板", "\n".join(store.startup_warnings),
            QSystemTrayIcon.Warning, 8000,
        )

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
