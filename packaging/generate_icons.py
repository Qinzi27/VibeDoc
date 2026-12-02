#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
从 ui/icon.png 生成多分辨率 Windows 图标 (windows/AppIcon.ico)。
零第三方依赖：在 macOS 上借助内置 sips 缩放，在纯 Python 标准库中编码标准 ICO
（16/24/32/48/64px 使用 32 位 BGRA DIB + AND 掩码以兼容全部 Win32/.NET 工具，
128/256px 使用标准 PNG-in-ICO 帧以兼顾高清与体积）。
"""

from __future__ import annotations

import shutil
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path
from typing import List, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_PNG = ROOT_DIR / "ui" / "icon.png"
OUT_ICO = ROOT_DIR / "windows" / "AppIcon.ico"
ICON_SIZES = (16, 24, 32, 48, 64, 128, 256)


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def _decode_png_rgba(png_bytes: bytes) -> Tuple[int, int, bytes]:
    """解码 8 位 RGB/RGBA 非隔行 PNG 为原始 RGBA 字节数组（自上而下）。"""
    if png_bytes[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("Invalid PNG signature")
    pos = 8
    width = height = bit_depth = color_type = 0
    idat_chunks: List[bytes] = []
    while pos < len(png_bytes):
        length = struct.unpack(">I", png_bytes[pos : pos + 4])[0]
        ctype = png_bytes[pos + 4 : pos + 8]
        data = png_bytes[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            width, height, bit_depth, color_type, comp, flt, interlace = struct.unpack(">IIBBBBB", data)
            if bit_depth != 8 or comp != 0 or flt != 0 or interlace != 0:
                raise ValueError(f"Unsupported PNG format: depth={bit_depth}, interlace={interlace}")
            if color_type not in (2, 6):
                raise ValueError(f"Unsupported PNG color type: {color_type}")
        elif ctype == b"IDAT":
            idat_chunks.append(data)
        elif ctype == b"IEND":
            break

    bpp = 4 if color_type == 6 else 3
    stride = width * bpp
    raw = zlib.decompress(b"".join(idat_chunks))

    recon = bytearray(height * stride)
    in_pos = 0
    for y in range(height):
        flt_type = raw[in_pos]
        in_pos += 1
        row_start = y * stride
        prev_start = (y - 1) * stride
        for x in range(stride):
            val = raw[in_pos]
            in_pos += 1
            a = recon[row_start + x - bpp] if x >= bpp else 0
            b = recon[prev_start + x] if y > 0 else 0
            c = recon[prev_start + x - bpp] if (y > 0 and x >= bpp) else 0
            if flt_type == 0:
                out = val
            elif flt_type == 1:
                out = (val + a) & 0xFF
            elif flt_type == 2:
                out = (val + b) & 0xFF
            elif flt_type == 3:
                out = (val + ((a + b) >> 1)) & 0xFF
            elif flt_type == 4:
                out = (val + _paeth(a, b, c)) & 0xFF
            else:
                raise ValueError(f"Unknown PNG filter type: {flt_type}")
            recon[row_start + x] = out

    if color_type == 6:
        return width, height, bytes(recon)

    rgba = bytearray(width * height * 4)
    for idx in range(width * height):
        rgba[idx * 4 : idx * 4 + 3] = recon[idx * 3 : idx * 3 + 3]
        rgba[idx * 4 + 3] = 255
    return width, height, bytes(rgba)


def _rgba_to_ico_dib(width: int, height: int, rgba: bytes) -> bytes:
    """将 RGBA 像素转换为标准 32 位 BGRA DIB（含 BITMAPINFOHEADER + XOR 位图 + 1 位 AND 掩码）。"""
    header = struct.pack(
        "<IIIHHIIIIII",
        40,              # biSize
        width,           # biWidth
        height * 2,      # biHeight (XOR + AND)
        1,               # biPlanes
        32,              # biBitCount
        0,               # biCompression (BI_RGB)
        0,               # biSizeImage
        0, 0, 0, 0,
    )
    xor_buf = bytearray(width * height * 4)
    and_row_bytes = ((width + 31) // 32) * 4
    and_buf = bytearray(and_row_bytes * height)

    # DIB 扫描线自下而上存储
    for dst_y in range(height):
        src_y = height - 1 - dst_y
        for x in range(width):
            s = (src_y * width + x) * 4
            r, g, b, a = rgba[s], rgba[s + 1], rgba[s + 2], rgba[s + 3]
            d = (dst_y * width + x) * 4
            xor_buf[d] = b
            xor_buf[d + 1] = g
            xor_buf[d + 2] = r
            xor_buf[d + 3] = a
            if a < 128:
                and_buf[dst_y * and_row_bytes + (x // 8)] |= 0x80 >> (x % 8)

    return header + bytes(xor_buf) + bytes(and_buf)


def _resize_png(src: Path, dst: Path, size: int) -> None:
    sips = shutil.which("sips")
    if sips:
        subprocess.run(
            [sips, "-z", str(size), str(size), "-s", "format", "png", str(src), "--out", str(dst)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return
    try:
        from PIL import Image  # type: ignore
        with Image.open(src) as img:
            img.convert("RGBA").resize((size, size), Image.LANCZOS).save(dst, format="PNG")
            return
    except ImportError as err:
        raise RuntimeError("Need macOS 'sips' or Python Pillow to resize icons") from err


def generate_ico(src_png: Path = SRC_PNG, out_ico: Path = OUT_ICO) -> Path:
    if not src_png.is_file():
        raise FileNotFoundError(f"Source icon not found: {src_png}")

    frames: List[Tuple[int, bytes]] = []
    with tempfile.TemporaryDirectory(prefix="vibedoc-ico-") as tmp:
        tmp_dir = Path(tmp)
        for size in ICON_SIZES:
            resized_path = tmp_dir / f"icon_{size}.png"
            _resize_png(src_png, resized_path, size)
            png_bytes = resized_path.read_bytes()
            if size <= 64:
                w, h, rgba = _decode_png_rgba(png_bytes)
                payload = _rgba_to_ico_dib(w, h, rgba)
            else:
                payload = png_bytes
            frames.append((size, payload))

    out_ico.parent.mkdir(parents=True, exist_ok=True)
    header = struct.pack("<HHH", 0, 1, len(frames))
    offset = 6 + 16 * len(frames)
    entries = bytearray()
    body = bytearray()
    for size, payload in frames:
        dim = 0 if size >= 256 else size
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(payload), offset)
        body += payload
        offset += len(payload)

    out_ico.write_bytes(header + bytes(entries) + bytes(body))
    return out_ico


if __name__ == "__main__":
    dest = generate_ico()
    print(f"Generated Windows multi-size icon: {dest} ({dest.stat().st_size} bytes)")
