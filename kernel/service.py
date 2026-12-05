# -*- coding: utf-8 -*-
"""L2 内核：服务枚举与启动类型切换（白名单制）。"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
from typing import Dict, List, Optional

from . import registry

SERVICES_KEY = r"SYSTEM\CurrentControlSet\Services"

START_NAME = {0: "boot", 1: "system", 2: "auto", 3: "manual", 4: "disabled"}
START_CODE = {v: k for k, v in START_NAME.items()}

# 一切涉及安全 / 更新 / 加密 / 凭据的服务，永远只读
DENY = {
    "windefend", "wscsvc", "securityhealthservice", "sense", "bfe", "mpssvc",
    "cryptsvc", "eventlog", "rpcss", "dcomlaunch", "gpsvc", "samss",
    "trustedinstaller", "winmgmt", "wuauserv", "usosvc", "bits",
    "keyiso", "ngcctnrsvc", "vaultsvc", "appidsvc", "msiserver",
}

# 允许调整的白名单：只放"关掉不影响系统可用性"的服务
WHITELIST: Dict[str, Dict[str, str]] = {
    "SysMain":            {"label": "SysMain（超级预读）",   "impact": "机械盘提速明显；纯 SSD 可关，省 200~400MB 内存"},
    "WSearch":            {"label": "Windows Search（索引）", "impact": "关掉后开始菜单搜文件变慢，CPU/磁盘占用下降"},
    "DiagTrack":          {"label": "连接用户体验遥测",       "impact": "纯遥测上传，关闭无副作用"},
    "dmwappushservice":   {"label": "WAP 推送消息路由",       "impact": "企业设备管理用，家用可关"},
    "WerSvc":             {"label": "Windows 错误报告",      "impact": "程序崩溃时不再生成报告，日常无感"},
    "MapsBroker":         {"label": "已下载地图管理",         "impact": "离线地图服务，不用地图可关"},
    "RetailDemo":         {"label": "零售演示模式",           "impact": "商店演示机专用，家用必关"},
    "Fax":                {"label": "传真",                  "impact": "无传真设备可关"},
    "RemoteRegistry":     {"label": "远程注册表",             "impact": "关闭可减少攻击面（推荐）"},
    "lfsvc":              {"label": "地理位置服务",           "impact": "关闭后应用无法定位"},
    "PhoneSvc":           {"label": "电话服务",               "impact": "无调制解调器可关"},
    "TabletInputService": {"label": "触摸键盘与手写",         "impact": "触屏设备建议保留"},
    "WMPNetworkSvc":      {"label": "WMP 网络共享",           "impact": "不使用媒体库共享可关"},
    "XblAuthManager":     {"label": "Xbox Live 身份验证",     "impact": "不玩 XGP/Xbox 游戏可关"},
    "XblGameSave":        {"label": "Xbox Live 游戏保存",     "impact": "不玩 XGP/Xbox 游戏可关"},
    "XboxNetApiSvc":      {"label": "Xbox Live 网络",         "impact": "不玩 XGP/Xbox 游戏可关"},
    "XboxGipSvc":         {"label": "Xbox 配件管理",          "impact": "不用 Xbox 手柄可关"},
    "PrintNotify":        {"label": "打印通知扩展",           "impact": "无打印机可关；Spooler 本体不动"},
    "FontCache":          {"label": "Windows 字体缓存",       "impact": "关掉后首次打开字体列表会卡，不建议关"},
    "WpnUserService":     {"label": "Windows 推送通知",       "impact": "关掉后收不到应用通知，不建议关"},
}

SC_MANAGER_CONNECT = 0x0001
SERVICE_QUERY_STATUS = 0x0004
SERVICE_RUNNING = 0x00000004
SERVICE_STOPPED = 0x00000001


class SERVICE_STATUS(ctypes.Structure):
    _fields_ = [
        ("dwServiceType", wintypes.DWORD),
        ("dwCurrentState", wintypes.DWORD),
        ("dwControlsAccepted", wintypes.DWORD),
        ("dwWin32ExitCode", wintypes.DWORD),
        ("dwServiceSpecificExitCode", wintypes.DWORD),
        ("dwCheckPoint", wintypes.DWORD),
        ("dwWaitHint", wintypes.DWORD),
    ]


def _query_state(service_name: str) -> str:
    try:
        adv = ctypes.windll.advapi32
        scm = adv.OpenSCManagerW(None, None, SC_MANAGER_CONNECT)
        if not scm:
            return "unknown"
        try:
            h = adv.OpenServiceW(scm, service_name, SERVICE_QUERY_STATUS)
            if not h:
                return "unknown"
            try:
                status = SERVICE_STATUS()
                if not adv.QueryServiceStatus(h, ctypes.byref(status)):
                    return "unknown"
                if status.dwCurrentState == SERVICE_RUNNING:
                    return "running"
                if status.dwCurrentState == SERVICE_STOPPED:
                    return "stopped"
                return "pending"
            finally:
                adv.CloseServiceHandle(h)
        finally:
            adv.CloseServiceHandle(scm)
    except (AttributeError, OSError):
        return "unknown"


def list_services(only_whitelist: bool = True) -> List[Dict[str, object]]:
    names = registry.list_subkeys("HKLM", SERVICES_KEY)
    rows: List[Dict[str, object]] = []
    for name in names:
        low = name.lower()
        if low in DENY:
            continue
        if only_whitelist and name not in WHITELIST:
            continue
        path = f"{SERVICES_KEY}\\{name}"
        start = registry.read_simple("HKLM", path, "Start", None)
        if start is None:
            continue
        display = registry.read_simple("HKLM", path, "DisplayName", name) or name
        delayed = registry.read_simple("HKLM", path, "DelayedAutoStart", 0)
        meta = WHITELIST.get(name, {})
        rows.append({
            "name": name,
            "display": str(display),
            "start": START_NAME.get(int(start), "unknown"),
            "delayed": bool(delayed),
            "state": _query_state(name),
            "label": meta.get("label", name),
            "impact": meta.get("impact", ""),
            "toggleable": name in WHITELIST,
        })
    rows.sort(key=lambda r: (r["start"] != "auto", str(r["display"]).lower()))
    return rows


def get_start(name: str) -> Optional[str]:
    value = registry.read_simple("HKLM", f"{SERVICES_KEY}\\{name}", "Start", None)
    return START_NAME.get(int(value)) if value is not None else None


def set_start(name: str, start: str, dry_run: bool = True) -> Dict[str, object]:
    if name not in WHITELIST:
        raise PermissionError(f"服务 {name} 不在可调整白名单内（系统关键服务全程只读）")
    if start not in START_CODE:
        raise ValueError(f"未知启动类型: {start}")
    before = get_start(name)
    if dry_run:
        return {"ok": True, "dry_run": True, "before": before, "after": start}
    registry.write_value("HKLM", f"{SERVICES_KEY}\\{name}", "Start", START_CODE[start], "dword")
    return {"ok": True, "before": before, "after": start}
