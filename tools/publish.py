# -*- coding: utf-8 -*-
"""WinOpt 一键发布到 GitHub。

做的事：
  1. 找到 gh（GitHub CLI），找不到就自动装（winget → 官方 zip 兜底，不需要管理员）
  2. 检查登录状态，未登录就走 gh auth login（浏览器一次性授权码）
  3. 在当前目录创建公开仓库并首推（仓库已存在则直接 push）
  4. 可选：上传 dist/WinOpt.exe 作为 Release 资产

用法：
    python tools/publish.py                 # 完整发布
    python tools/publish.py --setup         # 只安装 gh
    python tools/publish.py --check         # 只检查环境与登录状态
    python tools/publish.py --repo winopt --private
    python tools/publish.py --with-exe      # 顺手发一版 Release（需要先打包）
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GH_API = "https://api.github.com/repos/cli/cli/releases/latest"
DESCRIPTION = "iOS 27 风格的一体化 Windows 优化与游戏加速工具｜零依赖 · 可逐项回滚 · 不联网"


def log(msg: str) -> None:
    print(f"[publish] {msg}", flush=True)


# ------------------------------------------------------------------ gh 定位/安装

def _gh_candidates() -> list[str]:
    cands = []
    found = shutil.which("gh")
    if found:
        cands.append(found)
    for env in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        base = os.environ.get(env)
        if not base:
            continue
        cands.append(os.path.join(base, "GitHub CLI", "gh.exe"))
        cands.append(os.path.join(base, "Programs", "gh", "bin", "gh.exe"))
    return [c for c in cands if c and os.path.exists(c)]


def find_gh() -> str | None:
    hits = _gh_candidates()
    return hits[0] if hits else None


def _install_via_winget() -> bool:
    if not shutil.which("winget"):
        return False
    log("尝试 winget 安装 GitHub CLI…")
    cmd = ["winget", "install", "--id", "GitHub.cli", "-e", "--source", "winget",
           "--accept-package-agreements", "--accept-source-agreements",
           "--disable-interactivity"]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=600)
    except (subprocess.SubprocessError, OSError) as exc:
        log(f"winget 失败：{exc}")
        return False
    if res.returncode != 0:
        tail = (res.stdout or "")[-300:] + (res.stderr or "")[-300:]
        log(f"winget 退出码 {res.returncode}：{tail.strip()[:300]}")
        return False
    return bool(find_gh())


def _install_from_zip() -> str | None:
    """官方 release zip，解到 %LOCALAPPDATA%\\Programs\\gh，无需管理员。"""
    log("从官方 release 下载 gh…")
    with urllib.request.urlopen(GH_API, timeout=30) as resp:
        meta = json.load(resp)
    url = next((a["browser_download_url"] for a in meta["assets"]
                if a["name"].endswith("windows_amd64.zip")), None)
    if not url:
        raise RuntimeError("未找到 windows_amd64.zip")
    tmp = tempfile.mkdtemp(prefix="ghdl_")
    zpath = os.path.join(tmp, "gh.zip")
    urllib.request.urlretrieve(url, zpath)
    with zipfile.ZipFile(zpath) as zf:
        zf.extractall(tmp)
    src_bin = None
    for dirpath, _dirs, files in os.walk(tmp):
        if "gh.exe" in files:
            src_bin = dirpath
            break
    if not src_bin:
        raise RuntimeError("压缩包里没有 gh.exe")
    target = os.path.join(os.environ.get("LOCALAPPDATA", tmp), "Programs", "gh")
    os.makedirs(os.path.join(target, "bin"), exist_ok=True)
    dest = os.path.join(target, "bin")
    for name in os.listdir(src_bin):
        s = os.path.join(src_bin, name)
        d = os.path.join(dest, name)
        if os.path.isdir(s):
            shutil.copytree(s, d, dirs_exist_ok=True)
        else:
            shutil.copy2(s, d)
    exe = os.path.join(dest, "gh.exe")
    log(f"gh 已安装到 {exe}")
    return exe if os.path.exists(exe) else None


def ensure_gh() -> str:
    gh = find_gh()
    if gh:
        return gh
    if _install_via_winget():
        gh = find_gh()
        if gh:
            return gh
    gh = _install_from_zip()
    if not gh:
        raise SystemExit("gh 安装失败，请手动安装：winget install GitHub.cli")
    return gh


# ------------------------------------------------------------------ 登录

def run(gh: str, args: list[str], capture: bool = True) -> subprocess.CompletedProcess:
    kwargs = dict(text=True, encoding="utf-8", errors="replace")
    if capture:
        kwargs.update(capture_output=True)
    return subprocess.run([gh, *args], **kwargs)


def is_logged_in(gh: str) -> bool:
    return run(gh, ["auth", "status"]).returncode == 0


def login(gh: str) -> None:
    log("需要 GitHub 授权：即将打开浏览器，复制一次性验证码后按提示完成即可")
    res = subprocess.run([gh, "auth", "login", "--hostname", "github.com",
                          "--git-protocol", "https", "--web"],
                         text=True, encoding="utf-8", errors="replace")
    if res.returncode != 0 or not is_logged_in(gh):
        raise SystemExit("授权未完成，请重新运行")


def current_user(gh: str) -> str:
    res = run(gh, ["api", "user", "--jq", ".login"])
    return (res.stdout or "").strip()


# ------------------------------------------------------------------ 发布

def has_remote() -> bool:
    res = subprocess.run(["git", "remote"], capture_output=True, text=True,
                         encoding="utf-8", errors="replace")
    return "origin" in (res.stdout or "").split()


def ensure_committed() -> None:
    res = subprocess.run(["git", "rev-parse", "--verify", "HEAD"],
                         capture_output=True, text=True)
    if res.returncode != 0:
        raise SystemExit("还没有任何提交，先 git commit 一次")


def publish(gh: str, repo: str, private: bool) -> str:
    user = current_user(gh)
    visibility = "--private" if private else "--public"
    if has_remote():
        log("已存在 origin，直接推送…")
        subprocess.run(["git", "push", "-u", "origin", "HEAD:main"], check=True)
        return f"https://github.com/{user}/{repo}"

    res = run(gh, ["repo", "view", f"{user}/{repo}", "--json", "url"])
    if res.returncode == 0:
        log(f"远端仓库已存在，挂上 origin 并推送…")
        subprocess.run(["git", "remote", "add", "origin",
                        f"https://github.com/{user}/{repo}.git"], check=True)
        subprocess.run(["git", "push", "-u", "origin", "HEAD:main"], check=True)
        return f"https://github.com/{user}/{repo}"

    log(f"创建仓库 {user}/{repo} 并首推…")
    cmd = [gh, "repo", "create", repo, visibility, "--source", ".", "--remote", "origin",
           "--push", "--description", DESCRIPTION]
    res = run(gh, cmd[1:], capture=False)
    if res.returncode != 0:
        raise SystemExit("仓库创建失败，详见上方 gh 输出")
    try:
        run(gh, ["repo", "edit", f"{user}/{repo}", "--add-topic", "windows",
                 "--add-topic", "system-optimizer", "--add-topic", "python",
                 "--add-topic", "game-booster", "--add-topic", "no-dependencies"])
    except Exception:                                    # noqa: BLE001
        pass
    return f"https://github.com/{user}/{repo}"


def publish_release(gh: str, repo: str, user: str, tag: str) -> None:
    exe = os.path.join(ROOT, "dist", "WinOpt.exe")
    if not os.path.exists(exe):
        log("dist/WinOpt.exe 不存在，跳过 Release（先跑 python tools/build.py）")
        return
    log(f"创建 Release {tag} 并上传 exe…")
    res = run(gh, ["release", "create", tag, exe,
                   "--repo", f"{user}/{repo}",
                   "--title", f"WinOpt {tag}",
                   "--notes", "首个版本：清理 / 加速 / 启动 / 隐私 / 游戏 / 内核 / 桌面坞 / 工具 / 回滚",
                   "--latest"], capture=False)
    if res.returncode != 0:
        log("Release 创建失败（可能已存在同名 tag），跳过")


# ------------------------------------------------------------------ PAT 直连（无 gh 时）

def publish_with_token(token: str, repo: str, private: bool) -> str:
    """只用 Personal Access Token：API 建仓 + https 推送，不依赖 gh。"""
    def api(path: str, method: str = "GET", body: dict | None = None) -> dict:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(
            "https://api.github.com" + path, data=data, method=method,
            headers={"Authorization": f"Bearer {token}",
                     "Accept": "application/vnd.github+json",
                     "User-Agent": "winopt-publish",
                     "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.load(resp)

    user = api("/user")["login"]
    log(f"令牌属于 {user}")
    try:
        api("/user/repos", "POST", {"name": repo, "private": private,
                                    "description": DESCRIPTION, "auto_init": False})
        log(f"已创建 {user}/{repo}")
    except urllib.error.HTTPError as exc:
        if exc.code == 422:
            log("仓库已存在，直接推送")
        else:
            raise

    remote = f"https://github.com/{user}/{repo}.git"
    auth_remote = f"https://{user}:{token}@github.com/{user}/{repo}.git"
    subprocess.run(["git", "remote", "remove", "origin"], capture_output=True)
    subprocess.run(["git", "remote", "add", "origin", auth_remote], check=True)
    try:
        subprocess.run(["git", "push", "-u", "origin", "HEAD:main"], check=True)
    finally:
        # 推送后立刻把令牌从远端地址里抹掉，避免明文留在 .git/config
        subprocess.run(["git", "remote", "set-url", "origin", remote], capture_output=True)
    return f"https://github.com/{user}/{repo}"


# ------------------------------------------------------------------ 入口

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=os.path.basename(ROOT.rstrip("\\/")) or "winopt")
    ap.add_argument("--private", action="store_true")
    ap.add_argument("--setup", action="store_true", help="只安装 gh")
    ap.add_argument("--check", action="store_true", help="只检查环境")
    ap.add_argument("--with-exe", action="store_true", help="上传 exe 并发 Release")
    ap.add_argument("--tag", default="v1.0.0")
    ap.add_argument("--token", default=os.environ.get("GITHUB_TOKEN", ""),
                    help="Personal Access Token（repo 权限），给了就走 API 直连、不装 gh")
    args = ap.parse_args()

    os.chdir(ROOT)
    gh = find_gh()
    if args.check:
        log(f"gh: {gh or '未安装'}")
        if gh:
            log(f"登录: {'是' if is_logged_in(gh) else '否'}")
        log(f"git 远端: {'有' if has_remote() else '无'}")
        return 0

    if args.token:
        ensure_committed()
        url = publish_with_token(args.token, args.repo, args.private)
        print()
        log(f"完成 → {url}")
        return 0

    if args.setup:
        log(f"gh: {ensure_gh()}")
        return 0

    gh = ensure_gh()
    log(f"使用 {gh}")
    if not is_logged_in(gh):
        login(gh)
    user = current_user(gh)
    log(f"已登录：{user}")
    try:
        ensure_committed()
    except SystemExit:
        raise
    url = publish(gh, args.repo, args.private)
    if args.with_exe:
        publish_release(gh, args.repo, user, args.tag)
    print()
    log(f"完成 → {url}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
