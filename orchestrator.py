# -*- coding: utf-8 -*-
"""L4 编排层：事务化执行 + 动作规划。

所有写操作走同一条路径：
    plan_*() 生成 Action  →  execute(action, dry_run)  →  登记快照  →  落盘
没有任何模块可以直接调用 registry.write_value 而不经过这里。
"""
from __future__ import annotations

import os
import re
import threading
import time
from typing import Any, Dict, List, Optional

from contracts import (Action, ActionKind, ActionRecord, PrivilegeRequired,
                       RiskLevel, Snapshot, machine_id, new_id, now_iso)
from kernel import filesystem, process, registry, service, shell, telemetry
from kernel.privilege import is_elevated
from modules import catalog
from rollback.store import SnapshotStore

POWER_PLANS = {
    "high": "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c",
    "balanced": "381b4222-f694-41f0-9685-ff5bb260df2e",
    "saver": "a1841308-3541-4fab-bc81-f71556f20b4a",
    "ultimate": "e9a42b02-d5df-448d-aa00-03f14749eb61",
}
POWER_LABEL = {"high": "高性能", "balanced": "平衡", "saver": "节能", "ultimate": "卓越性能"}

_GUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)


# ------------------------------------------------------------------ 执行器

def _exec_reg(action: Action, dry_run: bool) -> bool:
    if dry_run:
        return True
    p = action.payload
    if action.after == catalog.DEL or action.after is None:
        registry.delete_value(p["hive"], p["path"], p["name"])
    else:
        registry.write_value(p["hive"], p["path"], p["name"], action.after,
                             p.get("type", "dword"))
    return True


def _exec_delete_path(action: Action, dry_run: bool) -> bool:
    path = action.payload.get("path") or action.target
    if dry_run or not os.path.exists(path):
        return True
    dest = filesystem.move_to_quarantine(path, action.payload["quarantine_root"])
    if dest:
        action.payload["quarantine"] = dest          # 供回滚使用
        return True
    return filesystem.hard_delete(path)              # 隔离失败则硬删（可再生数据）


def _exec_service(action: Action, dry_run: bool) -> bool:
    service.set_start(action.payload["name"], str(action.after), dry_run=dry_run)
    return True


def _exec_power(action: Action, dry_run: bool) -> bool:
    if dry_run:
        return True
    plan = action.payload.get("plan")
    if plan == "ultimate":
        shell.run(["powercfg", "-duplicatescheme", POWER_PLANS["ultimate"]], timeout=20)
    res = shell.run(["powercfg", "/setactive", str(action.after)], timeout=20)
    if not res["ok"]:
        raise OSError(res["err"] or "电源方案切换失败")
    return True


def _exec_priority(action: Action, dry_run: bool) -> bool:
    if dry_run:
        return True
    return process.set_priority(int(action.payload["pid"]), str(action.after))


def _exec_affinity(action: Action, dry_run: bool) -> bool:
    if dry_run:
        return True
    return process.set_affinity(int(action.payload["pid"]), int(action.after))


def _exec_suspend(action: Action, dry_run: bool) -> bool:
    if dry_run:
        return True
    return process.suspend_process(int(action.payload["pid"]))


def _exec_trim(action: Action, dry_run: bool) -> bool:
    if dry_run:
        return True
    return process.trim_working_set(int(action.payload["pid"]))


def _exec_command(action: Action, dry_run: bool) -> bool:
    if dry_run:
        return True
    cmd = action.payload.get("cmd")
    if not cmd:
        raise ValueError("RUN_COMMAND 缺少 cmd")
    res = shell.run(list(cmd), timeout=int(action.payload.get("timeout", 60)))
    if not res["ok"]:
        raise OSError(res["err"] or "命令执行失败")
    return True


EXECUTORS = {
    ActionKind.SET_REG_VALUE: _exec_reg,
    ActionKind.SET_SYSTEM_FLAG: _exec_reg,
    ActionKind.DELETE_REG_VALUE: _exec_reg,
    ActionKind.DELETE_PATH: _exec_delete_path,
    ActionKind.SET_SERVICE_START: _exec_service,
    ActionKind.SET_POWER_PLAN: _exec_power,
    ActionKind.SET_PROCESS_PRIORITY: _exec_priority,
    ActionKind.SET_PROCESS_AFFINITY: _exec_affinity,
    ActionKind.SUSPEND_PROCESS: _exec_suspend,
    ActionKind.TRIM_WORKING_SET: _exec_trim,
    ActionKind.RUN_COMMAND: _exec_command,
}


# ------------------------------------------------------------------ 编排器

class Orchestrator:
    def __init__(self, store: SnapshotStore):
        self.store = store
        self.snapshot: Optional[Snapshot] = None
        self._lock = threading.RLock()
        self._pending = 0

    # -- 批次 ---------------------------------------------------------
    def begin_batch(self, module: str, label: str) -> Snapshot:
        with self._lock:
            self.snapshot = Snapshot(
                snapshot_id=new_id(), created_at=now_iso(),
                module=module, machine_id=machine_id(), label=label,
            )
            self.store.save(self.snapshot)
            return self.snapshot

    def _ensure(self, module: str, label: str) -> Snapshot:
        if self.snapshot is None:
            return self.begin_batch(module, label)
        return self.snapshot

    def finish_batch(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            snap = self.snapshot
            self.snapshot = None
            self._pending = 0
        if snap is None:
            return None
        applied = sum(1 for r in snap.actions if r.status == "applied")
        failed = sum(1 for r in snap.actions if r.status == "failed")
        if applied == 0:
            snap.status = "empty"
            self.store.delete(snap.snapshot_id)   # 空批次（预演/无变更）不留垃圾
            return None
        self.store.save(snap)          # 收尾强制落盘，补齐节流期间未写的记录
        telemetry.log("batch", {"snapshot_id": snap.snapshot_id, "module": snap.module,
                                "applied": applied, "failed": failed})
        return {"snapshot_id": snap.snapshot_id, "module": snap.module,
                "label": snap.label, "applied": applied, "failed": failed,
                "created_at": snap.created_at}

    # -- 执行 ---------------------------------------------------------
    def execute(self, action: Action, dry_run: bool = True) -> ActionRecord:
        record = ActionRecord(
            action_id=new_id(), action=action,
            status="pending" if not dry_run else "skipped", timestamp=now_iso(),
        )
        if dry_run:
            record.error = None
            return record
        if action.payload.get("admin") and not is_elevated():
            raise PrivilegeRequired(
                f"「{action.description or action.target}」需要管理员权限，"
                f"请以管理员身份重启 WinOpt。")
        with self._lock:
            snap = self._ensure(action.module, action.module)
            snap.actions.append(record)
            # fail-closed：先落盘再改系统。清理批次条目极多，按 25 条节流落盘，
            # 结束时 finish_batch 会强制保存完整快照。
            throttle = action.module == "cleanup"
            if throttle:
                self._pending += 1
                if self._pending % 25 == 1:
                    self.store.save(snap)
            else:
                self.store.save(snap)
            try:
                ok = EXECUTORS[action.kind](action, dry_run)
                record.status = "applied" if ok else "failed"
                if not ok:
                    record.error = "执行器返回 False"
            except Exception as exc:   # noqa: BLE001
                record.status = "failed"
                record.error = f"{type(exc).__name__}: {exc}"
            if not throttle or record.status == "failed":
                self.store.save(snap)
        telemetry.log("action", {
            "action_id": record.action_id, "kind": action.kind.value,
            "target": action.target, "status": record.status,
            "module": action.module, "error": record.error,
            "snapshot_id": snap.snapshot_id,
        })
        return record

    def execute_many(self, actions: List[Action], dry_run: bool = True) -> List[ActionRecord]:
        out = []
        for action in actions:
            try:
                out.append(self.execute(action, dry_run))
            except PrivilegeRequired as exc:
                out.append(ActionRecord(action_id=new_id(), action=action,
                                        status="failed", timestamp=now_iso(),
                                        error=str(exc)))
        return out


# ------------------------------------------------------------------ 规划器

def _risk(value: str) -> RiskLevel:
    return {"low": RiskLevel.LOW, "medium": RiskLevel.MEDIUM,
            "high": RiskLevel.HIGH}.get(value, RiskLevel.MEDIUM)


def entry_state(entry: Dict[str, Any]) -> str:
    item = registry.read_value(entry["hive"], entry["path"], entry["name"])
    current = None if item is None else item["value"]
    if current == entry["on"]:
        return "on"
    if entry["off"] == catalog.DEL:
        return "off" if current is None else "custom"
    if current == entry["off"]:
        return "off"
    return "custom"


def toggle_state(toggle: catalog.Toggle) -> str:
    states = [entry_state(e) for e in toggle.entries]
    if all(s == "on" for s in states):
        return "on"
    if all(s in ("off",) for s in states):
        return "off"
    if all(s in ("off", "custom") for s in states):
        return "off" if "off" in states else "custom"
    return "partial"


def plan_toggle(toggle: catalog.Toggle, enable: bool) -> List[Action]:
    actions: List[Action] = []
    for entry in toggle.entries:
        item = registry.read_value(entry["hive"], entry["path"], entry["name"])
        before = item
        current = None if item is None else item["value"]
        after = entry["on"] if enable else entry["off"]
        if current == after and not (before is None and after is not catalog.DEL):
            continue
        actions.append(Action(
            kind=ActionKind.SET_REG_VALUE,
            target=f"{entry['hive']}\\{entry['path']}\\{entry['name']}",
            before=before, after=after, risk=_risk(toggle.risk),
            module=toggle.module,
            description=f"{'开启' if enable else '关闭'} · {toggle.name}",
            payload={"hive": entry["hive"], "path": entry["path"],
                     "name": entry["name"], "type": entry["type"],
                     "admin": toggle.admin, "toggle_id": toggle.id},
        ))
    return actions


def plan_service_toggle(name: str, enable: bool, module: str = "startup") -> Optional[Action]:
    meta = service.WHITELIST.get(name, {})
    before = service.get_start(name)
    after = "auto" if enable else "disabled"
    if before == after:
        return None
    return Action(
        kind=ActionKind.SET_SERVICE_START,
        target=f"service:{name}", before=before, after=after,
        risk=RiskLevel.MEDIUM, module=module,
        description=f"{'启用' if enable else '停用'}服务 · {meta.get('label', name)}",
        payload={"name": name, "admin": True},
    )


def current_power_plan() -> str:
    res = shell.run(["powercfg", "/getactivescheme"], timeout=15)
    match = _GUID_RE.search(res.get("out", ""))
    return match.group(0).lower() if match else ""


def plan_power(plan: str, module: str = "performance") -> Optional[Action]:
    if plan not in POWER_PLANS:
        raise ValueError(f"未知电源方案: {plan}")
    before = current_power_plan()
    after = POWER_PLANS[plan]
    if before == after:
        return None
    return Action(
        kind=ActionKind.SET_POWER_PLAN, target=f"power:{plan}",
        before=before, after=after, risk=RiskLevel.LOW, module=module,
        description=f"切换电源方案 · {POWER_LABEL.get(plan, plan)}",
        payload={"plan": plan, "admin": True},
    )


def plan_priority(pid: int, level: str, module: str = "flexcore") -> Action:
    before = process.get_priority(pid)
    return Action(
        kind=ActionKind.SET_PROCESS_PRIORITY, target=f"pid:{pid}",
        before=before, after=level, risk=RiskLevel.LOW, module=module,
        description=f"调整进程优先级 → {level}", reversible=False,
        payload={"pid": pid},
    )


def plan_affinity(pid: int, mask: int, module: str = "flexcore") -> Action:
    before = process.get_affinity(pid)
    return Action(
        kind=ActionKind.SET_PROCESS_AFFINITY, target=f"pid:{pid}",
        before=before, after=mask, risk=RiskLevel.LOW, module=module,
        description=f"绑定 CPU 核心 → {bin(mask).count('1')} 核",
        payload={"pid": pid},
    )


def plan_trim(pid: int, module: str = "flexcore") -> Action:
    return Action(
        kind=ActionKind.TRIM_WORKING_SET, target=f"pid:{pid}",
        before=None, after="trimmed", risk=RiskLevel.LOW, module=module,
        description="修剪工作集，归还空闲物理内存", reversible=False,
        payload={"pid": pid},
    )


def plan_suspend(pid: int, module: str = "flexcore") -> Action:
    return Action(
        kind=ActionKind.SUSPEND_PROCESS, target=f"pid:{pid}",
        before="running", after="suspended", risk=RiskLevel.MEDIUM, module=module,
        description="挂起进程（可回滚为恢复）", payload={"pid": pid},
    )


def plan_command(cmd: List[str], undo: Optional[List[str]], desc: str,
                 module: str = "tools", admin: bool = True,
                 timeout: int = 120) -> Action:
    return Action(
        kind=ActionKind.RUN_COMMAND, target="cmd:" + " ".join(cmd[:2]),
        before=None, after="executed", risk=RiskLevel.MEDIUM, module=module,
        description=desc, reversible=bool(undo),
        payload={"cmd": cmd, "undo": undo, "admin": admin, "timeout": timeout},
    )
