# -*- coding: utf-8 -*-
"""L2 内核：审计日志（JSONL，仅落地本地）。"""
from __future__ import annotations

import json
import os
import time
from typing import Dict, List, Optional

ROOT = os.path.join(os.environ.get("LOCALAPPDATA", os.path.abspath(".")), "WinOpt")
LOG_DIR = os.path.join(ROOT, "logs")
LOG_FILE = os.path.join(LOG_DIR, "audit.jsonl")


def ensure_dirs() -> None:
    os.makedirs(LOG_DIR, exist_ok=True)


def log(kind: str, payload: Dict[str, object]) -> None:
    ensure_dirs()
    row = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "kind": kind, **payload}
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        pass


def recent(limit: int = 120) -> List[Dict[str, object]]:
    if not os.path.exists(LOG_FILE):
        return []
    try:
        with open(LOG_FILE, "r", encoding="utf-8", errors="replace") as fh:
            lines = fh.readlines()[-limit:]
    except OSError:
        return []
    out: List[Dict[str, object]] = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    out.reverse()
    return out


def clear() -> None:
    try:
        open(LOG_FILE, "w", encoding="utf-8").close()
    except OSError:
        pass
