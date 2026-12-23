# -*- coding: utf-8 -*-
"""netguard_tools —— 给本地大模型 function calling 用的工具集。

TOOLS 是 OpenAI 兼容的 tools 定义；call_tool(name, args) 执行并返回文本结果。
本地 llama.cpp 若不支持 tool_calls，主程序另有关键词兜底（见 yiluo_pet2.py）。
"""
import json
import netguard

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_local_info",
            "description": "获取本机电脑信息和配置：主机名、系统版本、CPU、内存、磁盘用量、网卡IP/网关、以及正在监听的端口和进程。用户问「我的电脑配置」「本机开了哪些端口」「电脑信息」时用。",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "scan_lan",
            "description": "扫描局域网设备。被动模式读ARP缓存（快、零侵入）；主动模式ping扫本机/24网段（较慢，可能触发网络告警）。返回设备数量、每台设备的IP/类型(电脑/手机/服务器/摄像头)/厂商/开放端口和拓扑。用户问「局域网几台设备」「设备拓扑」「有哪些摄像头/手机」时用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "active": {"type": "boolean",
                               "description": "是否主动ping扫描网段，默认false只读ARP缓存"},
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_devices_by_type",
            "description": "按类型筛选局域网设备，类型可选：电脑/手机/服务器/摄像头/路由器。用于回答「局域网里有几台手机/几个摄像头」这类问题。",
            "parameters": {
                "type": "object",
                "properties": {
                    "type": {"type": "string",
                             "description": "设备类型关键词，如 手机/摄像头/服务器/电脑"},
                    "active": {"type": "boolean", "description": "是否主动扫描，默认false"},
                },
                "required": ["type"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kb_search",
            "description": "在本地知识库检索（混合检索）。用户问「知识库里有什么」「之前记的 xx」时用。",
            "parameters": {"type": "object", "properties": {
                "query": {"type": "string", "description": "关键词或问题"},
                "limit": {"type": "integer", "description": "返回条数，默认5"}},
                "required": ["query"]},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kb_add",
            "description": "把一条学习笔记/事实/命令写入本地知识库，会带版本和复习计划。用户说「记个笔记」「把这个记到知识库」时用。",
            "parameters": {"type": "object", "properties": {
                "text": {"type": "string", "description": "要记的正文"},
                "tags": {"type": "string", "description": "逗号分隔标签"},
                "kind": {"type": "string", "description": "note/howto/term/command/reference"}},
                "required": ["text"]},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kb_due",
            "description": "查看今天待复习的知识条目。",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kb_stats",
            "description": "知识库统计：多少条、待复习、关联和版本数。",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
]


def _call_kb(name, args):
    """知识库 AI 工具：返回给模型的文本结果。"""
    from toolkit import knowledge as kbmod
    kb = kbmod.default_kb()
    if name == "kb_search":
        q = str(args.get("query") or "").strip()
        rows = kb.search(q, limit=int(args.get("limit") or 5))
        if not rows:
            return "知识库里没有找到与「%s」相关的内容。" % q
        L = ["【知识库检索：%s】共 %d 条" % (q or "全部", len(rows))]
        for r in rows:
            L.append("#%s [%s] %s：%s" % (r["id"], r.get("kind", "note"),
                                          r["title"], (r.get("body") or "")[:160]))
        return "\n".join(L)
    if name == "kb_add":
        text = str(args.get("text") or "").strip()
        if not text:
            return "要记的内容为空。"
        title = text.split("。")[0].strip()[:40] or text[:40]
        eid = kb.add(title, text, kind=args.get("kind") or "note",
                     tags=args.get("tags") or "", source="ai")
        return "已写入知识库 #%d：%s" % (eid, title)
    if name == "kb_due":
        rows = kb.due_reviews(limit=8)
        if not rows:
            return "目前没有待复习的知识。"
        L = ["【待复习】%d 条" % len(rows)]
        for r in rows:
            L.append("#%s %s（下次 %s）" % (r["id"], r["title"], (r.get("due") or "")[:16] or "现在"))
        return "\n".join(L)
    if name == "kb_stats":
        st = kb.stats()
        return "知识库：共 %d 条，待复习 %d 条，关联 %d 条，版本 %d 个" % (
            st.get("total", 0), st.get("due", 0), st.get("links", 0), st.get("revisions", 0))
    return "未知知识库工具：" + name


def _fmt_info(info):
    L = ["【本机信息】"]
    L.append("主机名：%s，用户：%s" % (info.get("hostname"), info.get("user")))
    L.append("系统：%s" % info.get("os"))
    c = info.get("cpu") or {}
    L.append("CPU：%s（%s核/%s线程，当前%.0f%%）" % (
        c.get("model"), c.get("cores"), c.get("threads"), c.get("usage", 0)))
    m = info.get("memory") or {}
    L.append("内存：%s / %s（%.0f%%）" % (
        netguard.human_size(m.get("used", 0)), netguard.human_size(m.get("total", 0)),
        m.get("percent", 0)))
    for d in info.get("disks", [])[:6]:
        L.append("磁盘 %s：%s / %s（%.0f%%）" % (
            d.get("mount"), netguard.human_size(d.get("used")),
            netguard.human_size(d.get("total")), d.get("percent", 0)))
    p = info.get("primary") or {}
    if p:
        L.append("网络：网卡%s，IP %s，网关 %s，网段 %s" % (
            p.get("iface"), p.get("ip"), p.get("gateway"), p.get("cidr")))
    ports = info.get("listening", [])
    uniq = {}
    for x in ports:
        uniq.setdefault(x.get("port"), x.get("process"))
    L.append("监听端口共 %d 个，主要：%s" % (
        len(ports), "、".join("%d(%s)" % (k, v) for k, v in list(uniq.items())[:12])))
    return "\n".join(L)


def _fmt_devices(result, type_filter=None):
    devs = result.get("devices", [])
    if type_filter:
        devs = [d for d in devs if type_filter in d.get("type", "")]
    L = ["【局域网设备%s】" % ("·" + type_filter if type_filter else ""),
         "共 %d 台，扫描模式 %s，时间 %s" % (
             len(devs), result.get("mode"), result.get("generated"))]
    for d in devs:
        ps = "、".join("%d(%s)" % (p, netguard.PORTS.get(p, ("?",))[0])
                      for p in d.get("ports", []))
        L.append("- %s：%s，厂商 %s，名称 %s%s" % (
            d.get("ip"), d.get("type"), d.get("vendor"), d.get("name"),
            "，端口 " + ps if ps else ""))
    by = result.get("stats", {}).get("by_type", {})
    L.append("设备分类统计：" + ("、".join("%s %d台" % (k, v) for k, v in by.items())
                                 or "无"))
    return "\n".join(L)


def call_tool(name, args):
    """执行工具，返回给模型的文本结果（出错也返回文本，不抛异常）。"""
    try:
        if name == "get_local_info":
            return _fmt_info(netguard.local_info())
        if name == "scan_lan":
            active = bool((args or {}).get("active", False))
            return _fmt_devices(netguard.scan(passive=True, active=active,
                                              probe=True, max_hosts=48))
        if name == "get_devices_by_type":
            args = args or {}
            active = bool(args.get("active", False))
            t = str(args.get("type", "")).strip()
            return _fmt_devices(netguard.scan(passive=True, active=active,
                                              probe=True, max_hosts=48), t)
        if name in ("kb_search", "kb_add", "kb_due", "kb_stats"):
            return _call_kb(name, args or {})
        return "未知工具：" + name
    except Exception as e:
        return "工具执行出错：%s" % e


TOOL_BY_NAME = {t["function"]["name"]: t for t in TOOLS}


# 关键词兜底：本地模型不支持 tool_calls 时，主程序据此直接调用工具
KEYWORD_RULES = [
    (("配置", "电脑信息", "本机", "cpu", "内存", "磁盘", "开了哪些端口", "监听端口"), "get_local_info", {}),
    (("扫描", "拓扑", "几台设备", "多少设备", "局域网设备", "设备列表", "网络设备"), "scan_lan", {"active": False}),
    (("主动扫描", "深度扫描", "全网扫描"), "scan_lan", {"active": True}),
    (("几个摄像头", "有没有摄像头", "摄像头"), "get_devices_by_type", {"type": "摄像头"}),
    (("几台手机", "有哪些手机", "手机"), "get_devices_by_type", {"type": "手机"}),
    (("几台服务器", "服务器"), "get_devices_by_type", {"type": "服务器"}),
    (("几台电脑", "电脑设备"), "get_devices_by_type", {"type": "电脑"}),
]


def match_keywords(text):
    """返回 (tool_name, args) 或 None。长关键词优先，主动扫描优先。"""
    low = (text or "").lower()
    best = None
    best_len = 0
    for keys, name, args in KEYWORD_RULES:
        for k in keys:
            if k.lower() in low and len(k) > best_len:
                best, best_len = (name, dict(args)), len(k)
    return best
