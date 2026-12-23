# -*- coding: utf-8 -*-
"""sollus · 桌面安全工具箱 —— 能力层包（M1 安全内核骨架）。

设计口径（见开发目标文档）：
  * 程序是主体，AI 只是可选的自然语言命令层；
  * 每个能力都有统一 Tool Schema，菜单 / 关键词 / AI / CLI 四条路径行为一致；
  * 权限分级 safe / normal / danger，danger 必须二次确认 + 审计；
  * 所有扫描、演练、隐写操作生成可复盘的证据包。

本包仅依赖标准库；psutil / PySide6 / Pillow 均为可选增强，缺失时核心仍可用。
"""
from .events import Event, EventBus, Rule, make_event
from .registry import (ToolRegistry, ToolSpec, Result, RouteMatch,
                       SchemaError, ConfirmationRequired, PermissionDenied)
from .audit import AuditLog
from .router import Router
from .tools import build_registry, get_center, get_audit
from . import security_center

__version__ = "0.1.0-m1"
__all__ = [
    "Event", "EventBus", "Rule", "make_event",
    "ToolRegistry", "ToolSpec", "Result", "RouteMatch",
    "SchemaError", "ConfirmationRequired", "PermissionDenied",
    "AuditLog", "Router", "security_center",
    "build_registry", "get_center", "get_audit",
]
