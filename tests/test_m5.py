# -*- coding: utf-8 -*-
"""M5 受控演练测试：范围闸门 / Kill Switch / 限速 / 非破坏性模板 / 审计。

运行：
  python -m unittest discover -s tests -v
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

SCENE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCENE))

from toolkit import AuditLog, Router, build_registry, tools
from toolkit.pentest import DrillEngine, Scope, ScopeError
from toolkit.pentest.scope import is_public
from toolkit.registry import ConfirmationRequired


class TestScope(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def _scope(self, **kwargs):
        kwargs.setdefault("kill_flag", str(Path(self.tmp.name) / "kill.flag"))
        kwargs.setdefault("session_file", str(Path(self.tmp.name) / "session.json"))
        return Scope(**kwargs)

    def test_public_denied_by_default(self):
        s = self._scope()
        self.assertTrue(is_public("8.8.8.8"))
        self.assertFalse(is_public("127.0.0.1"))
        self.assertFalse(is_public("192.168.1.10"))
        s.start_session(["8.8.8.8"], ["discover"], confirmed=True)
        with self.assertRaises(ScopeError) as cm:
            s.check("8.8.8.8")
        self.assertEqual(cm.exception.code, "scope.deny")
        self.assertEqual(len(s.denied), 1)

    def test_session_required(self):
        s = self._scope()
        with self.assertRaises(ScopeError) as cm:
            s.check("127.0.0.1")
        self.assertEqual(cm.exception.code, "scope.no_session")
        with self.assertRaises(ScopeError) as cm:
            s.start_session(["127.0.0.1"], ["discover"], confirmed=False)
        self.assertEqual(cm.exception.code, "scope.confirm_required")
        with self.assertRaises(ScopeError):
            s.check("127.0.0.1")
        s.start_session(["127.0.0.1"], ["discover"], confirmed=True)
        self.assertTrue(s.check("127.0.0.1"))

    def test_add_allowlist(self):
        s = self._scope()
        with self.assertRaises(ScopeError):                  # 公网永久拒绝
            s.add("8.8.8.8", confirmed=True)
        with self.assertRaises(ScopeError):                  # 域名需确认
            s.add("example.com")
        self.assertTrue(s.add("example.com", confirmed=True))
        self.assertTrue(s.add("192.168.1.0/24", confirmed=True))
        s.start_session(["192.168.1.5"], ["discover"], confirmed=True)
        self.assertTrue(s.check("192.168.1.5"))

    def test_kill_switch(self):
        s = self._scope()
        s.start_session(["127.0.0.1"], ["discover"], confirmed=True)
        s.kill()
        self.assertTrue(s.killed)
        with self.assertRaises(ScopeError) as cm:
            s.check("127.0.0.1")
        self.assertEqual(cm.exception.code, "scope.killed")

    def test_rate_limit(self):
        s = self._scope(rate_limit=2)
        s.start_session(["127.0.0.1"], ["discover"], confirmed=True)
        self.assertTrue(s.check("127.0.0.1"))
        self.assertTrue(s.check("127.0.0.1"))
        with self.assertRaises(ScopeError) as cm:
            s.check("127.0.0.1")
        self.assertEqual(cm.exception.code, "scope.rate_limit")


class TestEngine(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.audit = AuditLog(Path(self.tmp.name) / "audit.jsonl")
        scope = Scope(kill_flag=str(Path(self.tmp.name) / "kill.flag"),
                      session_file=str(Path(self.tmp.name) / "session.json"))
        self.eng = DrillEngine(audit=self.audit, scope=scope)
        self.eng.scope.start_session(["127.0.0.1", "PORT-OPEN"],
                                     ["discover", "verify"],
                                     confirmed=True, dry_run=True)

    def tearDown(self):
        self.tmp.cleanup()

    def test_templates_non_destructive(self):
        tpls = self.eng.templates
        self.assertIn("PORT-OPEN", tpls)
        self.assertIn("HTTP-INFO", tpls)
        for t in tpls.values():
            self.assertTrue(t.get("non_destructive"))
            self.assertIn(t.get("probe", {}).get("type"), ("connect", "http_get", "banner"))

    def test_dry_run_no_probe(self):
        r = self.eng.discover("127.0.0.1", [80, 443])
        self.assertTrue(r["dry_run"])
        self.assertEqual(r["open"], [])
        r = self.eng.verify("127.0.0.1", "PORT-OPEN", 80)
        self.assertTrue(r["dry_run"])

    def test_destructive_probe_rejected(self):
        self.eng.templates["BAD"] = {
            "id": "BAD", "non_destructive": True,
            "probe": {"type": "delete"}, "ports": [80],
        }
        with self.assertRaises(ScopeError) as cm:
            self.eng.verify("127.0.0.1", "BAD", 80)
        self.assertEqual(cm.exception.code, "probe.denied")
        self.eng.templates["BAD"]["probe"]["type"] = "connect"
        self.eng.templates["BAD"]["non_destructive"] = False
        with self.assertRaises(ScopeError) as cm:
            self.eng.verify("127.0.0.1", "BAD", 80)
        self.assertEqual(cm.exception.code, "template.destructive")

    def test_audit_and_report(self):
        self.eng.discover("127.0.0.1", [80])
        try:
            self.eng.check_denied = self.eng.scope.check("8.8.8.8")
        except ScopeError:
            pass
        md = self.eng.report("md")
        self.assertIn("受控演练报告", md)
        self.assertIn("拒绝记录", md)
        js = self.eng.report("json")
        self.assertIn('"results"', js)
        self.assertGreater(len(self.audit.read()), 0)


class TestToolsM5(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._prev = tools._DRILL
        self.audit = AuditLog(Path(self.tmp.name) / "audit.jsonl")
        scope = Scope(kill_flag=str(Path(self.tmp.name) / "kill.flag"),
                      session_file=str(Path(self.tmp.name) / "session.json"))
        tools._DRILL = DrillEngine(audit=self.audit, scope=scope)
        self.reg = build_registry()

    def tearDown(self):
        tools._DRILL = self._prev
        self.tmp.cleanup()

    def test_confirm_gate(self):
        with self.assertRaises(ConfirmationRequired):
            self.reg.call("pentest_discover", {"target": "127.0.0.1"},
                          source="test", audit=self.audit)
        r = self.reg.call("pentest_discover", {"target": "127.0.0.1"},
                          confirm=True, source="test", audit=self.audit)
        self.assertFalse(r.ok)
        self.assertEqual(r.error, "scope.no_session")

    def test_session_and_discover(self):
        r = self.reg.call("pentest_session", {"targets": ["127.0.0.1"]},
                          confirm=True, source="test", audit=self.audit)
        self.assertTrue(r.ok, r.message)
        self.assertTrue(r.data["dry_run"])
        r = self.reg.call("pentest_discover", {"target": "127.0.0.1"},
                          confirm=True, source="test", audit=self.audit)
        self.assertTrue(r.ok)
        self.assertTrue(r.data["dry_run"])
        r = self.reg.call("pentest_kill", {}, source="test", audit=self.audit)
        self.assertTrue(r.ok)
        r = self.reg.call("pentest_discover", {"target": "127.0.0.1"},
                          confirm=True, source="test", audit=self.audit)
        self.assertFalse(r.ok)
        self.assertEqual(r.error, "scope.killed")

    def test_routes(self):
        router = Router(self.reg)
        cases = [("演练范围", "pentest_scope"), ("开启演练", "pentest_session"),
                 ("停止演练", "pentest_kill"), ("演练报告", "pentest_report")]
        for text, expected in cases:
            m = router.route(text)
            self.assertIsNotNone(m, text)
            self.assertEqual(m.tool, expected, text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
