# -*- coding: utf-8 -*-
"""L3 模块：FlexCore 进程级调优。

能力：进程全览 / 优先级 / CPU 亲和性（大小核分离）/ 工作集修剪 / 挂起恢复。
定位：把"系统级优化"下沉到"进程级"，游戏与生产力进程可以各拿各的核。
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from kernel import process, sysinfo

PROTECTED_NAMES = {
    "system", "registry", "memory compression", "idle", "csrss.exe", "wininit.exe",
    "smss.exe", "services.exe", "lsass.exe", "winlogon.exe", "svchost.exe",
    "dwm.exe", "fontdrvhost.exe", "audiodg.exe", "msmpeng.exe",
}


def topology() -> Dict[str, Any]:
    topo = sysinfo.cpu_topology()
    total = int(topo["physical"]) or 1
    return {
        "physical": topo["physical"],
        "p_cores": topo["p_count"], "e_cores": topo["e_count"],
        "hybrid": topo["hybrid"],
        "p_mask": topo["p_mask"], "e_mask": topo["e_mask"],
        "all_mask": (1 << int(sysinfo.cpu_info()["logical"])) - 1,
        "share": round(topo["p_count"] / total * 100) if topo["p_count"] else 0,
    }


def processes(limit: int = 80, include_system: bool = False) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for proc in process.list_processes():
        name = str(proc["name"])
        low = name.lower()
        detail = process.process_detail(int(proc["pid"]))
        if not detail:
            continue
        if not include_system and low in PROTECTED_NAMES:
            continue
        rows.append({
            "pid": int(proc["pid"]),
            "name": name,
            "threads": int(proc["threads"]),
            "memory": int(detail.get("working_set", 0)),
            "private": int(detail.get("private", 0)),
            "priority": process.get_priority(int(proc["pid"])),
            "affinity": process.get_affinity(int(proc["pid"])) or 0,
            "protected": low in PROTECTED_NAMES,
        })
    rows.sort(key=lambda r: int(r["memory"]), reverse=True)
    return rows[:limit]


def tune(pid: int, priority: Optional[str] = None,
         cores: Optional[str] = None) -> Dict[str, Any]:
    """执行进程调优。cores: p / e / all / 位掩码字符串。"""
    result: Dict[str, Any] = {"pid": pid, "changed": []}
    if priority:
        process.set_priority(pid, priority)
        result["changed"].append(f"priority={priority}")
    if cores:
        topo = topology()
        mask_map = {"p": topo["p_mask"], "e": topo["e_mask"] or topo["all_mask"],
                    "all": topo["all_mask"]}
        mask = mask_map.get(cores)
        if mask is None:
            try:
                mask = int(cores, 0)
            except ValueError:
                mask = topo["all_mask"]
        if mask:
            process.set_affinity(pid, int(mask))
            result["changed"].append(f"cores={bin(int(mask)).count('1')}")
    result["detail"] = process.enrich(pid)
    return result


def trim(pid: int) -> Dict[str, Any]:
    before = process.process_detail(pid) or {}
    ok = process.trim_working_set(pid)
    after = process.process_detail(pid) or {}
    return {"ok": ok, "before": before.get("working_set", 0),
            "after": after.get("working_set", 0),
            "freed": max(0, int(before.get("working_set", 0)) - int(after.get("working_set", 0)))}


def trim_many(pids: List[int]) -> Dict[str, Any]:
    freed = 0
    done = 0
    for pid in pids:
        try:
            res = trim(pid)
            freed += int(res["freed"])
            done += 1 if res["ok"] else 0
        except OSError:
            continue
    return {"processes": done, "freed": freed}


def suspend(pid: int) -> bool:
    return process.suspend_process(pid)


def resume(pid: int) -> bool:
    return process.resume_process(pid)


def summary() -> Dict[str, Any]:
    procs = processes(limit=10)
    return {
        "topology": topology(),
        "top": procs,
        "total": len(process.list_processes()),
        "priority_labels": process.PRIORITY_LABEL,
    }
