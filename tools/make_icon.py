# -*- coding: utf-8 -*-
"""纯标准库生成 WinOpt 应用图标（多尺寸 ICO + PNG 预览）。

不依赖 Pillow：4 倍超采样手写光栅化，再盒式降采样做抗锯齿。

用法：
    python tools/make_icon.py            # 输出 assets/winopt.ico 与 preview
"""
from __future__ import annotations

import math
import os
import struct
import sys
import zlib

SIZES = (16, 24, 32, 48, 64, 128, 256)

# 品牌色（iOS 系蓝紫渐变）
C_TOP = (10, 132, 255)      # #0A84FF
C_BOT = (94, 92, 230)       # #5E5CE6
SS = 4                      # 超采样倍数


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def _rounded_rect_alpha(x: float, y: float, w: float, h: float, r: float) -> float:
    """点 (x,y) 到圆角矩形的覆盖：返回 0/1（超采样阶段用硬判定）。"""
    cx = min(max(x, r), w - r)
    cy = min(max(y, r), h - r)
    if r <= x <= w - r or r <= y <= h - r:
        return 1.0 if (0 <= x <= w and 0 <= y <= h) else 0.0
    d = math.hypot(x - cx, y - cy)
    return 1.0 if d <= r else 0.0


BOLT = (
    (0.580, 0.100),
    (0.285, 0.545),
    (0.462, 0.545),
    (0.405, 0.900),
    (0.720, 0.442),
    (0.540, 0.442),
)


def _bolt_inside(x: float, y: float, w: float) -> bool:
    """闪电字形：经典六边形顶点 + 奇偶规则点内判定，坐标按宽度归一化。"""
    u, v = x / w, y / w
    inside = False
    n = len(BOLT)
    for i in range(n):
        x1, y1 = BOLT[i]
        x2, y2 = BOLT[(i + 1) % n]
        if (y1 > v) != (y2 > v):
            xcross = x1 + (v - y1) / (y2 - y1) * (x2 - x1)
            if u < xcross:
                inside = not inside
    return inside


def render(size: int) -> bytes:
    """返回 size×size 的 RGBA 原始像素（已预乘透明度不做，保持 straight alpha）。"""
    big = size * SS
    w = float(big)
    pad = w * 0.045
    inner = w - pad * 2
    radius = inner * 0.235
    buf = bytearray(big * big * 4)
    for py in range(big):
        y = py + 0.5
        ty = (py / (big - 1)) if big > 1 else 0.0
        for px in range(big):
            x = px + 0.5
            cov = _rounded_rect_alpha(x - pad, y - pad, inner, inner, radius)
            if not cov:
                continue
            # 对角渐变（无分段接缝）
            tx = (px / (big - 1)) if big > 1 else 0.0
            t = min(1.0, max(0.0, ty * 0.62 + tx * 0.38))
            r = _lerp(C_TOP[0], C_BOT[0], t)
            g = _lerp(C_TOP[1], C_BOT[1], t)
            b = _lerp(C_TOP[2], C_BOT[2], t)
            # 左上角径向高光，模拟玻璃质感
            dx, dy = tx - 0.18, ty - 0.06
            glow = max(0.0, 1.0 - math.hypot(dx, dy) / 0.78) ** 2 * 58
            r += glow
            g += glow
            b += glow
            if _bolt_inside(x, y, w):
                r, g, b = 255.0, 255.0, 255.0
            i = (py * big + px) * 4
            buf[i] = int(max(0, min(255, r)))
            buf[i + 1] = int(max(0, min(255, g)))
            buf[i + 2] = int(max(0, min(255, b)))
            buf[i + 3] = 255
    return _downsample(bytes(buf), big, size)


def _downsample(src: bytes, big: int, size: int) -> bytes:
    out = bytearray(size * size * 4)
    n = SS * SS
    for y in range(size):
        sy = y * SS
        for x in range(size):
            sx = x * SS
            r = g = b = a = 0
            for dy in range(SS):
                row = ((sy + dy) * big + sx) * 4
                for dx in range(SS):
                    i = row + dx * 4
                    al = src[i + 3]
                    r += src[i] * al
                    g += src[i + 1] * al
                    b += src[i + 2] * al
                    a += al
            o = (y * size + x) * 4
            if a:
                out[o] = min(255, r // a)
                out[o + 1] = min(255, g // a)
                out[o + 2] = min(255, b // a)
            out[o + 3] = a // n
    return bytes(out)


def png(width: int, height: int, rgba: bytes) -> bytes:
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        raw += rgba[y * width * 4:(y + 1) * width * 4]

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
            + chunk(b"IEND", b""))


def build_ico(path: str, sizes=SIZES) -> None:
    blobs = [(s, png(s, s, render(s))) for s in sizes]
    header = struct.pack("<HHH", 0, 1, len(blobs))
    offset = 6 + 16 * len(blobs)
    entries, data = b"", b""
    for s, blob in blobs:
        dim = 0 if s >= 256 else s
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(blob), offset)
        offset += len(blob)
        data += blob
    with open(path, "wb") as fh:
        fh.write(header + entries + data)


def main() -> None:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out_dir = os.path.join(root, "assets")
    os.makedirs(out_dir, exist_ok=True)
    ico = os.path.join(out_dir, "winopt.ico")
    build_ico(ico)
    preview = os.path.join(out_dir, "icon-256.png")
    with open(preview, "wb") as fh:
        fh.write(png(256, 256, render(256)))
    print(f"写出 {ico} ({os.path.getsize(ico)} 字节)")
    print(f"写出 {preview}")


if __name__ == "__main__":
    sys.exit(main())
