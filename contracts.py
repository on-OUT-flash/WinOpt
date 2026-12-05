# -*- coding: utf-8 -*-
"""
L1 契约层：纯数据 + 协议，无任何副作用。

三条红线在这里被固化：
  1. 默认只读 —— 所有写函数签名带 dry_run: bool = True
  2. 写前必快照 —— Action 必须能完整描述 before / after
  3. 无提权不降级 —— PrivilegeRequired 是显式异常，不允许静默 fallback
"""
from __future__ import annotations

import datetime
import hashlib
import platform
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional


class RiskLevel(str, Enum):
    LOW = "low"            # 只读 / 完全可逆
    MEDIUM = "medium"      # 可逆的常规改动
    HIGH = "high"          # 可能影响功能，需显式确认
    CRITICAL = "critical"  # 禁止自动执行


class ActionKind(str, Enum):
    DELETE_PATH = "delete_path"
    SET_REG_VALUE = "set_reg_value"
    DELETE_REG_VALUE = "delete_reg_value"
    SET_SERVICE_START = "set_service_start"
    TOGGLE_STARTUP = "toggle_startup"
    SET_POWER_PLAN = "set_power_plan"
    SET_PROCESS_PRIORITY = "set_process_priority"
    SET_PROCESS_AFFINITY = "set_process_affinity"
    SUSPEND_PROCESS = "suspend_process"
    TRIM_WORKING_SET = "trim_working_set"
    RUN_COMMAND = "run_command"
    SET_SYSTEM_FLAG = "set_system_flag"


class PrivilegeRequired(RuntimeError):
    """需要管理员权限才能继续 —— 绝不静默降级。"""


class BlockedTarget(PermissionError):
    """命中系统关键项保护名单，拒绝生成动作。"""


@dataclass(frozen=True)
class Action:
    """一次可回滚的系统变更描述（不可变对象）。"""
    kind: ActionKind
    target: str
    before: Any
    after: Any
    risk: RiskLevel = RiskLevel.LOW
    module: str = "core"
    description: str = ""
    reversible: bool = True
    payload: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "kind": self.kind.value,
            "target": self.target,
            "before": self.before,
            "after": self.after,
            "risk": self.risk.value,
            "module": self.module,
            "description": self.description,
            "reversible": self.reversible,
            "payload": self.payload,
        }

    @staticmethod
    def from_dict(d: Dict[str, Any]) -> "Action":
        return Action(
            kind=ActionKind(d["kind"]),
            target=d.get("target", ""),
            before=d.get("before"),
            after=d.get("after"),
            risk=RiskLevel(d.get("risk", "low")),
            module=d.get("module", "core"),
            description=d.get("description", ""),
            reversible=bool(d.get("reversible", True)),
            payload=d.get("payload") or {},
        )


@dataclass
class ActionRecord:
    action_id: str
    action: Action
    status: str = "pending"      # pending / applied / failed / rolled_back / skipped
    timestamp: str = ""
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "action_id": self.action_id,
            "action": self.action.to_dict(),
            "status": self.status,
            "timestamp": self.timestamp,
            "error": self.error,
        }

    @staticmethod
    def from_dict(d: Dict[str, Any]) -> "ActionRecord":
        return ActionRecord(
            action_id=d.get("action_id", uuid.uuid4().hex[:12]),
            action=Action.from_dict(d["action"]),
            status=d.get("status", "pending"),
            timestamp=d.get("timestamp", ""),
            error=d.get("error"),
        )


@dataclass
class Snapshot:
    snapshot_id: str
    created_at: str
    module: str
    machine_id: str
    label: str = ""
    status: str = "active"       # active / rolled_back / partial
    actions: List[ActionRecord] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "snapshot_id": self.snapshot_id,
            "created_at": self.created_at,
            "module": self.module,
            "machine_id": self.machine_id,
            "label": self.label,
            "status": self.status,
            "actions": [r.to_dict() for r in self.actions],
        }

    @staticmethod
    def from_dict(d: Dict[str, Any]) -> "Snapshot":
        snap = Snapshot(
            snapshot_id=d["snapshot_id"],
            created_at=d.get("created_at", ""),
            module=d.get("module", ""),
            machine_id=d.get("machine_id", ""),
            label=d.get("label", ""),
            status=d.get("status", "active"),
        )
        for item in d.get("actions", []):
            snap.actions.append(ActionRecord.from_dict(item))
        return snap

    @property
    def applied_count(self) -> int:
        return sum(1 for r in self.actions if r.status == "applied")


def now_iso() -> str:
    return datetime.datetime.now().isoformat(timespec="seconds")


def new_id(prefix: str = "") -> str:
    return (prefix + uuid.uuid4().hex)[:12]


def machine_id() -> str:
    raw = f"{platform.node()}-{platform.machine()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
