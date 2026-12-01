"""一键打包脚本：taskkill 旧实例 → PyInstaller → 校验产物。

解决旧 exe 占用导致的 PermissionError（onefile 运行时会拆成 bootloader + 子进程两个实例）。

用法：python build.py
"""
import os
import subprocess
import sys
import time

APP_NAME = "ClipboardHistory"
SPEC = "ClipboardHistory.spec"
EXE = os.path.join("dist", f"{APP_NAME}.exe")


def kill_instances():
    print("==> 结束正在运行的旧实例…")
    # taskkill 找不到进程时返回非 0，属正常，忽略
    subprocess.run(["taskkill", "/F", "/IM", f"{APP_NAME}.exe"], capture_output=True)
    time.sleep(0.5)  # 等文件句柄释放


def build():
    print(f"==> PyInstaller 打包 {SPEC} …")
    r = subprocess.run([sys.executable, "-m", "PyInstaller", SPEC, "--noconfirm"])
    return r.returncode == 0


def verify():
    if not os.path.exists(EXE):
        print(f"[FAIL] 未找到产物 {EXE}")
        return False
    size_mb = os.path.getsize(EXE) / 1024 / 1024
    mtime = time.strftime("%H:%M:%S", time.localtime(os.path.getmtime(EXE)))
    print(f"[OK] 打包完成 {EXE}（{size_mb:.1f} MB，{mtime}）")
    return True


def main():
    kill_instances()
    if not build():
        print("[FAIL] 打包失败")
        sys.exit(1)
    if not verify():
        sys.exit(1)
    print("完成。可双击 dist/ClipboardHistory.exe 验证。")


if __name__ == "__main__":
    main()
