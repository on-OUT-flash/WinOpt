# -*- coding: utf-8 -*-
"""L2 内核：提权检测。权限不足显式抛错，不做"试一下"式降级。"""
from __future__ import annotations

import ctypes
import os
import sys

from contracts import PrivilegeRequired


def is_elevated() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (AttributeError, OSError):
        return False


def require_admin(what: str) -> None:
    if not is_elevated():
        raise PrivilegeRequired(f"「{what}」需要管理员权限，请以管理员身份重新启动 WinOpt。")


def relaunch_as_admin() -> bool:
    """以管理员身份重启自身：优先使用 pythonw 保持无控制台。"""
    try:
        if getattr(sys, "frozen", False):
            exe = sys.executable
            params = " ".join(sys.argv[1:])
        else:
            exe = sys.executable
            params = " ".join([f'"{a}"' for a in sys.argv] + ["--elevated"])
        rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, os.getcwd(), 1)
        return rc > 32
    except (AttributeError, OSError):
        return False


def is_admin_capable() -> bool:
    """当前进程是否具备写 HKLM / 服务启动类型的资格。"""
    return is_elevated()
