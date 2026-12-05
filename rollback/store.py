# -*- coding: utf-8 -*-
"""快照存储与反向回放。

回放三原则：
  1. 只回放 status == applied 的记录；
  2. 回放前先核对"当前状态是否仍等于 after"，被外部改过就跳过并如实报告；
  3. 状态机结束后落盘（rolled_back / partial），不静默吞错。
"""
from __future__ import annotations

import json
import os
from typing import Callable, Dict, List, Optional

from contracts import (Action, ActionKind, ActionRecord, PrivilegeRequired,
                       Snapshot, now_iso)
from kernel import filesystem, process, registry, service, sysinfo
from kernel import shell


def _safe(fn: Callable[..., object], *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except (OSError, PermissionError, PrivilegeRequired, ValueError, TypeError):
        return None


class SnapshotStore:
    def __init__(self, root: str):
        self.root = root
        os.makedirs(root, exist_ok=True)

    def _path(self, snapshot_id: str) -> str:
        return os.path.join(self.root, f"{snapshot_id}.json")

    def save(self, snap: Snapshot) -> None:
        tmp = self._path(snap.snapshot_id) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(snap.to_dict(), fh, ensure_ascii=False, indent=2)
        os.replace(tmp, self._path(snap.snapshot_id))   # 原子替换

    def load(self, snapshot_id: str) -> Snapshot:
        with open(self._path(snapshot_id), "r", encoding="utf-8") as fh:
            return Snapshot.from_dict(json.load(fh))

    def exists(self, snapshot_id: str) -> bool:
        return os.path.exists(self._path(snapshot_id))

    def delete(self, snapshot_id: str) -> None:
        try:
            os.remove(self._path(snapshot_id))
        except OSError:
            pass

    def list(self) -> List[Dict[str, object]]:
        out: List[Dict[str, object]] = []
        if not os.path.isdir(self.root):
            return out
        for name in os.listdir(self.root):
            if not name.endswith(".json"):
                continue
            try:
                with open(os.path.join(self.root, name), "r", encoding="utf-8") as fh:
                    d = json.load(fh)
            except (OSError, json.JSONDecodeError):
                continue
            actions = d.get("actions", [])
            out.append({
                "snapshot_id": d.get("snapshot_id", ""),
                "created_at": d.get("created_at", ""),
                "module": d.get("module", ""),
                "label": d.get("label", ""),
                "status": d.get("status", ""),
                "total": len(actions),
                "applied": sum(1 for a in actions if a.get("status") == "applied"),
                "reversible": sum(1 for a in actions
                                  if a.get("status") == "applied"
                                  and (a.get("action") or {}).get("reversible", True)),
            })
        out.sort(key=lambda r: str(r["created_at"]), reverse=True)
        return out

    def detail(self, snapshot_id: str) -> Dict[str, object]:
        snap = self.load(snapshot_id)
        rows = []
        for rec in snap.actions:
            rows.append({
                "action_id": rec.action_id,
                "status": rec.status,
                "module": rec.action.module,
                "kind": rec.action.kind.value,
                "target": rec.action.target,
                "description": rec.action.description,
                "risk": rec.action.risk.value,
                "reversible": rec.action.reversible,
                "before": rec.action.before,
                "after": rec.action.after,
                "error": rec.error,
                "timestamp": rec.timestamp,
            })
        return {
            "snapshot_id": snap.snapshot_id,
            "created_at": snap.created_at,
            "module": snap.module,
            "label": snap.label,
            "status": snap.status,
            "actions": rows,
        }


# ---------------------------------------------------------------- 反向执行器

def _revert_reg(action: Action) -> bool:
    p = action.payload
    hive, path, name = p["hive"], p["path"], p["name"]
    before = action.before
    if before is None:
        registry.delete_value(hive, path, name)
        return True
    if isinstance(before, dict):
        registry.write_value(hive, path, name, before.get("value"),
                             before.get("type", p.get("type", "dword")))
    else:
        registry.write_value(hive, path, name, before, p.get("type", "dword"))
    return True


def _current_reg(action: Action):
    p = action.payload
    item = registry.read_value(p["hive"], p["path"], p["name"])
    return None if item is None else item.get("value")


def _conflict_reg(action: Action) -> Optional[str]:
    current = _current_reg(action)
    if current == action.after:
        return None
    return f"当前值 {current!r} 已不等于优化后的 {action.after!r}，判定为外部修改，跳过"


def _revert_path(action: Action) -> bool:
    quarantine = action.payload.get("quarantine")
    original = action.payload.get("path") or action.target
    if quarantine and os.path.exists(str(quarantine)):
        return filesystem.restore_from_quarantine(str(quarantine), original)
    raise OSError("隔离区副本已不存在，无法恢复（临时文件属可再生数据）")


def _revert_service(action: Action) -> bool:
    if not isinstance(action.before, str):
        raise OSError("缺少服务原始启动类型")
    service.set_start(action.payload["name"], action.before, dry_run=False)
    return True


def _revert_power(action: Action) -> bool:
    if not action.before:
        raise OSError("缺少原电源方案 GUID")
    shell.run(["powercfg", "/setactive", str(action.before)], timeout=20)
    return True


def _revert_priority(action: Action) -> bool:
    pid = int(action.payload.get("pid", 0))
    if not pid:
        return False
    return process.set_priority(pid, str(action.before))


def _revert_affinity(action: Action) -> bool:
    pid = int(action.payload.get("pid", 0))
    if not pid or action.before is None:
        return False
    return process.set_affinity(pid, int(action.before))


def _revert_command(action: Action) -> bool:
    undo = action.payload.get("undo")
    if not undo:
        raise OSError("该命令未提供撤销脚本")
    res = shell.run(list(undo), timeout=60)
    if not res["ok"]:
        raise OSError(res["err"] or "撤销命令执行失败")
    return True


def _revert_suspend(action: Action) -> bool:
    pid = int(action.payload.get("pid", 0))
    return process.resume_process(pid) if pid else False


REVERTERS = {
    ActionKind.SET_REG_VALUE: _revert_reg,
    ActionKind.SET_SYSTEM_FLAG: _revert_reg,
    ActionKind.DELETE_REG_VALUE: _revert_reg,
    ActionKind.DELETE_PATH: _revert_path,
    ActionKind.SET_SERVICE_START: _revert_service,
    ActionKind.SET_POWER_PLAN: _revert_power,
    ActionKind.SET_PROCESS_PRIORITY: _revert_priority,
    ActionKind.SET_PROCESS_AFFINITY: _revert_affinity,
    ActionKind.SUSPEND_PROCESS: _revert_suspend,
    ActionKind.RUN_COMMAND: _revert_command,
}

CONFLICT_CHECKERS = {
    ActionKind.SET_REG_VALUE: _conflict_reg,
    ActionKind.SET_SYSTEM_FLAG: _conflict_reg,
    ActionKind.DELETE_REG_VALUE: _conflict_reg,
}


def rollback(snap: Snapshot, store: SnapshotStore) -> Dict[str, object]:
    stats = {"done": 0, "skipped": 0, "failed": 0, "details": []}
    for record in reversed(snap.actions):
        if record.status != "applied":
            continue
        action = record.action
        if not action.reversible:
            record.status = "skipped"
            stats["skipped"] += 1
            stats["details"].append({"target": action.target, "result": "skipped",
                                     "reason": "该动作被标记为不可回滚"})
            continue
        checker = CONFLICT_CHECKERS.get(action.kind)
        if checker:
            reason = checker(action)
            if reason:
                record.status = "skipped"
                stats["skipped"] += 1
                stats["details"].append({"target": action.target, "result": "skipped",
                                         "reason": reason})
                continue
        handler = REVERTERS.get(action.kind)
        if handler is None:
            record.status = "skipped"
            stats["skipped"] += 1
            stats["details"].append({"target": action.target, "result": "skipped",
                                     "reason": "无对应反向执行器"})
            continue
        try:
            ok = handler(action)
            if ok:
                record.status = "rolled_back"
                stats["done"] += 1
                stats["details"].append({"target": action.target, "result": "done"})
            else:
                record.status = "failed"
                record.error = "反向执行返回 False"
                stats["failed"] += 1
                stats["details"].append({"target": action.target, "result": "failed",
                                         "reason": record.error})
        except Exception as exc:  # noqa: BLE001 —— 必须留痕
            record.status = "failed"
            record.error = f"{type(exc).__name__}: {exc}"
            stats["failed"] += 1
            stats["details"].append({"target": action.target, "result": "failed",
                                     "reason": record.error})
    snap.status = "rolled_back" if stats["failed"] == 0 else "partial"
    if not snap.actions:
        snap.status = "rolled_back"
    store.save(snap)
    return stats
