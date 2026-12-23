# -*- coding: utf-8 -*-
"""security_messages —— sollus说出口的网络风险 / 安全警告日志模块。

她（桌宠）说给用户听的网络风险内容、安全警告等，统一由本模块归档到程序目录下的
security_messages.log（可读文本，一行一条）：

    [2026-12-21 22:05:11] [高危] [安全中心] 高危端口暴露到全网 — 高危服务 445(SMB) 监听 0.0.0.0:445
    [2026-12-21 22:05:11] [警告] [sollus] ⚠ 高危端口暴露到全网：……

- record_speech(text): 她说的话里带风险/警告才记；普通聊天不记。
- record_alert(alert): 安全中心的 alert dict（title/message/severity/ts）直接记。
- recent(n): 读最近 n 条。
自动去重：3 分钟内相同或互相包含的消息只记一次。
永不抛异常，不影响桌宠主流程。
"""
from __future__ import annotations

import os
import re
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
LOG_FILE = os.path.join(ROOT, "security_messages.log")
DEDUP_WINDOW = 180.0
MAX_LEN = 500

# 明显属于网络风险/安全警告的词
_STRONG_RISK_WORDS = (
    "高危", "高危暴露", "暴露到全网", "异常外联", "异常连接", "可疑连接",
    "端口暴露", "木马", "病毒", "后门", "勒索", "入侵", "嗅探", "中间人",
    "dns劫持", "dns 劫持", "弱口令", "安全告警", "安全警告", "风险提示",
    "端口扫描", "被攻击", "网络攻击", "漏洞", "疑似中毒",
)
# 「风险」单独出现时，还需要同时出现网络/安全相关词才算
_NET_CONTEXT = ("端口", "网络", "连接", "外联", "安全", "漏洞", "监听", "流量",
                "ip", "地址", "设备", "防火墙")

_RECENT = []  # [(ts, norm)]，进程内去重用


def _norm(text):
    s = re.sub(r"\s+", "", str(text or ""))
    s = re.sub(r"[，。；：、！？!?,.;:\"“”'‘’（）()\[\]【】\-—_…·⚠]+", "", s)
    return s.lower()


def is_risk_text(text):
    """这句话是否在说网络风险 / 安全警告。"""
    t = str(text or "").lower()
    if not t.strip():
        return False
    if any(w in t for w in _STRONG_RISK_WORDS):
        return True
    if "风险" in t and any(w in t for w in _NET_CONTEXT):
        return True
    return False


def classify(text):
    """按词面严重程度分级：高危 / 警告 / 提示。"""
    t = str(text or "").lower()
    if any(w in t for w in ("高危", "严重", "木马", "病毒", "后门", "入侵",
                            "勒索", "被攻击", "漏洞", "暴露到全网")):
        return "高危"
    if any(w in t for w in ("警告", "告警", "异常", "可疑", "风险", "暴露", "监听")):
        return "警告"
    return "提示"


def _fmt_ts(ts=None):
    try:
        return time.strftime("%Y-%m-%d %H:%M:%S",
                             time.localtime(float(ts) if ts else time.time()))
    except Exception:
        return time.strftime("%Y-%m-%d %H:%M:%S")


def _seen(norm, now):
    """3 分钟内相同 / 互相包含（如「安全告警」与她说出口的那句）视为重复。"""
    global _RECENT
    if not norm:
        return False
    _RECENT = [(t, n) for (t, n) in _RECENT if now - t <= DEDUP_WINDOW]
    for _t, n in _RECENT:
        if not n:
            continue
        if norm == n:
            return True
        if len(norm) >= 8 and norm in n:
            return True
        if len(n) >= 8 and n in norm:
            return True
    return False


def _append(level, source, title, message, norm, ts=None, now=None):
    global _RECENT
    now = time.time() if now is None else now
    if _seen(norm, now):
        return False
    try:
        line = "[%s] [%s] [%s] %s%s\n" % (
            _fmt_ts(ts), level, source, ("%s — " % title) if title else "", message)
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line)
        _RECENT.append((now, norm))
        _RECENT = _RECENT[-200:]
        return True
    except Exception:
        return False


def record_speech(text, source="sollus", ts=None):
    """记录她说出口的网络风险/警告；不是风险内容返回 False。"""
    raw = " ".join(str(text or "").split()).strip()
    if not raw or not is_risk_text(raw):
        return False
    raw = raw[:MAX_LEN]
    now = time.time()
    return _append(classify(raw), source, "", raw, _norm(raw),
                   ts=ts if ts is not None else now, now=now)


def _parse_iso_ts(v):
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v or "").strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return time.mktime(time.strptime(s[:19], fmt))
        except Exception:
            pass
    return None


def record_alert(alert, source="安全中心"):
    """把安全中心的一条 alert dict 记入安全消息日志（带原始标题）。"""
    try:
        if not isinstance(alert, dict) or not alert:
            return False
        title = " ".join(str(alert.get("title") or "安全告警").split())[:80]
        msg = " ".join(str(alert.get("message") or title).split())[:MAX_LEN]
        sev = str(alert.get("severity") or "").lower()
        level = {"high": "高危", "medium": "警告", "low": "提示"}.get(sev) or classify(msg)
        now = time.time()
        ts = _parse_iso_ts(alert.get("ts")) or now
        norm = _norm(title + msg)
        return _append(level, source, title, msg, norm, ts=ts, now=now)
    except Exception:
        return False


def recent(n=20):
    """返回最近 n 行日志文本（文件不存在返回空列表）。"""
    try:
        with open(LOG_FILE, "r", encoding="utf-8", errors="ignore") as f:
            lines = [ln.rstrip("\r\n") for ln in f if ln.strip()]
        return lines[-max(1, int(n)):]
    except Exception:
        return []
