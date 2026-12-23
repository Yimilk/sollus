# -*- coding: utf-8 -*-
"""M6 AI 编排层（可选，非主力）：规则优先 → LLM 意图解析 → Schema 校验 → 回退。

对应开发文档 3.5。LLM 只是「自然语言 shell」的解析器；断网 / 无模型时
规则路由完全可用。所有解析来源写入审计（rule / llm / chat）。
"""
from __future__ import annotations

import json
import re
import threading
from typing import Callable, Optional

from .registry import Result, ToolRegistry
from .router import Router

_JSON_OBJ = re.compile(r"\{[\s\S]*\}")


class Orchestrator:
    def __init__(self, registry: ToolRegistry, *, llm: Optional[Callable[[str], str]] = None,
                 timeout: float = 8.0, router: Optional[Router] = None):
        self.registry = registry
        self.router = router or Router(registry)
        self.llm = llm
        self.timeout = float(timeout)

    def run(self, text: str, *, confirm: bool = False, audit=None,
            ctx=None) -> Result:
        """统一入口：规则命中直接跑；未命中才（可选）问 LLM；全程写审计。"""
        hit = self.router.route(text)
        if hit:
            return self._execute(hit.tool, self._fill_slots(hit, text),
                                 "rule", confirm, audit, ctx)

        if self.llm is not None:
            parsed = self._ask_llm(text)
            if parsed:
                name = str(parsed.get("tool") or "")
                params = parsed.get("params") or {}
                if self.registry.has(name) and isinstance(params, dict):
                    # Schema 校验交给 registry.call；失败返回可读错误而非回退聊天
                    return self._execute(name, params, "llm", confirm, audit, ctx)
        return Result.fail("orchestrator",
                           "未命中任何工具（规则与模型均未解析成功），可试试「查端口 / 记到知识库 / 藏文件」",
                           "no_route")

    def _fill_slots(self, hit, text: str) -> dict:
        """规则命中但缺少必填槽位时，把去掉触发词后的原文填给唯一的字符串参数。"""
        params = dict(hit.params or {})
        try:
            spec = self.registry.get(hit.tool)
        except KeyError:
            return params
        missing = [n for n, r in spec.params.items()
                   if r.get("required") and not str(params.get(n, "")).strip()]
        if len(missing) != 1:
            return params
        name = missing[0]
        if spec.params[name].get("type") not in ("string", "path"):
            return params
        payload = str(text or "")
        if hit.matched:
            payload = payload.replace(hit.matched, " ")
        payload = re.sub(r"[\s:：,，。；;]+", " ", payload).strip()
        if payload:
            params[name] = payload
        return params

    def _execute(self, name, params, source, confirm, audit, ctx):
        run_ctx = dict(ctx or {})
        run_ctx["parse_source"] = source
        try:
            return self.registry.call(name, params, confirm=confirm, audit=audit,
                                      source=source, ctx=run_ctx)
        except Exception as e:
            return Result.fail(name, "执行失败：%s" % e, "execute_error")

    def _ask_llm(self, text: str) -> Optional[dict]:
        """调用可注入的 LLM 函数；解析失败/异常/超时一律返回 None（回退）。"""
        out = {}
        error = []

        def work():
            try:
                out["text"] = self.llm(text)  # type: ignore[misc]
            except Exception as e:
                error.append(e)

        t = threading.Thread(target=work, daemon=True)
        t.start()
        t.join(self.timeout)
        if t.is_alive() or error or "text" not in out:
            return None
        return self._parse_json(str(out["text"]))

    @staticmethod
    def _parse_json(raw: str) -> Optional[dict]:
        raw = (raw or "").strip()
        m = _JSON_OBJ.search(raw)
        candidate = m.group(0) if m else raw
        try:
            data = json.loads(candidate)
        except Exception:
            return None
        if not isinstance(data, dict):
            return None
        return data
