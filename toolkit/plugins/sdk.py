# -*- coding: utf-8 -*-
"""插件契约：manifest 规范与 Plugin 基类。"""
from __future__ import annotations

from typing import Optional

PERMISSIONS = ("safe", "normal", "danger")
REQUIRED_FIELDS = ("name", "version", "intents", "params", "permission")


def validate_manifest(m: dict) -> tuple[bool, list]:
    """校验 manifest；返回 (是否通过, 错误列表)。失败插件必须隔离，不影响主程序。"""
    errors = []
    if not isinstance(m, dict):
        return False, ["manifest 不是对象"]
    for field in REQUIRED_FIELDS:
        if field not in m:
            errors.append("缺少字段：%s" % field)
    if "permission" in m and m["permission"] not in PERMISSIONS:
        errors.append("permission 必须是 safe/normal/danger")
    if "params" in m and not isinstance(m["params"], dict):
        errors.append("params 必须是对象")
    if "version" in m and not str(m["version"]).strip():
        errors.append("version 不能为空")
    return (not errors), errors


class Plugin:
    """第三方插件基类。实现 run(params, ctx) -> dict / Result；可选 dry_run()。"""

    name = ""
    version = "0.1.0"
    description = ""

    def __init__(self, manifest: Optional[dict] = None):
        self.manifest = manifest or {}

    def run(self, params: dict, ctx=None):
        raise NotImplementedError("插件必须实现 run(params, ctx)")

    def dry_run(self, params: dict, ctx=None):
        return {"dry_run": True, "plugin": self.name,
                "message": "dry-run：插件 %s（未执行）" % self.name}
