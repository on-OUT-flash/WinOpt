# -*- coding: utf-8 -*-
"""L3 模块：启动项全量枚举与启停。

三处注册表 + 两个启动文件夹 + 计划任务 + 自启服务，一个都不漏。
禁用不删文件（只改状态 / 移入备份区），全部可逆。
"""
from __future__ import annotations

import json
import os
import time
from typing import Any, Dict, List, Optional

from contracts import Action, ActionKind, RiskLevel
from kernel import registry, service, shell
from kernel.privilege import is_elevated
from orchestrator import plan_service_toggle

RUN_KEYS = [
    ("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Run", "当前用户", False),
    ("HKLM", r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run", "所有用户", True),
    ("HKLM", r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Run", "所有用户 (32位)", True),
]

STARTUP_DIRS = [
    (os.path.join(os.environ.get("APPDATA", ""),
                  r"Microsoft\Windows\Start Menu\Programs\Startup"), "用户启动文件夹", False),
    (os.path.join(os.environ.get("PROGRAMDATA", ""),
                  r"Microsoft\Windows\Start Menu\Programs\Startup"), "公共启动文件夹", True),
]

BACKUP_ROOT = os.path.join(os.environ.get("LOCALAPPDATA", os.path.abspath(".")), "WinOpt")
DISABLED_FILE = os.path.join(BACKUP_ROOT, "startup_disabled.json")
LNK_BACKUP = os.path.join(BACKUP_ROOT, "startup_lnk")

HEAVY_HINTS = {
    "steam": "高", "discord": "高", "adobe": "高", "creative cloud": "高",
    "onedrive": "中", "dropbox": "中", "teams": "高", "skype": "中",
    "qq": "高", "wechat": "中", "weixin": "中", "thunder": "高", "迅雷": "高",
    "netease": "中", "cloudmusic": "中", "iqiyi": "中", "tencent": "中",
    "update": "中", "updater": "中", "launcher": "中", "helper": "低",
    "security": "低", "defender": "低", "driver": "低", "audio": "低",
}

_task_cache: Dict[str, Any] = {"ts": 0.0, "rows": []}


def _impact(name: str, command: str) -> str:
    low = (name + " " + command).lower()
    for hint, level in HEAVY_HINTS.items():
        if hint in low:
            return level
    return "低"


def _read_json(path: str) -> Dict[str, Any]:
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, json.JSONDecodeError):
        return {}


def _write_json(path: str, data: Dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def _scheduled_tasks(force: bool = False) -> List[Dict[str, Any]]:
    if not force and time.time() - float(_task_cache["ts"]) < 90:
        return list(_task_cache["rows"])
    script = ("Get-ScheduledTask | Where-Object { $_.Triggers.CimClass.CimClassName -match "
              "'LogonTrigger|BootTrigger' } | Select-Object -First 60 TaskName,TaskPath,State "
              "| ForEach-Object { \"$($_.TaskName)|$($_.TaskPath)|$($_.State)\" }")
    res = shell.powershell(script, timeout=60)
    rows: List[Dict[str, Any]] = []
    for line in (res.get("out") or "").splitlines():
        parts = line.strip().split("|")
        if len(parts) != 3 or not parts[0]:
            continue
        name, path, state = parts[0], parts[1], parts[2]
        if name.lower().startswith("microsoft") or path.lower().startswith(r"\microsoft"):
            continue
        rows.append({
            "id": f"task:{path}{name}", "name": name, "command": f"{path}{name}",
            "source": "计划任务", "location": path or "\\", "enabled": state == "Ready",
            "impact": "中", "admin": True, "toggleable": True,
        })
    _task_cache["rows"] = rows
    _task_cache["ts"] = time.time()
    return rows


def list_all(include_tasks: bool = True, include_services: bool = True) -> Dict[str, Any]:
    items: List[Dict[str, Any]] = []

    for hive, path, label, admin in RUN_KEYS:
        for name, value, vtype in registry.list_values(hive, path):
            if not name:
                continue
            items.append({
                "id": f"reg:{hive}:{path}:{name}", "name": name,
                "command": str(value), "source": "注册表", "location": label,
                "enabled": True, "impact": _impact(name, str(value)),
                "admin": admin, "toggleable": True,
            })

    for folder, label, admin in STARTUP_DIRS:
        if not os.path.isdir(folder):
            continue
        for entry in os.listdir(folder):
            full = os.path.join(folder, entry)
            if not os.path.isfile(full):
                continue
            items.append({
                "id": f"lnk:{full}", "name": os.path.splitext(entry)[0],
                "command": full, "source": "启动文件夹", "location": label,
                "enabled": True, "impact": _impact(entry, full),
                "admin": admin, "toggleable": True,
            })

    if include_tasks:
        items.extend(_scheduled_tasks())

    if include_services:
        for row in service.list_services(only_whitelist=False):
            if row["start"] not in ("auto",):
                continue
            items.append({
                "id": f"svc:{row['name']}", "name": row["label"],
                "command": row["display"], "source": "服务", "location": "自动启动",
                "enabled": True, "impact": "中", "admin": True,
                "toggleable": bool(row["toggleable"]),
                "state": row["state"],
            })

    disabled = _read_json(DISABLED_FILE)
    for item in items:
        meta = disabled.get(item["id"])
        if meta:
            item["enabled"] = False
            item["restore"] = True

    order = {"高": 0, "中": 1, "低": 2}
    items.sort(key=lambda r: (not r["enabled"], order.get(str(r["impact"]), 3),
                              str(r["name"]).lower()))
    return {
        "items": items,
        "summary": {
            "total": len(items),
            "enabled": sum(1 for i in items if i["enabled"]),
            "disabled": sum(1 for i in items if not i["enabled"]),
            "high": sum(1 for i in items if i["impact"] == "高"),
            "admin": is_elevated(),
        },
    }


def plan_toggle(entry_id: str, enable: bool) -> List[Action]:
    kind, _, rest = entry_id.partition(":")

    if kind == "svc":
        action = plan_service_toggle(rest, enable)
        return [action] if action else []

    if kind == "reg":
        hive, path, name = rest.split(":", 2) if rest.count(":") >= 2 else ("", "", "")
        if not hive:
            raise ValueError("启动项标识非法")
        if not enable:
            item = registry.read_value(hive, path, name)
            if not item:
                return []
            disabled = _read_json(DISABLED_FILE)
            disabled[entry_id] = {"hive": hive, "path": path, "name": name,
                                  "value": item["value"], "type": item["type"],
                                  "ts": time.strftime("%Y-%m-%d %H:%M:%S")}
            _write_json(DISABLED_FILE, disabled)
            return [Action(
                kind=ActionKind.DELETE_REG_VALUE, target=f"{hive}\\{path}\\{name}",
                before=item, after="__DEL__", risk=RiskLevel.MEDIUM, module="startup",
                description=f"禁用启动项 · {name}", reversible=True,
                payload={"hive": hive, "path": path, "name": name,
                         "type": item["type"], "admin": hive == "HKLM"},
            )]
        disabled = _read_json(DISABLED_FILE)
        meta = disabled.get(entry_id)
        if not meta:
            raise ValueError("备份记录丢失，无法恢复该项")
        disabled.pop(entry_id, None)
        _write_json(DISABLED_FILE, disabled)
        return [Action(
            kind=ActionKind.SET_REG_VALUE, target=f"{meta['hive']}\\{meta['path']}\\{meta['name']}",
            before=None, after=meta["value"], risk=RiskLevel.LOW, module="startup",
            description=f"恢复启动项 · {meta['name']}", reversible=True,
            payload={"hive": meta["hive"], "path": meta["path"], "name": meta["name"],
                     "type": meta.get("type", "sz"), "admin": meta["hive"] == "HKLM"},
        )]

    if kind == "lnk":
        src = rest
        os.makedirs(LNK_BACKUP, exist_ok=True)
        if not enable:
            dest = os.path.join(LNK_BACKUP, os.path.basename(src))
            return [Action(
                kind=ActionKind.RUN_COMMAND, target=src,
                before={"exists": True}, after={"exists": False},
                risk=RiskLevel.MEDIUM, module="startup",
                description=f"禁用启动项 · {os.path.basename(src)}", reversible=True,
                payload={"cmd": ["cmd", "/c", "move", "/y", src, dest],
                         "undo": ["cmd", "/c", "move", "/y", dest, src],
                         "admin": False, "timeout": 30},
            )]
        backup = os.path.join(LNK_BACKUP, os.path.basename(src))
        if not os.path.exists(backup):
            raise ValueError("启动文件夹备份不存在")
        return [Action(
            kind=ActionKind.RUN_COMMAND, target=src,
            before={"exists": False}, after={"exists": True},
            risk=RiskLevel.LOW, module="startup",
            description=f"恢复启动项 · {os.path.basename(src)}", reversible=True,
            payload={"cmd": ["cmd", "/c", "move", "/y", backup, src],
                     "undo": ["cmd", "/c", "move", "/y", src, backup],
                     "admin": False, "timeout": 30},
        )]

    if kind == "task":
        task_name = rest
        verb = "/ENABLE" if enable else "/DISABLE"
        undo = "/DISABLE" if enable else "/ENABLE"
        return [Action(
            kind=ActionKind.RUN_COMMAND, target=f"task:{task_name}",
            before={"enabled": not enable}, after={"enabled": enable},
            risk=RiskLevel.MEDIUM, module="startup",
            description=f"{'启用' if enable else '禁用'}计划任务 · {task_name}",
            reversible=True,
            payload={"cmd": ["schtasks", "/Change", "/TN", task_name, verb],
                     "undo": ["schtasks", "/Change", "/TN", task_name, undo],
                     "admin": True, "timeout": 30},
        )]

    raise ValueError(f"不支持的启动项类型: {entry_id}")


def boot_time() -> Dict[str, Any]:
    """从诊断-性能事件日志取最近一次开机耗时。"""
    script = ("$e = Get-WinEvent -LogName 'Microsoft-Windows-Diagnostics-Performance/Operational' "
              "-MaxEvents 60 -ErrorAction SilentlyContinue | Where-Object { $_.Id -eq 100 } | "
              "Select-Object -First 1; if ($e) { $x=[xml]$e.ToXml(); "
              "$d=$x.Event.EventData.Data; "
              "\"$($d[0].'#text')|$($d[1].'#text')|$($d[2].'#text')\" }")
    res = shell.powershell(script, timeout=45)
    out = (res.get("out") or "").strip()
    if not out or "|" not in out:
        return {"available": False}
    parts = out.split("|")
    try:
        boot = int(parts[0]) / 1000.0
        main = int(parts[1]) / 1000.0
        post = int(parts[2]) / 1000.0
    except (ValueError, IndexError):
        return {"available": False}
    return {"available": True, "total_s": round(boot, 1),
            "main_s": round(main, 1), "post_s": round(post, 1)}
