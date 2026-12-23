# -*- coding: utf-8 -*-
"""事件总线：统一事件信封、规则匹配、去重、抑制、关联、环形缓冲、告警生命周期。

对应开发目标文档 2 / 3.1 / 4 节。纯标准库实现，UI 线程只消费事件。
"""
from __future__ import annotations

import json
import re
import threading
import time
import uuid
from collections import defaultdict, deque
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

SEVERITIES = ("info", "low", "medium", "high", "critical")
_SEVERITY_RANK = {s: i for i, s in enumerate(SEVERITIES)}


def now_iso() -> str:
    """带 +08:00 的秒级 ISO 时间，便于人读与比对。"""
    return datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")


def _fmt(value, event: "Event") -> str:
    """把 {actor.name} 这类占位符替换成事件字段值。"""
    def repl(m):
        v = get_field(event, m.group(1))
        return "" if v is None else str(v)
    return re.sub(r"\{([\w.]+)\}", repl, str(value))


@dataclass
class Event:
    ts: str
    kind: str
    severity: str = "info"
    actor: dict = field(default_factory=dict)
    target: dict = field(default_factory=dict)
    data: dict = field(default_factory=dict)
    source: str = ""
    dedup_key: str = ""
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])

    def to_dict(self) -> dict:
        return asdict(self)

    def to_json(self) -> str:
        import json
        return json.dumps(self.to_dict(), ensure_ascii=False, default=str)


def make_event(kind: str, severity: str = "info", *, actor=None, target=None,
               data=None, source: str = "", dedup_key: str = "", ts: str = "",
               event_id: str = "") -> Event:
    if severity not in _SEVERITY_RANK:
        raise ValueError("未知 severity: %s" % severity)
    return Event(ts=ts or now_iso(), kind=kind, severity=severity,
                 actor=dict(actor or {}), target=dict(target or {}),
                 data=dict(data or {}), source=source, dedup_key=dedup_key,
                 id=event_id or uuid.uuid4().hex[:12])


def get_field(event: Event, path: str):
    """点号路径取值，兼容 Sigma 风格别名 proc.* -> actor.*。"""
    if path.startswith("proc."):
        path = "actor." + path[5:]
    cur = event.to_dict()
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


class Rule:
    """轻量 YAML/Sigma 风格规则：when 里写字段匹配，action 决定产出告警/事件。

    when 支持的键（值可为标量或列表）：
      kind / severity                    精确匹配
      <field>                            精确匹配
      <field>_in / <field>_not_in        成员判断
      <field>_gt / <field>_lt            数值比较
    支持别名：proc.name -> actor.name。
    """

    def __init__(self, rid: str, when: dict, *, title: str = "",
                 severity: str = "info", action: str = "alert",
                 dedup: int = 0, silence: int = 0, explain: str = ""):
        self.id = rid
        self.title = title or rid
        self.when = dict(when or {})
        self.severity = severity
        self.action = action
        self.dedup = int(dedup)
        self.silence = int(silence)
        self.explain = explain

    @classmethod
    def from_dict(cls, d: dict) -> "Rule":
        return cls(d.get("id", "RULE"), d.get("when", {}),
                   title=d.get("title", d.get("id", "RULE")),
                   severity=d.get("severity", "info"),
                   action=d.get("action", "alert"),
                   dedup=d.get("dedup", 0), silence=d.get("silence", 0),
                   explain=d.get("explain", ""))

    def matches(self, event: Event) -> bool:
        for key, want in self.when.items():
            if key == "kind":
                if event.kind != want:
                    return False
                continue
            if key == "severity":
                if event.severity != want:
                    return False
                continue
            field_name, op = key, "eq"
            for suffix, name in (("_not_in", "notin"), ("_notin", "notin"),
                                 ("_in", "in"), ("_gt", "gt"), ("_lt", "lt")):
                if key.endswith(suffix):
                    field_name = key[:-len(suffix)]
                    op = name
                    break
            if op in ("in", "notin"):
                actual = get_field(event, field_name)
                values = want if isinstance(want, (list, tuple)) else [want]
                if op == "in" and actual not in values:
                    return False
                if op == "notin" and actual in values:
                    return False
            elif op in ("gt", "lt"):
                actual = get_field(event, field_name)
                try:
                    ok = (float(actual) > float(want) if op == "gt"
                          else float(actual) < float(want))
                except (TypeError, ValueError):
                    ok = False
                if not ok:
                    return False
            else:
                if get_field(event, key) != want:
                    return False
        return True

    def describe(self, event: Event) -> str:
        return _fmt(self.explain or self.title, event)

    def to_dict(self) -> dict:
        return {"id": self.id, "title": self.title, "when": dict(self.when),
                "severity": self.severity, "action": self.action,
                "dedup": self.dedup, "silence": self.silence,
                "explain": self.explain}


class EventBus:
    """事件环缓冲 + 去重 + 抑制 + 关联 + 规则告警 + 生命周期。

    线程安全；扫描线程 emit，UI 线程调 recent()/drain() 消费。
    """

    def __init__(self, capacity: int = 50000, *, persist_path: Optional[str | Path] = None,
                 max_alerts: int = 500):
        self.capacity = capacity
        self._events = deque(maxlen=capacity)
        self._handlers = defaultdict(list)
        self._dedup = {}       # dedup_key -> [Event, expires_at]
        self._suppress = {}    # suppress_key -> expires_at
        self._corr = defaultdict(list)  # correlation_key -> [event id, ...]
        self._rules = []
        self._alerts = {}      # alert id -> alert dict
        self._pending = deque()
        self.lock = threading.RLock()
        self.persist_path = Path(persist_path) if persist_path else None
        self.max_alerts = int(max_alerts)
        self._alert_handlers = []
        self._rule_last_alert = {}   # rule id -> epoch of last raised alert
        self._load_alerts()
        self._seed_rule_last_alerts()

    def _seed_rule_last_alerts(self) -> None:
        """用已持久化告警初始化各规则的最近告警时间，避免重启后重复轰炸。"""
        with self.lock:
            for a in self._alerts.values():
                rid = a.get("rule")
                ts = a.get("ts")
                if not rid or not ts:
                    continue
                try:
                    epoch = datetime.fromisoformat(str(ts)).timestamp()
                except Exception:
                    continue
                if epoch > self._rule_last_alert.get(rid, 0):
                    self._rule_last_alert[rid] = epoch

    # ---- 订阅 / 规则 ----
    def subscribe(self, kinds, handler) -> None:
        kinds = [kinds] if isinstance(kinds, str) else list(kinds or ["*"])
        with self.lock:
            for k in kinds:
                self._handlers[k].append(handler)

    def add_rule(self, rule: Rule) -> None:
        with self.lock:
            self._rules.append(rule)

    def set_rules(self, rules) -> None:
        """整体替换规则集（YAML 重载时使用）。"""
        with self.lock:
            self._rules = list(rules)

    def rules(self) -> list:
        with self.lock:
            return list(self._rules)

    def add_alert_handler(self, handler) -> None:
        """新告警回调：handler(alert_dict)；在锁外调用。"""
        with self.lock:
            self._alert_handlers.append(handler)

    # ---- 告警持久化（跨进程/重启保留 ack/close 状态） ----
    def _load_alerts(self) -> None:
        if not self.persist_path:
            return
        try:
            raw = json.loads(self.persist_path.read_text(encoding="utf-8"))
            items = raw.get("alerts", []) if isinstance(raw, dict) else raw
            with self.lock:
                for a in items or []:
                    if isinstance(a, dict) and a.get("id"):
                        self._alerts[a["id"]] = a
                if len(self._alerts) > self.max_alerts:
                    keep = sorted(self._alerts.values(),
                                  key=lambda x: x.get("ts", ""))[-self.max_alerts:]
                    self._alerts = {a["id"]: a for a in keep}
        except Exception:
            pass

    def _save_alerts(self) -> None:
        if not self.persist_path:
            return
        try:
            with self.lock:
                items = sorted(self._alerts.values(),
                               key=lambda a: a.get("ts", ""))[-self.max_alerts:]
            self.persist_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.persist_path.with_suffix(self.persist_path.suffix + ".tmp")
            tmp.write_text(json.dumps({"alerts": items}, ensure_ascii=False, indent=1),
                           encoding="utf-8")
            tmp.replace(self.persist_path)
        except Exception:
            pass

    def suppress(self, key: str, seconds: float) -> None:
        with self.lock:
            self._suppress[key] = time.time() + max(0, seconds)

    # ---- 发射 ----
    def emit(self, event: Event, *, run_rules: bool = True):
        """返回落库的 Event（被抑制/去重合并时返回已有的那条）。"""
        with self.lock:
            now = time.time()
            skey = event.dedup_key or ("%s:%s" % (event.kind, event.id))
            if self._suppress.get(skey, 0) > now:
                return None

            if event.dedup_key:
                prev = self._dedup.get(event.dedup_key)
                if prev and prev[1] > now:
                    merged = prev[0]
                    merged.data["dedup_count"] = int(merged.data.get("dedup_count", 1)) + 1
                    merged.data["last_seen"] = event.ts
                    if _SEVERITY_RANK.get(event.severity, 0) > _SEVERITY_RANK.get(merged.severity, 0):
                        merged.severity = event.severity
                    return merged

            corr_key = event.data.get("correlation_key")
            if corr_key:
                related = self._corr[corr_key]
                event.data["related"] = list(related[-10:])
                related.append(event.id)
                if len(related) > 200:
                    del related[:-200]

            self._events.append(event)
            self._pending.append(event)
            if event.dedup_key:
                window = event.data.get("dedup_window", 300)
                self._dedup[event.dedup_key] = [event, now + float(window)]

            new_alerts = []
            if run_rules:
                for rule in self._rules:
                    if rule.matches(event):
                        a = self._raise_alert(rule, event)
                        if a is not None:
                            new_alerts.append(a)
                        if rule.silence:
                            self._suppress["rule:%s" % rule.id] = now + rule.silence

            handlers = list(self._handlers.get(event.kind, [])) + list(self._handlers.get("*", []))
            alert_handlers = list(self._alert_handlers)
        for handler in handlers:
            try:
                handler(event)
            except Exception:
                pass  # 单个订阅者异常不影响总线
        for alert in new_alerts:
            for ah in alert_handlers:
                try:
                    ah(alert)
                except Exception:
                    pass
        return event

    def _raise_alert(self, rule: Rule, event: Event) -> Optional[dict]:
        now = time.time()
        if rule.dedup > 0:
            last = self._rule_last_alert.get(rule.id, 0.0)
            if now - last < float(rule.dedup):
                return None
        aid = uuid.uuid4().hex[:10]
        alert = {
            "id": aid, "rule": rule.id, "title": rule.title,
            "severity": event.severity if rule.severity == "info" else rule.severity,
            "message": rule.describe(event), "status": "open",
            "event_id": event.id, "ts": now_iso(),
            "ack_at": None, "closed_at": None,
            "evidence": event.to_dict(),
        }
        self._alerts[aid] = alert
        self._rule_last_alert[rule.id] = now
        self._save_alerts()
        return alert

    # ---- 消费 ----
    def recent(self, limit: int = 100, kind: str = "", severity: str = "") -> list:
        with self.lock:
            items = list(reversed(self._events))
        out = []
        for e in items:
            if kind and e.kind != kind:
                continue
            if severity and e.severity != severity:
                continue
            out.append(e.to_dict())
            if len(out) >= limit:
                break
        return out

    def drain(self, limit: int = 200) -> list:
        """取出待消费事件（供 UI 定时拉取），返回事件字典列表。"""
        with self.lock:
            out = []
            while self._pending and len(out) < limit:
                out.append(self._pending.popleft().to_dict())
            return out

    def stats(self) -> dict:
        with self.lock:
            by_kind = defaultdict(int)
            by_sev = defaultdict(int)
            for e in self._events:
                by_kind[e.kind] += 1
                by_sev[e.severity] += 1
            return {"total": len(self._events),
                    "by_kind": dict(by_kind), "by_severity": dict(by_sev),
                    "rules": len(self._rules), "alerts": len(self._alerts)}

    # ---- 告警生命周期 ----
    def alerts(self, status: str = "") -> list:
        with self.lock:
            items = list(self._alerts.values())
        items.sort(key=lambda a: a["ts"], reverse=True)
        return [a for a in items if not status or a["status"] == status]

    def ack(self, alert_id: str) -> bool:
        with self.lock:
            a = self._alerts.get(alert_id)
            if not a or a["status"] != "open":
                return False
            a["status"] = "ack"
            a["ack_at"] = now_iso()
            self._save_alerts()
            return True

    def close(self, alert_id: str) -> bool:
        with self.lock:
            a = self._alerts.get(alert_id)
            if not a:
                return False
            a["status"] = "closed"
            a["closed_at"] = now_iso()
            self._save_alerts()
            return True

    def clear(self) -> None:
        with self.lock:
            self._events.clear()
            self._pending.clear()
            self._dedup.clear()
            self._corr.clear()
            self._alerts.clear()
            self._save_alerts()
