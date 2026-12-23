# -*- coding: utf-8 -*-
"""M4 可塑知识库测试：SQLite/FTS5/向量/版本/复习/关联/导入导出/工具路由。

运行：
  python -m unittest discover -s tests -v
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

SCENE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCENE))

from toolkit import AuditLog, Router, build_registry, knowledge
from toolkit.knowledge import KnowledgeBase, embed, now_iso, _tokens


class TestTokenizeEmbedding(unittest.TestCase):
    def test_tokens_cjk_bigram(self):
        self.assertEqual(_tokens("网络"), ["网络"])
        self.assertEqual(_tokens("网络安全"), ["网络", "络安", "安全"])
        self.assertIn("python", _tokens("Python 3.12"))

    def test_embedding_normalized(self):
        v = embed("网络安全")
        self.assertEqual(len(v), 64)
        self.assertAlmostEqual(sum(x * x for x in v), 1.0, places=5)
        self.assertEqual(v, embed("网络安全"))


class TestKnowledgeBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "kb.db"
        self.kb = KnowledgeBase(self.db)

    def tearDown(self):
        self.tmp.cleanup()

    def test_schema_and_crud(self):
        eid = self.kb.add("ARP 欺骗排查", "看网关 MAC 是否变化", kind="howto",
                          tags="网络, 命令", confidence=0.8, source="test")
        self.assertGreater(eid, 0)
        d = self.kb.get(eid)
        self.assertEqual(d["title"], "ARP 欺骗排查")
        self.assertEqual(d["tags"], ["网络", "命令"])
        self.assertEqual(d["confidence"], 0.8)
        self.assertTrue(self.kb.update(eid, body="补充：对比 arp -a", reason="补充"))
        self.assertEqual(self.kb.get(eid)["body"], "补充：对比 arp -a")
        self.assertTrue(self.kb.archive(eid, True))
        self.assertEqual(self.kb.get(eid)["archived"], 1)
        self.assertTrue(self.kb.archive(eid, False))
        self.assertTrue(self.kb.delete(eid))
        self.assertIsNone(self.kb.get(eid))

    def test_fts_search_and_tags(self):
        self.kb.add("LSB 隐写", "最低有效位隐藏文件", tags="隐写, CTF")
        self.kb.add("ARP 欺骗", "网关 MAC 变化检测", tags="网络, 命令")
        r = self.kb.search("隐写")
        self.assertTrue(r)
        self.assertIn("LSB", r[0]["title"])
        tags = {t["tag"] for t in self.kb.tags()}
        self.assertTrue({"隐写", "网络", "CTF"}.issubset(tags))
        by_tag = self.kb.search("", tag="网络")
        self.assertTrue(all("网络" in x["tags"] for x in by_tag))

    def test_revisions(self):
        eid = self.kb.add("标题 A", "正文 A")
        self.kb.update(eid, title="标题 B", body="正文 B", reason="改名")
        d = self.kb.get(eid)
        self.assertEqual(d["revision"], 2)
        self.assertGreaterEqual(len(d["revisions"]), 1)
        self.assertEqual(d["revisions"][0]["body"], "正文 A")

    def test_links_and_related(self):
        a = self.kb.add("隐写", "LSB")
        b = self.kb.add("detect", "卡方分析", tags="隐写")
        self.assertTrue(self.kb.link(a, b, "related"))
        self.assertFalse(self.kb.link(a, a))
        rel = self.kb.related(a)
        self.assertTrue(any(x["id"] == b for x in rel))
        self.assertTrue(self.kb.unlink(a, b))
        # 语义相似仍可能召回 b，但显式关联关系必须已移除
        self.assertFalse(any(x.get("rel") == "related" and x["id"] == b
                             for x in self.kb.related(a)))

    def test_review_sm2(self):
        eid = self.kb.add("SM-2 间隔", "今天复习")
        self.assertTrue(any(x["id"] == eid for x in self.kb.due_reviews()))
        r = self.kb.review(eid, 5)
        self.assertEqual(r["quality"], 5)
        self.assertGreaterEqual(r["interval"], 1)
        self.assertFalse(any(x["id"] == eid for x in self.kb.due_reviews()))
        bad = self.kb.review(99999, 3)
        self.assertIsNone(bad)

    def test_stats_and_export_import(self):
        self.kb.add("条目一", "内容一", tags="测试")
        self.kb.add("条目二", "内容二", kind="command")
        st = self.kb.stats()
        self.assertEqual(st["total"], 2)
        self.assertEqual(st["kinds"].get("command"), 1)
        md = self.kb.export_markdown(Path(self.tmp.name) / "k.md")
        self.assertIn("条目一", Path(md).read_text(encoding="utf-8"))
        js = self.kb.export_json(Path(self.tmp.name) / "k.json")
        raw = json.loads(Path(js).read_text(encoding="utf-8"))
        self.assertEqual(len(raw["entries"]), 2)
        kb2 = KnowledgeBase(Path(self.tmp.name) / "kb2.db")
        self.assertEqual(kb2.import_json(js), 2)
        self.assertEqual(kb2.stats()["total"], 2)

    def test_remember_text(self):
        eid = self.kb.remember_text("标题行\n正文第一行\n正文第二行", tags="笔记")
        d = self.kb.get(eid)
        self.assertEqual(d["title"], "标题行")
        self.assertIn("正文第二行", d["body"])


class TestKBTools(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._prev = knowledge._DEFAULT_KB
        knowledge._DEFAULT_KB = KnowledgeBase(Path(self.tmp.name) / "tools.db")
        self.audit = AuditLog(Path(self.tmp.name) / "audit.jsonl")
        self.reg = build_registry()
        self.router = Router(self.reg)

    def tearDown(self):
        knowledge._DEFAULT_KB = self._prev
        self.tmp.cleanup()

    def _call(self, name, params):
        return self.reg.call(name, params, source="test", audit=self.audit)

    def test_tools(self):
        r = self._call("kb_add", {"text": "测一条 #标签", "tags": "标签"})
        self.assertTrue(r.ok, r.message)
        eid = r.data["id"]
        self.assertGreater(eid, 0)
        r = self._call("kb_search", {"query": "测一条", "limit": 5})
        self.assertTrue(r.ok)
        self.assertGreaterEqual(r.data["count"], 1)
        r = self._call("kb_stats", {})
        self.assertTrue(r.ok)
        self.assertGreaterEqual(r.data["total"], 1)
        r = self._call("kb_due", {"limit": 5})
        self.assertTrue(r.ok)
        self.assertGreaterEqual(r.data["count"], 1)
        r = self._call("kb_review", {"id": eid, "quality": 5})
        self.assertTrue(r.ok)
        self.assertIn("next_due", r.data)
        r = self._call("kb_open", {})
        self.assertTrue(r.ok)

    def test_routes(self):
        cases = [
            ("打开知识库", "kb_open"),
            ("记到知识库：测试路由 #标签", "kb_add"),
            ("查知识 路由", "kb_search"),
            ("待复习", "kb_due"),
            ("知识库统计", "kb_stats"),
            ("复习 #1", "kb_review"),
        ]
        for text, expected in cases:
            m = self.router.route(text)
            self.assertIsNotNone(m, text)
            self.assertEqual(m.tool, expected, text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
