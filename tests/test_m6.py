# -*- coding: utf-8 -*-
"""M6 AI 编排与插件 SDK 测试（无外网、无模型也能跑）。"""
from __future__ import annotations

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

SCENE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCENE))

from toolkit import AuditLog, Router, build_registry
from toolkit.orchestrator import Orchestrator
from toolkit.plugins import Plugin, PluginLoader, validate_manifest
from toolkit.tools import get_loader


class TestOrchestrator(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.audit = AuditLog(Path(self.tmp.name) / "audit.jsonl")
        self.reg = build_registry()

    def tearDown(self):
        self.tmp.cleanup()

    def test_rule_first(self):
        called = []
        orch = Orchestrator(self.reg, llm=lambda t: called.append(t) or "{}")
        r = orch.run("查端口", audit=self.audit)
        self.assertTrue(r.ok)
        self.assertEqual(r.tool, "check_ports")
        self.assertEqual(called, [])  # 规则命中时不应调用模型

    def test_llm_intent(self):
        def llm(text):
            return json.dumps({"tool": "encode_text",
                               "params": {"codec": "base64", "op": "encode",
                                          "text": "hi"}}, ensure_ascii=False)
        r = Orchestrator(self.reg, llm=llm).run("把 hi 编码一下", audit=self.audit)
        self.assertTrue(r.ok, r.message)
        self.assertEqual(r.tool, "encode_text")
        self.assertEqual(r.data["result"], "aGk=")

    def test_llm_codeblock(self):
        raw = '思考如下：\n```json\n{"tool": "kb_stats", "params": {}}\n```\n'
        r = Orchestrator(self.reg, llm=lambda t: raw).run("统计知识", audit=self.audit)
        self.assertTrue(r.ok)
        self.assertEqual(r.tool, "kb_stats")

    def test_fallbacks(self):
        cases = [
            (lambda t: "not json", "非法 JSON"),
            (lambda t: (_ for _ in ()).throw(RuntimeError("boom")), "模型异常"),
            (lambda t: json.dumps({"tool": "not_exist", "params": {}}), "未知工具"),
            (None, "无模型"),
        ]
        for llm, label in cases:
            r = Orchestrator(self.reg, llm=llm).run("随便说点什么呀", audit=self.audit)
            self.assertFalse(r.ok, label)
            self.assertEqual(r.error, "no_route", label)

    def test_llm_timeout(self):
        def slow(_):
            time.sleep(2)
            return "{}"
        r = Orchestrator(self.reg, llm=slow, timeout=0.2).run("随便说点什么呀",
                                                             audit=self.audit)
        self.assertFalse(r.ok)
        self.assertEqual(r.error, "no_route")


class TestPluginSDK(unittest.TestCase):
    def test_manifest_validation(self):
        ok, errs = validate_manifest({"name": "x", "version": "1", "intents": [],
                                      "params": {}, "permission": "safe"})
        self.assertTrue(ok, errs)
        ok, errs = validate_manifest({"name": "x"})
        self.assertFalse(ok)
        self.assertTrue(any("version" in e for e in errs))
        ok, errs = validate_manifest({"name": "x", "version": "1", "intents": [],
                                      "params": {}, "permission": "root"})
        self.assertFalse(ok)

    def test_load_and_call(self):
        reg = build_registry()
        self.assertTrue(reg.has("word_count"), "示例插件应自动注册")
        r = reg.call("word_count", {"text": "hello world"}, source="test")
        self.assertTrue(r.ok, r.message)
        self.assertEqual(r.data["count"], 11)
        # dry_run 也可通过参数触发（插件 handler 会检查 params["dry_run"]）
        r = reg.call("word_count", {"text": "abc", "dry_run": True}, source="test")
        self.assertTrue(r.ok)
        self.assertTrue(r.data["dry_run"])

    def test_plugin_route_and_dry_run(self):
        reg = build_registry()
        m = Router(reg).route("统计字数 hello")
        self.assertIsNotNone(m)
        self.assertEqual(m.tool, "word_count")
        r = reg.call("word_count", {"text": "abc", "dry_run": True}, source="test")
        self.assertTrue(r.ok)
        self.assertTrue(r.data["dry_run"])

    def test_bad_plugin_isolated(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            bad = root / "bad"
            bad.mkdir()
            (bad / "manifest.json").write_text(
                json.dumps({"name": "bad"}), encoding="utf-8")  # 缺字段
            good = root / "good"
            good.mkdir()
            (good / "manifest.json").write_text(json.dumps({
                "name": "good", "version": "1", "intents": [], "params": {},
                "permission": "safe", "entry": "entry.py"}), encoding="utf-8")
            (good / "entry.py").write_text(
                "from toolkit.plugins.sdk import Plugin\n"
                "class P(Plugin):\n"
                "    def run(self, params, ctx=None):\n"
                "        return {'message': 'ok'}\n", encoding="utf-8")
            loader = PluginLoader(root=root)
            reg = build_registry()
            n = loader.register(reg)
            self.assertEqual(n, 1)
            self.assertTrue(reg.has("good"))
            self.assertTrue(any("version" in e["error"] for e in loader.errors))
            r = reg.call("good", {}, source="test")
            self.assertTrue(r.ok)

    def test_plugin_list_tool(self):
        reg = build_registry()
        r = reg.call("plugin_list", {}, source="test")
        self.assertTrue(r.ok)
        self.assertGreaterEqual(r.data["count"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
