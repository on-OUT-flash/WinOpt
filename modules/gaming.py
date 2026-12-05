# -*- coding: utf-8 -*-
"""L3 模块：游戏模式（参考 GameOptimizer 的"识别-提速-守护"三段式）。

识别：扫描 Steam / Epic 库与常见游戏可执行名；
提速：预设开关 + 电源 + 服务 + 进程优先级/绑定大核 + 后台工作集修剪；
守护：进入前自动快照，退出时反向回放。
"""
from __future__ import annotations

import ctypes
import os
import re
import time
from ctypes import wintypes
from typing import Any, Dict, List, Optional

from contracts import Action, ActionKind, RiskLevel
from kernel import process, registry, sysinfo
from modules import catalog

KNOWN_EXES = {
    "cs2.exe": "Counter-Strike 2", "csgo.exe": "CS:GO", "dota2.exe": "Dota 2",
    "valorant.exe": "无畏契约", "valorant-win64-shipping.exe": "无畏契约",
    "overwatch.exe": "守望先锋", "r5apex.exe": "Apex 英雄",
    "gta5.exe": "GTA V", "rdr2.exe": "荒野大镖客 2",
    "eldenring.exe": "艾尔登法环", "cyberpunk2077.exe": "赛博朋克 2077",
    "league of legends.exe": "英雄联盟", "tslgame.exe": "PUBG",
    "rainbowsix.exe": "彩虹六号", "rainbowsix_dx11.exe": "彩虹六号",
    "minecraft.windows.exe": "Minecraft", "javaw.exe": "Minecraft (Java)",
    "witcher3.exe": "巫师 3", "forzahorizon5.exe": "极限竞速 地平线 5",
    "genshinimpact.exe": "原神", "yuanshen.exe": "原神",
    "starrail.exe": "崩坏：星穹铁道", "zenlesszonezero.exe": "绝区零",
    "deltaforceclient-win64-shipping.exe": "三角洲行动",
    "narakabladepoint.exe": "永劫无间", "naraka.exe": "永劫无间",
    "crossfire.exe": "穿越火线", "dnf.exe": "地下城与勇士",
    "hl2.exe": "Source 引擎", "destiny2.exe": "命运 2",
    "rocketleague.exe": "火箭联盟", "fifa23.exe": "FIFA 23",
    "fc24.exe": "EA FC 24", "pes2019.exe": "实况足球",
    "acvalhalla.exe": "刺客信条 英灵殿", "farcy5.exe": "孤岛惊魂 5",
    "bf2042.exe": "战地 2042", "battlefieldv.exe": "战地 V",
    "wow.exe": "魔兽世界", "ffxiv_dx11.exe": "最终幻想 14",
    "starcraft ii.exe": "星际争霸 II", "hearthstone.exe": "炉石传说",
}

_lib_cache: Dict[str, Any] = {"ts": 0.0, "data": []}

kernel32 = ctypes.windll.kernel32
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


def _image_path(pid: int) -> Optional[str]:
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return None
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(1024)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return buf.value
        return None
    finally:
        kernel32.CloseHandle(handle)


def _steam_libraries() -> List[str]:
    out: List[str] = []
    steam = registry.read_simple("HKCU", r"Software\Valve\Steam", "SteamPath", None)
    if not steam:
        steam = registry.read_simple("HKLM", r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath", None)
    if not steam or not os.path.isdir(steam):
        return out
    out.append(steam)
    vdf = os.path.join(steam, "steamapps", "libraryfolders.vdf")
    if os.path.exists(vdf):
        try:
            with open(vdf, "r", encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    match = re.search(r'"path"\s+"([^"]+)"', line)
                    if match:
                        path = match.group(1).replace("\\\\", "\\")
                        if os.path.isdir(path):
                            out.append(path)
        except OSError:
            pass
    return list(dict.fromkeys(out))


def library(force: bool = False) -> List[Dict[str, Any]]:
    if not force and time.time() - float(_lib_cache["ts"]) < 300:
        return list(_lib_cache["data"])
    games: List[Dict[str, Any]] = []
    seen = set()
    for root in _steam_libraries():
        common = os.path.join(root, "steamapps", "common")
        if not os.path.isdir(common):
            continue
        try:
            for name in os.listdir(common):
                game_dir = os.path.join(common, name)
                if not os.path.isdir(game_dir):
                    continue
                exe = _find_exe(game_dir, name)
                if exe and exe.lower() not in seen:
                    seen.add(exe.lower())
                    games.append({"name": name, "exe": exe, "source": "Steam",
                                  "size": 0})
                if len(games) >= 60:
                    break
        except OSError:
            continue
    manifest_dir = os.path.join(os.environ.get("PROGRAMDATA", r"C:\ProgramData"),
                                r"Epic\EpicGamesLauncher\Data\Manifests")
    if os.path.isdir(manifest_dir):
        import json
        for name in os.listdir(manifest_dir)[:60]:
            if not name.endswith(".item"):
                continue
            try:
                with open(os.path.join(manifest_dir, name), "r", encoding="utf-8") as fh:
                    data = json.load(fh)
                exe_rel = (data.get("LaunchExecutable") or "").replace("/", "\\")
                loc = data.get("InstallLocation") or ""
                exe = os.path.join(loc, exe_rel) if loc and exe_rel else ""
                title = data.get("DisplayName") or name
                if exe and os.path.exists(exe) and exe.lower() not in seen:
                    seen.add(exe.lower())
                    games.append({"name": title, "exe": exe, "source": "Epic", "size": 0})
            except (OSError, json.JSONDecodeError):
                continue
    games.sort(key=lambda g: g["name"].lower())
    _lib_cache["data"] = games
    _lib_cache["ts"] = time.time()
    return games


def _find_exe(game_dir: str, hint: str) -> Optional[str]:
    best: Optional[str] = None
    best_score = -1
    hint_low = re.sub(r"[^a-z0-9]", "", hint.lower())
    try:
        for root, dirs, files in os.walk(game_dir):
            if root.count(os.sep) - game_dir.count(os.sep) > 3:
                dirs[:] = []
                continue
            for f in files:
                if not f.lower().endswith(".exe"):
                    continue
                stem = re.sub(r"[^a-z0-9]", "", f[:-4].lower())
                if any(x in stem for x in ("unins", "crash", "report", "setup", "config", "helper", "dxsetup")):
                    continue
                score = 0
                if stem and (stem in hint_low or hint_low in stem):
                    score += 10
                full = os.path.join(root, f)
                try:
                    score += min(os.path.getsize(full) // (2 * 1024 * 1024), 8)
                except OSError:
                    pass
                if score > best_score:
                    best_score = score
                    best = full
    except OSError:
        return None
    return best


def running_games() -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for proc in process.list_processes():
        name = str(proc["name"]).lower()
        pid = int(proc["pid"])
        title = KNOWN_EXES.get(name)
        exe_path = None
        if not title:
            exe_path = _image_path(pid)
            if exe_path and ("\\steamapps\\common\\" in exe_path.lower()
                             or "\\epic games\\" in exe_path.lower()):
                title = os.path.splitext(os.path.basename(exe_path))[0]
        if not title:
            continue
        detail = process.process_detail(pid) or {}
        rows.append({
            "pid": pid, "exe": proc["name"], "name": title,
            "path": exe_path or "", "memory": detail.get("working_set", 0),
            "priority": process.get_priority(pid),
            "affinity": process.get_affinity(pid),
        })
    rows.sort(key=lambda r: int(r["memory"]), reverse=True)
    return rows


def plan_boost(pid: int, module: str = "gaming") -> List[Action]:
    actions: List[Action] = []
    topo = sysinfo.cpu_topology()
    actions.append(Action(
        kind=ActionKind.SET_PROCESS_PRIORITY,
        target=f"pid:{pid}", before=process.get_priority(pid), after="high",
        risk=RiskLevel.LOW, module=module, description="提升游戏进程优先级",
        reversible=False, payload={"pid": pid},
    ))
    if topo.get("hybrid") and topo.get("p_mask"):
        actions.append(Action(
            kind=ActionKind.SET_PROCESS_AFFINITY,
            target=f"pid:{pid}", before=process.get_affinity(pid), after=topo["p_mask"],
            risk=RiskLevel.LOW, module=module,
            description=f"游戏绑定 {topo['p_count']} 个性能核",
            payload={"pid": pid},
        ))
    actions.append(Action(
        kind=ActionKind.TRIM_WORKING_SET,
        target=f"pid:{pid}", before=None, after="trimmed",
        risk=RiskLevel.LOW, module=module, description="修剪游戏进程闲置工作集",
        reversible=False, payload={"pid": pid},
    ))
    return actions


BACKGROUND_KEEP = {
    "explorer.exe", "winlogon.exe", "csrss.exe", "wininit.exe", "services.exe",
    "lsass.exe", "smss.exe", "svchost.exe", "dwm.exe", "fontdrvhost.exe",
    "sihost.exe", "taskhostw.exe", "ctfmon.exe", "conhost.exe", "audiodg.exe",
    "registry", "memory compression", "system", "idle", "msmpeng.exe",
    "python.exe", "pythonw.exe", "node.exe",
}


def background_hogs(limit: int = 12, exclude_pids: Optional[List[int]] = None) -> List[Dict[str, Any]]:
    exclude = set(exclude_pids or [])
    rows: List[Dict[str, Any]] = []
    for proc in process.list_processes():
        name = str(proc["name"]).lower()
        pid = int(proc["pid"])
        if name in BACKGROUND_KEEP or pid in exclude or not name.endswith(".exe"):
            continue
        detail = process.process_detail(pid)
        if not detail:
            continue
        size = int(detail.get("working_set", 0))
        if size < 80 * 1024 * 1024:
            continue
        rows.append({"pid": pid, "name": proc["name"], "memory": size})
    rows.sort(key=lambda r: int(r["memory"]), reverse=True)
    return rows[:limit]


def plan_trim_background(limit: int = 8, exclude_pids: Optional[List[int]] = None) -> List[Action]:
    actions = []
    for row in background_hogs(limit, exclude_pids):
        actions.append(Action(
            kind=ActionKind.TRIM_WORKING_SET,
            target=f"pid:{row['pid']}", before=None, after="trimmed",
            risk=RiskLevel.LOW, module="gaming",
            description=f"回收后台内存 · {row['name']}",
            reversible=False, payload={"pid": row["pid"]},
        ))
    return actions


def preset_toggles() -> List[catalog.Toggle]:
    preset = catalog.preset("game") or {}
    return [t for t in (catalog.get(tid) for tid in preset.get("toggles", [])) if t]


def summary() -> Dict[str, Any]:
    topo = sysinfo.cpu_topology()
    games = running_games()
    return {
        "running": games,
        "library_count": len(library()),
        "topology": {"p_cores": topo["p_count"], "e_cores": topo["e_count"],
                     "hybrid": topo["hybrid"], "physical": topo["physical"]},
        "hogs": background_hogs(6, [g["pid"] for g in games]),
    }
