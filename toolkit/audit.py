# -*- coding: utf-8 -*-
"""审计日志（JSONL）与证据包。

对应开发目标文档 2 / 3.2 / 5 节：所有工具调用、主动测试、文件读写、
知识库改动写审计；不可关闭；可导出。证据包供复盘与报告生成复用。
"""
from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Any, Optional

from .events import now_iso

BASE_DIR = Path(__file__).resolve().parent.parent


class AuditLog:
    def __init__(self, path: Optional[str | Path] = None, *, enabled: bool = True):
        self.path = Path(path) if path else BASE_DIR / "audit.jsonl"
        self.enabled = enabled
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def record(self, *, tool: str, params: Optional[dict] = None,
               result: Any = None, source: str = "cli",
               ctx: Optional[dict] = None) -> dict:
        """追加一条审计记录；返回写入的字典。永不抛异常给调用方。"""
        entry = {
            "ts": now_iso(),
            "id": uuid.uuid4().hex[:12],
            "tool": tool,
            "source": source,
            "params": _safe(params or {}),
            "ok": bool(getattr(result, "ok", True) if result is not None else True),
            "message": str(getattr(result, "message", "") or ""),
            "artifacts": list(getattr(result, "artifacts", []) or []),
        }
        c = ctx or {}
        for key in ("target", "actor", "permission", "scope", "confirm"):
            if key in c:
                entry[key] = _safe(c[key])
        if not self.enabled:
            return entry
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")
        return entry

    def note(self, action: str, **fields) -> dict:
        """记录非工具事件（演练会话开启、导出报告、知识库改动等）。"""
        entry = {"ts": now_iso(), "id": uuid.uuid4().hex[:12],
                 "tool": "audit", "source": "note", "action": action,
                 "params": _safe(fields)}
        if self.enabled:
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")
        return entry

    def read(self, limit: int = 100) -> list:
        if not self.path.exists():
            return []
        out = []
        with self.path.open("r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
        return out[-max(0, limit):]

    def export_evidence(self, name: str, *, events=None, alerts=None,
                        snapshot=None, extra=None) -> str:
        """生成可复盘的证据包（JSON），保存到 evidence/ 并返回路径。"""
        folder = BASE_DIR / "evidence"
        folder.mkdir(parents=True, exist_ok=True)
        safe = "".join(c for c in name if c not in '\\/:*?"<>|') or "evidence"
        stamp = time.strftime("%Y%m%d-%H%M%S")
        path = folder / ("%s-%s.json" % (safe, stamp))
        pack = {
            "schema": "yiluo-evidence/1",
            "created": now_iso(),
            "name": name,
            "events": list(events or []),
            "alerts": list(alerts or []),
            "snapshot": _safe(snapshot),
            "audit_tail": self.read(200),
            "extra": _safe(extra or {}),
        }
        path.write_text(json.dumps(pack, ensure_ascii=False, indent=2, default=str),
                        encoding="utf-8")
        self.note("export_evidence", path=str(path), name=name)
        return str(path)


def _safe(value):
    """把不可序列化对象降级成字符串，保证审计永远写得下去。"""
    try:
        json.dumps(value, ensure_ascii=False)
        return value
    except (TypeError, ValueError):
        if isinstance(value, dict):
            return {k: _safe(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [_safe(v) for v in value]
        return str(value)
