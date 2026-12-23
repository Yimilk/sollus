# -*- coding: utf-8 -*-
"""工具装配：把能力层注册为统一 Tool Schema，供 CLI / 关键词 / UI 共用。"""
from __future__ import annotations

import time
from pathlib import Path

from . import encodings, knowledge, orchestrator, pentest, plugins, security_center, stego, stego_extract
from .audit import AuditLog
from .orchestrator import Orchestrator
from .pentest.scope import ScopeError
from .plugins.loader import PluginLoader
from .registry import Result, ToolRegistry, ToolSpec
from .security_center import SecurityCenter

_CENTER = None
_AUDIT = None
_DRILL = None
_LOADER = None
_REGISTRY = None


def get_loader(registry=None):
    global _LOADER
    if _LOADER is None:
        _LOADER = PluginLoader(registry=registry, audit=get_audit())
    return _LOADER


def get_drill():
    global _DRILL
    if _DRILL is None:
        _DRILL = pentest.DrillEngine(audit=get_audit())
    return _DRILL


def get_center() -> SecurityCenter:
    global _CENTER
    if _CENTER is None:
        _CENTER = SecurityCenter(audit=get_audit())
    return _CENTER


def get_audit() -> AuditLog:
    global _AUDIT
    if _AUDIT is None:
        _AUDIT = AuditLog()
    return _AUDIT


def _ports(params, ctx):
    center = get_center()
    ports = security_center.net.list_ports()
    high = [p for p in ports if p["risk"] == "高危暴露"]
    return {"count": len(ports), "high_risk": high, "ports": ports,
            "message": "监听端口 %d 个，其中高危暴露 %d 个" % (len(ports), len(high))}


def _center(params, ctx):
    center = get_center()
    section = params.get("section", "")
    if section == "ports":
        return {"section": section, "items": security_center.net.list_ports()}
    if section == "connections":
        return {"section": section, "items": security_center.net.list_connections()}
    if section == "devices":
        return {"section": section, "items": security_center.net.scan_devices().get("devices", [])}
    if section == "alerts":
        return {"section": section, "items": center.alerts()}
    if section == "baseline":
        return {"section": section, "items": security_center.host.baseline_check()}
    snap = center.snapshot()
    return {"section": "summary", "generated": snap["generated"],
            "risk_count": snap["risk_count"], "ports": len(snap["ports"]),
            "devices": len(snap["devices"]), "alerts": len(center.alerts()),
            "message": "风险 %d · 监听端口 %d · 设备 %d · 告警 %d" % (
                snap["risk_count"], len(snap["ports"]), len(snap["devices"]),
                len(center.alerts()))}


def _scan_lan(params, ctx):
    if params.get("active") and not ctx.get("confirm"):
        return Result.fail("scan_lan", "主动扫描需二次确认：请加 --confirm（仅限本机网段/授权靶场）",
                           "confirmation_required")
    r = security_center.net.scan_devices(active=bool(params.get("active")),
                                         max_hosts=int(params.get("max_hosts", 48)))
    return {"devices": r.get("devices", []), "stats": r.get("stats", {}),
            "mode": r.get("mode", ""), "message": "发现 %d 台设备" % len(r.get("devices", []))}


def _baseline(params, ctx):
    return {"items": security_center.host.baseline_check()}


def _encode(params, ctx):
    codec = params["codec"]
    op = params.get("op", "encode")
    text = params["text"]
    result = encodings.decode(codec, text) if op == "decode" else encodings.encode(codec, text)
    return {"codec": codec, "op": op, "result": result, "message": result}


def _extract(params, ctx):
    path = Path(params["path"])
    if not path.exists():
        return Result.fail("stego_extract", "文件不存在：%s" % path, "not_found")
    try:
        r = stego_extract.extract(path, params.get("password", ""))
    except Exception as e:
        return Result.fail("stego_extract", "提取失败：%s" % e, "extract_error")
    return Result(ok=True, tool="stego_extract", data=r, message=r["message"],
                  artifacts=list(r.get("artifacts") or []))


def _stego_hide(params, ctx):
    carrier = Path(params["carrier"])
    payload = Path(params["payload"])
    if not carrier.exists():
        return Result.fail("stego_hide", "载体文件不存在：%s" % carrier, "not_found")
    if not payload.exists():
        return Result.fail("stego_hide", "要藏的文件不存在：%s" % payload, "not_found")
    method = params.get("method", "lsb")
    out = params.get("out") or None
    password = params.get("password", "")
    try:
        if method == "lsb":
            r = stego.lsb_hide(carrier, payload, out, password)
        elif method == "chunk":
            text = payload.read_text(encoding="utf-8", errors="ignore")
            r = stego.chunk_hide(carrier, text, out)
        elif method == "tail":
            r = stego.tail_hide(carrier, payload, out)
        else:
            return Result.fail("stego_hide", "未知方法：%s" % method, "bad_method")
    except Exception as e:
        return Result.fail("stego_hide", "隐藏失败：%s" % e, "stego_error")
    r["method"] = method
    r["message"] = "%s（方法 %s）" % (r.get("message", "已完成"), method)
    return Result(ok=True, tool="stego_hide", data=r, message=r["message"],
                  artifacts=[r.get("out", "")] if r.get("out") else [])


def _stego_detect(params, ctx):
    try:
        r = stego.detect(params["path"])
    except Exception as e:
        return Result.fail("stego_detect", "检测失败：%s" % e, "detect_error")
    return Result(ok=True, tool="stego_detect", data=r, message=r.get("message", ""))


def _toolbox(params, ctx):
    return {"section": params.get("section", ""),
            "message": "工具箱请从桌宠菜单打开（或使用工具注册表直接调用）"}


def _report(params, ctx):
    center = get_center()
    snap = center.snapshot()
    path = center.report(snap, fmt=params.get("fmt", "md"), path=params.get("path") or None)
    return {"path": path, "message": "报告已生成：%s" % path}


def _audit_query(params, ctx):
    return {"items": get_audit().read(int(params.get("limit", 50)))}


def _kb_search(params, ctx):
    kb = knowledge.default_kb()
    q = (params.get("query") or "").strip()
    rows = kb.search(q, limit=int(params.get("limit", 8)))
    return {"items": rows, "count": len(rows),
            "message": ("找到 %d 条知识" % len(rows)) if rows else "知识库里没有匹配内容"}


def _kb_add(params, ctx):
    kb = knowledge.default_kb()
    text = (params.get("text") or "").strip()
    title = (params.get("title") or "").strip()
    if not text and not title:
        return Result.fail("kb_add", "要记的内容是空的", "bad_params")
    tags = params.get("tags") or ""
    kind = params.get("kind") or "note"
    if not title:
        title = (text.split("。")[0].strip()[:40]) or text[:40] or "未命名"
    eid = kb.add(title, text or title, kind=kind, tags=tags, source="tool")
    return {"id": eid, "title": title, "message": "已写入知识库 #%d：%s" % (eid, title)}


def _kb_due(params, ctx):
    rows = knowledge.default_kb().due_reviews(limit=int(params.get("limit", 10)))
    return {"items": rows, "count": len(rows),
            "message": ("有 %d 条待复习" % len(rows)) if rows else "暂时没有需要复习的知识"}


def _kb_review(params, ctx):
    kb = knowledge.default_kb()
    eid = int(params.get("id", 0))
    quality = int(params.get("quality", 3))
    r = kb.review(eid, quality)
    if not r:
        return Result.fail("kb_review", "没有找到条目 #%s" % eid, "not_found")
    return {"id": eid, "next_due": r.get("due", ""),
            "message": "已记录复习结果（%d），下次：%s" % (quality, r.get("due", "")[:16])}


def _kb_stats(params, ctx):
    st = knowledge.default_kb().stats()
    return dict(st, message="共 %d 条 · 待复习 %d · 关联 %d · 版本 %d" % (
        st.get("total", 0), st.get("due", 0), st.get("links", 0), st.get("revisions", 0)))


def _kb_gui(params, ctx):
    return {"query": params.get("query", ""), "entry_id": params.get("entry_id", 0),
            "message": "知识库面板已在桌宠里打开（Ctrl+Alt+K）"}


def _kb_open(params, ctx):
    return {"section": params.get("section", ""),
            "message": "知识库面板已打开（Ctrl+Alt+K）"}


def _drill_guard(fn):
    def wrapper(params, ctx):
        try:
            return fn(params, ctx)
        except ScopeError as e:
            return Result.fail("pentest", str(e), e.code)
    return wrapper


@_drill_guard
def _pentest_scope(params, ctx):
    d = get_drill()
    s = d.scope
    ses = s.session
    return {
        "allowlist": list(s.allowlist), "killed": s.killed,
        "session": ({"id": ses.id, "expires": ses.expires,
                     "dry_run": ses.dry_run, "active": ses.active()} if ses else None),
        "templates": list(d.templates), "denied": len(s.denied),
        "message": "白名单 %d 项 · Kill Switch %s · 模板 %d 个" % (
            len(s.allowlist), "已触发" if s.killed else "正常", len(d.templates)),
    }


@_drill_guard
def _pentest_add(params, ctx):
    target = params["target"]
    if not get_drill().scope.add(target, confirmed=bool(ctx.get("confirm"))):
        return Result.fail("pentest_add", "目标被拒绝：公网/域名需二次确认", "scope.deny")
    return {"target": target, "message": "已加入靶场白名单：%s" % target}


@_drill_guard
def _pentest_session(params, ctx):
    s = get_drill().scope
    ses = s.start_session(params["targets"], params.get("actions") or [],
                          minutes=int(params.get("minutes", 20)),
                          confirmed=bool(ctx.get("confirm")),
                          dry_run=bool(params.get("dry_run", True)))
    return {"id": ses.id, "expires": ses.expires, "dry_run": ses.dry_run,
            "message": "演练会话 %s 已开启（%s），到期 %s" % (
                ses.id, "dry-run" if ses.dry_run else "实探", ses.expires)}


@_drill_guard
def _pentest_discover(params, ctx):
    r = get_drill().discover(params["target"], params.get("ports"))
    return Result(ok=True, tool="pentest_discover", data=r, message=r["message"])


@_drill_guard
def _pentest_verify(params, ctx):
    r = get_drill().verify(params["target"], params["template"],
                           int(params.get("port") or 0))
    return Result(ok=True, tool="pentest_verify", data=r, message=r["message"])


@_drill_guard
def _pentest_report(params, ctx):
    d = get_drill()
    fmt = params.get("fmt", "md")
    text = d.report(fmt)
    from .audit import BASE_DIR
    folder = BASE_DIR / "reports"
    folder.mkdir(parents=True, exist_ok=True)
    ext = "md" if fmt == "md" else "json"
    path = folder / ("pentest-%s.%s" % (time.strftime("%Y%m%d-%H%M%S"), ext))
    path.write_text(text, encoding="utf-8")
    get_audit().note("pentest_report", path=str(path), fmt=fmt)
    return {"path": str(path), "message": "演练报告已生成：%s" % path}


@_drill_guard
def _pentest_kill(params, ctx):
    get_drill().scope.kill()
    return {"message": "Kill Switch 已触发，所有演练操作立即中止"}


@_drill_guard
def _pentest_end(params, ctx):
    get_drill().scope.end_session()
    return {"message": "演练会话已关闭"}


def _orch_chat(params, ctx):
    reg = _REGISTRY or build_registry()
    orch = Orchestrator(reg, llm=None)  # 默认无模型；规则路由兜底
    return orch.run(params["text"], confirm=bool(ctx.get("confirm")),
                    audit=get_audit(), ctx=ctx)


def _plugin_list(params, ctx):
    s = get_loader().summary()
    return dict(s, message="插件 %d 个已加载%s" % (
        s["count"], (" · %d 个失败隔离" % len(s["errors"])) if s["errors"] else ""))


def _plugin_reload(params, ctx):
    loader = get_loader()
    reg = _REGISTRY or build_registry()
    for item in list(loader.loaded):
        reg.unregister(item["name"])
    loader.loaded.clear()
    loader.errors.clear()
    n = loader.register(reg)
    return {"count": n, "errors": loader.errors,
            "message": "插件已重载，成功 %d 个" % n}


def _magic(params, ctx):
    return encodings.file_magic(params["path"])


def _hashes(params, ctx):
    return encodings.hash_file(params["path"])


def build_registry(*, strict_normal: bool = False) -> ToolRegistry:
    global _REGISTRY
    reg = ToolRegistry(strict_normal=strict_normal)

    reg.register(ToolSpec(
        name="check_ports", description="查看本机监听端口、进程与高危暴露（只读）",
        intents=["查端口", "查看端口", "监听端口", "list ports"],
        keywords=["查端口", "端口", "监听端口", "开了哪些端口", "本机端口"],
        params={}, permission="safe", side_effects=[], handler=_ports))

    reg.register(ToolSpec(
        name="security_center", description="安全中心总览 / 端口 / 连接 / 设备 / 告警 / 基线",
        intents=["安全中心", "本机体检", "安全检查"],
        keywords=["安全中心", "体检", "查安全", "风险评估", "安全面板"],
        params={"section": {"type": "string", "required": False, "default": "",
                            "choices": ["", "ports", "connections", "devices",
                                        "alerts", "baseline"]}},
        permission="safe", side_effects=[], handler=_center,
        extractor=lambda text, spec, matched: _section_params(text)))

    reg.register(ToolSpec(
        name="scan_lan", description="局域网设备发现（默认被动读 ARP，零侵入）",
        intents=["扫描局域网", "查设备", "设备拓扑"],
        keywords=["局域网", "拓扑", "几台设备", "扫描设备", "设备列表",
                  "网络设备", "摄像头", "几台手机"],
        params={"active": {"type": "bool", "required": False, "default": False},
                "max_hosts": {"type": "int", "required": False, "default": 48, "min": 1}},
        permission="safe", side_effects=[], handler=_scan_lan))

    reg.register(ToolSpec(
        name="baseline", description="只读安全基线检查，输出建议而不改系统",
        intents=["基线检查", "安全基线"], keywords=["基线", "安全配置", "配置检查"],
        params={}, permission="safe", side_effects=[], handler=_baseline))

    reg.register(ToolSpec(
        name="encode_text", description="Base64/Hex/URL/ROT/摩斯/ASCII/Unicode 编解码",
        intents=["编码", "解码"],
        keywords=["base64", "hex", "16进制", "url编码", "摩斯", "rot13", "ascii码",
                  "unicode转义", "编码", "解码", "还原"],
        params={"codec": {"type": "string", "required": False, "default": "base64"},
                "op": {"type": "string", "required": False, "default": "encode",
                       "choices": ["encode", "decode"]},
                "text": {"type": "string", "required": True}},
        permission="safe", side_effects=[], handler=_encode))

    reg.register(ToolSpec(
        name="stego_hide", description="把文件藏进图片（LSB 加密容器 / PNG 文本块 / 尾部附加）",
        intents=["隐藏文件", "藏文件", "把文件藏进图片", "隐写", "图种"],
        keywords=["藏文件", "隐藏文件", "藏进图片", "藏进", "隐藏进", "隐写", "图种", "藏到"],
        params={
            "carrier": {"type": "path", "required": True},
            "payload": {"type": "path", "required": True},
            "out": {"type": "path", "required": False, "default": ""},
            "password": {"type": "string", "required": False, "default": ""},
            "method": {"type": "string", "required": False, "default": "lsb",
                       "choices": ["lsb", "chunk", "tail"]},
        },
        permission="normal", side_effects=["写输出文件"], handler=_stego_hide))

    reg.register(ToolSpec(
        name="stego_extract", description="从图片提取隐藏数据（LSB 容器 / PNG 文本块 / 尾部附加）",
        intents=["提取图片", "图片提取", "隐写提取", "提取隐藏"],
        keywords=["提取", "提取图片", "提取文件", "看图", "隐写提取", "解隐写"],
        params={"path": {"type": "path", "required": True},
                "password": {"type": "string", "required": False, "default": ""}},
        permission="safe", side_effects=["写 extracted/ 目录"], handler=_extract))

    reg.register(ToolSpec(
        name="stego_detect", description="隐写检测分析（容器签名/文本块/尾部/LSB 统计）",
        intents=["检测隐写", "隐写分析", "查隐藏"],
        keywords=["检测隐写", "隐写检测", "隐写分析", "查隐藏", "可疑图片"],
        params={"path": {"type": "path", "required": True}},
        permission="safe", side_effects=[], handler=_stego_detect))

    reg.register(ToolSpec(
        name="toolbox", description="打开工具箱面板（隐写 / 编码 / 文件 / 审计）",
        intents=["工具箱", "工具面板", "小工具"],
        keywords=["工具箱", "工具面板", "隐写工具", "小工具", "编码工具"],
        params={"section": {"type": "string", "required": False, "default": "",
                            "choices": ["", "stego", "encode", "files", "audit"]}},
        permission="safe", side_effects=[], handler=_toolbox))

    reg.register(ToolSpec(
        name="export_report", description="导出安全中心报告（json / md / sarif）",
        intents=["导出报告", "生成报告"], keywords=["报告", "导出报告", "sarif"],
        params={"fmt": {"type": "string", "required": False, "default": "md",
                        "choices": ["md", "json", "sarif"]},
                "path": {"type": "path", "required": False, "default": ""}},
        permission="safe", side_effects=["写 reports/ 目录"], handler=_report))

    reg.register(ToolSpec(
        name="audit_query", description="查询最近审计记录",
        intents=["查审计"], keywords=["审计", "审计日志"],
        params={"limit": {"type": "int", "required": False, "default": 50, "min": 1}},
        permission="safe", side_effects=[], handler=_audit_query))

    reg.register(ToolSpec(
        name="file_magic", description="文件魔数 / MIME 识别",
        intents=["识别文件"], keywords=["魔数", "识别文件", "什么文件"],
        params={"path": {"type": "path", "required": True}},
        permission="safe", side_effects=[], handler=_magic))

    reg.register(ToolSpec(
        name="hash_file", description="计算文件 MD5/SHA1/SHA256/SHA512",
        intents=["算哈希"], keywords=["哈希", "md5", "sha256", "校验"],
        params={"path": {"type": "path", "required": True}},
        permission="safe", side_effects=[], handler=_hashes))

    reg.register(ToolSpec(
        name="kb_open", description="打开知识库面板（检索 / 编辑 / 复习 / 导入导出）",
        intents=["知识库", "打开知识库", "知识库面板"],
        keywords=["打开知识库", "知识库面板", "我的知识库", "知识库"],
        params={"section": {"type": "string", "required": False, "default": "",
                            "choices": ["", "due", "review", "stats"]}},
        permission="safe", side_effects=[], handler=_kb_open))

    reg.register(ToolSpec(
        name="kb_add", description="把一条学习笔记写入本地知识库（带版本与复习）",
        intents=["记笔记", "写入知识库", "记到知识库", "存到知识库", "记入知识库"],
        keywords=["记笔记", "记到知识库", "写入知识库", "存到知识库", "记入知识库",
                  "加到知识库", "记一下笔记", "学到一条"],
        params={"title": {"type": "string", "required": False, "default": ""},
                "text": {"type": "string", "required": True},
                "tags": {"type": "string", "required": False, "default": ""},
                "kind": {"type": "string", "required": False, "default": "note",
                         "choices": ["note", "howto", "term", "command", "reference"]}},
        permission="safe", side_effects=["写 knowledge.db"], handler=_kb_add))

    reg.register(ToolSpec(
        name="kb_search", description="在本地知识库里检索（BM25 + 向量混合）",
        intents=["查知识", "搜知识", "知识库搜索", "知识检索"],
        keywords=["查知识", "搜知识", "知识库搜索", "知识检索", "知识库里", "笔记里",
                  "找知识", "知识库"],
        params={"query": {"type": "string", "required": False, "default": ""},
                "limit": {"type": "int", "required": False, "default": 8, "min": 1}},
        permission="safe", side_effects=[], handler=_kb_search))

    reg.register(ToolSpec(
        name="kb_due", description="查看今天待复习的知识条目",
        intents=["待复习", "该复习", "复习提醒"],
        keywords=["待复习", "该复习", "要复习", "复习计划", "今天复习什么"],
        params={"limit": {"type": "int", "required": False, "default": 10, "min": 1}},
        permission="safe", side_effects=[], handler=_kb_due))

    reg.register(ToolSpec(
        name="kb_review", description="记录一次复习结果（1-5 分）",
        intents=["知识复习", "复习条目"],
        keywords=["知识复习", "复习 #", "记住了 #", "忘了 #"],
        params={"id": {"type": "int", "required": True, "min": 1},
                "quality": {"type": "int", "required": False, "default": 3,
                            "choices": [1, 2, 3, 4, 5]}},
        permission="safe", side_effects=["写 knowledge.db"], handler=_kb_review))

    reg.register(ToolSpec(
        name="kb_stats", description="知识库统计：条目、待复习、关联、版本数",
        intents=["知识库统计", "知识库概览"],
        keywords=["知识库统计", "知识库概览", "共有多少知识", "多少条知识"],
        params={}, permission="safe", side_effects=[], handler=_kb_stats))

    # ---- M5 受控演练（全部 danger 操作需二次确认，默认 dry-run） ----
    reg.register(ToolSpec(
        name="pentest_scope", description="查看演练白名单 / 会话 / 模板 / Kill Switch 状态",
        intents=["演练范围", "靶场状态"],
        keywords=["演练范围", "靶场", "白名单状态", "演练状态"],
        params={}, permission="safe", side_effects=[], handler=_pentest_scope))

    reg.register(ToolSpec(
        name="pentest_add", description="加入靶场白名单（公网 IP 拒绝，域名需确认）",
        intents=["加入靶场", "添加白名单"],
        keywords=["加入靶场", "添加白名单", "加入白名单"],
        params={"target": {"type": "string", "required": True}},
        permission="danger", confirm=True, side_effects=["修改白名单"], handler=_pentest_add))

    reg.register(ToolSpec(
        name="pentest_session", description="开启授权演练会话（二次确认，默认 dry-run）",
        intents=["开启演练", "开始演练"],
        keywords=["开启演练", "开始演练", "演练模式"],
        params={"targets": {"type": "list", "required": True},
                "actions": {"type": "list", "required": False, "default": []},
                "minutes": {"type": "int", "required": False, "default": 20, "min": 1},
                "dry_run": {"type": "bool", "required": False, "default": True}},
        permission="danger", confirm=True, side_effects=["开启授权会话"],
        handler=_pentest_session))

    reg.register(ToolSpec(
        name="pentest_discover", description="受控资产发现（TCP connect，需会话与白名单）",
        intents=["资产发现", "端口探测"],
        keywords=["资产发现", "受控探测", "演练扫描"],
        params={"target": {"type": "string", "required": True},
                "ports": {"type": "list", "required": False, "default": []}},
        permission="danger", confirm=True, side_effects=["网络探测"],
        handler=_pentest_discover))

    reg.register(ToolSpec(
        name="pentest_verify", description="非破坏性模板验证（只读探测，需会话与白名单）",
        intents=["漏洞验证", "模板验证"],
        keywords=["漏洞验证", "模板验证", "演练验证"],
        params={"target": {"type": "string", "required": True},
                "template": {"type": "string", "required": True},
                "port": {"type": "int", "required": False, "default": 0}},
        permission="danger", confirm=True, side_effects=["只读网络探测"],
        handler=_pentest_verify))

    reg.register(ToolSpec(
        name="pentest_report", description="导出演练报告与拒绝记录（json / md）",
        intents=["演练报告"], keywords=["演练报告", "演练记录"],
        params={"fmt": {"type": "string", "required": False, "default": "md",
                        "choices": ["md", "json"]}},
        permission="safe", side_effects=["写 reports/ 目录"], handler=_pentest_report))

    reg.register(ToolSpec(
        name="pentest_kill", description="触发 Kill Switch，立即中止所有演练",
        intents=["停止演练", "演练急停"],
        keywords=["停止演练", "演练急停", "kill switch", "急停"],
        params={}, permission="safe", side_effects=["中止会话"], handler=_pentest_kill))

    reg.register(ToolSpec(
        name="pentest_end", description="关闭当前演练会话",
        intents=["结束演练"], keywords=["结束演练", "关闭演练"],
        params={}, permission="safe", side_effects=["关闭会话"], handler=_pentest_end))

    # ---- M6 编排与插件 ----
    reg.register(ToolSpec(
        name="orch_chat", description="自然语言编排入口（规则优先，可选 LLM）",
        intents=["问工具", "智能命令"],
        keywords=["帮我做", "智能命令", "问工具"],
        params={"text": {"type": "string", "required": True}},
        permission="safe", side_effects=[], handler=_orch_chat))

    reg.register(ToolSpec(
        name="plugin_list", description="列出已加载插件与失败隔离项",
        intents=["插件列表"], keywords=["插件", "插件列表"],
        params={}, permission="safe", side_effects=[], handler=_plugin_list))

    reg.register(ToolSpec(
        name="plugin_reload", description="重新扫描并加载插件",
        intents=["重载插件"], keywords=["重载插件", "刷新插件"],
        params={}, permission="safe", side_effects=[], handler=_plugin_reload))

    _REGISTRY = reg
    get_loader(reg).register(reg)  # 失败插件隔离，不影响主程序
    return reg


def _section_params(text: str) -> dict:
    mapping = [("ports", ("端口", "监听")), ("connections", ("连接", "外联")),
               ("devices", ("设备", "局域网")), ("alerts", ("告警", "风险")),
               ("baseline", ("基线", "配置检查"))]
    for section, keys in mapping:
        if any(k in text for k in keys):
            return {"section": section}
    return {}
