# -*- coding: utf-8 -*-
"""M1 安全内核骨架单元测试（标准库 unittest，无 pytest 依赖）。

运行：
  python -m unittest discover -s tests -v
"""
from __future__ import annotations

import json
import struct
import sys
import tempfile
import time
import unittest
import zlib
from pathlib import Path

SCENE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCENE))

from toolkit import (AuditLog, EventBus, Result, Router, Rule, ToolRegistry,
                     ToolSpec, build_registry, make_event)
from toolkit.registry import ConfirmationRequired, SchemaError
from toolkit import encodings, stego_extract
from toolkit.security_center import render_report
from toolkit.tools import get_audit


class TestEvents(unittest.TestCase):
    def test_dedup_merges(self):
        bus = EventBus()
        a = make_event("net.port.listen", actor={"name": "x.exe"},
                       target={"port": 1234}, dedup_key="port:1234")
        b = make_event("net.port.listen", actor={"name": "x.exe"},
                       target={"port": 1234}, dedup_key="port:1234")
        self.assertIs(bus.emit(a), a)
        merged = bus.emit(b)
        self.assertIs(merged, a)
        self.assertEqual(merged.data["dedup_count"], 2)
        self.assertEqual(len(bus.recent()), 1)

    def test_suppression_drops(self):
        bus = EventBus()
        bus.suppress("quiet", 60)
        ev = make_event("test.event", dedup_key="quiet")
        self.assertIsNone(bus.emit(ev))
        self.assertEqual(len(bus.recent()), 0)

    def test_rule_creates_alert_and_lifecycle(self):
        bus = EventBus()
        bus.add_rule(Rule.from_dict({
            "id": "NET-002", "when": {"kind": "net.port.listen",
                                      "data.risk": "高危暴露"},
            "severity": "high", "explain": "{target.port} 暴露",
        }))
        ev = make_event("net.port.listen", target={"port": 445},
                        data={"risk": "高危暴露"})
        bus.emit(ev)
        alerts = bus.alerts()
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]["severity"], "high")
        self.assertIn("445", alerts[0]["message"])
        aid = alerts[0]["id"]
        self.assertTrue(bus.ack(aid))
        self.assertEqual(bus.alerts("ack")[0]["id"], aid)
        self.assertTrue(bus.close(aid))
        self.assertEqual(bus.alerts("closed")[0]["id"], aid)

    def test_correlation(self):
        bus = EventBus()
        e1 = make_event("a", data={"correlation_key": "pid:7"})
        e2 = make_event("b", data={"correlation_key": "pid:7"})
        bus.emit(e1); bus.emit(e2)
        self.assertEqual(e2.data["related"], [e1.id])

    def test_rule_dedup_throttles_alerts(self):
        bus = EventBus()
        bus.add_rule(Rule.from_dict({
            "id": "NET-002", "when": {"kind": "net.port.listen",
                                      "data.risk": "高危暴露"},
            "severity": "high", "dedup": 3600, "explain": "{target.port} 暴露",
        }))
        e1 = make_event("net.port.listen", target={"port": 445},
                        data={"risk": "高危暴露"})
        e2 = make_event("net.port.listen", target={"port": 135},
                        data={"risk": "高危暴露"})
        bus.emit(e1)
        bus.emit(e2)
        self.assertEqual(len(bus.alerts()), 1)
        # 窗口外可再次告警
        bus._rule_last_alert["NET-002"] = time.time() - 7200
        bus.emit(make_event("net.port.listen", target={"port": 445},
                            data={"risk": "高危暴露"}))
        self.assertEqual(len(bus.alerts()), 2)


class TestRegistry(unittest.TestCase):
    def test_schema_validation(self):
        reg = ToolRegistry()
        reg.register(ToolSpec(name="echo", params={
            "text": {"type": "string", "required": True},
            "n": {"type": "int", "required": False, "default": 1},
        }, handler=lambda p, c: p))
        r = reg.call("echo", {"n": "3"})
        self.assertFalse(r.ok)
        self.assertEqual(r.error, "schema_error")
        with self.assertRaises(SchemaError):
            reg.get("echo").validate({"oops": 1})
        r = reg.call("echo", {"text": "hi", "n": "3"})
        self.assertTrue(r.ok)
        self.assertEqual(r.data, {"text": "hi", "n": 3})

    def test_danger_requires_confirm(self):
        reg = ToolRegistry()
        reg.register(ToolSpec(name="danger_tool", permission="danger",
                              handler=lambda p, c: "done"))
        with self.assertRaises(ConfirmationRequired):
            reg.call("danger_tool")
        r = reg.call("danger_tool", confirm=True)
        self.assertTrue(r.ok)

    def test_audit_hook(self):
        with tempfile.TemporaryDirectory() as d:
            audit = AuditLog(Path(d) / "a.jsonl")
            reg = ToolRegistry()
            reg.register(ToolSpec(name="ok_tool", handler=lambda p, c: "yes"))
            reg.call("ok_tool", source="test", audit=audit)
            rows = audit.read()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["tool"], "ok_tool")
            self.assertEqual(rows[0]["source"], "test")


class TestRouter(unittest.TestCase):
    def test_four_keywords(self):
        reg = build_registry()
        router = Router(reg)
        cases = [
            ("查端口", "check_ports"),
            ("安全中心", "security_center"),
            ("base64 你好", "encode_text"),
            ("提取 cover.png", "stego_extract"),
        ]
        for text, expected in cases:
            m = router.route(text)
            self.assertIsNotNone(m, text)
            self.assertEqual(m.tool, expected, text)

    def test_no_route(self):
        self.assertIsNone(Router(build_registry()).route("今天天气怎么样"))

    def test_extract_params(self):
        m = Router(build_registry()).route("提取 'D:/tmp/a b.png'")
        self.assertEqual(m.tool, "stego_extract")
        self.assertEqual(m.params["path"], "D:/tmp/a b.png")


class TestEncodings(unittest.TestCase):
    def test_roundtrip(self):
        samples = ["hello", "你好，世界", "a b&c=/?"]
        for codec in ("base64", "hex", "url", "rot13", "morse", "ascii", "unicode"):
            for s in samples:
                if codec == "morse":
                    s = "HELLO 123"
                self.assertEqual(encodings.decode(codec, encodings.encode(codec, s)), s,
                                 (codec, s))

    def test_magic_and_hash(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.png"
            p.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 32)
            self.assertEqual(encodings.file_magic(p)["type"], "PNG 图片")
            self.assertEqual(len(encodings.hash_file(p)["sha256"]), 64)


class TestReports(unittest.TestCase):
    def test_formats(self):
        snap = {"generated": "2026-01-01T00:00:00+08:00", "risk_count": 1,
                "ports": [{"port": 445, "proto": "TCP", "process": "System",
                           "pid": 4, "address": "0.0.0.0", "service": "SMB",
                           "risk": "高危暴露"}],
                "devices": [], "baseline": [{"id": "BASE-001", "title": "防火墙",
                                             "status": "risk", "detail": "关闭",
                                             "suggest": "开启"}],
                "connections": []}
        j = json.loads(render_report(snap, "json"))
        self.assertEqual(j["snapshot"]["risk_count"], 1)
        self.assertIn("# sollus", render_report(snap, "md"))
        sarif = json.loads(render_report(snap, "sarif"))
        self.assertEqual(sarif["version"], "2.1.0")
        self.assertEqual(sarif["runs"][0]["tool"]["driver"]["name"], "sollus Security Center")
        self.assertGreater(len(sarif["runs"][0]["results"]), 0)


class TestStegoExtract(unittest.TestCase):
    def test_png_text_chunk(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "cover.png"
            raw = b"\x89PNG\r\n\x1a\n"
            ihdr = struct.pack(">I", 13) + b"IHDR" + b"\x00" * 13 + struct.pack(">I", zlib.crc32(b"IHDR" + b"\x00" * 13) & 0xffffffff)
            text = b"secret\x00hello-yiluo"
            chunk = struct.pack(">I", len(text)) + b"tEXt" + text
            chunk += struct.pack(">I", zlib.crc32(b"tEXt" + text) & 0xffffffff)
            iend = struct.pack(">I", 0) + b"IEND" + struct.pack(">I", zlib.crc32(b"IEND") & 0xffffffff)
            p.write_bytes(raw + ihdr + chunk + iend + b"APPENDED")
            r = stego_extract.extract(p)
            texts = [f["text"] for f in r["found"] if f["method"] == "tEXt"]
            self.assertIn("secret = hello-yiluo", texts)
            self.assertTrue(any(f["method"] == "tail_append" for f in r["found"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
