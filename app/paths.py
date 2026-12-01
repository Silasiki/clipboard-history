"""路径工具：区分开发环境与打包（PyInstaller）后的资源/数据路径。

数据目录支持用户配置：指针文件放在 `%APPDATA%\\ClipboardHistory\\location.json`，
启动时优先读取；没有指针时使用默认目录（打包版为 %APPDATA%\\ClipboardHistory\\data，
开发时为项目 data/）。配置变更需重启程序生效。
"""
import json
import os
import shutil
import sys


def is_frozen():
    return getattr(sys, "frozen", False)


def resource_path(relative):
    """资源文件路径：打包后从 _MEIPASS 读取，开发时相对项目根目录。"""
    if is_frozen():
        return os.path.join(sys._MEIPASS, relative)
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), relative)


def config_dir():
    """应用配置目录（存放数据目录指针），固定在 %APPDATA% 下。"""
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, "ClipboardHistory")


def location_file():
    return os.path.join(config_dir(), "location.json")


def default_data_dir():
    """默认数据目录：打包后用 %APPDATA%（可写、持久），开发时用项目 data 目录。"""
    if is_frozen():
        return os.path.join(config_dir(), "data")
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")


def configured_data_dir(location=None):
    """读取用户配置的数据目录；未配置或指针损坏时返回 None。"""
    location = location or location_file()
    try:
        with open(location, "r", encoding="utf-8") as f:
            data = json.load(f)
        path = data.get("dataDir") if isinstance(data, dict) else None
        if isinstance(path, str) and path.strip():
            return os.path.abspath(os.path.expandvars(path.strip()))
    except (OSError, json.JSONDecodeError):
        pass
    return None


def data_dir(location=None):
    """当前生效的数据目录：用户配置优先，否则默认目录。"""
    return configured_data_dir(location) or default_data_dir()


def set_data_dir(path, location=None):
    """写入数据目录指针；设为默认目录时删除指针。返回实际记录的路径（None 表示默认）。

    写指针失败会抛 OSError，由调用方提示用户。
    """
    location = location or location_file()
    path = os.path.abspath(path)
    if os.path.normcase(path) == os.path.normcase(os.path.abspath(default_data_dir())):
        if os.path.exists(location):
            os.remove(location)
        return None
    os.makedirs(os.path.dirname(location), exist_ok=True)
    tmp = location + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"dataDir": path}, f, ensure_ascii=False, indent=2)
    os.replace(tmp, location)
    return path


def twin_page_path(dst_dir=None):
    """数字分身页面路径：数据目录里的 `twin.html`，每次调用都与内置资源同步。

    总是把 `resource_path("twin/index.html")` 复制过去再返回——副本只用于让浏览器
    打开一个稳定路径（也避免打包版 _MEIPASS 临时目录被清理后刷新 404），内容永远
    跟随内置版本。要定制页面请改 `twin/index.html` 源文件后重新打包；直接改数据
    目录里的副本会在下次打开时被覆盖。复制失败抛 OSError，由调用方提示。
    """
    dst_dir = dst_dir or data_dir()
    dst = os.path.join(dst_dir, "twin.html")
    src = resource_path("twin/index.html")
    os.makedirs(dst_dir, exist_ok=True)
    shutil.copyfile(src, dst)
    return dst
