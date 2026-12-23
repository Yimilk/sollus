# -*- coding: utf-8 -*-
"""插件加载器：扫描 manifest、校验、隔离失败、注册到统一 ToolRegistry。"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Optional

from ..audit import AuditLog
from ..registry import Result, ToolRegistry, ToolSpec
from .sdk import Plugin, validate_manifest

ROOT = Path(__file__).resolve().parent


class PluginLoader:
    def __init__(self, root: Optional[str | Path] = None, registry: Optional[ToolRegistry] = None,
                 audit: Optional[AuditLog] = None):
        self.root = Path(root) if root else ROOT
        self.registry = registry
        self.audit = audit
        self.loaded = []
        self.errors = []

    def scan(self) -> list:
        """返回通过校验的 manifest 列表；失败项记入 self.errors 并隔离。"""
        found = []
        if not self.root.exists():
            return found
        for folder in sorted(p for p in self.root.iterdir() if p.is_dir()):
            manifest_path = folder / "manifest.json"
            if not manifest_path.exists():
                continue
            try:
                data = json.loads(manifest_path.read_text(encoding="utf-8"))
            except Exception as e:
                self.errors.append({"path": str(manifest_path), "error": "JSON 解析失败：%s" % e})
                continue
            ok, errors = validate_manifest(data)
            if not ok:
                self.errors.append({"path": str(manifest_path),
                                    "error": "；".join(errors)})
                continue
            data["_folder"] = folder
            found.append(data)
        return found

    def register(self, registry: Optional[ToolRegistry] = None) -> int:
        reg = registry or self.registry
        if reg is None:
            raise ValueError("需要 ToolRegistry 实例")
        n = 0
        for manifest in self.scan():
            try:
                plugin = self._load_plugin(manifest)
                spec = ToolSpec(
                    name=manifest["name"].strip(),
                    description=str(manifest.get("description") or plugin.description or ""),
                    intents=list(manifest.get("intents") or []),
                    keywords=list(manifest.get("keywords") or []),
                    params=dict(manifest.get("params") or {}),
                    permission=manifest.get("permission", "safe"),
                    confirm=bool(manifest.get("confirm", False)),
                    side_effects=list(manifest.get("side_effects") or []),
                    handler=self._handler(plugin),
                )
                if not reg.has(spec.name):
                    reg.register(spec)
                    self.loaded.append({"name": spec.name, "version": manifest.get("version"),
                                        "path": str(manifest["_folder"])})
                    n += 1
                    self._audit("plugin_load", name=spec.name,
                                version=manifest.get("version"))
            except Exception as e:
                self.errors.append({"path": str(manifest.get("_folder", "")),
                                    "error": "加载失败：%s" % e})
        return n

    def _load_plugin(self, manifest: dict) -> Plugin:
        folder = manifest["_folder"]
        entry = folder / str(manifest.get("entry") or "entry.py")
        if not entry.exists():
            raise FileNotFoundError("缺少入口文件：%s" % entry)
        spec = importlib.util.spec_from_file_location(
            "yiluo_plugin_%s" % manifest["name"].replace("-", "_"), entry)
        if spec is None or spec.loader is None:
            raise ImportError("无法加载插件模块")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
        candidates = [v for v in vars(mod).values()
                      if isinstance(v, type) and issubclass(v, Plugin) and v is not Plugin]
        if not candidates:
            raise TypeError("未找到 Plugin 子类")
        return candidates[0](manifest)

    @staticmethod
    def _handler(plugin: Plugin):
        def run(params, ctx):
            try:
                if params.get("dry_run") or (ctx or {}).get("dry_run"):
                    raw = plugin.dry_run(params, ctx)
                else:
                    raw = plugin.run(params, ctx)
            except Exception as e:
                return Result.fail(plugin.name or "plugin", "插件执行失败：%s" % e,
                                   "plugin_error")
            if isinstance(raw, Result):
                return raw
            return Result(ok=True, tool=plugin.name,
                          data=raw,
                          message=(raw.get("message", "") if isinstance(raw, dict) else ""))
        return run

    def _audit(self, action: str, **fields) -> None:
        if self.audit is not None:
            try:
                self.audit.note(action, **fields)
            except Exception:
                pass

    def summary(self) -> dict:
        return {"loaded": list(self.loaded), "errors": list(self.errors),
                "count": len(self.loaded)}
