#!/usr/bin/env python3
"""產生 PWA 圖示（純標準庫，唔需要 PIL）。

設計：深色底 + 中線 + 左紅（空）右綠（多）橫條，對應頁面 cohort 多空 bar。
用法：python3 scripts/gen_icons.py  → 寫入 icons/
"""
import os
import struct
import zlib

BG = (14, 16, 20)
GREEN = (47, 191, 113)
RED = (239, 91, 91)
MID = (120, 128, 142)
CARD = (22, 26, 33)


def write_png(path, size, draw):
    rows = []
    for y in range(size):
        row = bytearray([0])  # filter type 0
        for x in range(size):
            row += bytes(draw(x, y, size))
        rows.append(bytes(row))
    raw = b"".join(rows)

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(raw, 9))
    png += chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(png)
    return os.path.getsize(path)


def make_draw(inset_ratio=0.0):
    """inset_ratio：圖示內容縮入比例（maskable 用 0.12 留安全區）。"""

    def draw(x, y, size):
        u = x / size
        v = y / size
        pad = inset_ratio
        if u < pad or u > 1 - pad or v < pad or v > 1 - pad:
            return BG
        # 內容座標（0..1 within 內容框）
        cu = (u - pad) / (1 - 2 * pad)
        cv = (v - pad) / (1 - 2 * pad)
        # 中央卡片
        if 0.10 <= cu <= 0.90 and 0.30 <= cv <= 0.70:
            # 中線
            if abs(cu - 0.5) < 0.012:
                return MID
            # 左紅（空）由中線向左伸 34%、右綠（多）向右伸 42%
            if cu < 0.5 and (0.5 - cu) <= 0.34:
                return RED
            if cu > 0.5 and (cu - 0.5) <= 0.42:
                return GREEN
            return CARD
        # 上方細 bar（第二行，較短）
        if 0.10 <= cu <= 0.90 and 0.76 <= cv <= 0.84:
            if abs(cu - 0.5) < 0.012:
                return MID
            if cu < 0.5 and (0.5 - cu) <= 0.20:
                return RED
            if cu > 0.5 and (cu - 0.5) <= 0.26:
                return GREEN
            return CARD
        return BG

    return draw


def main():
    out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "icons")
    os.makedirs(out, exist_ok=True)
    for name, size, inset in [
        ("icon-192.png", 192, 0.0),
        ("icon-512.png", 512, 0.0),
        ("icon-maskable-512.png", 512, 0.12),
    ]:
        p = os.path.join(out, name)
        n = write_png(p, size, make_draw(inset))
        print(f"{name}: {size}x{size} {n} bytes")


if __name__ == "__main__":
    main()
