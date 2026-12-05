# -*- coding: utf-8 -*-
"""L3 模块：垃圾清理。

扫描只读；删除必须经过 orchestrator（隔离区语义 + 动作登记）。
绝不触碰：系统文件、WinSxS、页面文件、休眠文件、用户文档。
"""
from __future__ import annotations

import glob
import os
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional

from contracts import Action, ActionKind, RiskLevel
from kernel import filesystem, shell
from kernel.privilege import is_elevated

ENV = os.environ
LOCAL = ENV.get("LOCALAPPDATA", "")
ROAMING = ENV.get("APPDATA", "")
WINDIR = ENV.get("SystemRoot", r"C:\Windows")
SYSTEMDRIVE = ENV.get("SystemDrive", "C:")


def _browser_dirs() -> List[str]:
    out = []
    candidates = [
        os.path.join(LOCAL, r"Google\Chrome\User Data\Default\Cache"),
        os.path.join(LOCAL, r"Google\Chrome\User Data\Default\Code Cache"),
        os.path.join(LOCAL, r"Microsoft\Edge\User Data\Default\Cache"),
        os.path.join(LOCAL, r"Microsoft\Edge\User Data\Default\Code Cache"),
        os.path.join(LOCAL, r"BraveSoftware\Brave-Browser\User Data\Default\Cache"),
        os.path.join(ROAMING, r"Mozilla\Firefox\Profiles"),
        os.path.join(LOCAL, r"360Chrome\Chrome\User Data\Default\Cache"),
        os.path.join(LOCAL, r"Tencent\QQBrowser\User Data\Default\Cache"),
    ]
    for c in candidates:
        if os.path.isdir(c):
            out.append(c)
    return out


def _shader_dirs() -> List[str]:
    out = []
    for p in (
        os.path.join(LOCAL, "D3DSCache"),
        os.path.join(LOCAL, r"NVIDIA\DXCache"),
        os.path.join(LOCAL, r"NVIDIA\GLCache"),
        os.path.join(LOCAL, r"AMD\DxCache"),
        os.path.join(LOCAL, r"AMD\DxcCache"),
    ):
        if os.path.isdir(p):
            out.append(p)
    return out


CATEGORIES: List[Dict[str, Any]] = [
    {
        "id": "temp_user", "name": "用户临时文件", "icon": "clock",
        "desc": "程序运行时产生的临时文件，重启后多数已无用。",
        "dirs": [ENV.get("TEMP", "")], "glob": [], "admin": False, "risk": "low",
    },
    {
        "id": "temp_system", "name": "系统临时文件", "icon": "gear",
        "desc": "Windows\\Temp 下的安装残留与驱动解包副本。",
        "dirs": [os.path.join(WINDIR, "Temp")], "glob": [], "admin": True, "risk": "low",
    },
    {
        "id": "browser", "name": "浏览器缓存", "icon": "globe",
        "desc": "网页图片与脚本缓存，清理后首次加载略慢，登录状态保留。",
        "dirs": _browser_dirs(), "glob": [], "admin": False, "risk": "low",
    },
    {
        "id": "shader", "name": "显卡着色器缓存", "icon": "gpu",
        "desc": "D3D/NVIDIA/AMD 编译缓存，删掉后游戏首次进入需重新编译。",
        "dirs": _shader_dirs(), "glob": [], "admin": False, "risk": "low",
    },
    {
        "id": "thumb", "name": "缩略图与图标缓存", "icon": "image",
        "desc": "资源管理器缩略图数据库，会自动重建。",
        "dirs": [], "glob": [os.path.join(LOCAL, r"Microsoft\Windows\Explorer\thumbcache_*.db"),
                             os.path.join(LOCAL, r"Microsoft\Windows\Explorer\iconcache_*.db")],
        "admin": False, "risk": "low",
    },
    {
        "id": "crash", "name": "崩溃转储与错误报告", "icon": "alert",
        "desc": "程序崩溃时生成的 dump 与 WER 报告，单文件常达数百 MB。",
        "dirs": [os.path.join(LOCAL, "CrashDumps"),
                 os.path.join(LOCAL, r"Microsoft\Windows\WER")],
        "glob": [os.path.join(LOCAL, "*.dmp")], "admin": False, "risk": "low",
    },
    {
        "id": "wu_cache", "name": "Windows 更新缓存", "icon": "download",
        "desc": "已安装更新的安装包副本，可安全清理。",
        "dirs": [os.path.join(WINDIR, r"SoftwareDistribution\Download")],
        "glob": [], "admin": True, "risk": "medium",
    },
    {
        "id": "delivery", "name": "传递优化缓存", "icon": "share",
        "desc": "用于局域网分发的更新碎片。",
        "dirs": [os.path.join(WINDIR, r"ServiceProfiles\NetworkService\AppData\Local\Microsoft\Windows\DeliveryOptimization")],
        "glob": [], "admin": True, "risk": "low",
    },
    {
        "id": "logs", "name": "系统与安装日志", "icon": "doc",
        "desc": "CBS、DISM、安装器日志，排障时才需要。",
        "dirs": [os.path.join(WINDIR, "Logs")], "glob": [], "admin": True, "risk": "low",
    },
    {
        "id": "recent", "name": "最近使用记录", "icon": "history",
        "desc": "快速访问与最近文档列表（不删文件本体）。",
        "dirs": [os.path.join(ROAMING, r"Microsoft\Windows\Recent")],
        "glob": [], "admin": False, "risk": "low",
    },
    {
        "id": "old_windows", "name": "上一版 Windows", "icon": "box",
        "desc": "升级前的系统备份，通常 10~20GB，删除后无法回退旧版本。",
        "dirs": [os.path.join(SYSTEMDRIVE + "\\", "Windows.old")],
        "glob": [], "admin": True, "risk": "high",
    },
    {
        "id": "recycle", "name": "回收站", "icon": "trash",
        "desc": "已删除但仍占空间的文件，清空后不可恢复。",
        "dirs": [], "glob": [], "admin": False, "risk": "medium", "special": "recycle",
    },
]


def _expand(cat: Dict[str, Any]) -> List[str]:
    paths: List[str] = []
    for d in cat.get("dirs", []):
        if d and os.path.isdir(d):
            paths.append(d)
    for pattern in cat.get("glob", []):
        paths.extend(glob.glob(pattern))
    return paths


def _children(paths: List[str], limit: int = 600) -> List[str]:
    out: List[str] = []
    for p in paths:
        if os.path.isdir(p) and not filesystem.is_junction(p):
            out.extend(filesystem.list_children(p, limit))
        elif os.path.exists(p):
            out.append(p)
    return out


def _scan_one(cat: Dict[str, Any]) -> Dict[str, Any]:
    if cat.get("special") == "recycle":
        size = filesystem.dir_size(os.path.join(SYSTEMDRIVE + "\\", "$Recycle.Bin"), deadline=3.0)
        return {**{k: cat[k] for k in ("id", "name", "desc", "icon", "risk")},
                "files": 0 if size == 0 else 1, "bytes": size, "admin": False,
                "available": is_elevated() or not cat.get("admin"), "special": "recycle"}
    targets = _expand(cat)
    files = 0
    size = 0
    for p in targets:
        f, s = filesystem.scan_targets([p])
        files += f
        size += s
    return {
        "id": cat["id"], "name": cat["name"], "desc": cat["desc"], "icon": cat["icon"],
        "risk": cat["risk"], "files": files, "bytes": size,
        "admin": bool(cat.get("admin")),
        "available": (is_elevated() or not cat.get("admin")) and size > 0,
    }


def scan(selected: Optional[List[str]] = None) -> List[Dict[str, Any]]:
    cats = [c for c in CATEGORIES if not selected or c["id"] in selected]
    with ThreadPoolExecutor(max_workers=6) as pool:
        rows = list(pool.map(_scan_one, cats))
    rows.sort(key=lambda r: int(r["bytes"]), reverse=True)
    return rows


def plan_cleanup(cat_ids: List[str], quarantine_root: str) -> List[Action]:
    actions: List[Action] = []
    for cat in CATEGORIES:
        if cat["id"] not in cat_ids:
            continue
        if cat.get("special") == "recycle":
            actions.append(Action(
                kind=ActionKind.RUN_COMMAND, target="recycle:empty",
                before=None, after="empty", risk=RiskLevel.MEDIUM,
                module="cleanup", description="清空回收站（不可恢复）",
                reversible=False,
                payload={"cmd": ["powershell", "-NoProfile", "-Command",
                                 "Clear-RecycleBin -Force -ErrorAction SilentlyContinue"],
                         "admin": False, "timeout": 120},
            ))
            continue
        paths = _children(_expand(cat))
        total = 0
        for path in paths:
            try:
                size = filesystem.path_size(path)
            except OSError:
                size = 0
            if size == 0 and not os.path.isdir(path):
                continue
            total += size
            actions.append(Action(
                kind=ActionKind.DELETE_PATH, target=path,
                before={"exists": True, "size": size}, after={"exists": False},
                risk=RiskLevel.LOW if cat["risk"] == "low" else RiskLevel.MEDIUM,
                module="cleanup",
                description=f"清理 {cat['name']} · {os.path.basename(path) or path}",
                payload={"path": path, "quarantine_root": quarantine_root,
                         "admin": bool(cat.get("admin")), "category": cat["id"]},
            ))
        if total == 0 and filesystem.dir_size(
                os.path.join(SYSTEMDRIVE + "\\", "$Recycle.Bin"), deadline=1.0) == 0:
            continue
    return actions


def purge_quarantine(quarantine_root: str) -> Dict[str, Any]:
    """清空隔离区（不可回滚，用户显式触发）。"""
    deleted = 0
    freed = 0
    if not os.path.isdir(quarantine_root):
        return {"deleted": 0, "freed": 0}
    for name in os.listdir(quarantine_root):
        path = os.path.join(quarantine_root, name)
        freed += filesystem.dir_size(path, deadline=5.0)
        if filesystem.hard_delete(path):
            deleted += 1
    return {"deleted": deleted, "freed": freed}


def quarantine_stats(quarantine_root: str) -> Dict[str, Any]:
    if not os.path.isdir(quarantine_root):
        return {"batches": 0, "bytes": 0}
    batches = [d for d in os.listdir(quarantine_root)
               if os.path.isdir(os.path.join(quarantine_root, d))]
    total = filesystem.dir_size(quarantine_root, deadline=4.0)
    return {"batches": len(batches), "bytes": total}


def big_dirs(drive: str, top: int = 12) -> List[Dict[str, Any]]:
    root = drive + ":\\"
    return filesystem.biggest_dirs(root, top=top)


def disk_report() -> Dict[str, Any]:
    from kernel import sysinfo
    return {"disks": sysinfo.disks(), "recycle": quarantine_stats("")}
