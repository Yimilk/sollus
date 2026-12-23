# -*- coding: utf-8 -*-
"""M6 插件 SDK：第三方以 manifest 注册工具，不改主程序（文档 3.6）。"""
from .sdk import Plugin, validate_manifest
from .loader import PluginLoader

__all__ = ["Plugin", "validate_manifest", "PluginLoader"]
