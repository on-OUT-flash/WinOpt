# -*- coding: utf-8 -*-
"""WinOpt 启动器：起本地服务 → 用 Edge/Chrome 的应用模式开一个无地址栏窗口。

用法：
    python app.py            # 普通权限
    python app.py --admin    # 请求 UAC 提权后启动
"""
from __future__ import annotations

import os
import subprocess
import sys
import time

FROZEN = bool(getattr(sys, "frozen", False))

if FROZEN:
    # 打包成无控制台 exe 后 sys.stdout/stderr 为 None，print 会抛异常 —— 统一重定向到日志文件
    _LOG_DIR = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
                            "WinOpt", "logs")
    try:
        os.makedirs(_LOG_DIR, exist_ok=True)
        _stream = open(os.path.join(_LOG_DIR, "app.log"), "a", encoding="utf-8", buffering=1)
    except OSError:
        _stream = open(os.devnull, "w", encoding="utf-8")
    if sys.stdout is None:
        sys.stdout = _stream
    if sys.stderr is None:
        sys.stderr = _stream

BASE = os.path.dirname(os.path.abspath(__file__))
if BASE not in sys.path:
    sys.path.insert(0, BASE)

# 冻结态：代码与 web/ 被打进临时解包目录（sys._MEIPASS），数据仍写 %LOCALAPPDATA%
RES_DIR = getattr(sys, "_MEIPASS", BASE) if FROZEN else BASE

BROWSERS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
]


def _find_browser() -> str | None:
    for path in BROWSERS:
        if os.path.exists(path):
            return path
    return None


def _open_window(url: str) -> bool:
    exe = _find_browser()
    if not exe:
        return False
    profile = os.path.join(os.environ.get("LOCALAPPDATA", BASE), "WinOpt", "appwin")
    os.makedirs(profile, exist_ok=True)
    args = [
        exe,
        f"--app={url}",
        f"--user-data-dir={profile}",
        "--window-size=1360,900",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-features=Translate,MediaRouter",
        "--force-device-scale-factor=1",
    ]
    try:
        subprocess.Popen(args, creationflags=0x00000008)
        return True
    except OSError:
        return False


def _run_dock() -> None:
    """冻结态下由主程序自身以 --dock 参数重新拉起桌面坞。"""
    import traceback

    try:
        import dock
        dock.main()
    except Exception:                                    # noqa: BLE001
        traceback.print_exc()


def main() -> None:
    if "--dock" in sys.argv:
        _run_dock()
        return
    if "--admin" in sys.argv:
        from kernel.privilege import is_elevated, relaunch_as_admin
        if not is_elevated():
            if relaunch_as_admin():
                return
    import server
    port = server.find_port()
    httpd = server.serve(port, block=False)
    url = f"http://127.0.0.1:{port}/"
    print("=" * 56)
    print("  WinOpt · 系统优化与游戏加速")
    print(f"  地址：{url}")
    print("  关闭此窗口即退出")
    print("=" * 56)
    time.sleep(0.4)
    if not _open_window(url):
        import webbrowser
        webbrowser.open(url)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        print("\n正在退出…")
        httpd.shutdown()


if __name__ == "__main__":
    main()
