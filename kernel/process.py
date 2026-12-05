# -*- coding: utf-8 -*-
"""L2 内核：进程枚举与调度（优先级 / 亲和性 / 工作集 / 挂起）。纯 ctypes。"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
from typing import Dict, List, Optional

kernel32 = ctypes.windll.kernel32
try:
    ntdll = ctypes.windll.ntdll
except (AttributeError, OSError):  # pragma: no cover
    ntdll = None

TH32CS_SNAPPROCESS = 0x00000002
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
PROCESS_SET_INFORMATION = 0x0200
PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_SUSPEND_RESUME = 0x0800

PRIORITY_CLASS = {
    "idle": 0x00000040,
    "below_normal": 0x00004000,
    "normal": 0x00000020,
    "above_normal": 0x00008000,
    "high": 0x00000080,
    "realtime": 0x00000100,
}
PRIORITY_NAME = {
    0x00000040: "idle",
    0x00004000: "below_normal",
    0x00000020: "normal",
    0x00008000: "above_normal",
    0x00000080: "high",
    0x00000100: "realtime",
}
PRIORITY_LABEL = {
    "idle": "低", "below_normal": "低于正常", "normal": "正常",
    "above_normal": "高于正常", "high": "高", "realtime": "实时",
}


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", ctypes.c_wchar * 260),
    ]


class PROCESS_MEMORY_COUNTERS_EX(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
        ("PrivateUsage", ctypes.c_size_t),
    ]


def _open(pid: int, access: int) -> Optional[int]:
    handle = kernel32.OpenProcess(access, False, pid)
    return handle or None


def _close(handle: int) -> None:
    try:
        kernel32.CloseHandle(handle)
    except (OSError, TypeError):
        pass


def list_processes() -> List[Dict[str, object]]:
    snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snap == INVALID_HANDLE_VALUE or not snap:
        return []
    entry = PROCESSENTRY32W()
    entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
    rows: List[Dict[str, object]] = []
    try:
        ok = kernel32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            pid = int(entry.th32ProcessID)
            if pid > 4:
                rows.append({
                    "pid": pid,
                    "name": entry.szExeFile,
                    "ppid": int(entry.th32ParentProcessID),
                    "threads": int(entry.cntThreads),
                    "base_priority": int(entry.pcPriClassBase),
                })
            ok = kernel32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        _close(snap)
    return rows


def process_detail(pid: int) -> Optional[Dict[str, object]]:
    handle = _open(pid, PROCESS_QUERY_LIMITED_INFORMATION)
    if not handle:
        return None
    try:
        counters = PROCESS_MEMORY_COUNTERS_EX()
        counters.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS_EX)
        if not ctypes.windll.psapi.GetProcessMemoryInfo(
                handle, ctypes.byref(counters), counters.cb):
            return None
        return {
            "working_set": int(counters.WorkingSetSize),
            "private": int(counters.PrivateUsage),
            "peak": int(counters.PeakWorkingSetSize),
        }
    finally:
        _close(handle)


def get_priority(pid: int) -> str:
    handle = _open(pid, PROCESS_QUERY_LIMITED_INFORMATION)
    if not handle:
        return "unknown"
    try:
        cls = kernel32.GetPriorityClass(handle)
        return PRIORITY_NAME.get(int(cls), "unknown")
    finally:
        _close(handle)


def set_priority(pid: int, level: str) -> bool:
    if level not in PRIORITY_CLASS:
        raise ValueError(f"未知优先级: {level}")
    handle = _open(pid, PROCESS_SET_INFORMATION | PROCESS_QUERY_INFORMATION)
    if not handle:
        raise PermissionError(f"无法打开进程 {pid}（可能是系统进程或权限不足）")
    try:
        return bool(kernel32.SetPriorityClass(handle, PRIORITY_CLASS[level]))
    finally:
        _close(handle)


def get_affinity(pid: int) -> Optional[int]:
    handle = _open(pid, PROCESS_QUERY_INFORMATION)
    if not handle:
        return None
    try:
        proc_mask = ctypes.c_size_t()
        sys_mask = ctypes.c_size_t()
        if not kernel32.GetProcessAffinityMask(handle, ctypes.byref(proc_mask),
                                               ctypes.byref(sys_mask)):
            return None
        return int(proc_mask.value)
    finally:
        _close(handle)


def set_affinity(pid: int, mask: int) -> bool:
    handle = _open(pid, PROCESS_SET_INFORMATION | PROCESS_QUERY_INFORMATION)
    if not handle:
        raise PermissionError(f"无法打开进程 {pid}（可能是受保护进程）")
    try:
        return bool(kernel32.SetProcessAffinityMask(handle, ctypes.c_size_t(mask)))
    finally:
        _close(handle)


def trim_working_set(pid: int) -> bool:
    handle = _open(pid, PROCESS_QUERY_INFORMATION | PROCESS_SET_QUOTA)
    if not handle:
        return False
    try:
        return bool(kernel32.K32EmptyWorkingSet(handle))
    except (AttributeError, OSError):
        try:
            return bool(ctypes.windll.psapi.EmptyWorkingSet(handle))
        except (AttributeError, OSError):
            return False
    finally:
        _close(handle)


def suspend_process(pid: int) -> bool:
    if ntdll is None:
        return False
    handle = _open(pid, PROCESS_SUSPEND_RESUME)
    if not handle:
        return False
    try:
        return ntdll.NtSuspendProcess(handle) == 0
    finally:
        _close(handle)


def resume_process(pid: int) -> bool:
    if ntdll is None:
        return False
    handle = _open(pid, PROCESS_SUSPEND_RESUME)
    if not handle:
        return False
    try:
        return ntdll.NtResumeProcess(handle) == 0
    finally:
        _close(handle)


def enrich(pid: int) -> Dict[str, object]:
    detail = process_detail(pid) or {}
    return {
        "priority": get_priority(pid),
        "affinity": get_affinity(pid),
        **detail,
    }
