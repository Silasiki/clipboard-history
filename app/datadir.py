"""数据目录相关：占用统计与迁移。"""
import os
import shutil


class TargetNotEmptyError(Exception):
    """目标目录已有历史数据，需用户确认覆盖。"""


def _iter_files(root):
    for dirpath, _dirnames, filenames in os.walk(root):
        for name in filenames:
            yield os.path.join(dirpath, name)


def usage(path):
    """统计目录占用：总字节、文件数、图片数、备份数。"""
    total = 0
    files = 0
    for fp in _iter_files(path):
        try:
            total += os.path.getsize(fp)
            files += 1
        except OSError:
            pass
    images = 0
    image_bytes = 0
    try:
        with os.scandir(os.path.join(path, "images")) as it:
            for entry in it:
                try:
                    if entry.is_file():
                        images += 1
                        image_bytes += entry.stat().st_size
                except OSError:
                    pass
    except OSError:
        pass
    backups = 0
    try:
        with os.scandir(os.path.join(path, "backups")) as it:
            for entry in it:
                try:
                    if entry.is_file():
                        backups += 1
                except OSError:
                    pass
    except OSError:
        pass
    return {
        "bytes": total,
        "files": files,
        "images": images,
        "imageBytes": image_bytes,
        "backups": backups,
    }


def format_size(size):
    size = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            if unit == "B":
                return f"{int(size)} B"
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


def describe_usage(path):
    """设置面板里的一行占用说明。"""
    u = usage(path)
    parts = [f"当前占用 {format_size(u['bytes'])}", f"{u['images']} 张图片"]
    if u["backups"]:
        parts.append(f"{u['backups']} 份备份")
    return " · ".join(parts)


def _norm(path):
    return os.path.normcase(os.path.abspath(path))


def _is_within(parent, child):
    parent = _norm(parent)
    child = _norm(child)
    return child == parent or child.startswith(parent + os.sep)


def _relative_files(root):
    result = {}
    for fp in _iter_files(root):
        rel = os.path.relpath(fp, root)
        try:
            result[rel] = os.path.getsize(fp)
        except OSError:
            result[rel] = -1
    return result


def migrate(src, dst, overwrite=False):
    """把 src 全部内容复制到 dst，并逐个校验文件大小。

    不删除 src（保留作为备份）。目标已有历史数据且 overwrite=False 时抛
    TargetNotEmptyError；目录互相包含或相同时抛 ValueError；校验失败抛 OSError。
    返回 {"files": n, "bytes": n}。
    """
    src = os.path.abspath(src)
    dst = os.path.abspath(dst)
    if _norm(src) == _norm(dst):
        raise ValueError("新旧数据目录不能相同")
    if _is_within(src, dst) or _is_within(dst, src):
        raise ValueError("数据目录不能互相包含")
    if not overwrite and os.path.isfile(os.path.join(dst, "history.json")):
        raise TargetNotEmptyError("目标目录已有历史数据")
    os.makedirs(dst, exist_ok=True)
    shutil.copytree(src, dst, dirs_exist_ok=True)

    src_files = _relative_files(src)
    dst_files = _relative_files(dst)
    missing = [rel for rel in src_files if rel not in dst_files]
    if missing:
        raise OSError(f"迁移校验失败：缺少 {len(missing)} 个文件")
    different = [
        rel for rel, size in src_files.items() if dst_files.get(rel) != size
    ]
    if different:
        raise OSError(f"迁移校验失败：{len(different)} 个文件大小不一致")
    return {"files": len(src_files), "bytes": sum(max(0, v) for v in src_files.values())}
