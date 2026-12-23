# -*- coding: utf-8 -*-
"""工具注册表：统一 Tool Schema + 参数校验 + 权限分级 + 结果信封。

对应开发目标文档 2 / 3.5 / 4 节。菜单 / 关键词 / AI / CLI 四条路径共用同一契约。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

PERMISSIONS = ("safe", "normal", "danger")
RESERVED_PARAMS = {"dry_run"}  # 所有工具/插件通用，handler 可选消费


class SchemaError(ValueError):
    """参数不符合工具 Schema。"""


class PermissionDenied(Exception):
    """权限不足或目标超出授权范围。"""


class ConfirmationRequired(Exception):
    """需要二次确认；异常对象携带工具规格与待执行参数。"""

    def __init__(self, spec: "ToolSpec", params: dict, reason: str = ""):
        self.spec = spec
        self.params = params
        self.reason = reason
        super().__init__("%s 需二次确认：%s" % (spec.name, reason or spec.description))


@dataclass
class Result:
    ok: bool
    tool: str = ""
    data: Any = None
    message: str = ""
    artifacts: List[str] = field(default_factory=list)
    error: str = ""

    def to_dict(self) -> dict:
        return {"ok": self.ok, "tool": self.tool, "data": self.data,
                "message": self.message, "artifacts": list(self.artifacts),
                "error": self.error}

    @classmethod
    def fail(cls, tool: str, message: str, error: str = "") -> "Result":
        return cls(ok=False, tool=tool, data=None, message=message,
                   error=error or message)


@dataclass
class RouteMatch:
    """关键词路由命中结果（source=rule，无 AI）。"""
    tool: str
    params: dict = field(default_factory=dict)
    score: float = 0.0
    source: str = "rule"
    matched: str = ""

    def to_dict(self) -> dict:
        return {"tool": self.tool, "params": self.params, "score": self.score,
                "source": self.source, "matched": self.matched}


@dataclass
class ToolSpec:
    name: str
    description: str = ""
    intents: List[str] = field(default_factory=list)
    keywords: List[str] = field(default_factory=list)
    params: Dict[str, dict] = field(default_factory=dict)
    permission: str = "safe"
    confirm: bool = False
    side_effects: List[str] = field(default_factory=list)
    examples: List[str] = field(default_factory=list)
    handler: Optional[Callable] = field(default=None, repr=False)
    extractor: Optional[Callable] = field(default=None, repr=False)

    def __post_init__(self):
        if self.permission not in PERMISSIONS:
            raise ValueError("未知权限级别: %s" % self.permission)

    def schema(self) -> dict:
        return {
            "name": self.name, "description": self.description,
            "intents": list(self.intents), "keywords": list(self.keywords),
            "params": self.params, "permission": self.permission,
            "confirm": self.confirm, "side_effects": list(self.side_effects),
            "examples": list(self.examples),
        }

    def validate(self, params: Optional[dict]) -> dict:
        """校验并按默认值补全参数；失败抛 SchemaError。"""
        raw = dict(params or {})
        unknown = set(raw) - set(self.params) - RESERVED_PARAMS
        if unknown:
            raise SchemaError("未知参数: %s" % ", ".join(sorted(unknown)))
        out = {}
        for name, rule in self.params.items():
            typ = rule.get("type", "string")
            if name in raw:
                value = raw[name]
            elif "default" in rule:
                value = rule["default"]
            elif rule.get("required", False):
                raise SchemaError("缺少必填参数: %s" % name)
            else:
                continue
            value = _coerce(name, value, typ)
            choices = rule.get("choices")
            if choices and value not in choices:
                raise SchemaError("%s 必须是 %s 之一" % (name, "/".join(map(str, choices))))
            if "min" in rule and value is not None and float(value) < rule["min"]:
                raise SchemaError("%s 不能小于 %s" % (name, rule["min"]))
            if "max" in rule and value is not None and float(value) > rule["max"]:
                raise SchemaError("%s 不能大于 %s" % (name, rule["max"]))
            out[name] = value
        if "dry_run" in raw:
            out["dry_run"] = _coerce("dry_run", raw["dry_run"], "bool")
        return out


def _coerce(name: str, value: Any, typ: str) -> Any:
    if typ in ("path", "string"):
        return str(value)
    if typ == "int":
        try:
            return int(value)
        except (TypeError, ValueError):
            raise SchemaError("%s 必须是整数" % name)
    if typ == "float":
        try:
            return float(value)
        except (TypeError, ValueError):
            raise SchemaError("%s 必须是数字" % name)
    if typ == "bool":
        if isinstance(value, bool):
            return value
        if str(value).lower() in ("1", "true", "yes", "on", "是"):
            return True
        if str(value).lower() in ("0", "false", "no", "off", "否"):
            return False
        raise SchemaError("%s 必须是布尔值" % name)
    if typ == "list":
        if isinstance(value, (list, tuple)):
            return list(value)
        return [x for x in str(value).replace(",", " ").split() if x]
    return value


class ToolRegistry:
    """注册表本体。thread-safe 读；注册一般在启动时完成。"""

    def __init__(self, *, strict_normal: bool = False):
        self._specs: Dict[str, ToolSpec] = {}
        self._remembered = set()
        self.strict_normal = strict_normal  # UI 可开启「normal 首次提示」

    def register(self, spec: ToolSpec | dict) -> ToolSpec:
        if isinstance(spec, dict):
            data = dict(spec)
            handler = data.pop("handler", None)
            extractor = data.pop("extractor", None)
            spec = ToolSpec(handler=handler, extractor=extractor, **data)
        if spec.name in self._specs:
            raise ValueError("工具已注册: %s" % spec.name)
        self._specs[spec.name] = spec
        return spec

    def unregister(self, name: str) -> None:
        self._specs.pop(name, None)
        self._remembered.discard(name)

    def get(self, name: str) -> ToolSpec:
        try:
            return self._specs[name]
        except KeyError:
            raise KeyError("未注册的工具: %s" % name)

    def has(self, name: str) -> bool:
        return name in self._specs

    def all(self) -> List[ToolSpec]:
        return list(self._specs.values())

    def schemas(self) -> List[dict]:
        return [s.schema() for s in self._specs.values()]

    def remember(self, name: str) -> None:
        """用户确认后记住 normal 权限工具，之后不再重复提示。"""
        self._remembered.add(name)

    def call(self, name: str, params: Optional[dict] = None, *,
             confirm: bool = False, source: str = "cli",
             audit=None, ctx: Optional[dict] = None) -> Result:
        spec = self.get(name)
        try:
            validated = spec.validate(params)
        except SchemaError as e:
            return Result.fail(name, str(e), "schema_error")

        if spec.permission == "danger" and not confirm:
            raise ConfirmationRequired(spec, validated,
                                       "危险操作必须二次确认（目标/参数/后果见详情）")
        if spec.confirm and not confirm:
            raise ConfirmationRequired(spec, validated)
        if (self.strict_normal and spec.permission == "normal"
                and name not in self._remembered and not confirm):
            raise ConfirmationRequired(spec, validated, "首次使用该工具需确认")

        if spec.handler is None:
            return Result.fail(name, "工具未绑定执行函数", "no_handler")

        run_ctx = dict(ctx or {})
        run_ctx["confirm"] = confirm  # handler 可读（danger 已在本方法前面校验）
        try:
            raw = spec.handler(validated, run_ctx)
        except Exception as e:
            result = Result.fail(name, "执行失败：%s" % e, "handler_error")
        else:
            if isinstance(raw, Result):
                result = raw
                result.tool = result.tool or name
            elif isinstance(raw, dict) and "ok" in raw:
                result = Result(**{k: raw[k] for k in Result.__dataclass_fields__ if k in raw})
                result.tool = result.tool or name
            else:
                result = Result(ok=True, tool=name, data=raw,
                                message=raw.get("message", "") if isinstance(raw, dict) else "")

        if audit is not None:
            try:
                audit.record(tool=name, params=validated, result=result,
                             source=source, ctx=ctx)
            except Exception:
                pass  # 审计失败不能反过来破坏主流程（审计本身另有健康告警）
        return result
