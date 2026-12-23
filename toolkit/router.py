# -*- coding: utf-8 -*-
"""规则/关键词路由：零延迟、零 AI、零外网。

对应开发目标文档 2 / 3.5 / 8 节。评分 = 关键词命中数*2 + 最长匹配长度/4
+ 参数槽位可解析性加分；超过阈值直接执行，未命中才（可选）交给 LLM。
"""
from __future__ import annotations

import re
from typing import Callable, Dict, Optional

from .registry import Result, RouteMatch, ToolRegistry, ToolSpec

THRESHOLD = 2.0

_QUOTED = re.compile(r'"([^"\n]+)"|\'([^\'\n]+)\'|「([^」\n]+)」')
_WIN_PATH = re.compile(r'[A-Za-z]:[\\/][^\s"\'，。；]+')
_UNIX_PATH = re.compile(r'/[^\s"\'，。；]+')
_FILENAME = re.compile(r'[\w\u4e00-\u9fff.\-]+\.[A-Za-z0-9]{1,6}')


def extract_paths(text: str) -> list:
    """从自然语言里抽文件路径：引号内优先，其次绝对/相对路径与带扩展名文件名。"""
    out = []
    for m in _QUOTED.finditer(text or ""):
        value = next((g for g in m.groups() if g), "")
        if value.strip():
            out.append(value.strip())
    for rx in (_WIN_PATH, _UNIX_PATH, _FILENAME):
        for m in rx.finditer(text or ""):
            v = m.group(0)
            if v not in out:
                out.append(v)
    return out


# ---- 各工具的槽位解析器 -------------------------------------------------
def _ports_params(text, spec, matched):
    return {}


def _center_params(text, spec, matched):
    mapping = [
        ("ports", ("端口", "监听")),
        ("connections", ("连接", "外联")),
        ("devices", ("设备", "局域网")),
        ("alerts", ("告警", "风险")),
        ("baseline", ("基线", "配置检查")),
    ]
    for section, keys in mapping:
        if any(k in text for k in keys):
            return {"section": section}
    return {}


def _encode_params(text, spec, matched):
    low = text.lower()
    codec = "base64"
    for name, keys in (("base64", ("base64",)), ("hex", ("hex", "16进制", "十六进制")),
                       ("url", ("urlencode", "url编码", "url"))):
        if any(k in low for k in keys):
            codec = name
            break
    decode = any(k in low for k in ("解码", "解密", "还原", "decode", "-d"))
    payload = text
    # 去掉触发词、编码名、动作词，留下待处理内容
    for token in [matched or "", "base64", "hex", "url", "16进制", "十六进制",
                  "编码", "解码", "解密", "还原", "encode", "decode", "-d",
                  "帮我", "请", "一下", "把"]:
        if token:
            payload = payload.replace(token, " ")
    payload = re.sub(r"[\s:：,，。；;]+", " ", payload).strip()
    if not payload:
        return None
    return {"codec": codec, "op": "decode" if decode else "encode", "text": payload}


_PASSWORD = re.compile(r'(?:密码|口令|password)\s*[：:\s]\s*([^\s，。；,;]+)', re.I)


def _password_of(text: str) -> str:
    m = _PASSWORD.search(text or "")
    if not m:
        return ""
    return m.group(1).strip().strip('"\'「」')


def _extract_params(text, spec, matched):
    paths = extract_paths(text)
    if not paths:
        return None
    out = {"path": paths[0]}
    pwd = _password_of(text)
    if pwd:
        out["password"] = pwd
    return out


def _stego_hide_params(text, spec, matched):
    paths = extract_paths(text)
    if len(paths) < 2:
        return None
    # 默认句式「把 <payload> 藏进 <carrier>」：第一个是被藏的文件，第二个是载体
    payload, carrier = paths[0], paths[1]
    low = (text or "").lower()
    method = "lsb"
    if any(k in low for k in ("文本块", "chunk", "itxt", "text块")):
        method = "chunk"
    elif any(k in low for k in ("尾部", "附加", "图种", "tail")):
        method = "tail"
    return {"carrier": carrier, "payload": payload, "method": method,
            "password": _password_of(text), "out": ""}


def _stego_detect_params(text, spec, matched):
    paths = extract_paths(text)
    return {"path": paths[0]} if paths else None


def _toolbox_params(text, spec, matched):
    for section, keys in (("stego", ("隐写", "藏文件", "提取")),
                          ("encode", ("编码", "解码", "base64", "hex")),
                          ("files", ("魔数", "哈希", "文件识别")),
                          ("audit", ("审计",))):
        if any(k in text for k in keys):
            return {"section": section}
    return {}


_KB_ADD_TRIGGERS = ("记到知识库", "写入知识库", "存到知识库", "记入知识库", "加到知识库",
                    "记一下笔记", "记笔记", "学到一条", "帮我", "请", "一下")
_KB_SEARCH_TRIGGERS = ("知识库搜索", "知识检索", "查知识", "搜知识", "知识库里", "笔记里",
                       "找知识", "知识库", "帮我", "请", "搜一下", "查一下")
_KB_TAG = re.compile(r"#([\w\u4e00-\u9fff-]+)")
_KB_REVIEW = re.compile(r"#\s*(\d+)")


def _kb_add_params(text, spec, matched):
    payload = text or ""
    for t in sorted(_KB_ADD_TRIGGERS, key=len, reverse=True):
        payload = payload.replace(t, " ")
    tags = " ".join(_KB_TAG.findall(payload))
    payload = _KB_TAG.sub("", payload)
    payload = payload.strip().strip("：:，,。;； ")
    if not payload:
        return None
    out = {"text": payload, "tags": tags, "kind": "note"}
    low = (text or "").lower()
    if "命令" in text or "command" in low:
        out["kind"] = "command"
    elif "术语" in text:
        out["kind"] = "term"
    elif any(k in text for k in ("做法", "步骤", "howto")):
        out["kind"] = "howto"
    elif "资料" in text or "参考" in text:
        out["kind"] = "reference"
    return out


def _kb_search_params(text, spec, matched):
    payload = text or ""
    for t in sorted(_KB_SEARCH_TRIGGERS, key=len, reverse=True):
        payload = payload.replace(t, " ")
    payload = re.sub(r"[\s:：,，。；;?？]+", " ", payload).strip()
    return {"query": payload, "limit": 8}


def _kb_review_params(text, spec, matched):
    m = _KB_REVIEW.search(text or "")
    if not m:
        return None
    quality = 3
    if "忘了" in text:
        quality = 1
    elif "模糊" in text:
        quality = 3
    elif any(k in text for k in ("会了", "记住了", "熟练")):
        quality = 5
    return {"id": int(m.group(1)), "quality": quality}


_EXTRACTORS: Dict[str, Callable[[str, ToolSpec, str], Optional[dict]]] = {
    "check_ports": _ports_params,
    "security_center": _center_params,
    "encode_text": _encode_params,
    "stego_extract": _extract_params,
    "stego_hide": _stego_hide_params,
    "stego_detect": _stego_detect_params,
    "toolbox": _toolbox_params,
    "kb_add": _kb_add_params,
    "kb_search": _kb_search_params,
    "kb_review": _kb_review_params,
}


class Router:
    def __init__(self, registry: ToolRegistry):
        self.registry = registry

    def route(self, text: str) -> Optional[RouteMatch]:
        if not text or not text.strip():
            return None
        low = text.lower()
        best = None
        best_score = 0.0
        for spec in self.registry.all():
            hits, longest = 0, 0
            matched = ""
            for phrase in list(spec.keywords) + list(spec.intents):
                if phrase and phrase.lower() in low:
                    hits += 1
                    if len(phrase) > longest:
                        longest, matched = len(phrase), phrase
            if not hits:
                continue
            score = hits * 2.0 + longest / 4.0
            extractor = spec.extractor or _EXTRACTORS.get(spec.name)
            params = {}
            if extractor is not None:
                try:
                    parsed = extractor(text, spec, matched)
                except Exception:
                    parsed = None
                if parsed is None and _has_required(spec):
                    score -= 0.5  # 槽位没解析出来，降权但不淘汰（便于给出可读错误）
                params = parsed or {}
                if parsed:
                    score += 1.0
            if score > best_score:
                best_score = score
                best = RouteMatch(tool=spec.name, params=params,
                                  score=round(score, 2), source="rule",
                                  matched=matched)
        return best if best and best_score >= THRESHOLD else None

    def execute(self, text: str, *, confirm: bool = False, audit=None,
                source: str = "rule", ctx=None) -> Result:
        match = self.route(text)
        if match is None:
            return Result.fail("router", "未命中任何工具，试试「查端口 / 安全中心 / base64 你好 / 提取 图片」",
                               "no_route")
        try:
            return self.registry.call(match.tool, match.params, confirm=confirm,
                                      audit=audit, source=source, ctx=ctx)
        except Exception as e:
            return Result.fail(match.tool, "路由执行失败：%s" % e, "route_error")


def _has_required(spec: ToolSpec) -> bool:
    return any(bool(r.get("required")) for r in spec.params.values())
