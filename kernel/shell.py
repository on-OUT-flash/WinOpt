# -*- coding: utf-8 -*-
"""L2 内核：外部命令调度（PowerShell / cmd），统一隐藏窗口与超时。"""
from __future__ import annotations

import json
import subprocess
from typing import Any, Dict, List, Optional

CREATE_NO_WINDOW = 0x08000000


def _popen_kwargs() -> Dict[str, Any]:
    return {
        "capture_output": True,
        "creationflags": CREATE_NO_WINDOW,
        "encoding": "utf-8",
        "errors": "replace",
    }


def run(cmd: List[str], timeout: int = 60) -> Dict[str, Any]:
    try:
        proc = subprocess.run(cmd, timeout=timeout, **_popen_kwargs())
        return {"ok": proc.returncode == 0, "code": proc.returncode,
                "out": (proc.stdout or "").strip(), "err": (proc.stderr or "").strip()}
    except subprocess.TimeoutExpired:
        return {"ok": False, "code": -1, "out": "", "err": f"命令超时（{timeout}s）"}
    except (OSError, ValueError) as exc:
        return {"ok": False, "code": -1, "out": "", "err": str(exc)}


def powershell(script: str, timeout: int = 90) -> Dict[str, Any]:
    prelude = ("$ProgressPreference='SilentlyContinue';"
               "$ErrorActionPreference='SilentlyContinue';"
               "[Console]::OutputEncoding=[Text.Encoding]::UTF8;")
    return run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                "-Command", prelude + script], timeout=timeout)


def powershell_json(script: str, timeout: int = 90) -> Optional[Any]:
    res = powershell(script + " | ConvertTo-Json -Compress -Depth 4", timeout=timeout)
    text = (res.get("out") or "").strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


def cmd(command: str, timeout: int = 60) -> Dict[str, Any]:
    return run(["cmd", "/c", command], timeout=timeout)
