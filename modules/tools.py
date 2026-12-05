# -*- coding: utf-8 -*-
"""L3 模块：系统工具箱。

长任务（SFC / DISM / ReTrim / 磁盘检查）走后台作业，前端轮询日志，
不阻塞界面，也不会让 HTTP 请求超时。
"""
from __future__ import annotations

import os
import threading
import time
import uuid
from typing import Any, Dict, List, Optional

from kernel import filesystem, process, registry, service, shell, sysinfo
from kernel.privilege import is_elevated, require_admin

HOSTS = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                     "System32", "drivers", "etc", "hosts")
REPORT_DIR = os.path.join(os.environ.get("LOCALAPPDATA", os.path.abspath(".")),
                          "WinOpt", "reports")

JOBS: Dict[str, Dict[str, Any]] = {}
_job_lock = threading.Lock()


def _new_job(name: str) -> str:
    job_id = uuid.uuid4().hex[:10]
    with _job_lock:
        JOBS[job_id] = {"id": job_id, "name": name, "status": "running",
                        "log": [], "started": time.strftime("%H:%M:%S"),
                        "finished": None, "progress": 0}
    # 只保留最近 12 个作业
    if len(JOBS) > 12:
        for old in list(JOBS)[:-12]:
            JOBS.pop(old, None)
    return job_id


def start_job(name: str, cmd: List[str], timeout: int = 3600,
              admin: bool = True) -> Dict[str, Any]:
    if admin and not is_elevated():
        require_admin(name)
    job_id = _new_job(name)

    def worker() -> None:
        job = JOBS[job_id]
        try:
            res = shell.run(cmd, timeout=timeout)
            job["log"].append("$ " + " ".join(cmd))
            if res["out"]:
                job["log"].extend(res["out"].splitlines()[-400:])
            if res["err"]:
                job["log"].extend(("[stderr] " + l) for l in res["err"].splitlines()[-120:])
            job["status"] = "done" if res["ok"] else "failed"
            job["code"] = res["code"]
        except Exception as exc:  # noqa: BLE001
            job["status"] = "failed"
            job["log"].append(f"{type(exc).__name__}: {exc}")
        finally:
            job["finished"] = time.strftime("%H:%M:%S")
            job["progress"] = 100

    threading.Thread(target=worker, daemon=True).start()
    return {"job_id": job_id, "name": name}


def job_status(job_id: str) -> Dict[str, Any]:
    job = JOBS.get(job_id)
    if not job:
        return {"error": "作业不存在"}
    return job


def system_info() -> Dict[str, Any]:
    topo = sysinfo.cpu_topology()
    return {
        "os": sysinfo.os_info(),
        "cpu": sysinfo.cpu_info(),
        "gpu": sysinfo.gpu_names(),
        "mem": sysinfo.memory(),
        "disks": sysinfo.disks(),
        "uptime": sysinfo.uptime(),
        "admin": is_elevated(),
        "core_topology": {"p": topo["p_count"], "e": topo["e_count"],
                          "hybrid": topo["hybrid"]},
    }


# ------------------------------------------------------------------ 系统修复

def run_sfc() -> Dict[str, Any]:
    return start_job("系统文件完整性校验 (SFC)",
                     ["sfc", "/scannow"], timeout=3600)


def run_dism() -> Dict[str, Any]:
    return start_job("组件存储修复 (DISM)",
                     ["dism", "/Online", "/Cleanup-Image", "/RestoreHealth"], timeout=5400)


def run_retrim(drive: str = "C") -> Dict[str, Any]:
    return start_job(f"SSD ReTrim · {drive}:",
                     ["defrag", f"{drive}:", "/L", "/V"], timeout=1800)


def run_chkdsk(drive: str = "C") -> Dict[str, Any]:
    return start_job(f"磁盘只读检查 · {drive}:",
                     ["chkdsk", f"{drive}:", "/scan"], timeout=3600)


def run_disk_optimize(drive: str = "C") -> Dict[str, Any]:
    return start_job(f"磁盘优化 · {drive}:",
                     ["defrag", f"{drive}:", "/O", "/V"], timeout=3600)


# ------------------------------------------------------------------ 网络

DNS_PRESETS = {
    "auto": {"name": "自动获取", "servers": []},
    "ali": {"name": "阿里 DNS", "servers": ["223.5.5.5", "223.6.6.6"]},
    "dnspod": {"name": "腾讯 DNS", "servers": ["119.29.29.29", "182.254.116.116"]},
    "cf": {"name": "Cloudflare", "servers": ["1.1.1.1", "1.0.0.1"]},
    "google": {"name": "Google", "servers": ["8.8.8.8", "8.8.4.4"]},
}


def dns_info() -> Dict[str, Any]:
    res = shell.powershell(
        "Get-DnsClientServerAddress -AddressFamily IPv4 | "
        "Where-Object { $_.ServerAddresses.Count -gt 0 } | "
        "ForEach-Object { \"$($_.InterfaceAlias)|$($_.ServerAddresses -join ',')\" }",
        timeout=40)
    rows = []
    for line in (res.get("out") or "").splitlines():
        if "|" in line:
            alias, servers = line.split("|", 1)
            rows.append({"interface": alias.strip(), "servers": servers.strip()})
    return {"interfaces": rows, "presets": DNS_PRESETS}


def dns_set(preset: str) -> Dict[str, Any]:
    require_admin("切换 DNS")
    if preset not in DNS_PRESETS:
        raise ValueError("未知 DNS 预设")
    servers = DNS_PRESETS[preset]["servers"]
    script = ("$if = (Get-NetAdapter -Physical | Where-Object Status -eq 'Up' | "
              "Select-Object -First 1).Name; if (-not $if) { 'NO_ADAPTER'; exit } ; ")
    if servers:
        arr = ",".join(f"'{s}'" for s in servers)
        script += f"Set-DnsClientServerAddress -InterfaceAlias $if -ServerAddresses @({arr}); $if"
    else:
        script += "Set-DnsClientServerAddress -InterfaceAlias $if -ResetServerAddresses; $if"
    res = shell.powershell(script, timeout=60)
    shell.run(["ipconfig", "/flushdns"], timeout=30)
    return {"ok": res["ok"], "interface": (res["out"] or "").strip(),
            "preset": preset, "error": res["err"]}


def flush_dns() -> Dict[str, Any]:
    res = shell.run(["ipconfig", "/flushdns"], timeout=30)
    return {"ok": res["ok"], "out": res["out"]}


def network_reset() -> Dict[str, Any]:
    require_admin("重置网络栈")
    out = []
    for cmd in (["netsh", "winsock", "reset"], ["netsh", "int", "ip", "reset"]):
        res = shell.run(cmd, timeout=60)
        out.append({"cmd": " ".join(cmd), "ok": res["ok"], "err": res["err"]})
    return {"steps": out, "reboot": True}


# ------------------------------------------------------------------ hosts

def hosts_read() -> Dict[str, Any]:
    try:
        with open(HOSTS, "r", encoding="utf-8", errors="replace") as fh:
            return {"path": HOSTS, "content": fh.read(), "readonly": not is_elevated()}
    except OSError as exc:
        return {"path": HOSTS, "content": "", "error": str(exc), "readonly": True}


def hosts_write(content: str) -> Dict[str, Any]:
    require_admin("写入 hosts")
    backup = HOSTS + time.strftime(".bak-%Y%m%d%H%M%S")
    try:
        if os.path.exists(HOSTS):
            with open(HOSTS, "r", encoding="utf-8", errors="replace") as src:
                data = src.read()
            with open(backup, "w", encoding="utf-8") as dst:
                dst.write(data)
        with open(HOSTS, "w", encoding="utf-8") as fh:
            fh.write(content)
        shell.run(["ipconfig", "/flushdns"], timeout=30)
        return {"ok": True, "backup": backup}
    except OSError as exc:
        return {"ok": False, "error": str(exc)}


# ------------------------------------------------------------------ 还原点 / 报告

def create_restore_point(desc: str = "WinOpt 优化前") -> Dict[str, Any]:
    require_admin("创建系统还原点")
    script = ("Enable-ComputerRestore -Drive \"$env:SystemDrive\\\" -ErrorAction SilentlyContinue;"
              f"Checkpoint-Computer -Description '{desc}' -RestorePointType MODIFY_SETTINGS;"
              "Get-ComputerRestorePoint | Select-Object -Last 1 | "
              "ForEach-Object { \"$($_.SequenceNumber)|$($_.Description)\" }")
    res = shell.powershell(script, timeout=300)
    return {"ok": res["ok"], "out": res["out"], "err": res["err"]}


def battery_report() -> Dict[str, Any]:
    os.makedirs(REPORT_DIR, exist_ok=True)
    path = os.path.join(REPORT_DIR, "battery-report.html")
    res = shell.run(["powercfg", "/batteryreport", "/output", path], timeout=60)
    return {"ok": res["ok"], "path": path if os.path.exists(path) else "",
            "err": res["err"]}


def energy_report() -> Dict[str, Any]:
    os.makedirs(REPORT_DIR, exist_ok=True)
    path = os.path.join(REPORT_DIR, "energy-report.html")
    res = shell.run(["powercfg", "/energy", "/output", path, "/duration", "60"], timeout=180)
    return {"ok": res["ok"], "path": path if os.path.exists(path) else "",
            "err": res["err"]}


# ------------------------------------------------------------------ 目录搬家

def junction_move(src: str, dest_root: str) -> Dict[str, Any]:
    """把 src 迁到 dest_root 下并建 junction 回原位置（C 盘瘦身标准做法）。"""
    require_admin("目录搬家")
    src = os.path.abspath(src).rstrip("\\")
    if not os.path.isdir(src):
        return {"ok": False, "error": "源目录不存在"}
    if filesystem.is_junction(src):
        return {"ok": False, "error": "源目录已经是 junction"}
    name = os.path.basename(src)
    dest = os.path.join(dest_root, name)
    if os.path.exists(dest):
        return {"ok": False, "error": f"目标已存在: {dest}"}
    os.makedirs(dest_root, exist_ok=True)
    copy = shell.run(["robocopy", src, dest, "/E", "/MOVE", "/R:1", "/W:1", "/NFL", "/NDL"],
                     timeout=7200)
    if copy["code"] not in (0, 1, 2, 3):
        return {"ok": False, "error": "robocopy 失败", "log": copy["out"][-2000:]}
    link = shell.run(["cmd", "/c", "mklink", "/J", src, dest], timeout=60)
    return {"ok": link["ok"], "src": src, "dest": dest,
            "log": (link["out"] or "")[-500:], "error": link["err"]}


def junction_remove(src: str, dest: str) -> Dict[str, Any]:
    """撤销搬家：先仅删 junction（rmdir，不带 /S），再把数据搬回。"""
    require_admin("撤销目录搬家")
    if not filesystem.is_junction(src):
        return {"ok": False, "error": "源路径不是 junction，已中止（避免误删真实数据）"}
    shell.run(["cmd", "/c", "rmdir", src], timeout=30)
    copy = shell.run(["robocopy", dest, src, "/E", "/MOVE", "/R:1", "/W:1", "/NFL", "/NDL"],
                     timeout=7200)
    return {"ok": copy["code"] in (0, 1, 2, 3), "log": copy["out"][-1000:]}


def restart_explorer() -> Dict[str, Any]:
    shell.run(["taskkill", "/f", "/im", "explorer.exe"], timeout=30)
    time.sleep(1.5)
    shell.run(["cmd", "/c", "start", "explorer.exe"], timeout=30)
    return {"ok": True}


def power_report() -> Dict[str, Any]:
    os.makedirs(REPORT_DIR, exist_ok=True)
    path = os.path.join(REPORT_DIR, "power-report.html")
    res = shell.run(["powercfg", "/batteryreport", "/output", path], timeout=60)
    return {"ok": res["ok"], "path": path if os.path.exists(path) else ""}
