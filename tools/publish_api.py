# -*- coding: utf-8 -*-
"""通过 GitHub REST API 发布仓库（不依赖 git push / github.com 的 git 服务）。

适用场景：网络环境只放通 api.github.com，`git push`（POST 到 github.com/**/git-receive-pack）
被代理拦截时，用 Git Data API 直接写入 blob / tree / commit / ref，效果等价于推送。

用法：
    set GITHUB_TOKEN=ghp_xxx && python tools/publish_api.py
    python tools/publish_api.py --token ghp_xxx --repo winopt
    python tools/publish_api.py --token ghp_xxx --with-exe        # 顺便发 Release
    python tools/publish_api.py --token ghp_xxx --check           # 只探测，不写

令牌只需要 classic PAT 的 repo 权限（或 Fine-grained 的 Contents+Administration 写权限）。
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
API = "https://api.github.com"
UPLOAD = "https://uploads.github.com"
DESCRIPTION = "iOS 27 风格的一体化 Windows 优化与游戏加速工具｜零依赖 · 可逐项回滚 · 不联网"
TOPICS = ["windows", "system-optimizer", "game-booster", "python",
          "no-dependencies", "privacy", "desktop-customization"]
TOKEN = ""
DRY = False


def log(msg: str) -> None:
    print(f"[api] {msg}", flush=True)


# ------------------------------------------------------------------ HTTP

def api(path: str, method: str = "GET", body: dict | None = None,
        accept: str = "application/vnd.github+json", raw: bytes | None = None,
        base: str = API) -> tuple[int, dict | list | None]:
    url = base + path
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    headers = {"Authorization": f"Bearer {TOKEN}", "Accept": accept,
               "User-Agent": "winopt-publish-api", "X-GitHub-Api-Version": "2022-11-28"}
    if raw is None and data is not None:
        headers["Content-Type"] = "application/json"
    if raw is not None:
        headers["Content-Type"] = "application/octet-stream"
    last = ""
    for attempt in range(4):
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                payload = resp.read()
                try:
                    return resp.status, json.loads(payload) if payload else None
                except json.JSONDecodeError:
                    return resp.status, None
        except urllib.error.HTTPError as exc:
            payload = exc.read()
            try:
                parsed = json.loads(payload) if payload else None
            except json.JSONDecodeError:
                parsed = {"message": payload[:200].decode("utf-8", "replace")}
            return exc.code, parsed
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last = str(exc)
            time.sleep(1.5 * (attempt + 1))
    raise SystemExit(f"网络失败（重试 4 次）：{last}")


def must(code: int, payload, what: str):
    if code >= 400:
        raise SystemExit(f"{what} 失败 HTTP {code}：{json.dumps(payload, ensure_ascii=False)[:400]}")
    return payload


# ------------------------------------------------------------------ git 读取

def git(*args: str) -> bytes:
    res = subprocess.run(["git", *args], cwd=ROOT, capture_output=True)
    if res.returncode != 0:
        raise SystemExit(f"git {' '.join(args)} 失败：{res.stderr.decode('utf-8', 'replace')[:300]}")
    return res.stdout


def local_commits() -> list[dict]:
    """按时间正序取出本地全部提交（sha / message / author / date）。"""
    out = git("log", "--reverse", "--pretty=%H\x1f%an\x1f%ae\x1f%aI\x1f%B\x1e").decode("utf-8", "replace")
    commits = []
    for chunk in out.split("\x1e"):
        chunk = chunk.strip("\n")
        if not chunk:
            continue
        sha, name, email, date, message = chunk.split("\x1f", 4)
        commits.append({"sha": sha, "author": name, "email": email,
                        "date": date, "message": message.strip()})
    return commits


def tree_entries(sha: str) -> list[dict]:
    """git ls-tree -r → [{path, mode, blob(git sha)}]"""
    raw = git("ls-tree", "-r", "-z", "--full-tree", sha)
    entries = []
    for item in raw.split(b"\0"):
        if not item:
            continue
        meta, path = item.split(b"\t", 1)
        mode, kind, obj = meta.split()
        if kind != b"blob":
            continue
        entries.append({"path": path.decode("utf-8", "replace"),
                        "mode": mode.decode(), "blob": obj.decode()})
    return entries


def blob_bytes(git_sha: str) -> bytes:
    return git("cat-file", "blob", git_sha)


# ------------------------------------------------------------------ 发布

class Publisher:
    def __init__(self, owner: str, repo: str):
        self.owner = owner
        self.repo = repo
        self.base = f"/repos/{owner}/{repo}"
        self.blob_cache: dict[str, str] = {}

    def repo_exists(self) -> bool:
        code, _ = api(self.base)
        return code == 200

    def ensure_repo(self, private: bool) -> None:
        if self.repo_exists():
            log(f"仓库 {self.owner}/{self.repo} 已存在，追加提交")
            return
        code, payload = api("/user/repos", "POST", {
            "name": self.repo, "private": private, "description": DESCRIPTION,
            "has_issues": True, "has_wiki": False,
        })
        must(code, payload, "创建仓库")
        log(f"已创建 {self.owner}/{self.repo}")

    def remote_head(self) -> str | None:
        code, payload = api(f"{self.base}/git/ref/heads/main")
        if code == 200 and isinstance(payload, dict):
            return payload["object"]["sha"]
        return None

    def bootstrap(self) -> None:
        """GitHub 对全空仓库拒绝 POST /git/blobs（409 Git Repository is empty）。

        先用 contents API 落一个占位文件，让仓库拥有第一个提交，之后 blobs 才可用。
        """
        code, payload = api(f"{self.base}/contents/.bootstrap", "PUT", {
            "message": "bootstrap", "content": base64.b64encode(b"winopt").decode()})
        if code >= 400:
            raise SystemExit(f"初始化空仓库失败 HTTP {code}："
                             f"{json.dumps(payload, ensure_ascii=False)[:300]}")
        log("空仓库已初始化（占位提交，稍后被历史覆盖）")

    def is_bootstrap_only(self, head: str) -> bool:
        """判断远端 main 是否只包含 bootstrap 的占位文件。"""
        code, payload = api(f"{self.base}/git/commits/{head}")
        if code != 200:
            return False
        tree_sha = payload["tree"]["sha"]
        code, tree = api(f"{self.base}/git/trees/{tree_sha}")
        if code != 200:
            return False
        names = [e.get("path") for e in tree.get("tree", [])]
        return names == [".bootstrap"]

    def upload_blob(self, git_sha: str) -> str:
        if git_sha in self.blob_cache:
            return self.blob_cache[git_sha]
        content = base64.b64encode(blob_bytes(git_sha)).decode()
        code, payload = api(f"{self.base}/git/blobs", "POST",
                            {"content": content, "encoding": "base64"})
        sha = must(code, payload, "上传 blob")["sha"]
        self.blob_cache[git_sha] = sha
        return sha

    def make_tree(self, entries: list[dict], base_tree: str | None = None) -> str:
        tree = []
        for ent in entries:
            tree.append({"path": ent["path"], "mode": ent["mode"],
                         "type": "blob", "sha": self.upload_blob(ent["blob"])})
        body: dict = {"tree": tree}
        if base_tree:
            body["base_tree"] = base_tree
        code, payload = api(f"{self.base}/git/trees", "POST", body)
        return must(code, payload, "创建 tree")["sha"]

    def make_commit(self, message: str, tree: str, parents: list[str],
                    author: dict | None = None) -> str:
        body: dict = {"message": message, "tree": tree, "parents": parents}
        if author:
            body["author"] = author
            body["committer"] = author
        code, payload = api(f"{self.base}/git/commits", "POST", body)
        return must(code, payload, "创建 commit")["sha"]

    def set_ref(self, sha: str, exists: bool) -> None:
        if exists:
            code, payload = api(f"{self.base}/git/refs/heads/main", "PATCH",
                                {"sha": sha, "force": True})
        else:
            code, payload = api(f"{self.base}/git/refs", "POST",
                                {"ref": "refs/heads/main", "sha": sha})
        must(code, payload, "更新 ref")

    def apply_topics(self) -> None:
        code, payload = api(f"{self.base}/topics", "PUT", {"names": TOPICS},
                            accept="application/vnd.github.mercy-preview+json")
        if code < 400:
            log("topics 已设置")
        else:
            log(f"topics 跳过（HTTP {code}）")

    def release(self, tag: str, exe: str, body: str) -> None:
        code, payload = api(f"{self.base}/releases", "POST", {
            "tag_name": tag, "name": f"WinOpt {tag}", "body": body, "draft": False})
        rel = must(code, payload, "创建 Release")
        upload_url = rel["upload_url"].split("{")[0]
        with open(exe, "rb") as fh:
            data = fh.read()
        log(f"上传 {os.path.basename(exe)} ({len(data) / 1048576:.1f} MB)…")
        url = upload_url.replace(API, UPLOAD) + f"?name={os.path.basename(exe)}"
        req = urllib.request.Request(url, data=data, method="POST", headers={
            "Authorization": f"Bearer {TOKEN}", "Accept": "application/vnd.github+json",
            "Content-Type": "application/octet-stream", "User-Agent": "winopt-publish-api"})
        try:
            with urllib.request.urlopen(req, timeout=300) as resp:
                log(f"资产上传成功（HTTP {resp.status}）")
        except urllib.error.HTTPError as exc:
            log(f"资产上传失败 HTTP {exc.code}：{exc.read()[:200]}")
        except (urllib.error.URLError, OSError) as exc:
            log(f"资产上传失败（{exc}）——可在网页上手动附加 dist/WinOpt.exe")


def wire_local_remote(owner: str, repo: str, head: str) -> None:
    """把本地仓库指向远端，并同步 remote-tracking ref（不触发 git push）。"""
    url = f"https://github.com/{owner}/{repo}.git"
    subprocess.run(["git", "remote", "remove", "origin"], cwd=ROOT, capture_output=True)
    subprocess.run(["git", "remote", "add", "origin", url], cwd=ROOT, check=False)
    subprocess.run(["git", "update-ref", "refs/remotes/origin/main", head], cwd=ROOT, check=False)
    subprocess.run(["git", "branch", "--set-upstream-to=origin/main", "main"],
                   cwd=ROOT, capture_output=True)


def main() -> int:
    global TOKEN, DRY
    ap = argparse.ArgumentParser()
    ap.add_argument("--token", default=os.environ.get("GITHUB_TOKEN", ""))
    ap.add_argument("--repo", default=os.path.basename(ROOT.rstrip("\\/")) or "winopt")
    ap.add_argument("--private", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--with-exe", action="store_true")
    ap.add_argument("--no-proxy", action="store_true",
                    help="强制直连，忽略 HTTP(S)_PROXY（本机代理会掐断 GitHub 长连接时用）")
    ap.add_argument("--tag", default="v1.0.0")
    args = ap.parse_args()

    if args.no_proxy:
        urllib.request.install_opener(
            urllib.request.build_opener(urllib.request.ProxyHandler({})))

    os.chdir(ROOT)
    TOKEN = args.token.strip()
    if not TOKEN:
        # 便捷入口：把令牌粘进仓库根目录的 .token 文件（已在 .gitignore 里），之后直接跑脚本
        token_file = os.path.join(ROOT, ".token")
        if os.path.exists(token_file):
            with open(token_file, encoding="utf-8") as fh:
                TOKEN = fh.read().strip()
    if not TOKEN:
        raise SystemExit("缺少令牌：--token ghp_xxx ／ set GITHUB_TOKEN=ghp_xxx ／ 写入 .token 文件")

    code, me = api("/user")
    if code != 200:
        raise SystemExit(f"令牌无效（HTTP {code}）：{json.dumps(me, ensure_ascii=False)[:200]}")
    owner = me["login"]
    log(f"令牌有效：{owner}（{me.get('name') or '未设置昵称'}）")
    if args.check:
        log(f"目标：https://github.com/{owner}/{args.repo}")
        log("网络：api.github.com 可用，未做任何写入")
        return 0

    pub = Publisher(owner, args.repo)
    pub.ensure_repo(args.private)

    head = pub.remote_head()
    commits = local_commits()
    ref_exists = head is not None
    if head and pub.is_bootstrap_only(head):
        head = None            # 远端只有占位提交，按空仓库处理
    log(f"本地 {len(commits)} 个提交，远端 {'已有 main' if ref_exists else '为空'}")
    if head is None and not ref_exists:
        pub.bootstrap()
        ref_exists = pub.remote_head() is not None

    if head is None:
        parent: list[str] = []
        for idx, cm in enumerate(commits, 1):
            entries = tree_entries(cm["sha"])
            tree = pub.make_tree(entries)
            parent = [pub.make_commit(
                cm["message"], tree, parent,
                {"name": cm["author"], "email": cm["email"], "date": cm["date"]})]
            log(f"  [{idx}/{len(commits)}] {cm['message'].splitlines()[0][:48]} "
                f"（{len(entries)} 个文件）")
        pub.set_ref(parent[0], exists=ref_exists)
        head = parent[0]
    else:
        # 远端已有历史：以远端树为基底，覆盖式同步工作区文件
        code, payload = api(f"{pub.base}/git/commits/{head}")
        base_tree = must(code, payload, "读取远端 head")["tree"]["sha"]
        entries = tree_entries("HEAD")
        tree = pub.make_tree(entries, base_tree=base_tree)
        msg = commits[-1]["message"] if commits else "sync from WinOpt"
        head = pub.make_commit(msg, tree, [head])
        pub.set_ref(head, exists=True)
        log(f"已同步 {len(entries)} 个文件（新提交 {head[:8]}）")

    pub.apply_topics()
    wire_local_remote(owner, args.repo, head)

    if args.with_exe:
        exe = os.path.join(ROOT, "dist", "WinOpt.exe")
        if os.path.exists(exe):
            pub.release(args.tag, exe,
                        "首个版本：清理 / 加速 / 启动 / 隐私 / 游戏 / 内核 / 桌面坞 / 工具 / 回滚。\n\n"
                        "下载下方 `WinOpt.exe` 双击即可运行（无需 Python）。")
        else:
            log("dist/WinOpt.exe 不存在，跳过 Release（先 python tools/build.py）")

    print()
    log(f"完成 → https://github.com/{owner}/{args.repo}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
