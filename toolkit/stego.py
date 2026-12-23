# -*- coding: utf-8 -*-
"""隐写工具箱核心（文档 3.3 / 7-M3）。

- LSB 容器 YLSTG1：头部明文（签名/版本/标志/nonce/长度）+ AES-256-GCM 密文；
  密钥 = scrypt(口令, salt=nonce)（空口令用固定派生，仅作混淆非安全）；
  密文体素按 keyed PRNG 随机游走顺序写入各通道 LSB（1 bit）。
- PNG 文本块写入（iTXt，UTF-8）
- 尾部附加 / 图种
- EXIF 读写（ImageDescription）
- 检测分析：容器签名 / 文本块 / 尾部 / LSB 卡方与位平面熵
用法见 tests/test_m3.py。
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import struct
import zlib
from pathlib import Path
from typing import Optional

from .audit import BASE_DIR

MAGIC = b"YLSTG1\x00"
VERSION = 1
HEADER_LEN = len(MAGIC) + 1 + 1 + 16 + 4   # 29
BODY_OVERHEAD = HEADER_LEN + 16            # GCM tag 16
BITS = 1


# ---------------------------------------------------------------- 容器
def _derive_key(password: str, nonce: bytes) -> bytes:
    if password:
        return hashlib.scrypt(password.encode("utf-8"), salt=nonce,
                              n=2 ** 14, r=8, p=1, dklen=32)
    return hashlib.sha256(b"YiluoStego/YLSTG1/public\x00" + nonce).digest()


def pack_container(payload: bytes, password: str = "") -> bytes:
    """payload → YLSTG1 容器字节。"""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    nonce = os.urandom(16)
    key = _derive_key(password, nonce)
    flags = 1 if password else 0
    header = MAGIC + bytes([VERSION, flags]) + nonce + struct.pack(">I", len(payload))
    ct = AESGCM(key).encrypt(nonce[:12], bytes(payload), header)
    return header + ct


def unpack_container(blob: bytes, password: str = "") -> tuple:
    """容器字节 → (payload, meta)；失败抛 ValueError。"""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.exceptions import InvalidTag
    if len(blob) < BODY_OVERHEAD or not blob.startswith(MAGIC):
        raise ValueError("不是 YLSTG1 容器")
    version = blob[len(MAGIC)]
    flags = blob[len(MAGIC) + 1]
    nonce = blob[len(MAGIC) + 2:len(MAGIC) + 18]
    length = struct.unpack(">I", blob[len(MAGIC) + 18:HEADER_LEN])[0]
    ct = blob[HEADER_LEN:HEADER_LEN + length + 16]
    if len(ct) != length + 16:
        raise ValueError("容器数据不完整")
    header = blob[:HEADER_LEN]
    key = _derive_key(password, nonce)
    try:
        data = AESGCM(key).decrypt(nonce[:12], ct, header)
    except InvalidTag:
        raise ValueError("口令错误或容器已损坏")
    return data, {"version": version, "encrypted": bool(flags & 1), "length": length}


# ---------------------------------------------------------------- 图像 LSB
def _open_image(path: str | Path):
    from PIL import Image
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError("文件不存在：%s" % p)
    img = Image.open(p)
    fmt = (img.format or "").upper()
    return img, fmt


def _carrier_bytes(path: str | Path):
    """返回 (img, fmt, raw_bytes, out_format)；PNG/BMP 保持无损，其它转 RGB 读。"""
    img, fmt = _open_image(path)
    if img.mode not in ("RGB", "RGBA"):
        img = img.convert("RGBA" if "A" in img.getbands() else "RGB")
    raw = bytearray(img.tobytes())
    return img, fmt, raw


def _body_seq(key: bytes, nonce: bytes, total: int):
    """keyed PRNG 随机游走序列参数（start, stride，互素），覆盖 [0, total)。"""
    if total <= 0:
        return 0, 1
    seed = hashlib.sha256(key + b"|pos|" + nonce).digest()
    start = int.from_bytes(seed[:8], "big") % total
    stride = (int.from_bytes(seed[8:16], "big") % total) or 1
    if stride % 2 == 0:
        stride += 1
    while math.gcd(stride, total) != 1:
        stride += 2
        if stride >= total:
            stride = 1
    return start, stride


def capacity(cover: str | Path, password: str = "") -> dict:
    """估算可藏 payload 字节数（1 bit/channel LSB + YLSTG1 容器开销）。"""
    img, fmt, raw = _carrier_bytes(cover)
    channels = len(raw)          # 每个通道字节只存 1 bit
    usable = max(0, (channels - BODY_OVERHEAD * 8) // 8)
    return {"width": img.width, "height": img.height, "channels": len(img.getbands()),
            "format": fmt or "", "lsb_capacity_bits": channels,
            "payload_capacity_bytes": usable,
            "note": "LSB 需要 PNG/BMP 等无损载体"}


def lsb_hide(carrier: str | Path, payload: bytes | str | Path,
             out: Optional[str | Path] = None, password: str = "") -> dict:
    """把 payload 藏进载体 PNG/BMP，写出新文件（默认 <stem>_stego.png）。"""
    from PIL import Image
    carry_path = Path(carrier)
    if isinstance(payload, (str, Path)):
        payload_bytes = Path(payload).read_bytes() if Path(payload).exists() else str(payload).encode("utf-8")
        payload_name = Path(payload).name if Path(payload).exists() else "text"
    else:
        payload_bytes = bytes(payload)
        payload_name = "payload"
    img, fmt, raw = _carrier_bytes(carry_path)
    if (fmt or "").upper() not in ("PNG", "BMP", ""):
        raise ValueError("LSB 容器需要无损载体（PNG/BMP），当前为 %s" % (fmt or "未知"))
    container = pack_container(payload_bytes, password)
    need_bits = len(container) * 8
    total_bits = len(raw)          # 通道数 = 可用的 LSB 位数
    if need_bits > total_bits:
        raise ValueError("载体容量不足：需要 %d 字节，最多约 %d 字节" % (
            len(payload_bytes), max(0, (total_bits - BODY_OVERHEAD * 8) // 8)))
    nonce = container[len(MAGIC) + 2:len(MAGIC) + 18]
    key = _derive_key(password, nonce)

    # 1) 头部顺序写入前 HEADER_LEN 字节的 LSB（每个 raw 通道字节存 1 bit）
    for byte_i in range(HEADER_LEN):
        v = container[byte_i]
        base = byte_i * 8
        for bit_i in range(8):
            raw[base + bit_i] = (raw[base + bit_i] & 0xFE) | ((v >> bit_i) & 1)
    # 2) 密文体按 keyed 随机游走写入 remaining
    body_start = HEADER_LEN * 8
    safe_total = len(raw) - body_start
    start, stride = _body_seq(key, nonce, safe_total * 8)
    body = container[HEADER_LEN:]
    idx = start
    for v in body:
        for bit_i in range(8):
            pos = body_start + (idx // 8)
            bit_pos = idx % 8
            raw[pos] = (raw[pos] & ~(1 << bit_pos)) | (((v >> bit_i) & 1) << bit_pos)
            idx = (idx + stride) % (safe_total * 8)

    out_path = Path(out) if out else carry_path.with_name(carry_path.stem + "_stego.png")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    new_img = Image.frombytes(img.mode, img.size, bytes(raw))
    save_fmt = "BMP" if out_path.suffix.lower() == ".bmp" else "PNG"
    new_img.save(out_path, format=save_fmt)
    return {"out": str(out_path), "bytes": len(payload_bytes), "container_bytes": len(container),
            "password": bool(password), "payload_name": payload_name,
            "message": "已藏入 %s（%d 字节）" % (out_path.name, len(payload_bytes))}


def lsb_extract(path: str | Path, password: str = "") -> Optional[dict]:
    """从 LSB 提取 YLSTG1 容器返回 {"payload": bytes, "meta": ...}，无容器返回 None。"""
    img, fmt, raw = _carrier_bytes(path)
    if len(raw) < HEADER_LEN:
        return None
    header = bytearray(HEADER_LEN)
    for byte_i in range(HEADER_LEN):
        v = 0
        base = byte_i * 8
        for bit_i in range(8):
            v |= (raw[base + bit_i] & 1) << bit_i
        header[byte_i] = v
    if not bytes(header).startswith(MAGIC):
        return None
    nonce = bytes(header[len(MAGIC) + 2:len(MAGIC) + 18])
    key = _derive_key(password, nonce)
    body_start = HEADER_LEN * 8
    safe_total = len(raw) - body_start
    start, stride = _body_seq(key, nonce, safe_total * 8)
    length = struct.unpack(">I", bytes(header)[len(MAGIC) + 18:HEADER_LEN])[0]
    ct_len = length + 16
    if ct_len <= 0 or (BODY_OVERHEAD + length) * 8 > len(raw):
        raise ValueError("容器长度异常")
    need = ct_len
    out = bytearray()
    idx = start
    for _ in range(need):
        v = 0
        for bit_i in range(8):
            pos_byte = body_start + (idx // 8)
            bit_pos = idx % 8
            v |= ((raw[pos_byte] >> bit_pos) & 1) << bit_i
            idx = (idx + stride) % (safe_total * 8)
        out.append(v)
    blob = bytes(header) + bytes(out)
    payload, meta = unpack_container(blob, password)
    return {"payload": payload, "meta": meta}


# ---------------------------------------------------------------- PNG 文本块
def _png_insert_chunk(png: bytes, chunk: bytes) -> bytes:
    if not png.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("不是 PNG 文件")
    idx = png.rfind(b"IEND")
    if idx < 0:
        raise ValueError("PNG 缺少 IEND")
    pos = idx - 4  # chunk length(4) starts before 'IEND'
    return png[:pos] + chunk + png[pos:]


def _make_chunk(ctype: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + ctype + data + struct.pack(
        ">I", zlib.crc32(ctype + data) & 0xFFFFFFFF)


def chunk_hide(carrier: str | Path, text: str, out: Optional[str | Path] = None,
               keyword: str = "Comment") -> dict:
    """向 PNG 注入 iTXt 文本块（UTF-8 安全）。"""
    p = Path(carrier)
    data = p.read_bytes()
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("文本块只支持 PNG 载体")
    kw = (keyword or "Comment").encode("latin1", "replace")[:79]
    t = text.encode("utf-8")
    # iTXt 结构：keyword\0 + compression_flag(1) + compression_method(1)
    #            + language_tag\0 + translated_keyword\0 + text
    payload = kw + b"\x00" + b"\x00" + b"\x00" + b"\x00" + b"\x00" + t
    chunk = _make_chunk(b"iTXt", payload)
    out_path = Path(out) if out else p.with_name(p.stem + "_chunk.png")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(_png_insert_chunk(data, chunk))
    return {"out": str(out_path), "bytes": len(t), "keyword": keyword,
            "message": "已写入文本块 %s（%d 字节）" % (out_path.name, len(t))}


# ---------------------------------------------------------------- 尾部附加
def tail_hide(carrier: str | Path, payload: str | Path, out: Optional[str | Path] = None) -> dict:
    """把 payload 文件字节附加到载体末尾（图种）。"""
    p = Path(carrier)
    payload_bytes = Path(payload).read_bytes() if Path(payload).exists() else str(payload).encode("utf-8")
    out_path = Path(out) if out else p.with_name(p.stem + "_tail" + p.suffix)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(p.read_bytes() + payload_bytes)
    return {"out": str(out_path), "bytes": len(payload_bytes),
            "message": "已把 %d 字节附加到末尾" % len(payload_bytes)}


# ---------------------------------------------------------------- EXIF
def exif_read(path: str | Path) -> dict:
    """读取 EXIF 文本字段（ImageDescription/Artist/Software 等）。"""
    try:
        from PIL import Image
        with Image.open(path) as img:
            ex = img.getexif()
            out = {}
            for k, v in ex.items():
                try:
                    out[str(k)] = str(v)
                except Exception:
                    out[str(k)] = repr(v)
        return out
    except Exception as e:
        return {"error": str(e)}


def exif_write(path: str | Path, text: str, out: Optional[str | Path] = None) -> dict:
    """把 text 写入 ImageDescription(270) 并另存（保留原图格式）。"""
    from PIL import Image
    p = Path(path)
    img = Image.open(p)
    ex = img.getexif()
    ex[270] = str(text)
    out_path = Path(out) if out else p.with_name(p.stem + "_exif" + p.suffix)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, exif=ex.tobytes())
    return {"out": str(out_path), "bytes": len(str(text)),
            "message": "EXIF 已写入 %s" % out_path.name}


# ---------------------------------------------------------------- 检测分析
def _chi2_p(chi2: float, df: int) -> float:
    """卡方上尾概率近似（Wilson-Hilferty）；df<=0 返回 1。"""
    if df <= 0:
        return 1.0
    z = ((chi2 / df) ** (1.0 / 3.0) - (1.0 - 2.0 / (9.0 * df))) / math.sqrt(2.0 / (9.0 * df))
    return 0.5 * math.erfc(z / math.sqrt(2.0))


def _lsb_stats(raw: bytes) -> dict:
    """LSB 卡方（偶/奇频数均衡度）与位平面熵。"""
    hist = [0] * 256
    for b in raw:
        hist[b] += 1
    chi2 = 0.0
    df = 0
    for i in range(0, 256, 2):
        e, o = hist[i], hist[i + 1]
        exp = (e + o) / 2.0
        if exp > 5:
            chi2 += (e - exp) ** 2 / exp + (o - exp) ** 2 / exp
            df += 1
    p = _chi2_p(chi2, df)
    ones = sum(1 for b in raw if b & 1)
    zeros = len(raw) - ones
    tot = max(1, ones + zeros)
    ent = 0.0
    for n in (ones, zeros):
        if n:
            q = n / tot
            ent -= q * math.log2(q)
    return {"chi2_p_value": round(p, 4), "lsb_entropy": round(ent, 4),
            "one_ratio": round(ones / tot, 4), "df": df}


def detect(path: str | Path) -> dict:
    """隐写检测：容器签名 / PNG 文本块 / 尾部附加 / LSB 统计。"""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError("文件不存在：%s" % p)
    from .stego_extract import _png_chunks, _decode_chunk
    data = p.read_bytes()
    findings = []
    score = 0
    fmt = ""
    stats = {}

    # 1) LSB 容器签名（顺序头部）
    try:
        img, fmt, raw = _carrier_bytes(p)
        header = bytearray(HEADER_LEN)
        for byte_i in range(HEADER_LEN):
            v = 0
            base = byte_i * 8
            for bit_i in range(8):
                v |= (raw[base + bit_i] & 1) << bit_i
            header[byte_i] = v
        if bytes(header).startswith(MAGIC):
            version = header[len(MAGIC)]
            flags = header[len(MAGIC) + 1]
            length = struct.unpack(">I", bytes(header)[len(MAGIC) + 18:HEADER_LEN])[0]
            findings.append({"method": "lsb_container", "version": version,
                             "encrypted": bool(flags & 1), "length": length})
            score += 1000
        stats = _lsb_stats(bytes(raw))
        if stats["chi2_p_value"] > 0.95:
            findings.append({"method": "lsb_chi2_random", "detail": stats})
            score += 10
        if stats["lsb_entropy"] > 0.999:
            findings.append({"method": "lsb_entropy_high", "detail": stats})
            score += 5
    except Exception as e:
        stats = {}
        findings.append({"method": "lsb_stats_error", "detail": str(e)})

    # 2) PNG 文本块
    chunks, end = _png_chunks(data)
    for ctype, payload in chunks:
        if ctype in (b"tEXt", b"zTXt", b"iTXt"):
            text = _decode_chunk(ctype, payload)
            if text:
                findings.append({"method": ctype.decode(), "text": text[:200]})
                score += 30

    # 3) 尾部附加
    tail = b""
    if data.startswith(b"\x89PNG"):
        tail = data[end:]
    elif data.startswith(b"\xff\xd8\xff"):
        idx = data.rfind(b"\xff\xd9")
        tail = data[idx + 2:] if idx >= 0 else b""
    else:
        for sig in (b"PK\x03\x04", MAGIC, b"\x89PNG\r\n\x1a\n", b"%PDF-", b"Rar!"):
            idx = data.find(sig, 4)
            if idx > 4:
                tail = data[idx:]
                break
    if tail.strip(b"\x00 \n\r\t"):
        findings.append({"method": "tail_append", "size": len(tail)})
        score += 25

    return {"path": str(p), "size": len(data), "format": fmt,
            "suspicious": score >= 30 or any(f.get("method") == "lsb_container" for f in findings),
            "score": score, "findings": findings, "lsb_stats": stats,
            "message": ("可疑（得分 %d，%d 项发现）" % (score, len(findings)))
                       if (score >= 30 or findings) else "未发现明显隐写痕迹"}
