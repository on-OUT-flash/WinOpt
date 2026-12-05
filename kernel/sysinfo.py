# -*- coding: utf-8 -*-
"""L2 内核：系统信息采样（CPU / 内存 / 磁盘 / 拓扑 / 运行时）。仅 ctypes + 注册表。"""
from __future__ import annotations

import ctypes
import os
import platform
import struct
import threading
import time
from ctypes import wintypes
from typing import Dict, List, Optional

from . import registry

kernel32 = ctypes.windll.kernel32


class FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]


class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


_cpu_lock = threading.Lock()
_cpu_prev: Optional[Dict[str, int]] = None
_gpu_cache: Optional[List[str]] = None


def _ft(ft: FILETIME) -> int:
    return (ft.dwHighDateTime << 32) | ft.dwLowDateTime


def cpu_percent() -> float:
    """两次 GetSystemTimes 采样差值算占用率。"""
    global _cpu_prev
    idle, kern, user = FILETIME(), FILETIME(), FILETIME()
    if not kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kern), ctypes.byref(user)):
        return 0.0
    cur = {"idle": _ft(idle), "kern": _ft(kern), "user": _ft(user)}
    with _cpu_lock:
        prev, _cpu_prev = _cpu_prev, cur
    if not prev:
        return 0.0
    d_idle = cur["idle"] - prev["idle"]
    d_total = (cur["kern"] - prev["kern"]) + (cur["user"] - prev["user"])
    if d_total <= 0:
        return 0.0
    value = (d_total - d_idle) / d_total * 100.0
    return max(0.0, min(100.0, round(value, 1)))


def memory() -> Dict[str, int]:
    status = MEMORYSTATUSEX()
    status.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    if not kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return {"total": 0, "free": 0, "used": 0, "percent": 0}
    total = int(status.ullTotalPhys)
    free = int(status.ullAvailPhys)
    return {"total": total, "free": free, "used": total - free,
            "percent": int(status.dwMemoryLoad)}


def os_info() -> Dict[str, object]:
    key = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion"
    product = registry.read_simple("HKLM", key, "ProductName", "Windows")
    edition = registry.read_simple("HKLM", key, "EditionID", "")
    display = registry.read_simple("HKLM", key, "DisplayVersion", "")
    build = registry.read_simple("HKLM", key, "CurrentBuildNumber", "")
    ubr = registry.read_simple("HKLM", key, "UBR", 0)
    return {
        "name": str(product),
        "edition": str(edition),
        "version": str(display),
        "build": f"{build}.{ubr}" if build else "",
        "arch": platform.machine(),
        "host": platform.node(),
        "python": platform.python_version(),
    }


def cpu_info() -> Dict[str, object]:
    name = registry.read_simple(
        "HKLM", r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
        "ProcessorNameString", "Unknown CPU")
    base = registry.read_simple(
        "HKLM", r"HARDWARE\DESCRIPTION\System\CentralProcessor\0", "~MHz", 0)
    logical = int(kernel32.GetActiveProcessorCount(0xFFFF))
    topo = cpu_topology()
    return {
        "name": " ".join(str(name).split()),
        "mhz": int(base or 0),
        "logical": logical,
        "physical": topo["physical"],
        "p_cores": topo["p_count"],
        "e_cores": topo["e_count"],
        "hybrid": topo["hybrid"],
    }


def cpu_topology() -> Dict[str, object]:
    """解析 GetLogicalProcessorInformationEx(RelationProcessorCore)：
    按 EfficiencyClass 区分性能核(P)与能效核(E)，返回聚合掩码供绑核使用。"""
    fallback = {"physical": int(kernel32.GetActiveProcessorCount(0xFFFF)),
                "p_mask": 0, "e_mask": 0, "p_count": 0, "e_count": 0,
                "hybrid": False, "cores": []}
    try:
        fn = kernel32.GetLogicalProcessorInformationEx
    except AttributeError:
        return fallback
    length = wintypes.DWORD(0)
    fn(0, None, ctypes.byref(length))
    if length.value <= 0:
        return fallback
    buf = ctypes.create_string_buffer(length.value)
    if not fn(0, buf, ctypes.byref(length)):
        return fallback
    data = buf.raw[:length.value]
    off = 0
    cores: List[Dict[str, int]] = []
    ptr_size = struct.calcsize("P")
    while off + 8 <= len(data):
        rel, size = struct.unpack_from("<II", data, off)
        if size <= 0:
            break
        if rel == 0:  # RelationProcessorCore
            eff = data[off + 9]
            group_count = struct.unpack_from("<H", data, off + 30)[0]
            mask = 0
            for g in range(max(1, group_count)):
                base = off + 32 + g * (ptr_size + 8)
                if base + ptr_size > len(data):
                    break
                if ptr_size == 8:
                    mask |= struct.unpack_from("<Q", data, base)[0]
                else:
                    mask |= struct.unpack_from("<I", data, base)[0]
            cores.append({"eff": eff, "mask": mask})
        off += size
    if not cores:
        return fallback
    classes = sorted({c["eff"] for c in cores}, reverse=True)
    hybrid = len(classes) > 1
    p_class = classes[0]
    p_mask = e_mask = 0
    for c in cores:
        if c["eff"] == p_class:
            p_mask |= c["mask"]
        else:
            e_mask |= c["mask"]
    return {
        "physical": len(cores),
        "p_mask": p_mask, "e_mask": e_mask,
        "p_count": sum(1 for c in cores if c["eff"] == p_class),
        "e_count": sum(1 for c in cores if c["eff"] != p_class),
        "hybrid": hybrid,
        "cores": cores,
    }


def disks() -> List[Dict[str, object]]:
    rows: List[Dict[str, object]] = []
    try:
        mask = kernel32.GetLogicalDrives()
    except (AttributeError, OSError):
        return rows
    for i in range(26):
        if not (mask >> i) & 1:
            continue
        letter = chr(ord("A") + i)
        root = f"{letter}:\\"
        dtype = kernel32.GetDriveTypeW(ctypes.c_wchar_p(root))
        if dtype not in (2, 3, 4):     # 只列固定/可移动/网络盘
            continue
        free = ctypes.c_ulonglong(0)
        total = ctypes.c_ulonglong(0)
        if not kernel32.GetDiskFreeSpaceExW(ctypes.c_wchar_p(root), ctypes.byref(free),
                                            ctypes.byref(total), None):
            continue
        if total.value == 0:
            continue
        rows.append({
            "drive": letter,
            "type": {2: "可移动", 3: "本地磁盘", 4: "网络"}.get(dtype, "其他"),
            "total": int(total.value),
            "free": int(free.value),
            "used": int(total.value - free.value),
            "percent": round((total.value - free.value) / total.value * 100, 1),
        })
    return rows


def uptime() -> int:
    try:
        return int(kernel32.GetTickCount64() // 1000)
    except (AttributeError, OSError):
        return 0


def gpu_names() -> List[str]:
    global _gpu_cache
    if _gpu_cache is not None:
        return _gpu_cache
    names: List[str] = []
    for sub in registry.list_subkeys("HKLM", r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"):
        if not sub.isdigit():
            continue
        val = registry.read_simple(
            "HKLM",
            rf"SYSTEM\CurrentControlSet\Control\Class\{{4d36e968-e325-11ce-bfc1-08002be10318}}\{sub}",
            "DriverDesc", None)
        if val:
            names.append(str(val))
    _gpu_cache = names or ["未识别"]
    return _gpu_cache


def is_laptop() -> bool:
    try:
        return bool(kernel32.GetSystemPowerStatus and False)
    except (AttributeError, OSError):
        return False


def snapshot() -> Dict[str, object]:
    mem = memory()
    return {
        "cpu": cpu_percent(),
        "mem": mem,
        "disks": [d for d in disks() if d["drive"] == os.environ.get("SystemDrive", "C:")[0]],
        "uptime": uptime(),
        "ts": int(time.time()),
    }
