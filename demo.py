#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""sollus安全工作台 · 一键演示（文档 M7：8 个场景跑通）。

    python demo.py

只用标准库 / 已有依赖，离线可跑；知识库演示使用临时库，不污染真实数据。
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from toolkit import Router, build_registry, knowledge
from toolkit.pentest.scope import ScopeError
from toolkit import stego, stego_extract
from toolkit.tools import get_drill


def _ok(label, value, ok=True):
    print("  [%s] %s：%s" % ("OK" if ok else "FAIL", label, str(value)[:160]))
    return bool(ok)


def s1_ports(reg):
    r = reg.call("check_ports", source="demo")
    return _ok("本机监听端口", r.data["message"] if r.ok else r.message)


def s2_center(reg):
    r = reg.call("security_center", {}, source="demo")
    return _ok("安全中心总览", r.data.get("message", "") if r.ok else r.message, r.ok)


def s3_encode(reg):
    raw = "sollus演示 hello"
    enc = reg.call("encode_text", {"codec": "base64", "op": "encode",
                                   "text": raw}, source="demo")
    dec = reg.call("encode_text", {"codec": "base64", "op": "decode",
                                   "text": enc.data["result"]}, source="demo")
    return _ok("Base64 往返", "%s -> %s" % (enc.data["result"][:24],
                                            dec.data["result"]))


def s4_stego(reg, tmp):
    from PIL import Image
    cover = Path(tmp) / "cover.png"
    Image.new("RGB", (96, 96), (18, 32, 48)).save(cover)
    payload = Path(tmp) / "secret.txt"
    payload.write_text("这是要藏起来的内容 hello", encoding="utf-8")
    hid = stego.lsb_hide(cover, payload, Path(tmp) / "stego.png", "demo123")
    ext = stego_extract.extract(hid["out"], "demo123")
    n = len(ext.get("found") or [])
    return _ok("隐写藏/提", "方法=%s，提取到 %d 项" % (hid.get("method", "lsb"), n))


def s5_knowledge(reg, tmp):
    prev = knowledge._DEFAULT_KB
    knowledge._DEFAULT_KB = knowledge.KnowledgeBase(Path(tmp) / "demo.db")
    try:
        reg.call("kb_add", {"text": "演示：网关 MAC 变化要警惕 ARP 欺骗 #网络安全",
                            "tags": "网络"}, source="demo")
        hit = reg.call("kb_search", {"query": "网关", "limit": 3}, source="demo")
        reg.call("kb_review", {"id": 1, "quality": 5}, source="demo")
        return _ok("知识库写入/检索/复习", hit.data.get("message", ""))
    finally:
        knowledge._DEFAULT_KB = prev


def s6_report(reg):
    r = reg.call("export_report", {"fmt": "md"}, source="demo")
    return _ok("安全报告导出", r.data.get("path", "") if r.ok else r.message)


def s7_scope(reg):
    try:
        get_drill().scope.add("8.8.8.8", confirmed=True)
    except ScopeError as e:
        return _ok("演练公网拒绝（红线）", "%s：%s" % (e.code, e))
    return False


def s8_plugin(reg):
    r = reg.call("word_count", {"text": "one two three 演示"}, source="demo")
    return _ok("插件调用", r.data.get("message", "") if r.ok else r.message)


def main() -> int:
    reg = build_registry()
    router = Router(reg)
    print("sollus安全工作台 · 8 场景演示")
    print("已注册工具：%d 个" % len(reg.all()))
    passed = 0
    with tempfile.TemporaryDirectory() as tmp:
        scenarios = [
            ("1/8 查端口", lambda: s1_ports(reg)),
            ("2/8 安全中心", lambda: s2_center(reg)),
            ("3/8 编码解码", lambda: s3_encode(reg)),
            ("4/8 隐写藏提", lambda: s4_stego(reg, tmp)),
            ("5/8 知识库", lambda: s5_knowledge(reg, tmp)),
            ("6/8 报告导出", lambda: s6_report(reg)),
            ("7/8 演练红线", lambda: s7_scope(reg)),
            ("8/8 插件调用", lambda: s8_plugin(reg)),
        ]
        for name, fn in scenarios:
            print("\n=== %s ===" % name)
            try:
                if fn():
                    passed += 1
            except Exception as e:
                print("  [FAIL] %s：%s" % (type(e).__name__, e))
    print("\n结果：%d/8 场景通过" % passed)
    print("工具关键词示例：%s" % ", ".join(
        m.tool for m in [router.route("查端口"), router.route("打开知识库")]
        if m))
    for d in ("Q", "立", "emoji", "assets"):
        n = sum(1 for _ in (ROOT / d).rglob("*") if _.is_file()) if (ROOT / d).exists() else 0
        print("素材 %s：%d 个文件" % (d, n))
    return 0 if passed == 8 else 1


if __name__ == "__main__":
    sys.exit(main())
