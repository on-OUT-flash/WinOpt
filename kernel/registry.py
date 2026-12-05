# -*- coding: utf-8 -*-
"""L2 内核：注册表读写统一封装。

写操作前置两道闸：受保护路径拒绝 + 调用方必须自带 Action（写前登记）。
"""
from __future__ import annotations

import os
import subprocess
import tempfile
from typing import Any, Dict, List, Optional, Tuple

try:
    import winreg
except ImportError:  # pragma: no cover
    winreg = None  # type: ignore

HIVES = {
    "HKCU": "HKEY_CURRENT_USER",
    "HKLM": "HKEY_LOCAL_MACHINE",
    "HKCR": "HKEY_CLASSES_ROOT",
    "HKU": "HKEY_USERS",
}

_HIVE_MAP = {}
if winreg:
    _HIVE_MAP = {
        "HKCU": winreg.HKEY_CURRENT_USER,
        "HKLM": winreg.HKEY_LOCAL_MACHINE,
        "HKCR": winreg.HKEY_CLASSES_ROOT,
        "HKU": winreg.HKEY_USERS,
    }

# 受保护路径：命中即拒绝，调用方无法覆盖。
# 依据：安全 / 加密 / 凭据 / 更新 —— 这四类永远不生成动作。
PROTECTED_PATTERNS = (
    r"currentcontrolset\services\crypt",
    r"currentcontrolset\control\lsa",
    r"currentcontrolset\services\windefend",
    r"policies\microsoft\windows\windowsupdate",
    r"currentcontrolset\control\deviceguard",
    r"microsoft\systemcertificates",
    r"currentcontrolset\services\bfe",
    r"currentcontrolset\services\mpssvc",
    r"currentcontrolset\control\safeboot",
)

TYPE_NAME = {
    "dword": "REG_DWORD",
    "sz": "REG_SZ",
    "expand_sz": "REG_EXPAND_SZ",
    "qword": "REG_QWORD",
    "binary": "REG_BINARY",
}
_TYPE_CODE = {}
if winreg:
    _TYPE_CODE = {
        "dword": winreg.REG_DWORD,
        "sz": winreg.REG_SZ,
        "expand_sz": winreg.REG_EXPAND_SZ,
        "qword": winreg.REG_QWORD,
        "binary": winreg.REG_BINARY,
    }


def is_protected(path: str) -> bool:
    low = path.replace("/", "\\").lower()
    return any(p in low for p in PROTECTED_PATTERNS)


def read_value(hive: str, path: str, name: str) -> Optional[Dict[str, Any]]:
    """读取值，返回 {'value':..., 'type':'dword'}；不存在返回 None。"""
    if not winreg:
        return None
    try:
        with winreg.OpenKey(_HIVE_MAP[hive], path, 0, winreg.KEY_READ) as key:
            value, vtype = winreg.QueryValueEx(key, name or "")
    except (FileNotFoundError, OSError, KeyError):
        return None
    name_map = {v: k for k, v in _TYPE_CODE.items()}
    return {"value": value, "type": name_map.get(vtype, "dword")}


def read_simple(hive: str, path: str, name: str, default: Any = None) -> Any:
    item = read_value(hive, path, name)
    return default if item is None else item["value"]


def list_subkeys(hive: str, path: str) -> List[str]:
    if not winreg:
        return []
    out: List[str] = []
    try:
        with winreg.OpenKey(_HIVE_MAP[hive], path, 0, winreg.KEY_READ) as key:
            idx = 0
            while True:
                try:
                    out.append(winreg.EnumKey(key, idx))
                except OSError:
                    break
                idx += 1
    except OSError:
        return []
    return out


def list_values(hive: str, path: str) -> List[Tuple[str, Any, str]]:
    """返回 [(名字, 值, 类型名)]。"""
    if not winreg:
        return []
    rows: List[Tuple[str, Any, str]] = []
    name_map = {v: k for k, v in _TYPE_CODE.items()}
    try:
        with winreg.OpenKey(_HIVE_MAP[hive], path, 0, winreg.KEY_READ) as key:
            idx = 0
            while True:
                try:
                    name, value, vtype = winreg.EnumValue(key, idx)
                except OSError:
                    break
                rows.append((name, value, name_map.get(vtype, "dword")))
                idx += 1
    except OSError:
        return []
    return rows


def write_value(hive: str, path: str, name: str, value: Any, vtype: str = "dword") -> None:
    if not winreg:
        raise OSError("当前环境不支持注册表操作")
    if is_protected(path):
        raise PermissionError(f"拒绝修改受保护键: {hive}\\{path}\\{name}")
    with winreg.CreateKeyEx(_HIVE_MAP[hive], path, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, name, 0, _TYPE_CODE.get(vtype, winreg.REG_DWORD), value)


def delete_value(hive: str, path: str, name: str) -> None:
    if not winreg:
        raise OSError("当前环境不支持注册表操作")
    if is_protected(path):
        raise PermissionError(f"拒绝修改受保护键: {hive}\\{path}\\{name}")
    try:
        with winreg.OpenKey(_HIVE_MAP[hive], path, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, name)
    except FileNotFoundError:
        return


def export_key(hive: str, path: str, dest: str) -> bool:
    """reg export 备份整个键 —— HIGH 风险动作的前置保险。"""
    try:
        subprocess.run(
            ["reg", "export", f"{HIVES[hive]}\\{path}", dest, "/y"],
            capture_output=True, timeout=20, check=False,
        )
        return os.path.exists(dest)
    except (OSError, subprocess.SubprocessError):
        return False


def export_key_to_temp(hive: str, path: str) -> Optional[str]:
    fd, tmp = tempfile.mkstemp(prefix="winopt-", suffix=".reg")
    os.close(fd)
    try:
        os.remove(tmp)
    except OSError:
        pass
    return tmp if export_key(hive, path, tmp) else None
