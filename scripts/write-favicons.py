#!/usr/bin/env python3
"""Generate PNG favicons (stdlib only) for browsers that request .ico / apple-touch-icon."""

import struct
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "app" / "static"


def _chunk(tag, data):
    crc = zlib.crc32(tag + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)


def write_png(path, size):
    cx = cy = (size - 1) / 2

    def pixel(x, y):
        dist = ((x - cx) ** 2 + (y - cy) ** 2) ** 0.5
        if dist <= size * 0.14:
            return (56, 189, 248, 255)
        if dist <= size * 0.44:
            return (30, 58, 95, 255)
        return (15, 20, 25, 255)

    rows = []
    for y in range(size):
        row = b"\x00"
        for x in range(size):
            row += bytes(pixel(x, y))
        rows.append(row)

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n"
    png += _chunk(b"IHDR", ihdr)
    png += _chunk(b"IDAT", zlib.compress(b"".join(rows), 9))
    png += _chunk(b"IEND", b"")
    path.write_bytes(png)


def write_ico(path, png32):
    data = png32.read_bytes()
    # Single embedded PNG in ICO (Vista+).
    header = struct.pack("<HHH", 0, 1, 1)
    entry = struct.pack("<BBBBHHII", 32, 32, 0, 0, 1, 32, len(data), 6 + 16)
    path.write_bytes(header + entry + data)


def main():
    STATIC.mkdir(parents=True, exist_ok=True)
    touch = STATIC / "apple-touch-icon.png"
    fav32 = STATIC / "favicon-32.png"
    write_png(touch, 180)
    write_png(fav32, 32)
    write_ico(STATIC / "favicon.ico", fav32)
    print(f"Wrote {touch.name}, {fav32.name}, favicon.ico")


if __name__ == "__main__":
    main()
