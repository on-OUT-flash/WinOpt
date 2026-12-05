# -*- coding: utf-8 -*-
"""WinOpt 打包脚本：生成单文件 exe → 部署到桌面 → 建开始菜单快捷方式。

用法：
    python tools/build.py              # 完整打包并部署
    python tools/build.py --no-deploy  # 只打包，不碰桌面

产物：
    dist/WinOpt.exe                    单文件免安装可执行程序
    桌面/WinOpt.exe                     部署副本
    %APPDATA%\\...\\Start Menu\\...\\WinOpt.lnk
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP_NAME = "WinOpt"
VERSION = (1, 0, 0, 0)
VERSION_STR = ".".join(str(x) for x in VERSION)

VERSION_TEMPLATE = """VSVersionInfo(
  ffi=FixedFileInfo(
    filevers=%(v)s,
    prodvers=%(v)s,
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable('080404B0', [
        StringStruct('CompanyName', 'WinOpt Project'),
        StringStruct('FileDescription', 'WinOpt · 系统优化与游戏加速'),
        StringStruct('FileVersion', '%(s)s'),
        StringStruct('InternalName', '%(n)s'),
        StringStruct('LegalCopyright', 'MIT License'),
        StringStruct('OriginalFilename', '%(n)s.exe'),
        StringStruct('ProductName', 'WinOpt'),
        StringStruct('ProductVersion', '%(s)s')
      ])
    ]),
    VarFileInfo([VarStruct('Translation', [2052, 1200])])
  ]
)
"""


def log(msg: str) -> None:
    print(f"[build] {msg}", flush=True)


def ensure_icon() -> str:
    ico = os.path.join(ROOT, "assets", "winopt.ico")
    if not os.path.exists(ico):
        log("图标缺失，先生成…")
        subprocess.run([sys.executable, os.path.join(ROOT, "tools", "make_icon.py")],
                       cwd=ROOT, check=True)
    return ico


def write_version_file() -> str:
    path = os.path.join(ROOT, "build", "version_info.txt")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(VERSION_TEMPLATE % {"v": VERSION, "s": VERSION_STR, "n": APP_NAME})
    return path


def build_exe(ico: str, ver: str) -> str:
    dist = os.path.join(ROOT, "dist")
    work = os.path.join(ROOT, "build", "work")
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean",
        "--onefile", "--windowed",
        f"--name={APP_NAME}",
        f"--icon={ico}",
        f"--version-file={ver}",
        f"--add-data={os.path.join(ROOT, 'web')}{os.pathsep}web",
        f"--distpath={dist}",
        f"--workpath={work}",
        f"--specpath={os.path.join(ROOT, 'build')}",
        "--exclude-module=tkinter",
        "--exclude-module=unittest",
        "--exclude-module=pydoc",
        "--exclude-module=test",
        os.path.join(ROOT, "app.py"),
    ]
    log("调用 PyInstaller…")
    subprocess.run(cmd, cwd=ROOT, check=True)
    exe = os.path.join(dist, f"{APP_NAME}.exe")
    if not os.path.exists(exe):
        raise SystemExit("打包失败：未生成 dist/WinOpt.exe")
    log(f"产物 {exe} ({os.path.getsize(exe) / 1048576:.1f} MB)")
    return exe


def desktop_dir() -> str:
    home = os.path.expanduser("~")
    for cand in (os.path.join(home, "Desktop"),
                 os.path.join(home, "OneDrive", "Desktop")):
        if os.path.isdir(cand):
            return cand
    return home


def deploy(exe: str) -> str:
    target = os.path.join(desktop_dir(), f"{APP_NAME}.exe")
    shutil.copy2(exe, target)
    log(f"已部署到桌面 {target}")
    return target


def make_shortcuts(exe: str) -> None:
    """开始菜单 + 桌面快捷方式（WScript.Shell，无第三方依赖）。"""
    lnk_dirs = [
        os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows",
                     "Start Menu", "Programs"),
        desktop_dir(),
    ]
    ps = (
        "$ws = New-Object -ComObject WScript.Shell;"
        "$targets = @({targets});"
        "foreach ($t in $targets) {{"
        "  $s = $ws.CreateShortcut($t);"
        "  $s.TargetPath = '{exe}';"
        "  $s.WorkingDirectory = '{cwd}';"
        "  $s.IconLocation = '{exe},0';"
        "  $s.Description = 'WinOpt · 系统优化与游戏加速';"
        "  $s.Save();"
        "}}"
    ).format(
        targets=",".join(f"'{os.path.join(d, APP_NAME + '.lnk')}'" for d in lnk_dirs if d),
        exe=exe,
        cwd=os.path.dirname(exe),
    )
    try:
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                       check=True, capture_output=True, timeout=60,
                       creationflags=0x08000000)
        log("已创建开始菜单快捷方式")
    except (subprocess.SubprocessError, OSError) as exc:
        log(f"快捷方式创建跳过：{exc}")


def main() -> int:
    deploy_it = "--no-deploy" not in sys.argv
    if not os.path.exists(os.path.join(ROOT, "app.py")):
        raise SystemExit("app.py 不存在，请在项目根目录运行")
    ico = ensure_icon()
    ver = write_version_file()
    exe = build_exe(ico, ver)
    if deploy_it:
        target = deploy(exe)
        make_shortcuts(target)
    log("完成")
    return 0


if __name__ == "__main__":
    sys.exit(main())
