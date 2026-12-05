# -*- coding: utf-8 -*-
"""L2 内核：文件枚举与隔离删除。

原则：
  * 只允许触碰白名单根目录下的可再生数据；
  * 清理走"隔离区"语义 —— 先移动再删除，回滚时移回原位；
  * 删除 junction 只用 rmdir（不带 /S），绝不顺着联接删到真实数据。
"""
from __future__ import annotations

import ctypes
import os
import shutil
import stat
import time
from typing import Dict, Iterable, List, Optional, Tuple

# 白名单根：全部是"可再生"目录，命中其二层以上即拒绝。
_ENV = os.environ


def _allowed_roots() -> List[str]:
    roots = [
        _ENV.get("TEMP", ""),
        _ENV.get("TMP", ""),
        os.path.join(_ENV.get("SystemRoot", r"C:\Windows"), "Temp"),
        os.path.join(_ENV.get("LOCALAPPDATA", ""), "Temp"),
        os.path.join(_ENV.get("SystemRoot", r"C:\Windows"), "Prefetch"),
        os.path.join(_ENV.get("SystemRoot", r"C:\Windows"), "SoftwareDistribution", "Download"),
        os.path.join(_ENV.get("LOCALAPPDATA", ""), "Microsoft", "Windows", "Explorer"),
        os.path.join(_ENV.get("LOCALAPPDATA", ""), "Microsoft", "Windows", "INetCache"),
        os.path.join(_ENV.get("LOCALAPPDATA", ""), "Microsoft", "Windows", "WER"),
        os.path.join(_ENV.get("LOCALAPPDATA", ""), "CrashDumps"),
        os.path.join(_ENV.get("LOCALAPPDATA", ""), "D3DSCache"),
        os.path.join(_ENV.get("APPDATA", ""), "Microsoft", "Windows", "Recent"),
        _ENV.get("SystemDrive", "C:") + os.sep + "$Recycle.Bin",
    ]
    return [r for r in roots if r]


ALLOWED_ROOTS = _allowed_roots()


def is_allowed(path: str) -> bool:
    rp = os.path.realpath(path).lower().rstrip("\\")
    if not rp or len(rp) < 8:
        return False
    if rp.count("\\") < 3:          # C:\Windows 这种根不动
        return False
    for root in ALLOWED_ROOTS:
        rr = os.path.realpath(root).lower().rstrip("\\")
        if rr and rp.startswith(rr + "\\"):
            return True
    return False


def is_junction(path: str) -> bool:
    try:
        attrs = os.lstat(path).st_file_attributes  # type: ignore[attr-defined]
    except (OSError, AttributeError):
        return False
    return bool(attrs & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def dir_size(path: str, deadline: float = 6.0) -> int:
    """目录体积；带时间预算，避免扫描卡死。"""
    total = 0
    start = time.time()
    for root, dirs, files in os.walk(path, onerror=lambda _e: None):
        if time.time() - start > deadline:
            break
        for name in files:
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                continue
    return total


def path_size(path: str) -> int:
    if os.path.isdir(path) and not is_junction(path):
        return dir_size(path)
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def list_children(path: str, limit: int = 400) -> List[str]:
    try:
        out = []
        for i, name in enumerate(os.scandir(path)):
            if i >= limit:
                break
            out.append(name.path)
        return out
    except OSError:
        return []


def scan_targets(paths: Iterable[str], min_age_seconds: int = 0) -> Tuple[int, int]:
    """统计一组路径的 (文件数, 字节数)。min_age 用于跳过刚被占用的文件。"""
    now = time.time()
    files = 0
    size = 0
    for p in paths:
        if not os.path.exists(p):
            continue
        if os.path.isdir(p):
            for root, _dirs, names in os.walk(p, onerror=lambda _e: None):
                for n in names:
                    fp = os.path.join(root, n)
                    try:
                        st = os.stat(fp)
                    except OSError:
                        continue
                    if min_age_seconds and now - st.st_mtime < min_age_seconds:
                        continue
                    files += 1
                    size += st.st_size
        else:
            try:
                st = os.stat(p)
                if min_age_seconds and now - st.st_mtime < min_age_seconds:
                    continue
                files += 1
                size += st.st_size
            except OSError:
                continue
    return files, size


def empty_recycle_bin() -> bool:
    """清空回收站（不可回滚，UI 需明示）。"""
    try:
        flags = 0x1 | 0x2 | 0x4  # NOCONFIRMATION | NOPROGRESSUI | NOSOUND
        return ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, flags) == 0
    except (AttributeError, OSError):
        return False


def move_to_quarantine(path: str, quarantine_root: str) -> Optional[str]:
    """把目标移动到隔离区，返回隔离后的路径；失败返回 None（调用方决定是否硬删）。"""
    try:
        rel = path.replace(":", "").replace("\\", "_").strip("_")[-120:]
        dest_dir = os.path.join(quarantine_root, time.strftime("%Y%m%d-%H%M%S"))
        os.makedirs(dest_dir, exist_ok=True)
        dest = os.path.join(dest_dir, rel)
        if os.path.isdir(path) and is_junction(path):
            os.rmdir(path)            # junction 只能 rmdir，绝不 rmtree
            return None
        shutil.move(path, dest)
        return dest
    except (OSError, shutil.Error):
        return None


def restore_from_quarantine(src: str, dest: str) -> bool:
    try:
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        if os.path.exists(dest):
            return False
        shutil.move(src, dest)
        return True
    except (OSError, shutil.Error):
        return False


def hard_delete(path: str) -> bool:
    try:
        if os.path.isdir(path):
            if is_junction(path):
                os.rmdir(path)
            else:
                shutil.rmtree(path, ignore_errors=True)
        elif os.path.exists(path):
            os.remove(path)
        return True
    except OSError:
        return False


def free_space(drive: str) -> Dict[str, int]:
    try:
        usage = shutil.disk_usage(drive + "\\")
        return {"total": usage.total, "used": usage.used, "free": usage.free}
    except OSError:
        return {"total": 0, "used": 0, "free": 0}


def biggest_dirs(root: str, top: int = 12) -> List[Dict[str, object]]:
    """一层目录体积排行，用于"谁在占空间"。"""
    rows: List[Dict[str, object]] = []
    for child in list_children(root):
        if os.path.isdir(child):
            rows.append({"path": child, "size": dir_size(child, deadline=3.0)})
        else:
            try:
                rows.append({"path": child, "size": os.path.getsize(child)})
            except OSError:
                continue
    rows.sort(key=lambda r: int(r["size"]), reverse=True)
    return rows[:top]
