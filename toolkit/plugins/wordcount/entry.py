# -*- coding: utf-8 -*-
"""示例插件：统计字符数（只读、无副作用）。"""
from toolkit.plugins.sdk import Plugin


class WordCountPlugin(Plugin):
    name = "word_count"

    def run(self, params, ctx=None):
        text = str(params.get("text") or "")
        n = len(text)
        return {"count": n, "words": len(text.split()),
                "message": "共 %d 个字符、%d 个词" % (n, len(text.split()))}

    def dry_run(self, params, ctx=None):
        return {"dry_run": True, "plugin": self.name,
                "message": "预计统计 %d 个字符" % len(str(params.get("text") or ""))}
