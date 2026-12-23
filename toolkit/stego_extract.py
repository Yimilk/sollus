# -*- coding: utf-8 -*-
"""隐写提取 v0（M1 先行版）：PNG 文本块 + 尾部附加数据。

文档 M3 会补齐 LSB / 容器 / 检测；本版只做「提取 图片」关键词需要的最小能力，
不修改原文件，提取结果写到 extracted/ 目录。
"""
from __future__ import annotations

import struct
import zlib
from pathlib import Path

from .audit import BASE_DIR

OUT_DIR = BASE_DIR / "extracted"


def _png_chunks(data: bytes):
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return [], len(data)
    pos, chunks = 8, []
    end = len(data)
    while pos + 12 <= len(data):
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        ctype = data[pos + 4:pos + 8]
        payload = data[pos + 8:pos + 8 + length]
        chunks.append((ctype, payload))
        pos += 12 + length
        if ctype == b"IEND":
            end = pos
            break
    return chunks, end


def _decode_chunk(ctype: bytes, payload: bytes) -> str:
    if ctype == b"tEXt":
        key, _, text = payload.partition(b"\x00")
        return "%s = %s" % (key.decode("latin1", "replace"),
                            text.decode("latin1", "replace"))
    if ctype == b"zTXt":
        key, _, rest = payload.partition(b"\x00")
        if rest:
            try:
                text = zlib.decompress(rest[1:]).decode("utf-8", "replace")
            except Exception:
                text = rest[1:].decode("latin1", "replace")
            return "%s = %s" % (key.decode("latin1", "replace"), text)
    if ctype == b"iTXt":
        parts = payload.split(b"\x00", 5)
        if len(parts) >= 5:
            key = parts[0].decode("latin1", "replace")
            flag = parts[1][:1] == b"\x01"
            raw = parts[5] if len(parts) > 5 else b""
            if flag:
                try:
                    raw = zlib.decompress(raw)
                except Exception:
                    pass
            return "%s = %s" % (key, raw.decode("utf-8", "replace"))
    return ""


def extract(path: str | Path, password: str = "") -> dict:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError("文件不存在：%s" % p)
    data = p.read_bytes()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    found = []
    artifacts = []

    # 1) YLSTG1 LSB 容器（带/不带口令；口令错误不中断，继续尝试其它方式）
    try:
        from .stego import lsb_extract
        r = lsb_extract(p, password)
        if r:
            out = OUT_DIR / (p.stem + "_lsb.bin")
            out.write_bytes(r["payload"])
            found.append({"method": "lsb_container", "size": len(r["payload"]),
                          "path": str(out), "encrypted": bool(r["meta"].get("encrypted"))})
            artifacts.append(str(out))
    except Exception as e:
        if "口令错误" in str(e):
            found.append({"method": "lsb_container", "error": str(e)})

    # PNG 文本块
    chunks, end = _png_chunks(data)
    for ctype, payload in chunks:
        if ctype in (b"tEXt", b"zTXt", b"iTXt"):
            text = _decode_chunk(ctype, payload)
            if text:
                found.append({"method": ctype.decode(), "text": text})

    # 尾部附加（PNG IEND 之后 / JPEG EOI 之后 / 其它文件末尾的已知魔数）
    tail = b""
    if data.startswith(b"\x89PNG"):
        tail = data[end:]
    elif data.startswith(b"\xff\xd8\xff"):
        idx = data.rfind(b"\xff\xd9")
        tail = data[idx + 2:] if idx >= 0 else b""
    else:
        for sig in (b"PK\x03\x04", b"YLSTG1\x00", b"\x89PNG\r\n\x1a\n", b"%PDF-", b"Rar!"):
            idx = data.find(sig, 4)
            if idx > 4:
                tail = data[idx:]
                break

    if tail.strip(b"\x00 \n\r\t"):
        ext = ".zip" if tail.startswith(b"PK") else (
            ".png" if tail.startswith(b"\x89PNG") else (
                ".pdf" if tail.startswith(b"%PDF") else ".bin"))
        out = OUT_DIR / (p.stem + "_tail" + ext)
        out.write_bytes(tail)
        found.append({"method": "tail_append", "size": len(tail), "path": str(out)})
        artifacts.append(str(out))

    return {
        "path": str(p), "size": len(data),
        "found": found, "artifacts": artifacts,
        "message": ("提取到 %d 项" % len(found)) if found else "未发现可提取的隐藏数据",
    }
