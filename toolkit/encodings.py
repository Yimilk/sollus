# -*- coding: utf-8 -*-
"""编码/解码矩阵 + 文件识别 + 哈希 + 时间线（文档 3.3）。

纯标准库；QR 生成在 qrcode 可用时才支持。所有函数对输入做容错，返回可读结果。
"""
from __future__ import annotations

import base64
import binascii
import codecs
import hashlib
import os
import urllib.parse
import zipfile
from pathlib import Path

CODECS = ("base64", "hex", "url", "rot13", "morse", "ascii", "unicode")

_MORSE = {
    "A": ".-", "B": "-...", "C": "-.-.", "D": "-..", "E": ".", "F": "..-.",
    "G": "--.", "H": "....", "I": "..", "J": ".---", "K": "-.-", "L": ".-..",
    "M": "--", "N": "-.", "O": "---", "P": ".--.", "Q": "--.-", "R": ".-.",
    "S": "...", "T": "-", "U": "..-", "V": "...-", "W": ".--", "X": "-..-",
    "Y": "-.--", "Z": "--..", "0": "-----", "1": ".----", "2": "..---",
    "3": "...--", "4": "....-", "5": ".....", "6": "-....", "7": "--...",
    "8": "---..", "9": "----.", ".": ".-.-.-", ",": "--..--", "?": "..--..",
    "!": "-.-.--", "/": "-..-.", "-": "-....-", " ": "/",
}
_MORSE_REV = {v: k for k, v in _MORSE.items()}


def encode(codec: str, text: str) -> str:
    codec = (codec or "base64").lower()
    if codec == "base64":
        return base64.b64encode(text.encode("utf-8")).decode("ascii")
    if codec == "base64url":
        return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii")
    if codec == "hex":
        return text.encode("utf-8").hex()
    if codec == "url":
        return urllib.parse.quote(text, safe="")
    if codec in ("rot13", "rot-n"):
        return _rot(text, 13)
    if codec == "morse":
        return " ".join(_MORSE.get(ch.upper(), ch) for ch in text)
    if codec == "ascii":
        return " ".join(str(ord(ch)) for ch in text)
    if codec == "unicode":
        return "".join("\\u%04x" % ord(ch) for ch in text)
    raise ValueError("不支持的编码: %s" % codec)


def decode(codec: str, text: str) -> str:
    codec = (codec or "base64").lower()
    if codec == "base64":
        raw = "".join(c for c in text if c.isalnum() or c in "+/= -_\n\r")
        raw = raw.replace(" ", "").replace("-", "+").replace("_", "/")
        raw += "=" * (-len(raw) % 4)
        return base64.b64decode(raw).decode("utf-8", "replace")
    if codec == "base64url":
        raw = text + "=" * (-len(text) % 4)
        return base64.urlsafe_b64decode(raw).decode("utf-8", "replace")
    if codec == "hex":
        cleaned = "".join(c for c in text if c in "0123456789abcdefABCDEF")
        if len(cleaned) % 2:
            raise ValueError("hex 字符数为奇数")
        return bytes.fromhex(cleaned).decode("utf-8", "replace")
    if codec == "url":
        return urllib.parse.unquote(text)
    if codec in ("rot13", "rot-n"):
        return _rot(text, 13)
    if codec == "morse":
        words = text.split(" / ")
        return " ".join("".join(_MORSE_REV.get(tok, tok) for tok in w.split()) for w in words)
    if codec == "ascii":
        parts = [p for p in text.replace(",", " ").split() if p]
        return "".join(chr(int(p)) for p in parts)
    if codec == "unicode":
        return codecs.decode(text, "unicode_escape")
    raise ValueError("不支持的编码: %s" % codec)


def _rot(text: str, n: int) -> str:
    out = []
    for ch in text:
        if "a" <= ch <= "z":
            out.append(chr((ord(ch) - 97 + n) % 26 + 97))
        elif "A" <= ch <= "Z":
            out.append(chr((ord(ch) - 65 + n) % 26 + 65))
        else:
            out.append(ch)
    return "".join(out)


# ---- 文件识别 / 哈希 / 时间线 ----
MAGIC = [
    (b"\x89PNG\r\n\x1a\n", "PNG 图片", "image/png"),
    (b"\xff\xd8\xff", "JPEG 图片", "image/jpeg"),
    (b"GIF87a", "GIF 图片", "image/gif"),
    (b"GIF89a", "GIF 图片", "image/gif"),
    (b"%PDF-", "PDF 文档", "application/pdf"),
    (b"PK\x03\x04", "ZIP 压缩包/Office 新格式", "application/zip"),
    (b"MZ", "Windows PE 可执行文件", "application/x-msdownload"),
    (b"\x7fELF", "Linux ELF 可执行文件", "application/x-executable"),
    (b"SQLite format 3\x00", "SQLite 数据库", "application/x-sqlite3"),
    (b"Rar!\x1a\x07", "RAR 压缩包", "application/vnd.rar"),
    (b"7z\xbc\xaf\x27\x1c", "7z 压缩包", "application/x-7z-compressed"),
    (b"\xd0\xcf\x11\xe0", "OLE2 / Office 旧格式", "application/x-ole-storage"),
    (b"BM", "BMP 图片", "image/bmp"),
    (b"ID3", "MP3 音频", "audio/mpeg"),
    (b"OggS", "OGG 容器", "application/ogg"),
]


def file_magic(path: str | Path, read_len: int = 64) -> dict:
    p = Path(path)
    head = p.read_bytes()[:read_len]
    for sig, name, mime in MAGIC:
        if head.startswith(sig):
            return {"path": str(p), "type": name, "mime": mime,
                    "signature": sig.hex(), "size": p.stat().st_size}
    return {"path": str(p), "type": "未知/文本", "mime": "application/octet-stream",
            "signature": head[:8].hex(), "size": p.stat().st_size}


def hash_file(path: str | Path, algos=("md5", "sha1", "sha256", "sha512")) -> dict:
    p = Path(path)
    hs = {a: hashlib.new(a) for a in algos}
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            for h in hs.values():
                h.update(chunk)
    return {a: h.hexdigest() for a, h in hs.items()}


def file_timeline(path: str | Path) -> dict:
    st = os.stat(path)
    return {
        "path": str(path),
        "created": _ts(st.st_ctime), "modified": _ts(st.st_mtime),
        "accessed": _ts(st.st_atime), "size": st.st_size,
    }


def _ts(value: float) -> str:
    import time
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(value))


def zip_list(path: str | Path) -> list:
    with zipfile.ZipFile(path) as z:
        return [{"name": i.filename, "size": i.file_size,
                 "compressed": i.compress_size, "date": str(i.date_time)}
                for i in z.infolist()]


def qr_generate(text: str, out: str) -> str:
    try:
        import qrcode
    except ImportError:
        raise RuntimeError("未安装 qrcode，无法生成二维码（pip install qrcode）")
    img = qrcode.make(text)
    img.save(out)
    return out


def qr_decode(path: str) -> str:
    try:
        from PIL import Image
        import cv2
    except ImportError:
        raise RuntimeError("二维码解码需要 opencv-python（pip install opencv-python）")
    detector = cv2.QRCodeDetector()
    data, _, _ = detector.detectAndDecode(cv2.imread(path))
    return data or "未识别到二维码"
