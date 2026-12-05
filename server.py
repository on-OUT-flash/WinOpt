# -*- coding: utf-8 -*-
"""本地 HTTP 服务：静态 UI + JSON API。仅绑定 127.0.0.1，不对外暴露。"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import parse_qs, urlparse

BASE = os.path.dirname(os.path.abspath(__file__))
if BASE not in sys.path:
    sys.path.insert(0, BASE)

from contracts import PrivilegeRequired                       # noqa: E402
from kernel import (filesystem, process, registry, service,    # noqa: E402
                    shell, sysinfo, telemetry)
from kernel.privilege import is_elevated, relaunch_as_admin     # noqa: E402
from modules import catalog, cleaner, flexcore, gaming, report, startup, tools  # noqa: E402
import orchestrator as engine                                   # noqa: E402
from rollback.store import SnapshotStore, rollback              # noqa: E402

FROZEN = bool(getattr(sys, "frozen", False))
RES_DIR = getattr(sys, "_MEIPASS", BASE) if FROZEN else BASE
WEB_DIR = os.path.join(RES_DIR, "web")
DATA_DIR = os.path.join(os.environ.get("LOCALAPPDATA", os.path.abspath(".")), "WinOpt")
SNAP_DIR = os.path.join(DATA_DIR, "snapshots")
QUARANTINE = os.path.join(DATA_DIR, "quarantine")
for path in (DATA_DIR, SNAP_DIR, QUARANTINE):
    os.makedirs(path, exist_ok=True)

STORE = SnapshotStore(SNAP_DIR)
ORC = engine.Orchestrator(STORE)
STATE: Dict[str, Any] = {"last_snapshot": None, "game_snapshot": None,
                         "dock": None, "started": time.time()}


def _prune_empty_snapshots() -> None:
    """清掉历史遗留的空快照（无任何动作，无法回滚也无审计价值）。"""
    for item in STORE.list():
        if int(item.get("total", 0)) == 0:
            STORE.delete(str(item["snapshot_id"]))


_prune_empty_snapshots()


# ------------------------------------------------------------------ 概览

def _health() -> Dict[str, Any]:
    mem = sysinfo.memory()
    disks = sysinfo.disks()
    sysdrive = next((d for d in disks if d["drive"] ==
                     os.environ.get("SystemDrive", "C:")[0]), None)
    score = 100
    issues: List[Dict[str, Any]] = []

    if sysdrive:
        used = float(sysdrive["percent"])
        if used > 92:
            score -= 26
            issues.append({"level": "high", "text": f"系统盘已用 {used}%，空间告急"})
        elif used > 82:
            score -= 14
            issues.append({"level": "medium", "text": f"系统盘已用 {used}%，建议清理"})
    if mem["percent"] > 88:
        score -= 16
        issues.append({"level": "high", "text": f"内存占用 {mem['percent']}%，接近上限"})
    elif mem["percent"] > 72:
        score -= 8
        issues.append({"level": "medium", "text": f"内存占用 {mem['percent']}%，偏高"})

    run_items = 0
    for hive, path, _label, _admin in startup.RUN_KEYS:
        run_items += len(registry.list_values(hive, path))
    if run_items > 26:
        score -= 10
        issues.append({"level": "medium", "text": f"注册表启动项 {run_items} 条，偏多"})
    elif run_items > 16:
        score -= 4
        issues.append({"level": "low", "text": f"注册表启动项 {run_items} 条"})

    score = max(20, min(100, score))
    level = "优秀" if score >= 90 else "良好" if score >= 75 else "一般" if score >= 60 else "待优化"
    return {"score": score, "level": level, "issues": issues,
            "startup_items": run_items,
            "disk_percent": sysdrive["percent"] if sysdrive else 0}


def api_dashboard(_q: Dict[str, Any]) -> Dict[str, Any]:
    info = sysinfo.os_info()
    cpu = sysinfo.cpu_info()
    mem = sysinfo.memory()
    disks = sysinfo.disks()
    quota = cleaner.quarantine_stats(QUARANTINE)
    snaps = STORE.list()
    return {
        "health": _health(),
        "cpu": {"percent": sysinfo.cpu_percent(), **cpu},
        "mem": mem,
        "disks": disks,
        "uptime": sysinfo.uptime(),
        "os": info,
        "gpu": sysinfo.gpu_names(),
        "quarantine": quota,
        "snapshots": snaps[:5],
        "admin": is_elevated(),
        "power": engine.current_power_plan(),
        "running_games": gaming.running_games()[:3],
        "ts": int(time.time()),
    }


def api_bootstrap(_q: Dict[str, Any]) -> Dict[str, Any]:
    toggles = []
    for t in catalog.CATALOG:
        row = t.to_dict()
        row["state"] = engine.toggle_state(t)
        toggles.append(row)
    power = engine.current_power_plan()
    return {
        "app": {"name": "WinOpt", "version": "1.0.0"},
        "admin": is_elevated(),
        "os": sysinfo.os_info(),
        "cpu": sysinfo.cpu_info(),
        "toggles": toggles,
        "presets": catalog.PRESETS,
        "power": power,
        "power_key": next((k for k, v in engine.POWER_PLANS.items() if v == power), ""),
        "power_label": next((v for k, v in engine.POWER_LABEL.items()
                             if engine.POWER_PLANS[k] == power), "未知"),
        "modules": [
            {"id": "performance", "name": "性能加速", "color": "orange"},
            {"id": "privacy", "name": "隐私保护", "color": "blue"},
            {"id": "gaming", "name": "游戏调优", "color": "purple"},
            {"id": "system", "name": "系统设置", "color": "green"},
        ],
    }


# ------------------------------------------------------------------ 开关执行

def _run_toggles(toggle_ids: List[str], enable: bool, dry_run: bool,
                 module: str, label: str) -> Dict[str, Any]:
    actions = []
    for tid in toggle_ids:
        toggle = catalog.get(tid)
        if not toggle:
            continue
        actions.extend(engine.plan_toggle(toggle, enable))
    if not actions:
        return {"ok": True, "results": [], "message": "已处于目标状态，无需变更"}
    ORC.begin_batch(module, label)
    records = ORC.execute_many(actions, dry_run=dry_run)
    snap = ORC.finish_batch()
    results = [{
        "target": r.action.target,
        "description": r.action.description,
        "status": r.status,
        "error": r.error,
        "risk": r.action.risk.value,
        "toggle_id": r.action.payload.get("toggle_id"),
    } for r in records]
    if snap:
        STATE["last_snapshot"] = snap["snapshot_id"]
    failed = [r for r in results if r["status"] == "failed"]
    return {
        "ok": not failed,
        "dry_run": dry_run,
        "results": results,
        "snapshot": snap,
        "message": (f"{len([r for r in results if r['status']=='applied'])} 项已生效"
                    if not dry_run else f"预演：将变更 {len(results)} 项"),
        "errors": [r["error"] for r in failed][:5],
    }


def api_apply(payload: Dict[str, Any]) -> Dict[str, Any]:
    ids = payload.get("toggles") or []
    return _run_toggles(ids, bool(payload.get("enable", True)),
                        bool(payload.get("dry_run", False)),
                        str(payload.get("module", "optimize")),
                        str(payload.get("label", "手动优化")))


def api_preset(payload: Dict[str, Any]) -> Dict[str, Any]:
    preset = catalog.preset(str(payload.get("id", "")))
    if not preset:
        raise ValueError("未知预设")
    dry = bool(payload.get("dry_run", False))
    out: Dict[str, Any] = {"preset": preset["id"], "steps": []}

    res = _run_toggles(list(preset["toggles"]), True, dry, preset["id"], preset["name"])
    out["steps"].append({"name": "系统开关", **res})

    if preset.get("power"):
        action = engine.plan_power(str(preset["power"]), module=preset["id"])
        if action:
            ORC.begin_batch(preset["id"], preset["name"] + " · 电源")
            rec = ORC.execute(action, dry)
            snap = ORC.finish_batch()
            out["steps"].append({"name": "电源方案",
                                 "ok": rec.status in ("applied", "skipped"),
                                 "message": f"{rec.status}", "snapshot": snap})

    svc_actions = [a for a in (engine.plan_service_toggle(n, False, preset["id"])
                               for n in preset.get("services", [])) if a]
    if svc_actions:
        ORC.begin_batch(preset["id"], preset["name"] + " · 服务")
        recs = ORC.execute_many(svc_actions, dry)
        snap = ORC.finish_batch()
        out["steps"].append({"name": "服务",
                             "ok": all(r.status in ("applied", "skipped") for r in recs),
                             "message": f"{len(recs)} 项", "snapshot": snap})

    if preset.get("boost_process") and not dry:
        games = gaming.running_games()
        if games:
            pid = int(games[0]["pid"])
            actions = gaming.plan_boost(pid, preset["id"])
            ORC.begin_batch(preset["id"], f"{games[0]['name']} · 进程提速")
            recs = ORC.execute_many(actions, False)
            snap = ORC.finish_batch()
            out["steps"].append({"name": "游戏进程", "ok": True,
                                 "message": f"{games[0]['name']} 已提速",
                                 "snapshot": snap})
            if snap:
                STATE["game_snapshot"] = snap["snapshot_id"]
    out["ok"] = all(s.get("ok", True) for s in out["steps"])
    return out


def api_power(payload: Dict[str, Any]) -> Dict[str, Any]:
    plan = str(payload.get("plan", "high"))
    action = engine.plan_power(plan)
    if not action:
        return {"ok": True, "message": "已处于该电源方案"}
    ORC.begin_batch("performance", "电源方案")
    rec = ORC.execute(action, bool(payload.get("dry_run", False)))
    snap = ORC.finish_batch()
    return {"ok": rec.status in ("applied", "skipped"), "status": rec.status,
            "error": rec.error, "snapshot": snap}


def api_game_exit(_payload: Dict[str, Any]) -> Dict[str, Any]:
    snap_id = STATE.get("game_snapshot") or STATE.get("last_snapshot")
    if not snap_id:
        return {"ok": False, "message": "没有可回滚的游戏模式快照"}
    snap = STORE.load(snap_id)
    stats = rollback(snap, STORE)
    STATE["game_snapshot"] = None
    return {"ok": True, "snapshot_id": snap_id, "stats": stats}


# ------------------------------------------------------------------ 清理

def api_scan(payload: Dict[str, Any]) -> Dict[str, Any]:
    rows = cleaner.scan(payload.get("categories") or None)
    return {"categories": rows,
            "total_bytes": sum(int(r["bytes"]) for r in rows),
            "total_files": sum(int(r["files"]) for r in rows),
            "quarantine": cleaner.quarantine_stats(QUARANTINE)}


def api_cleanup(payload: Dict[str, Any]) -> Dict[str, Any]:
    ids = payload.get("categories") or []
    dry = bool(payload.get("dry_run", False))
    actions = cleaner.plan_cleanup(ids, QUARANTINE)
    if not actions:
        return {"ok": True, "message": "没有可清理的内容", "freed": 0}
    estimate = sum(int(a.before.get("size", 0)) for a in actions
                   if isinstance(a.before, dict))
    if dry:
        return {"ok": True, "dry_run": True, "count": len(actions), "freed": estimate,
                "message": f"预演：将清理 {len(actions)} 个对象，约 {estimate // 1024 // 1024} MB"}
    ORC.begin_batch("cleanup", "垃圾清理")
    records = ORC.execute_many(actions, dry_run=False)
    snap = ORC.finish_batch()
    freed = sum(int(r.action.before.get("size", 0)) for r in records
                if r.status == "applied" and isinstance(r.action.before, dict))
    ok = sum(1 for r in records if r.status == "applied")
    STATE["last_snapshot"] = (snap or {}).get("snapshot_id") or STATE["last_snapshot"]
    return {"ok": True, "freed": freed, "cleaned": ok, "total": len(records),
            "snapshot": snap,
            "message": f"已清理 {ok} 个对象，释放 {freed / 1024 / 1024:.1f} MB"}


def api_quarantine(payload: Dict[str, Any]) -> Dict[str, Any]:
    action = str(payload.get("action", "stats"))
    if action == "purge":
        res = cleaner.purge_quarantine(QUARANTINE)
        return {"ok": True, **res,
                "message": f"隔离区已清空，释放 {res['freed'] / 1024 / 1024:.1f} MB"}
    return {"ok": True, **cleaner.quarantine_stats(QUARANTINE)}


# ------------------------------------------------------------------ 启动项 / 服务

def api_startup(_q=None, payload=None) -> Dict[str, Any]:
    return startup.list_all()


def api_startup_toggle(payload: Dict[str, Any]) -> Dict[str, Any]:
    entry_id = str(payload.get("id", ""))
    enable = bool(payload.get("enable", False))
    actions = startup.plan_toggle(entry_id, enable)
    if not actions:
        return {"ok": True, "message": "已处于目标状态"}
    ORC.begin_batch("startup", "启动项管理")
    records = ORC.execute_many(actions, bool(payload.get("dry_run", False)))
    snap = ORC.finish_batch()
    rec = records[0] if records else None
    if snap:
        STATE["last_snapshot"] = snap["snapshot_id"]
    return {"ok": bool(rec and rec.status in ("applied", "skipped")),
            "status": rec.status if rec else "skipped",
            "error": rec.error if rec else None, "snapshot": snap}


def api_services(_q=None, payload=None) -> Dict[str, Any]:
    return {"items": service.list_services(only_whitelist=True),
            "admin": is_elevated()}


def api_service(payload: Dict[str, Any]) -> Dict[str, Any]:
    name = str(payload.get("name", ""))
    start = str(payload.get("start", ""))
    if start not in service.START_CODE:
        raise ValueError("启动类型非法")
    action = engine.plan_service_toggle(name, start == "auto" or start == "manual",
                                        "performance")
    if not action:
        return {"ok": True, "message": "已处于目标状态"}
    action.after = start
    ORC.begin_batch("performance", f"服务 · {name}")
    rec = ORC.execute(action, bool(payload.get("dry_run", False)))
    snap = ORC.finish_batch()
    return {"ok": rec.status in ("applied", "skipped"), "status": rec.status,
            "error": rec.error, "snapshot": snap}


# ------------------------------------------------------------------ 游戏

def api_game(_q=None, payload=None) -> Dict[str, Any]:
    data = gaming.summary()
    data["library"] = gaming.library()[:40]
    data["power"] = engine.current_power_plan()
    return data


def api_game_boost(payload: Dict[str, Any]) -> Dict[str, Any]:
    pid = int(payload.get("pid") or 0)
    if not pid:
        games = gaming.running_games()
        if not games:
            return {"ok": False, "message": "没有检测到正在运行的游戏"}
        pid = int(games[0]["pid"])
    actions = gaming.plan_boost(pid)
    trim = gaming.plan_trim_background(6, [pid])
    ORC.begin_batch("gaming", "游戏进程提速")
    recs = ORC.execute_many(actions + trim, bool(payload.get("dry_run", False)))
    snap = ORC.finish_batch()
    if snap:
        STATE["game_snapshot"] = snap["snapshot_id"]
    return {"ok": all(r.status in ("applied", "skipped") for r in recs),
            "count": len(recs), "snapshot": snap,
            "message": f"已优化 {len(recs)} 项（优先级 / 绑核 / 内存回收）"}


def api_game_launch(payload: Dict[str, Any]) -> Dict[str, Any]:
    exe = str(payload.get("exe", ""))
    if not exe or not os.path.exists(exe):
        return {"ok": False, "message": "可执行文件不存在"}
    try:
        subprocess.Popen([exe], cwd=os.path.dirname(exe))
    except OSError as exc:
        return {"ok": False, "message": str(exc)}
    time.sleep(2.5)
    return api_game_boost({"pid": 0})


def api_processes(payload: Dict[str, Any]) -> Dict[str, Any]:
    return {"items": flexcore.processes(limit=int(payload.get("limit") or 80),
                                        include_system=bool(payload.get("system"))),
            "topology": flexcore.topology()}


def api_process_tune(payload: Dict[str, Any]) -> Dict[str, Any]:
    pid = int(payload.get("pid") or 0)
    if not pid:
        raise ValueError("缺少 pid")
    actions = []
    priority = payload.get("priority")
    cores = payload.get("cores")
    if priority:
        actions.append(engine.plan_priority(pid, str(priority)))
    if cores:
        topo = flexcore.topology()
        mask = {"p": topo["p_mask"], "e": topo["e_mask"], "all": topo["all_mask"]}.get(
            str(cores), 0) or topo["all_mask"]
        actions.append(engine.plan_affinity(pid, int(mask)))
    if not actions:
        return {"ok": False, "message": "没有需要变更的项"}
    ORC.begin_batch("flexcore", "进程调优")
    recs = ORC.execute_many(actions, bool(payload.get("dry_run", False)))
    snap = ORC.finish_batch()
    return {"ok": all(r.status == "applied" for r in recs), "snapshot": snap,
            "message": f"已调整 {len(recs)} 项"}


def api_process_trim(payload: Dict[str, Any]) -> Dict[str, Any]:
    pids = [int(p) for p in (payload.get("pids") or [])]
    if not pids:
        return {"ok": False, "message": "没有选中进程"}
    res = flexcore.trim_many(pids)
    return {"ok": True, **res,
            "message": f"回收 {res['freed'] / 1024 / 1024:.0f} MB 物理内存"}


def api_process_suspend(payload: Dict[str, Any]) -> Dict[str, Any]:
    pid = int(payload.get("pid") or 0)
    suspend = bool(payload.get("suspend", True))
    ok = flexcore.suspend(pid) if suspend else flexcore.resume(pid)
    return {"ok": ok, "message": "已挂起" if suspend else "已恢复"}


# ------------------------------------------------------------------ 快照 / 回滚 / 报告

def api_snapshots(_q=None, payload=None) -> Dict[str, Any]:
    return {"items": STORE.list(), "last": STATE.get("last_snapshot"),
            "game": STATE.get("game_snapshot")}


def api_snapshot(payload: Dict[str, Any]) -> Dict[str, Any]:
    return STORE.detail(str(payload.get("id", "")))


def api_rollback(payload: Dict[str, Any]) -> Dict[str, Any]:
    snap_id = str(payload.get("id", ""))
    if not STORE.exists(snap_id):
        return {"ok": False, "message": "快照不存在"}
    snap = STORE.load(snap_id)
    stats = rollback(snap, STORE)
    return {"ok": stats["failed"] == 0, "stats": stats, "snapshot_id": snap_id,
            "message": f"已回滚 {stats['done']} 项，跳过 {stats['skipped']} 项，"
                       f"失败 {stats['failed']} 项"}


def api_report(payload: Dict[str, Any]) -> Dict[str, Any]:
    snap_id = str(payload.get("id") or STATE.get("last_snapshot") or "")
    actions: List[Dict[str, Any]] = []
    snapshot = None
    if snap_id and STORE.exists(snap_id):
        detail = STORE.detail(snap_id)
        actions = detail.get("actions", [])
        snapshot = {k: detail[k] for k in ("snapshot_id", "created_at", "label", "module")}
    doc = report.build({"snapshot": snapshot, "actions": actions,
                        "freed": int(payload.get("freed") or 0)})
    path = report.write(doc["html"])
    return {"ok": True, "path": path, "title": doc["title"]}


def api_logs(_q=None, payload=None) -> Dict[str, Any]:
    return {"items": telemetry.recent(120)}


# ------------------------------------------------------------------ 工具箱

def api_tools_info(_q=None, payload=None) -> Dict[str, Any]:
    return {"system": tools.system_info(),
            "dns": tools.DNS_PRESETS,
            "jobs": sorted(tools.JOBS.values(), key=lambda j: j["started"], reverse=True)[:6]}


def api_tool(payload: Dict[str, Any]) -> Dict[str, Any]:
    action = str(payload.get("action", ""))
    if action == "sfc":
        return {"ok": True, **tools.run_sfc()}
    if action == "dism":
        return {"ok": True, **tools.run_dism()}
    if action == "retrim":
        return {"ok": True, **tools.run_retrim(str(payload.get("drive") or "C"))}
    if action == "chkdsk":
        return {"ok": True, **tools.run_chkdsk(str(payload.get("drive") or "C"))}
    if action == "optimize":
        return {"ok": True, **tools.run_disk_optimize(str(payload.get("drive") or "C"))}
    if action == "dns_set":
        return {"ok": True, **tools.dns_set(str(payload.get("preset") or "ali"))}
    if action == "dns_info":
        return {"ok": True, **tools.dns_info()}
    if action == "flush_dns":
        return {"ok": True, **tools.flush_dns()}
    if action == "network_reset":
        return {"ok": True, **tools.network_reset()}
    if action == "hosts_read":
        return {"ok": True, **tools.hosts_read()}
    if action == "hosts_write":
        return {"ok": True, **tools.hosts_write(str(payload.get("content") or ""))}
    if action == "restore_point":
        return {"ok": True, **tools.create_restore_point(
            str(payload.get("desc") or "WinOpt 优化前"))}
    if action == "battery":
        return {"ok": True, **tools.battery_report()}
    if action == "energy":
        return {"ok": True, **tools.energy_report()}
    if action == "junction_move":
        return {"ok": True, **tools.junction_move(
            str(payload.get("src") or ""), str(payload.get("dest") or ""))}
    if action == "junction_remove":
        return {"ok": True, **tools.junction_remove(
            str(payload.get("src") or ""), str(payload.get("dest") or ""))}
    if action == "restart_explorer":
        return {"ok": True, **tools.restart_explorer()}
    if action == "big_dirs":
        return {"ok": True, "items": cleaner.big_dirs(
            str(payload.get("drive") or "C"), int(payload.get("top") or 12))}
    if action == "purge_quarantine":
        return api_quarantine({"action": "purge"})
    if action == "job":
        return {"ok": True, **tools.job_status(str(payload.get("id") or ""))}
    raise ValueError(f"未知工具动作: {action}")


# ------------------------------------------------------------------ 桌面坞

def api_dock(payload: Dict[str, Any]) -> Dict[str, Any]:
    action = str(payload.get("action", "status"))
    cfg_path = os.path.join(DATA_DIR, "dock.json")

    if action == "start":
        proc = STATE.get("dock")
        if proc and proc.poll() is None:
            return {"ok": True, "message": "桌面坞已在运行", "pid": proc.pid}
        script = os.path.join(BASE, "dock.py")
        if FROZEN:
            cmd = [sys.executable, "--dock"]
            cwd = os.path.dirname(sys.executable)
        elif os.path.exists(script):
            cmd = [sys.executable, script]
            cwd = BASE
        else:
            return {"ok": False, "message": "dock.py 缺失"}
        os.makedirs(os.path.join(DATA_DIR, "logs"), exist_ok=True)
        errlog = open(os.path.join(DATA_DIR, "logs", "dock.err"), "a", encoding="utf-8")
        try:
            proc = subprocess.Popen(cmd,
                                    cwd=cwd,
                                    stdout=subprocess.DEVNULL,
                                    stderr=errlog,
                                    creationflags=0x08000000)
            STATE["dock"] = proc
            time.sleep(1.0)
            if proc.poll() is not None:
                return {"ok": False, "message": f"桌面坞启动后退出（code={proc.returncode}），"
                                                f"详情见 logs\\dock.err"}
            return {"ok": True, "message": "桌面坞已启动", "pid": proc.pid}
        except OSError as exc:
            return {"ok": False, "message": str(exc)}
    if action == "stop":
        proc = STATE.get("dock")
        if proc and proc.poll() is None:
            proc.terminate()
        STATE["dock"] = None
        return {"ok": True, "message": "已关闭桌面坞"}
    if action == "status":
        proc = STATE.get("dock")
        running = bool(proc and proc.poll() is None)
        return {"ok": True, "running": running,
                "pid": proc.pid if running else None}

    raise ValueError("未知 dock 动作")


# ------------------------------------------------------------------ 系统

def api_elevate(_payload: Dict[str, Any]) -> Dict[str, Any]:
    if is_elevated():
        return {"ok": True, "message": "已是管理员权限"}
    ok = relaunch_as_admin()
    return {"ok": ok, "message": "已请求提权，请在 UAC 弹窗中确认" if ok else "提权失败"}


def api_open(payload: Dict[str, Any]) -> Dict[str, Any]:
    target = os.path.expandvars(str(payload.get("target", "")))
    if not target:
        raise ValueError("缺少路径")
    if not os.path.exists(target):
        return {"ok": False, "message": f"路径不存在: {target}"}
    try:
        os.startfile(target)  # noqa: S606
        return {"ok": True}
    except OSError as exc:
        return {"ok": False, "message": str(exc)}


# ------------------------------------------------------------------ 路由表

ROUTES: Dict[str, Callable[..., Dict[str, Any]]] = {
    "dashboard": api_dashboard,
    "bootstrap": api_bootstrap,
    "apply": api_apply,
    "preset": api_preset,
    "power": api_power,
    "scan": api_scan,
    "cleanup": api_cleanup,
    "quarantine": api_quarantine,
    "startup": api_startup,
    "startup_toggle": api_startup_toggle,
    "services": api_services,
    "service": api_service,
    "game": api_game,
    "game_boost": api_game_boost,
    "game_launch": api_game_launch,
    "game_exit": api_game_exit,
    "processes": api_processes,
    "process_tune": api_process_tune,
    "process_trim": api_process_trim,
    "process_suspend": api_process_suspend,
    "snapshots": api_snapshots,
    "snapshot": api_snapshot,
    "rollback": api_rollback,
    "report": api_report,
    "logs": api_logs,
    "tools_info": api_tools_info,
    "tool": api_tool,
    "dock": api_dock,
    "elevate": api_elevate,
    "open": api_open,
}


class Handler(BaseHTTPRequestHandler):
    server_version = "WinOpt/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: Any) -> None:   # 静音访问日志
        return

    # -- 工具 ---------------------------------------------------------
    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, data: Any, code: int = 200) -> None:
        body = json.dumps(data, ensure_ascii=False, default=str).encode("utf-8")
        self._send(code, body, "application/json; charset=utf-8")

    def _static(self, rel: str) -> None:
        rel = rel.lstrip("/")
        if not rel or rel.endswith("/"):
            rel = "index.html"
        path = os.path.normpath(os.path.join(WEB_DIR, rel))
        if not path.startswith(WEB_DIR) or not os.path.isfile(path):
            self._send(404, b"not found", "text/plain; charset=utf-8")
            return
        ctype = {
            ".html": "text/html; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".js": "application/javascript; charset=utf-8",
            ".svg": "image/svg+xml",
            ".png": "image/png",
            ".woff2": "font/woff2",
            ".json": "application/json",
        }.get(os.path.splitext(path)[1].lower(), "application/octet-stream")
        try:
            with open(path, "rb") as fh:
                body = fh.read()
        except OSError:
            self._send(500, b"read error", "text/plain")
            return
        self._send(200, body, ctype)

    def _read_json(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        try:
            raw = self.rfile.read(length)
            return json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return {}

    # -- 动词 ---------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path.startswith("/api/"):
            name = parsed.path[5:].strip("/")
            handler = ROUTES.get(name)
            if not handler:
                self._json({"ok": False, "error": f"未知接口: {name}"}, 404)
                return
            query = {k: v[0] for k, v in parse_qs(parsed.query).items()}
            self._invoke(handler, query, {})
            return
        self._static(parsed.path)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        name = parsed.path[5:].strip("/") if parsed.path.startswith("/api/") else ""
        handler = ROUTES.get(name)
        if not handler:
            self._json({"ok": False, "error": f"未知接口: {name or parsed.path}"}, 404)
            return
        query = {k: v[0] for k, v in parse_qs(parsed.query).items()}
        self._invoke(handler, query, self._read_json())

    def _invoke(self, handler: Callable[..., Dict[str, Any]],
                query: Dict[str, Any], payload: Dict[str, Any]) -> None:
        try:
            if handler.__code__.co_argcount >= 2:
                result = handler(query, payload)
            else:
                result = handler({**query, **payload})
            self._json(result)
        except PrivilegeRequired as exc:
            self._json({"ok": False, "need_admin": True, "error": str(exc)})
        except (ValueError, KeyError, PermissionError, OSError) as exc:
            self._json({"ok": False, "error": f"{type(exc).__name__}: {exc}"})
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self._json({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, 500)


def find_port(start: int = 8760) -> int:
    for port in range(start, start + 40):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise OSError("找不到可用端口")


def serve(port: Optional[int] = None, block: bool = True) -> ThreadingHTTPServer:
    port = port or find_port()
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    httpd.daemon_threads = True
    if block:
        print(f"WinOpt 已启动 → http://127.0.0.1:{port}")
        httpd.serve_forever()
    else:
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


if __name__ == "__main__":
    serve(int(sys.argv[1]) if len(sys.argv) > 1 else None)
