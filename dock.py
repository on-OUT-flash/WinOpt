# -*- coding: utf-8 -*-
"""WinOpt Dock —— 桌面坞（BitDock 风格复刻）。

为什么不用 tkinter：零依赖。整个坞只用 ctypes 调 Win32 + GDI：
  * WS_EX_LAYERED + UpdateLayeredWindow → 真正的逐像素透明与圆角
  * PrivateExtractIconsW + DrawIconEx  → 从 exe 里取真图标（不需要 PIL）
  * 预渲染背景层 + GDI AlphaBlend      → 60fps 磁贴放大不掉帧
  * 配置文件 %LOCALAPPDATA%\\WinOpt\\dock.json，主界面改动后自动热重载
"""
from __future__ import annotations

import ctypes
import json
import math
import os
import shutil
import subprocess
import sys
import time
from ctypes import wintypes as wt
from typing import Any, Dict, List, Optional, Tuple

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
msimg32 = ctypes.WinDLL("msimg32", use_last_error=True)
comdlg32 = ctypes.WinDLL("comdlg32", use_last_error=True)

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)

WS_POPUP = 0x80000000
WS_EX_LAYERED = 0x00080000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_TOPMOST = 0x00000008
WS_EX_NOACTIVATE = 0x08000000

ULW_ALPHA = 0x00000002
AC_SRC_OVER = 0x00
AC_SRC_ALPHA = 0x01
DI_NORMAL = 0x0003
SRCCOPY = 0x00CC0020
WM_DESTROY = 0x0002
WM_TIMER = 0x0113
WM_MOUSEMOVE = 0x0200
WM_LBUTTONUP = 0x0202
WM_RBUTTONUP = 0x0205
WM_MOUSEWHEEL = 0x020A
WM_APP_RELOAD = 0x8001
SWP_NOSIZE = 0x0001
SWP_NOZORDER = 0x0004

CONFIG_DIR = os.path.join(os.environ.get("LOCALAPPDATA", os.path.abspath(".")), "WinOpt")
CONFIG_PATH = os.path.join(CONFIG_DIR, "dock.json")

THEMES = {
    "light": {"bar": (247, 249, 252), "edge": (208, 214, 226), "alpha": 214},
    "dark": {"bar": (26, 29, 36), "edge": (66, 72, 86), "alpha": 222},
}


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.UINT), ("style", wt.UINT), ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
        ("hInstance", wt.HINSTANCE), ("hIcon", wt.HICON), ("hCursor", wt.HANDLE),
        ("hbrBackground", wt.HBRUSH), ("lpszMenuName", wt.LPCWSTR),
        ("lpszClassName", wt.LPCWSTR), ("hIconSm", wt.HICON),
    ]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
                ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG),
                ("biPlanes", wt.WORD), ("biBitCount", wt.WORD),
                ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
                ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG),
                ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD)]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wt.DWORD * 3)]


class OPENFILENAMEW(ctypes.Structure):
    _fields_ = [
        ("lStructSize", wt.DWORD), ("hwndOwner", wt.HWND), ("hInstance", wt.HINSTANCE),
        ("lpstrFilter", wt.LPCWSTR), ("lpstrCustomFilter", wt.LPWSTR),
        ("nMaxCustFilter", wt.DWORD), ("nFilterIndex", wt.DWORD),
        ("lpstrFile", wt.LPWSTR), ("nMaxFile", wt.DWORD), ("lpstrFileTitle", wt.LPWSTR),
        ("nMaxFileTitle", wt.DWORD), ("lpstrInitialDir", wt.LPCWSTR),
        ("lpstrTitle", wt.LPCWSTR), ("Flags", wt.DWORD), ("nFileOffset", wt.WORD),
        ("nFileExtension", wt.WORD), ("lpstrDefExt", wt.LPCWSTR),
        ("lCustData", wt.LPARAM), ("lpfnHook", ctypes.c_void_p),
        ("lpTemplateName", wt.LPCWSTR),
    ]


# 显式声明参数类型，避免 64 位下指针被截断
user32.CreateWindowExW.restype = wt.HWND
user32.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
                                   ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                   wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID]
user32.DefWindowProcW.restype = LRESULT
user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
user32.UpdateLayeredWindow.argtypes = [wt.HWND, wt.HDC, ctypes.POINTER(wt.POINT),
                                       ctypes.POINTER(wt.SIZE), wt.HDC,
                                       ctypes.POINTER(wt.POINT), wt.DWORD,
                                       ctypes.POINTER(BLENDFUNCTION), wt.DWORD]
gdi32.CreateDIBSection.restype = wt.HBITMAP
gdi32.CreateDIBSection.argtypes = [wt.HDC, ctypes.POINTER(BITMAPINFO), wt.UINT,
                                   ctypes.POINTER(ctypes.c_void_p), wt.HANDLE, wt.DWORD]
gdi32.SelectObject.restype = wt.HGDIOBJ
gdi32.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]
gdi32.BitBlt.argtypes = [wt.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                         wt.HDC, ctypes.c_int, ctypes.c_int, wt.DWORD]
msimg32.AlphaBlend.argtypes = [wt.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                               ctypes.c_int, wt.HDC, ctypes.c_int, ctypes.c_int,
                               ctypes.c_int, ctypes.c_int, BLENDFUNCTION]
user32.DrawIconEx.argtypes = [wt.HDC, ctypes.c_int, ctypes.c_int, wt.HICON,
                              ctypes.c_int, ctypes.c_int, wt.UINT, wt.HBRUSH, wt.UINT]
user32.PrivateExtractIconsW.restype = wt.UINT
user32.PrivateExtractIconsW.argtypes = [wt.LPCWSTR, ctypes.c_int, ctypes.c_int,
                                        ctypes.c_int, ctypes.POINTER(wt.HICON),
                                        ctypes.POINTER(wt.UINT), wt.UINT, wt.UINT]
user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, wt.UINT]

# 64 位下句柄必须显式声明 restype，否则默认 c_int 会截断指针
user32.GetDC.restype = wt.HDC
user32.GetDC.argtypes = [wt.HWND]
user32.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
kernel32.GetModuleHandleW.restype = wt.HMODULE
kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
user32.LoadCursorW.restype = wt.HANDLE
user32.CreatePopupMenu.restype = wt.HMENU
user32.TrackPopupMenu.restype = ctypes.c_int
user32.TrackPopupMenu.argtypes = [wt.HMENU, wt.UINT, ctypes.c_int, ctypes.c_int,
                                  ctypes.c_int, wt.HWND, ctypes.c_void_p]
user32.AppendMenuW.argtypes = [wt.HMENU, wt.UINT, ctypes.c_size_t, wt.LPCWSTR]
user32.DestroyMenu.argtypes = [wt.HMENU]
user32.SetTimer.restype = ctypes.c_size_t
user32.SetTimer.argtypes = [wt.HWND, ctypes.c_size_t, wt.UINT, ctypes.c_void_p]
user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.SystemParametersInfoW.argtypes = [wt.UINT, wt.UINT, ctypes.c_void_p, wt.UINT]
gdi32.CreateCompatibleDC.restype = wt.HDC
gdi32.CreateCompatibleDC.argtypes = [wt.HDC]
gdi32.DeleteDC.argtypes = [wt.HDC]
gdi32.DeleteObject.argtypes = [wt.HGDIOBJ]
comdlg32.GetOpenFileNameW.argtypes = [ctypes.POINTER(OPENFILENAMEW)]



def _resolve_exe(path: str) -> str:
    """把 calc.exe / ms-settings: 这类目标解析成真实可读的图标来源文件。"""
    path = os.path.expandvars(str(path or ""))
    if not path:
        return ""
    if os.path.exists(path):
        return path
    found = shutil.which(path)
    if found and os.path.exists(found):
        return found
    apps = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WindowsApps")
    cand = os.path.join(apps, path)
    if os.path.exists(cand):
        return cand
    if not os.path.isabs(path):
        cand = os.path.join(os.environ.get("SystemRoot", r"C://Windows"), "System32", path)
        if os.path.exists(cand):
            return cand
    return ""


# ------------------------------------------------------------------ 配置

def _first_existing(*cands: str) -> str:
    for c in cands:
        c = os.path.expandvars(c)
        if c and os.path.exists(c):
            return c
    return ""


def _default_config() -> Dict[str, Any]:
    windir = os.environ.get("SystemRoot", r"C:\Windows")
    edge = _first_existing(
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe")
    terminal = _first_existing(os.path.join(windir, "System32", "wt.exe"),
                               os.path.join(windir, "System32", "cmd.exe"))
    icons = [
        {"name": "此电脑", "target": os.path.join(windir, "explorer.exe")},
        {"name": "浏览器", "target": edge},
        {"name": "终端", "target": terminal},
        {"name": "记事本", "target": os.path.join(windir, "System32", "notepad.exe")},
        {"name": "任务管理器", "target": os.path.join(windir, "System32", "taskmgr.exe")},
        {"name": "计算器", "target": "calc.exe",
         "icon": _first_existing(os.path.join(windir, "System32", "win32calc.exe"),
                                 os.path.join(windir, "System32", "mspaint.exe"))},
        {"name": "截图", "target": "ms-screenclip:",
         "icon": _first_existing(
             os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WindowsApps",
                          "SnippingTool.exe"),
             os.path.join(windir, "System32", "SnippingTool.exe"),
             os.path.join(windir, "System32", "ScreenClip.exe"))},
        {"name": "设置", "target": "ms-settings:",
         "icon": _first_existing(os.path.join(windir, "ImmersiveControlPanel", "SystemSettings.exe"),
                                 os.path.join(windir, "System32", "control.exe"))},
    ]
    return {"icons": [i for i in icons if i["target"]], "size": 52, "gap": 12,
            "theme": "light", "magnify": True, "autohide": False}


def load_config() -> Dict[str, Any]:
    os.makedirs(CONFIG_DIR, exist_ok=True)
    if not os.path.exists(CONFIG_PATH):
        cfg = _default_config()
        save_config(cfg)
        return cfg
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as fh:
            cfg = json.load(fh)
        base = _default_config()
        base.update(cfg)
        return base
    except (OSError, json.JSONDecodeError):
        return _default_config()


def save_config(cfg: Dict[str, Any]) -> None:
    os.makedirs(CONFIG_DIR, exist_ok=True)
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(cfg, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, CONFIG_PATH)


# ------------------------------------------------------------------ 位图工具

class Surface:
    """一块 32 位预乘 ARGB 的离屏画布。"""

    def __init__(self, width: int, height: int) -> None:
        self.width = max(1, width)
        self.height = max(1, height)
        self.hdc = gdi32.CreateCompatibleDC(None)
        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = self.width
        bmi.bmiHeader.biHeight = -self.height
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0
        self.bits = ctypes.c_void_p()
        self.hbmp = gdi32.CreateDIBSection(self.hdc, ctypes.byref(bmi), 0,
                                           ctypes.byref(self.bits), None, 0)
        self.old = gdi32.SelectObject(self.hdc, self.hbmp)
        self.size = self.width * self.height * 4
        ctypes.memset(self.bits, 0, self.size)

    def buffer(self) -> ctypes.Array:
        return (ctypes.c_ubyte * self.size).from_address(self.bits.value)

    def clear(self) -> None:
        ctypes.memset(self.bits, 0, self.size)

    def blit_from(self, data: bytes) -> None:
        ctypes.memmove(self.bits, data, min(len(data), self.size))

    def destroy(self) -> None:
        try:
            gdi32.SelectObject(self.hdc, self.old)
            gdi32.DeleteObject(self.hbmp)
            gdi32.DeleteDC(self.hdc)
        except OSError:
            pass


def _hsv_to_rgb(h: float, s: float, v: float) -> Tuple[int, int, int]:
    h = (h % 360) / 60.0
    i = int(h) % 6
    f = h - int(h)
    p, q, t = v * (1 - s), v * (1 - s * f), v * (1 - s * (1 - f))
    rgb = [(v, t, p), (q, v, p), (p, v, t), (p, q, v), (t, p, v), (v, p, q)][i]
    return tuple(int(c * 255) for c in rgb)  # type: ignore[return-value]


def build_bar(width: int, height: int, radius: int, theme: Dict[str, Any]) -> bytes:
    """预渲染毛玻璃底：圆角 + 内外描边，输出预乘 BGRA。"""
    buf = bytearray(width * height * 4)
    bar = theme["bar"]
    edge = theme["edge"]
    base_alpha = theme["alpha"]
    r = min(radius, height // 2, width // 2)
    for y in range(height):
        for x in range(width):
            # 圆角覆盖率（1px 抗锯齿）
            dx = max(r - x, x - (width - 1 - r), 0)
            dy = max(r - y, y - (height - 1 - r), 0)
            if dx > 0 and dy > 0:
                d = math.hypot(dx, dy)
                cov = max(0.0, min(1.0, r - d + 0.5))
            else:
                cov = 1.0
            if cov <= 0.004:
                continue
            # 边缘 1px 描边更亮/更暗，模拟玻璃高光
            near_edge = (x < 1 or y < 1 or x >= width - 1 or y >= height - 1)
            color = edge if near_edge else bar
            a = int(base_alpha * cov)
            i = (y * width + x) * 4
            buf[i] = color[2] * a // 255
            buf[i + 1] = color[1] * a // 255
            buf[i + 2] = color[0] * a // 255
            buf[i + 3] = a
    return bytes(buf)


# ------------------------------------------------------------------ Dock

class Dock:
    def __init__(self) -> None:
        self.cfg = load_config()
        self.theme = THEMES.get(str(self.cfg.get("theme", "light")), THEMES["light"])
        self.base = int(self.cfg.get("size", 52))
        self.gap = int(self.cfg.get("gap", 12))
        self.pad_x = 14
        self.pad_bottom = 12
        self.pad_top = int(self.base * 0.66)
        self.margin = max(6, int(self.base * 0.26))
        self.icons: List[Dict[str, Any]] = [i for i in self.cfg.get("icons", [])
                                            if isinstance(i, dict) and i.get("target")]
        self._icon_cache: Dict[Tuple[int, int], Surface] = {}
        self._hicon_cache: Dict[Tuple[str, int], int] = {}
        self.scale = [1.0] * len(self.icons)
        self.target = [1.0] * len(self.icons)
        self.hover = -1
        self.width, self.height = 400, self.base + self.pad_top + self.pad_bottom
        self.bar_cache: Optional[bytes] = None
        self.frame: Optional[Surface] = None
        self.cfg_mtime = self._mtime()
        self.wndproc_ref = WNDPROC(self._wndproc)
        self.hwnd: Optional[int] = None
        self._create_window()
        self._resize(self._calc_width())

    # -- 基础 ---------------------------------------------------------
    def _mtime(self) -> float:
        try:
            return os.path.getmtime(CONFIG_PATH)
        except OSError:
            return 0.0

    def _calc_width(self) -> int:
        n = len(self.icons)
        if not n:
            return 150
        return self.pad_x * 2 + self.margin * 2 + n * self.base + (n - 1) * self.gap

    def _slot_center(self, i: int) -> float:
        return self.pad_x + self.margin + i * (self.base + self.gap) + self.base / 2

    def _create_window(self) -> None:
        hinst = kernel32.GetModuleHandleW(None)
        cls = WNDCLASSEXW()
        cls.cbSize = ctypes.sizeof(WNDCLASSEXW)
        cls.style = 0
        cls.lpfnWndProc = self.wndproc_ref
        cls.hInstance = hinst
        cls.hCursor = user32.LoadCursorW(None, 32512)      # IDC_ARROW
        cls.lpszClassName = "WinOptDockWnd"
        if not user32.RegisterClassExW(ctypes.byref(cls)):
            err = ctypes.get_last_error()
            if err not in (0, 1410):                        # 1410 = 类已注册
                raise OSError(f"RegisterClassEx 失败: {err}")
        self.hwnd = user32.CreateWindowExW(
            WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_TOPMOST | WS_EX_NOACTIVATE,
            "WinOptDockWnd", "WinOpt Dock", WS_POPUP,
            0, 0, self.width, self.height, None, None, hinst, None)
        if not self.hwnd:
            raise OSError(f"CreateWindowEx 失败: {ctypes.get_last_error()}")
        user32.ShowWindow(self.hwnd, 4)                     # SW_SHOWNOACTIVATE
        user32.SetTimer(self.hwnd, 1, 16, None)

    def _place(self) -> None:
        rect = wt.RECT()
        user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0)   # SPI_GETWORKAREA
        sw = rect.right - rect.left
        bottom = rect.bottom
        x = rect.left + (sw - self.width) // 2
        y = bottom - self.height - (2 if self.cfg.get("autohide") else 8)
        user32.SetWindowPos(self.hwnd, None, x, y, self.width, self.height,
                            SWP_NOZORDER | 0x0010)          # SWP_NOACTIVATE

    # -- 图标 ---------------------------------------------------------
    def _hicon(self, path: str, size: int) -> Optional[int]:
        key = (path, size)
        if key in self._hicon_cache:
            return self._hicon_cache[key]
        ph = (wt.HICON * 1)()
        pid = wt.UINT(0)
        n = user32.PrivateExtractIconsW(path, 0, size, size, ph, ctypes.byref(pid), 1, 0)
        if n <= 0 or not ph[0]:
            return None
        self._hicon_cache[key] = int(ph[0])
        return self._hicon_cache[key]

    def _icon_surface(self, idx: int, size: int) -> Optional[Surface]:
        key = (idx, size)
        if key in self._icon_cache:
            return self._icon_cache[key]
        raw = self.icons[idx]
        path = _resolve_exe(str(raw.get("icon") or raw.get("target", "")))
        surf = Surface(size, size)
        drawn = False
        if path and os.path.exists(path):
            hicon = self._hicon(path, size)
            if hicon:
                drawn = bool(user32.DrawIconEx(surf.hdc, 0, 0, hicon, size, size,
                                               0, None, DI_NORMAL))
        if not drawn:
            self._paint_fallback(surf, str(raw.get("name", "?")))
        self._icon_cache[key] = surf
        return surf

    @staticmethod
    def _paint_fallback(surf: Surface, name: str) -> None:
        """没有可用图标时画一个圆角色块（按名称散列取色），保证观感统一。"""
        w, h = surf.width, surf.height
        hue = sum(ord(c) for c in name) % 360
        r0, g0, b0 = _hsv_to_rgb(hue, 0.55, 0.92)
        r1, g1, b1 = _hsv_to_rgb(hue, 0.72, 0.74)
        buf = surf.buffer()
        radius = w * 0.26
        for y in range(h):
            for x in range(w):
                dx = max(radius - x, x - (w - 1 - radius), 0)
                dy = max(radius - y, y - (h - 1 - radius), 0)
                cov = 1.0
                if dx > 0 and dy > 0:
                    cov = max(0.0, min(1.0, radius - math.hypot(dx, dy) + 0.5))
                if cov <= 0.004:
                    continue
                t = (x + y) / max(1, 2 * w)
                a = int(255 * cov)
                i = (y * w + x) * 4
                buf[i] = int((b0 + (b1 - b0) * t) * a // 255)
                buf[i + 1] = int((g0 + (g1 - g0) * t) * a // 255)
                buf[i + 2] = int((r0 + (r1 - r0) * t) * a // 255)
                buf[i + 3] = a

    # -- 绘制 ---------------------------------------------------------
    def _resize(self, width: int) -> None:
        self.width = max(150, width)
        self.height = self.base + self.pad_top + self.pad_bottom
        self.bar_cache = build_bar(self.width, self.height, 20, self.theme)
        if self.frame:
            self.frame.destroy()
        self.frame = Surface(self.width, self.height)
        self._icon_cache = {k: v for k, v in self._icon_cache.items()}
        self._place()

    def _paint(self) -> None:
        if not self.frame or not self.bar_cache:
            return
        self.frame.clear()
        self.frame.blit_from(self.bar_cache)
        baseline = self.height - self.pad_bottom
        blend = BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)
        for i in range(len(self.icons)):
            px = max(16, int(round(self.base * self.scale[i])))
            surf = self._icon_surface(i, px)
            if surf:
                left = int(round(self._slot_center(i) - px / 2))
                top = baseline - px
                msimg32.AlphaBlend(self.frame.hdc, left, top, px, px,
                                   surf.hdc, 0, 0, px, px, blend)
        screen = user32.GetDC(None)
        try:
            dst = wt.POINT(0, 0)
            size = wt.SIZE(self.width, self.height)
            src = wt.POINT(0, 0)
            win = wt.POINT(0, 0)
            rect = wt.RECT()
            user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0)
            win.x = rect.left + (rect.right - rect.left - self.width) // 2
            win.y = rect.bottom - self.height - (2 if self.cfg.get("autohide") else 8)
            user32.UpdateLayeredWindow(self.hwnd, screen, ctypes.byref(win),
                                       ctypes.byref(size), self.frame.hdc,
                                       ctypes.byref(src), 0, ctypes.byref(blend),
                                       ULW_ALPHA)
            user32.SetWindowPos(self.hwnd, None, win.x, win.y, self.width, self.height,
                                SWP_NOZORDER | 0x0010)
        finally:
            user32.ReleaseDC(None, screen)

    # -- 交互 ---------------------------------------------------------
    def _index_at(self, x: int) -> int:
        half = (self.base + self.gap) / 2
        for i in range(len(self.icons)):
            if abs(x - self._slot_center(i)) <= half:
                return i
        return -1

    def _launch(self, idx: int) -> None:
        target = os.path.expandvars(str(self.icons[idx].get("target", "")))
        try:
            if os.path.exists(target):
                subprocess.Popen([target], cwd=os.path.dirname(target) or None,
                                 creationflags=0x00000008, close_fds=True)
            elif ":" in target and len(target) < 60:
                os.startfile(target)          # ms-settings: 等协议
            else:
                subprocess.Popen(["cmd", "/c", "start", "", target],
                                 creationflags=0x00000008)
        except OSError:
            pass

    def _reload(self) -> None:
        self.cfg = load_config()
        self.theme = THEMES.get(str(self.cfg.get("theme", "light")), THEMES["light"])
        new_icons = [i for i in self.cfg.get("icons", [])
                     if isinstance(i, dict) and i.get("target")]
        if [(i.get("target"), i.get("icon")) for i in new_icons] != \
                [(i.get("target"), i.get("icon")) for i in self.icons]:
            self._destroy_icons()
            self.icons = new_icons
            self.scale = [1.0] * len(new_icons)
            self.target = [1.0] * len(new_icons)
        self.base = int(self.cfg.get("size", 52))
        self.gap = int(self.cfg.get("gap", 12))
        self.pad_top = int(self.base * 0.66)
        self._resize(self._calc_width())
        self._paint()

    def _destroy_icons(self) -> None:
        for surf in self._icon_cache.values():
            surf.destroy()
        self._icon_cache.clear()
        for hicon in self._hicon_cache.values():
            user32.DestroyIcon(hicon)
        self._hicon_cache.clear()

    # -- 菜单 ---------------------------------------------------------
    def _menu(self) -> None:
        hmenu = user32.CreatePopupMenu()
        items = [
            (1001, "添加应用…"),
            (1002, "移除此图标"),
            (0, None),
            (1003, "切换主题"),
            (1004, "放大动效 开/关"),
            (1005, "自动隐藏 开/关"),
            (0, None),
            (1006, "打开配置目录"),
            (1007, "退出桌面坞"),
        ]
        for cmd, label in items:
            if label is None:
                user32.AppendMenuW(hmenu, 0x00000800, 0, None)   # MF_SEPARATOR
            else:
                user32.AppendMenuW(hmenu, 0x00000000, cmd, label)
        pt = wt.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        user32.SetForegroundWindow(self.hwnd)
        cmd = user32.TrackPopupMenu(hmenu, 0x0100, pt.x, pt.y, 0, self.hwnd, None)
        user32.PostMessageW(self.hwnd, 0, 0, 0)                 # 关闭菜单后释放捕获
        user32.DestroyMenu(hmenu)
        self._command(int(cmd))

    def _command(self, cmd: int) -> None:
        if cmd == 1001:
            path = self._ask_file()
            if path:
                self.icons.append({"name": os.path.splitext(os.path.basename(path))[0],
                                   "target": path})
                self.cfg["icons"] = self.icons
                save_config(self.cfg)
                self.scale.append(1.0)
                self.target.append(1.0)
                self._resize(self._calc_width())
                self._paint()
        elif cmd == 1002:
            if 0 <= self.hover < len(self.icons):
                self.icons.pop(self.hover)
                self.cfg["icons"] = self.icons
                save_config(self.cfg)
                self._destroy_icons()
                self.scale = [1.0] * len(self.icons)
                self.target = [1.0] * len(self.icons)
                self._resize(self._calc_width())
                self._paint()
        elif cmd == 1003:
            self.cfg["theme"] = "dark" if self.cfg.get("theme") != "dark" else "light"
            save_config(self.cfg)
            self._reload()
        elif cmd == 1004:
            self.cfg["magnify"] = not self.cfg.get("magnify", True)
            save_config(self.cfg)
            for i in range(len(self.target)):
                self.target[i] = 1.0
        elif cmd == 1005:
            self.cfg["autohide"] = not self.cfg.get("autohide", False)
            save_config(self.cfg)
            self._place()
        elif cmd == 1006:
            try:
                os.startfile(CONFIG_DIR)
            except OSError:
                pass
        elif cmd == 1007:
            user32.PostMessageW(self.hwnd, WM_DESTROY, 0, 0)

    def _ask_file(self) -> str:
        buf = ctypes.create_unicode_buffer(1024)
        ofn = OPENFILENAMEW()
        ofn.lStructSize = ctypes.sizeof(OPENFILENAMEW)
        ofn.hwndOwner = self.hwnd
        ofn.lpstrFilter = "程序\0*.exe;*.lnk\0所有文件\0*.*\0\0"
        ofn.lpstrFile = ctypes.cast(buf, wt.LPWSTR)
        ofn.nMaxFile = 1024
        ofn.lpstrTitle = "选择要加入坞的程序"
        ofn.Flags = 0x00001000 | 0x00000800 | 0x00080000   # FILEMUSTEXIST|PATHMUSTEXIST|EXPLORER
        if comdlg32.GetOpenFileNameW(ctypes.byref(ofn)):
            return buf.value
        return ""

    # -- 消息循环 -----------------------------------------------------
    def _wndproc(self, hwnd, msg, wparam, lparam):
        if msg == WM_TIMER:
            self._on_timer()
            return 0
        if msg == WM_MOUSEMOVE:
            x = ctypes.c_short(lparam & 0xFFFF).value
            idx = self._index_at(x)
            if idx != self.hover:
                self.hover = idx
                self._set_targets(idx)
            return 0
        if msg == WM_LBUTTONUP:
            x = ctypes.c_short(lparam & 0xFFFF).value
            idx = self._index_at(x)
            if idx >= 0:
                self._launch(idx)
            return 0
        if msg == WM_RBUTTONUP:
            x = ctypes.c_short(lparam & 0xFFFF).value
            self.hover = self._index_at(x)
            self._menu()
            return 0
        if msg == WM_DESTROY:
            self._shutdown()
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _set_targets(self, idx: int) -> None:
        if not self.cfg.get("magnify", True) or idx < 0:
            for i in range(len(self.target)):
                self.target[i] = 1.0
            return
        for i in range(len(self.target)):
            d = abs(i - idx)
            self.target[i] = 1.0 + 0.38 * math.exp(-(d * d) / 1.4)

    def _on_timer(self) -> None:
        changed = False
        for i in range(len(self.target)):
            delta = self.target[i] - self.scale[i]
            if abs(delta) > 0.004:
                self.scale[i] += delta * 0.28
                changed = True
            else:
                self.scale[i] = self.target[i]
        if changed:
            self._paint()
        if self._mtime() != self.cfg_mtime:
            self.cfg_mtime = self._mtime()
            self._reload()

    def _shutdown(self) -> None:
        try:
            user32.KillTimer(self.hwnd, 1)
        except OSError:
            pass
        self._destroy_icons()
        if self.frame:
            self.frame.destroy()

    def run(self) -> None:
        self._paint()
        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))


def main() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)      # 逐像素缩放，避免模糊
    except (AttributeError, OSError):
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except (AttributeError, OSError):
            pass
    dock = Dock()
    if os.environ.get("WINOPT_DOCK_SELFTEST"):
        user32.SetTimer(dock.hwnd, 9, 1600, None)
        # 用一条独立线程发退出消息，避免测试时阻塞
        import threading

        def _quit() -> None:
            time.sleep(1.8)
            user32.PostMessageW(dock.hwnd, WM_DESTROY, 0, 0)

        threading.Thread(target=_quit, daemon=True).start()
    try:
        dock.run()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
