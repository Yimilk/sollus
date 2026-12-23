# -*- coding: utf-8 -*-
"""M4 可塑知识库：SQLite + FTS5(bigram) + 向量余弦 + 版本 + 复习 + 关联 + 导入导出。

结构对应开发目标文档 4.5 节：一条知识 = 标题 / 正文 / 标签 / 置信度 /
来源 / 元数据 / 版本；可链接成图；可按 SM-2 复习；可导出 Markdown/JSON。
纯标准库实现，不依赖 AI，离线可用。
"""
from __future__ import annotations

import hashlib
import json
from contextlib import contextmanager
import math
import re
import sqlite3
import struct
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, Optional

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "knowledge.db"
DIM = 64
_TOKEN_RE = re.compile(r"[\w\u4e00-\u9fff]+")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def now_iso() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")


def _tokens(text: str) -> list:
    """中文按字二元组、英文数字按词切分，供 FTS5 与向量共用。"""
    out = []
    for run in _TOKEN_RE.findall(str(text or "").lower()):
        if _CJK_RE.search(run):
            if len(run) == 1:
                out.append(run)
            else:
                out.extend(run[i:i + 2] for i in range(len(run) - 1))
        else:
            out.append(run)
    return out


def embed(text: str) -> list:
    """极轻量 hashing 向量（64 维，L2 归一化），离线、确定性。"""
    vec = [0.0] * DIM
    for tok in _tokens(text):
        h = hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(h[:4], "big") % DIM
        sign = 1.0 if h[4] & 1 else -1.0
        vec[idx] += sign * (1.0 + 0.5 * min(len(tok), 8) / 8.0)
    n = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / n for v in vec]


def _pack(vec: list) -> bytes:
    return struct.pack("<%df" % len(vec), *vec)


def _unpack(blob: bytes) -> list:
    if not blob:
        return [0.0] * DIM
    try:
        return list(struct.unpack("<%df" % (len(blob) // 4), blob))
    except Exception:
        return [0.0] * DIM


def _cosine(a: list, b: list) -> float:
    return max(-1.0, min(1.0, sum(x * y for x, y in zip(a, b))))


def _split_tags(tags) -> str:
    if tags is None:
        return ""
    if isinstance(tags, str):
        parts = re.split(r"[\s,，;；#]+", tags)
    else:
        parts = []
        for t in tags:
            parts.extend(re.split(r"[\s,，;；#]+", str(t)))
    seen = []
    for p in parts:
        p = p.strip()
        if p and p not in seen:
            seen.append(p)
    return ",".join(seen)


class KnowledgeBase:
    """本地知识库。线程安全（内部 RLock + 每次调用独立连接）。"""

    def __init__(self, path: Optional[str | Path] = None):
        self.path = Path(path) if path else DB_PATH
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self._init_schema()

    # ---- 连接与建表 ----
    def _conn(self) -> sqlite3.Connection:
        c = sqlite3.connect(str(self.path), timeout=8, check_same_thread=False)
        c.row_factory = sqlite3.Row
        try:
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA busy_timeout=5000")
        except Exception:
            pass
        return c

    @contextmanager
    def _tx(self):
        """事务 + 保证关闭连接（Windows 上不关会导致 db 文件句柄泄漏）。"""
        c = self._conn()
        try:
            with c:
                yield c
        finally:
            c.close()

    def _init_schema(self) -> None:
        with self.lock, self._tx() as c:
            c.executescript("""
            CREATE TABLE IF NOT EXISTS entries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                body TEXT NOT NULL DEFAULT '',
                kind TEXT NOT NULL DEFAULT 'note',
                tags TEXT NOT NULL DEFAULT '',
                confidence REAL NOT NULL DEFAULT 0.6,
                source TEXT NOT NULL DEFAULT '',
                meta TEXT NOT NULL DEFAULT '{}',
                vec BLOB,
                created TEXT NOT NULL,
                updated TEXT NOT NULL,
                revision INTEGER NOT NULL DEFAULT 1,
                archived INTEGER NOT NULL DEFAULT 0,
                due TEXT NOT NULL DEFAULT '',
                ease REAL NOT NULL DEFAULT 2.5,
                interval REAL NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS revisions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                entry_id INTEGER NOT NULL,
                revision INTEGER NOT NULL,
                ts TEXT NOT NULL,
                title TEXT, body TEXT, tags TEXT,
                confidence REAL, reason TEXT
            );
            CREATE TABLE IF NOT EXISTS links (
                src INTEGER NOT NULL,
                dst INTEGER NOT NULL,
                rel TEXT NOT NULL DEFAULT 'related',
                created TEXT NOT NULL,
                UNIQUE(src, dst, rel)
            );
            CREATE TABLE IF NOT EXISTS reviews (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                entry_id INTEGER NOT NULL,
                ts TEXT NOT NULL,
                quality INTEGER NOT NULL,
                ease REAL, interval REAL, next_due TEXT, note TEXT
            );
            CREATE VIRTUAL TABLE IF NOT EXISTS entries_fts USING fts5(
                title_tok, body_tok, tags_tok
            );
            """)

    # ---- 内部 ----
    def _row(self, row) -> dict:
        d = dict(row)
        d.pop("vec", None)
        try:
            d["meta"] = json.loads(d.get("meta") or "{}")
        except Exception:
            d["meta"] = {}
        d["tags"] = [t for t in (d.get("tags") or "").split(",") if t]
        d["due"] = d.get("due") or ""
        return d

    def _index(self, c, eid: int, title: str, body: str, tags: str) -> None:
        c.execute("DELETE FROM entries_fts WHERE rowid=?", (eid,))
        c.execute(
            "INSERT INTO entries_fts(rowid, title_tok, body_tok, tags_tok) VALUES (?,?,?,?)",
            (eid, " ".join(_tokens(title)), " ".join(_tokens(body)),
             " ".join(_tokens(tags))))

    # ---- CRUD ----
    def add(self, title: str, body: str = "", *, kind: str = "note",
            tags=None, confidence: float = 0.6, source: str = "manual",
            meta: Optional[dict] = None, lines: Optional[Iterable[int]] = None) -> int:
        title = (str(title or "").strip() or (str(body or "").strip()[:40] or "未命名"))
        body = str(body or "")
        tags_s = _split_tags(tags)
        meta_s = json.dumps(meta or {}, ensure_ascii=False)
        vec = embed(title + "\n" + body + "\n" + tags_s)
        ts = now_iso()
        with self.lock, self._tx() as c:
            cur = c.execute(
                "INSERT INTO entries(title, body, kind, tags, confidence, source, "
                "meta, vec, created, updated, due) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (title, body, str(kind or "note"), tags_s,
                 max(0.0, min(1.0, float(confidence))), str(source or ""),
                 meta_s, _pack(vec), ts, ts, ts))
            eid = int(cur.lastrowid)
            self._index(c, eid, title, body, tags_s)
            return eid

    def get(self, eid: int) -> Optional[dict]:
        with self.lock, self._tx() as c:
            row = c.execute("SELECT * FROM entries WHERE id=?", (int(eid),)).fetchone()
            if not row:
                return None
            d = self._row(row)
            d["revisions"] = [dict(r) for r in c.execute(
                "SELECT revision, ts, title, body, tags, confidence, reason FROM revisions "
                "WHERE entry_id=? ORDER BY revision DESC LIMIT 20", (int(eid),)).fetchall()]
            d["links"] = [dict(r) for r in c.execute(
                "SELECT dst AS id, rel FROM links WHERE src=?", (int(eid),)).fetchall()]
            return d

    def update(self, eid: int, *, title: Optional[str] = None,
               body: Optional[str] = None, tags=None, kind: Optional[str] = None,
               confidence: Optional[float] = None, meta: Optional[dict] = None,
               reason: str = "") -> bool:
        with self.lock, self._tx() as c:
            row = c.execute("SELECT * FROM entries WHERE id=?", (int(eid),)).fetchone()
            if not row:
                return False
            old = dict(row)
            new_title = old["title"] if title is None else (str(title).strip() or old["title"])
            new_body = old["body"] if body is None else str(body)
            new_kind = old["kind"] if kind is None else str(kind or "note")
            new_tags = old["tags"] if tags is None else _split_tags(tags)
            new_conf = (float(old["confidence"]) if confidence is None
                        else max(0.0, min(1.0, float(confidence))))
            new_meta = (old["meta"] if meta is None
                        else json.dumps(meta, ensure_ascii=False))
            c.execute(
                "INSERT INTO revisions(entry_id, revision, ts, title, body, tags, "
                "confidence, reason) VALUES (?,?,?,?,?,?,?,?)",
                (int(eid), int(old["revision"]), now_iso(), old["title"], old["body"],
                 old["tags"], old["confidence"], str(reason or "")))
            rev = int(old["revision"]) + 1
            vec = embed(new_title + "\n" + new_body + "\n" + new_tags)
            c.execute(
                "UPDATE entries SET title=?, body=?, kind=?, tags=?, confidence=?, "
                "meta=?, vec=?, updated=?, revision=? WHERE id=?",
                (new_title, new_body, new_kind, new_tags, new_conf, new_meta,
                 _pack(vec), now_iso(), rev, int(eid)))
            self._index(c, int(eid), new_title, new_body, new_tags)
            return True

    def archive(self, eid: int, on: bool = True) -> bool:
        with self.lock, self._tx() as c:
            cur = c.execute("UPDATE entries SET archived=?, updated=? WHERE id=?",
                            (1 if on else 0, now_iso(), int(eid)))
            return cur.rowcount > 0

    def delete(self, eid: int) -> bool:
        with self.lock, self._tx() as c:
            cur = c.execute("DELETE FROM entries WHERE id=?", (int(eid),))
            c.execute("DELETE FROM entries_fts WHERE rowid=?", (int(eid),))
            c.execute("DELETE FROM links WHERE src=? OR dst=?", (int(eid), int(eid)))
            return cur.rowcount > 0

    # ---- 关联（知识图谱边） ----
    def link(self, src: int, dst: int, rel: str = "related") -> bool:
        if int(src) == int(dst):
            return False
        with self.lock, self._tx() as c:
            try:
                c.execute("INSERT OR IGNORE INTO links(src, dst, rel, created) VALUES (?,?,?,?)",
                          (int(src), int(dst), str(rel or "related"), now_iso()))
            except Exception:
                return False
            return True

    def unlink(self, src: int, dst: int, rel: Optional[str] = None) -> bool:
        with self.lock, self._tx() as c:
            if rel:
                cur = c.execute("DELETE FROM links WHERE src=? AND dst=? AND rel=?",
                                (int(src), int(dst), str(rel)))
            else:
                cur = c.execute("DELETE FROM links WHERE src=? AND dst=?",
                                (int(src), int(dst)))
            return cur.rowcount > 0

    def related(self, eid: int, limit: int = 6) -> list:
        """先走显式链接，再按向量相似度补足。"""
        out, seen = [], {int(eid)}
        with self.lock, self._tx() as c:
            for r in c.execute("SELECT dst AS id, rel FROM links WHERE src=?", (int(eid),)):
                if r["id"] in seen:
                    continue
                row = c.execute("SELECT * FROM entries WHERE id=?", (r["id"],)).fetchone()
                if row and not row["archived"]:
                    d = self._row(row)
                    d["rel"] = r["rel"]
                    d["score"] = 1.0
                    out.append(d)
                    seen.add(r["id"])
            if len(out) < limit:
                base = c.execute("SELECT vec FROM entries WHERE id=?", (int(eid),)).fetchone()
                if base and base["vec"]:
                    bv = _unpack(base["vec"])
                    rows = c.execute("SELECT * FROM entries WHERE archived=0").fetchall()
                    scored = []
                    for row in rows:
                        if row["id"] in seen:
                            continue
                        sc = _cosine(bv, _unpack(row["vec"]))
                        if sc > 0.25:
                            scored.append((sc, row))
                    scored.sort(key=lambda x: x[0], reverse=True)
                    for sc, row in scored[:max(0, limit - len(out))]:
                        d = self._row(row)
                        d["rel"] = "semantic"
                        d["score"] = round(sc, 3)
                        out.append(d)
        return out[:limit]

    # ---- 混合检索 ----
    def search(self, query: str = "", *, tag: str = "", kind: str = "",
               limit: int = 10, include_archived: bool = False) -> list:
        q = str(query or "").strip()
        with self.lock, self._tx() as c:
            rows, rank = [], {}
            if q:
                toks = _tokens(q)[:12]
                if toks:
                    match = " AND ".join('"%s"' % t.replace('"', '""') for t in toks)
                    try:
                        cur = c.execute(
                            "SELECT e.*, bm25(entries_fts) AS rank FROM entries_fts "
                            "JOIN entries e ON e.id = entries_fts.rowid "
                            "WHERE entries_fts MATCH ?", (match,))
                        for r in cur.fetchall():
                            rows.append(r)
                            rank[r["id"]] = float(r["rank"] or 0.0)
                    except sqlite3.OperationalError:
                        rows = []
                if not rows:
                    like = "%" + q[:30] + "%"
                    for r in c.execute(
                            "SELECT e.* FROM entries e WHERE e.title LIKE ? OR "
                            "e.body LIKE ? OR e.tags LIKE ?", (like, like, like)):
                        rows.append(r)
                        rank[r["id"]] = -0.5
            if not rows:
                rows = c.execute("SELECT e.* FROM entries e").fetchall()
                rank = {r["id"]: -10.0 for r in rows}
        qv = embed(q) if q else None
        out = []
        for row in rows:
            if (not include_archived) and row["archived"]:
                continue
            if kind and row["kind"] != kind:
                continue
            if tag and tag not in [x for x in (row["tags"] or "").split(",")]:
                continue
            d = self._row(row)
            rel = rank.get(row["id"], -10.0)
            rel_norm = rel / (rel + 1.0) if rel > 0 else 0.0
            cos = _cosine(qv, _unpack(row["vec"])) if qv else 0.0
            exact = 1.0 if (q and q.lower() in d["title"].lower()) else 0.0
            score = 0.55 * rel_norm + 0.35 * max(0.0, cos) + 0.08 * exact + 0.02 * d["confidence"]
            if not q:
                score = 1.0
            d["score"] = round(score, 4)
            out.append(d)
        out.sort(key=lambda x: x["score"], reverse=True)
        return out[:int(limit or 10)]

    # ---- 复习（SM-2 简化版） ----
    def due_reviews(self, now: Optional[str] = None, limit: int = 50) -> list:
        now = now or now_iso()
        with self.lock, self._tx() as c:
            rows = c.execute(
                "SELECT * FROM entries WHERE archived=0 AND (due='' OR due<=?) "
                "ORDER BY due LIMIT ?", (now, int(limit))).fetchall()
        return [self._row(r) for r in rows]

    def review(self, eid: int, quality: int, note: str = "") -> Optional[dict]:
        """quality 0-5：<3 记为忘了（10 分钟后重来），>=3 按间隔递增。"""
        q = max(0, min(5, int(quality)))
        with self.lock, self._tx() as c:
            row = c.execute("SELECT * FROM entries WHERE id=?", (int(eid),)).fetchone()
            if not row:
                return None
            ease = float(row["ease"] or 2.5)
            interval = float(row["interval"] or 0)
            if q < 3:
                interval = 0
                ease = max(1.3, ease - 0.2)
                due = (datetime.now(timezone(timedelta(hours=8))) +
                       timedelta(minutes=10)).isoformat(timespec="seconds")
            else:
                if interval < 1:
                    interval = 1
                elif interval < 6:
                    interval = 6
                else:
                    interval = interval * ease
                ease = max(1.3, ease + (0.1 - (5 - q) * 0.08))
                due = (datetime.now(timezone(timedelta(hours=8))) +
                       timedelta(days=interval)).isoformat(timespec="seconds")
            c.execute("UPDATE entries SET ease=?, interval=?, due=?, updated=? WHERE id=?",
                      (ease, interval, due, now_iso(), int(eid)))
            c.execute("INSERT INTO reviews(entry_id, ts, quality, ease, interval, "
                      "next_due, note) VALUES (?,?,?,?,?,?,?)",
                      (int(eid), now_iso(), q, ease, interval, due, str(note or "")))
            return {"id": int(eid), "quality": q, "ease": round(ease, 2),
                    "interval": round(interval, 2), "due": due}

    # ---- 统计 / 标签 / 导出导入 ----
    def tags(self) -> list:
        with self.lock, self._tx() as c:
            rows = c.execute("SELECT tags FROM entries WHERE archived=0").fetchall()
        counts = {}
        for r in rows:
            for t in (r["tags"] or "").split(","):
                if t:
                    counts[t] = counts.get(t, 0) + 1
        return [{"tag": k, "count": v} for k, v in
                sorted(counts.items(), key=lambda x: -x[1])]

    def stats(self) -> dict:
        with self.lock, self._tx() as c:
            total = c.execute("SELECT COUNT(*) FROM entries WHERE archived=0").fetchone()[0]
            archived = c.execute("SELECT COUNT(*) FROM entries WHERE archived=1").fetchone()[0]
            due = c.execute("SELECT COUNT(*) FROM entries WHERE archived=0 AND "
                            "(due='' OR due<=?)", (now_iso(),)).fetchone()[0]
            links = c.execute("SELECT COUNT(*) FROM links").fetchone()[0]
            revs = c.execute("SELECT COUNT(*) FROM revisions").fetchone()[0]
            kinds = {r[0]: r[1] for r in c.execute(
                "SELECT kind, COUNT(*) FROM entries WHERE archived=0 GROUP BY kind")}
        return {"total": int(total), "archived": int(archived), "due": int(due),
                "links": int(links), "revisions": int(revs), "kinds": kinds,
                "path": str(self.path)}

    def export_markdown(self, path: Optional[str | Path] = None) -> str:
        path = Path(path) if path else (ROOT / "reports" / "knowledge.md")
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = ["# sollus知识库导出", "", "导出时间：%s" % now_iso(), ""]
        with self.lock, self._tx() as c:
            rows = c.execute("SELECT * FROM entries WHERE archived=0 ORDER BY updated DESC").fetchall()
        for r in rows:
            d = self._row(r)
            lines.append("## %s" % d["title"])
            lines.append("")
            lines.append("> 类型：%s · 标签：%s · 置信度：%.2f · 更新：%s" % (
                d["kind"], "、".join(d["tags"]) or "无", d["confidence"], d["updated"]))
            lines.append("")
            lines.append(d["body"] or "（空）")
            lines.append("")
        path.write_text("\n".join(lines), encoding="utf-8")
        return str(path)

    def export_json(self, path: Optional[str | Path] = None) -> str:
        path = Path(path) if path else (ROOT / "reports" / "knowledge.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.lock, self._tx() as c:
            rows = c.execute("SELECT * FROM entries WHERE archived=0").fetchall()
        items = [self._row(r) for r in rows]
        path.write_text(json.dumps({"exported": now_iso(), "entries": items},
                                   ensure_ascii=False, indent=1), encoding="utf-8")
        return str(path)

    def import_json(self, path: str | Path) -> int:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        items = raw.get("entries", raw) if isinstance(raw, dict) else raw
        n = 0
        for it in items or []:
            if not isinstance(it, dict) or not (it.get("title") or it.get("body")):
                continue
            self.add(it.get("title", ""), it.get("body", ""),
                     kind=it.get("kind", "note"), tags=it.get("tags", []),
                     confidence=it.get("confidence", 0.6),
                     source="import:%s" % Path(path).name,
                     meta=it.get("meta") if isinstance(it.get("meta"), dict) else {})
            n += 1
        return n

    def remember_text(self, text: str, *, kind: str = "note", tags=None,
                      source: str = "chat") -> int:
        """从一段自然语言/对话里存一条：首行做标题，其余做正文。"""
        raw = str(text or "").strip()
        if not raw:
            raise ValueError("内容为空")
        lines = [l.strip() for l in raw.splitlines() if l.strip()]
        title = lines[0][:48]
        body = "\n".join(lines[1:]) if len(lines) > 1 else raw
        return self.add(title, body, kind=kind, tags=tags, source=source)


_DEFAULT_KB: Optional[KnowledgeBase] = None
_KB_LOCK = threading.Lock()


def default_kb() -> KnowledgeBase:
    global _DEFAULT_KB
    with _KB_LOCK:
        if _DEFAULT_KB is None:
            _DEFAULT_KB = KnowledgeBase()
        return _DEFAULT_KB
