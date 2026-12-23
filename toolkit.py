#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""sollus · 桌面安全工具箱 —— headless / CLI 入口。

    python toolkit.py run "查端口"
    python toolkit.py run "安全中心"
    python toolkit.py run "base64 你好"
    python toolkit.py run "提取 cover.png"
    python toolkit.py scan --active --json
    python toolkit.py report --fmt sarif

无 AI、无外网、无大模型时完整可用；所有调用走统一 Tool Schema 并写审计。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from toolkit import (Router, build_registry, get_audit, get_center)
from toolkit.registry import ConfirmationRequired, Result, SchemaError

REG = build_registry()
ROUTER = Router(REG)
AUDIT = get_audit()


def _dump(obj, pretty=True):
    return json.dumps(obj, ensure_ascii=False, indent=2 if pretty else None, default=str)


def _show(result: Result, as_json: bool) -> int:
    if as_json:
        print(_dump(result.to_dict()))
        return 0 if result.ok else 1
    if not result.ok:
        print("[失败] %s" % (result.message or result.error))
        return 1
    print(result.message or "完成")
    data = result.data
    if isinstance(data, dict) and "message" in data:
        data = {k: v for k, v in data.items() if k != "message"}
    if isinstance(data, dict) and data:
        for key, value in data.items():
            if isinstance(value, list) and len(value) > 12:
                print("  %s: %d 条（--json 查看全部）" % (key, len(value)))
            else:
                print("  %s: %s" % (key, _line(value)))
    elif isinstance(data, list) and data:
        for item in data[:20]:
            print("  " + _line(item))
    for art in result.artifacts:
        print("  产物: %s" % art)
    return 0


def _line(value) -> str:
    s = _dump(value, pretty=False)
    return s if len(s) <= 160 else s[:157] + "..."


def _call(name, params=None, args=None):
    args = args or argparse.Namespace()
    return REG.call(name, params, confirm=getattr(args, "confirm", False),
                    source="cli", audit=AUDIT)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="toolkit.py", description="sollus · 桌面安全工具箱 CLI")
    p.add_argument("--json", action="store_true", help="输出完整 JSON")
    p.add_argument("--confirm", action="store_true", help="确认危险/需确认操作")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("tools", help="列出所有已注册工具")
    r = sub.add_parser("route", help="只显示关键词路由结果，不执行")
    r.add_argument("text")
    r = sub.add_parser("run", help="自然语言直通（文档指定的关键词）")
    r.add_argument("text")
    r = sub.add_parser("scan", help="安全中心扫描快照")
    r.add_argument("--active", action="store_true", help="主动 ping 扫描（较慢）")
    sub.add_parser("ports", help="监听端口")
    sub.add_parser("connections", help="实时连接")
    sub.add_parser("devices", help="局域网设备")
    sub.add_parser("baseline", help="只读基线检查")
    r = sub.add_parser("encode", help="编码")
    r.add_argument("text"); r.add_argument("--codec", default="base64")
    r = sub.add_parser("decode", help="解码")
    r.add_argument("text"); r.add_argument("--codec", default="base64")
    r = sub.add_parser("extract", help="图片提取（PNG 文本块 / 尾部数据）")
    r.add_argument("path")
    r = sub.add_parser("report", help="导出报告")
    r.add_argument("--fmt", default="md", choices=["md", "json", "sarif"])
    r.add_argument("--path", default="")
    r = sub.add_parser("audit", help="查看审计记录")
    r.add_argument("--limit", type=int, default=50)
    r = sub.add_parser("events", help="查看最近事件")
    r.add_argument("--limit", type=int, default=50)
    sub.add_parser("alerts", help="查看告警")
    r = sub.add_parser("chat", help="自然语言编排（规则优先，可选 LLM）")
    r.add_argument("text")
    sub.add_parser("plugins", help="列出插件与失败隔离项")
    sub.add_parser("plugin-reload", help="重新扫描加载插件")
    sub.add_parser("drill-scope", help="演练范围 / 会话 / 模板状态")
    r = sub.add_parser("drill-add", help="加入靶场白名单（公网拒绝）")
    r.add_argument("target")
    r = sub.add_parser("drill-start", help="开启授权会话（默认 dry-run）")
    r.add_argument("targets", nargs="+")
    r.add_argument("--minutes", type=int, default=20)
    r.add_argument("--live", action="store_true", help="实探（默认仅演练）")
    r = sub.add_parser("drill-scan", help="受控资产发现")
    r.add_argument("target")
    r = sub.add_parser("drill-verify", help="非破坏性模板验证")
    r.add_argument("target")
    r.add_argument("--template", default="PORT-OPEN")
    r.add_argument("--port", type=int, default=0)
    r = sub.add_parser("drill-report", help="导出演练报告")
    r.add_argument("--fmt", default="md", choices=["md", "json"])
    sub.add_parser("drill-kill", help="Kill Switch 急停")
    sub.add_parser("drill-end", help="关闭演练会话")
    r = sub.add_parser("ack", help="确认告警")
    r.add_argument("alert_id")

    argv = list(sys.argv[1:] if argv is None else argv)
    # 全局开关（--json / --confirm）允许写在子命令前后任意位置
    globals_ = [a for a in argv if a in ("--json", "--confirm")]
    argv = globals_ + [a for a in argv if a not in ("--json", "--confirm")]
    args = p.parse_args(argv)
    try:
        return dispatch(args)
    except ConfirmationRequired as e:
        print("[需确认] %s\n  工具：%s\n  参数：%s" % (
            e.reason or e.spec.description, e.spec.name, _dump(e.params, pretty=False)))
        print("  确认后重试：加 --confirm")
        return 2
    except SchemaError as e:
        print("[参数错误] %s" % e)
        return 2
    except Exception as e:
        print("[错误] %s" % e)
        return 1


def dispatch(args) -> int:
    cmd = args.cmd
    if cmd == "tools":
        schemas = REG.schemas()
        if args.json:
            print(_dump(schemas))
        else:
            for s in schemas:
                print("%-16s %-8s %s" % (s["name"], s["permission"], s["description"]))
                print("    关键词: %s" % " / ".join(s["keywords"][:8]))
        return 0

    if cmd == "route":
        m = ROUTER.route(args.text)
        print(_dump(m.to_dict()) if m else "未命中")
        return 0

    if cmd == "run":
        return _show(ROUTER.execute(args.text, confirm=args.confirm,
                                    audit=AUDIT, source="cli"), args.json)

    if cmd == "scan":
        center = get_center()
        snap = center.snapshot(active=args.active)
        AUDIT.note("cli_scan", active=args.active)
        print(_dump(snap) if args.json else (
            "风险 %s · 端口 %d · 设备 %d · 连接 %d\n报告：%s" % (
                snap["risk_count"], len(snap["ports"]), len(snap["devices"]),
                len(snap["connections"]),
                center.report(snap, "md"))))
        return 0

    simple = {
        "ports": ("check_ports", {}),
        "connections": ("security_center", {"section": "connections"}),
        "devices": ("scan_lan", {}),
        "baseline": ("baseline", {}),
    }
    if cmd in simple:
        name, params = simple[cmd]
        return _show(_call(name, params, args), args.json)

    if cmd == "encode":
        return _show(_call("encode_text", {"codec": args.codec, "op": "encode",
                                           "text": args.text}, args), args.json)
    if cmd == "decode":
        return _show(_call("encode_text", {"codec": args.codec, "op": "decode",
                                           "text": args.text}, args), args.json)
    if cmd == "extract":
        return _show(_call("stego_extract", {"path": args.path}, args), args.json)
    if cmd == "report":
        return _show(_call("export_report", {"fmt": args.fmt, "path": args.path}, args), args.json)
    if cmd == "audit":
        return _show(_call("audit_query", {"limit": args.limit}, args), args.json)
    if cmd == "events":
        print(_dump(get_center().bus.recent(args.limit)))
        return 0
    if cmd == "alerts":
        print(_dump(get_center().alerts()))
        return 0
    if cmd == "chat":
        return _show(_call("orch_chat", {"text": args.text}, args), args.json)
    if cmd == "plugins":
        return _show(_call("plugin_list", {}, args), args.json)
    if cmd == "plugin-reload":
        return _show(_call("plugin_reload", {}, args), args.json)
    if cmd == "drill-scope":
        return _show(_call("pentest_scope", {}, args), args.json)
    if cmd == "drill-add":
        return _show(_call("pentest_add", {"target": args.target}, args), args.json)
    if cmd == "drill-start":
        return _show(_call("pentest_session", {
            "targets": args.targets, "actions": ["discover", "verify"],
            "minutes": args.minutes, "dry_run": not args.live}, args), args.json)
    if cmd == "drill-scan":
        return _show(_call("pentest_discover", {"target": args.target}, args), args.json)
    if cmd == "drill-verify":
        return _show(_call("pentest_verify", {
            "target": args.target, "template": args.template,
            "port": args.port}, args), args.json)
    if cmd == "drill-report":
        return _show(_call("pentest_report", {"fmt": args.fmt}, args), args.json)
    if cmd in ("drill-kill", "drill-end"):
        name = "pentest_kill" if cmd == "drill-kill" else "pentest_end"
        return _show(_call(name, {}, args), args.json)
    if cmd == "ack":
        ok = get_center().ack(args.alert_id)
        print("已确认" if ok else "告警不存在或已处理")
        return 0 if ok else 1
    return 1


if __name__ == "__main__":
    sys.exit(main())
