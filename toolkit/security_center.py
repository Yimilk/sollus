# -*- coding: utf-8 -*-
"""安全中心：观测归一化 → 事件 → 规则告警 → 报告导出。

对应开发目标文档 3.1 / 4 / 7(M1-M2)。采集在调用线程执行（UI 请放工作线程）。
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from .audit import BASE_DIR, AuditLog
from .collectors import host, net
from .events import EventBus, Rule, make_event, now_iso
from .rules import load_rules as load_yaml_rules

STATE_PATH = BASE_DIR / "security_state.json"
ALERTS_PATH = BASE_DIR / "alerts.json"
SECURITY_LOG = BASE_DIR / "security.log"   # 可读文本安全日志，固定在程序目录下
REPORT_DIR = BASE_DIR / "reports"


def _write_security_log(alert: dict) -> None:
    """把每条告警以可读文本追加到程序目录下的 security.log。永不抛异常。"""
    try:
        line = "[%s] [%s] %s — %s\n" % (
            alert.get("ts", ""), str(alert.get("severity", "info")).upper(),
            alert.get("title", "安全告警"), alert.get("message", ""))
        with SECURITY_LOG.open("a", encoding="utf-8") as f:
            f.write(line)
    except Exception:
        pass

# ---------------------------------------------------------------- 白名单（降误报）
# 常见合法进程：浏览器 / 输入法 / 聊天 / 开发工具 / 系统组件。这些进程的网络行为默认不算异常。
SAFE_PROCS = {
    "system", "registry", "svchost.exe", "lsass.exe", "services.exe", "wininit.exe",
    "csrss.exe", "smss.exe", "explorer.exe", "dwm.exe", "conhost.exe", "spoolsv.exe",
    "searchindexer.exe", "audiodg.exe", "dllhost.exe", "runtimebroker.exe",
    "sihost.exe", "taskhostw.exe", "ctfmon.exe", "fontcache.exe",
    "chrome.exe", "msedge.exe", "firefox.exe", "opera.exe", "brave.exe",
    "python.exe", "pythonw.exe", "code.exe", "devenv.exe", "idea64.exe",
    "node.exe", "git.exe", "ssh.exe", "powershell.exe", "pwsh.exe", "cmd.exe",
    "wechat.exe", "weixin.exe", "qq.exe", "tim.exe", "dingtalk.exe", "wxwork.exe",
    "telegram.exe", "discord.exe", "spotify.exe", "steam.exe", "sogouinput.exe",
}
# 常见合法端口：DNS / NTP / mDNS / SSDP / HTTP(S) / 本地开发服务 / 常用代理
SAFE_PORTS = {53, 80, 123, 443, 5353, 1900, 5357, 1080, 7890,
              3000, 5000, 8000, 8080, 8443, 8888}
# 小写入：只匹配进程名，统一小写比较
_SAFE_PROCS_LOW = {p.lower() for p in SAFE_PROCS}


def _is_private_ip(ip: str) -> bool:
    """回环 / 私有 / 链路本地 / 组播 / 保留地址 —— 都不算"外联"。"""
    import ipaddress
    try:
        a = ipaddress.ip_address(str(ip).split("%")[0].strip())
        return (a.is_loopback or a.is_private or a.is_link_local or
                a.is_multicast or a.is_reserved or a.is_unspecified)
    except Exception:
        return False


# 内置规则初始集（文档 3.1）；详情字段用 data.* / actor.* / target.*
# 原则：只对"真正危险"的行为告警；配置类 / 普通端口变化不告警（仍进报告）。
DEFAULT_RULES = [
    # 新增监听端口：只有带风险标签的才告警，普通程序开端口不再误报
    Rule.from_dict({
        "id": "NET-001", "title": "新增高风险监听端口",
        "when": {"kind": "net.port.new",
                 "data.risk_in": ["高危暴露", "敏感服务", "全网监听"]},
        "severity": "low", "action": "alert", "dedup": 600,
        "explain": "新增有风险的监听端口 {target.port}（{actor.name}，PID {actor.pid}，{data.risk}）",
    }),
    Rule.from_dict({
        "id": "NET-002", "title": "高危端口暴露到全网",
        "when": {"kind": "net.port.listen", "data.risk": "高危暴露"},
        "severity": "high", "action": "alert", "dedup": 900,
        "explain": "高危服务 {target.port}({data.service}) 监听 {target.ip}：{data.detail}",
    }),
    Rule.from_dict({
        "id": "NET-003", "title": "默认网关 MAC 变化（疑似 ARP 欺骗）",
        "when": {"kind": "net.arp.gateway_change"}, "severity": "high",
        "action": "alert", "dedup": 3600,
        "explain": "网关 {target.ip} 的 MAC 变为 {data.mac}，请核对",
    }),
    # 异常外联：白名单进程 / 合法端口 / 内网地址已在源头过滤，这里只兜底
    Rule.from_dict({
        "id": "NET-004", "title": "异常外联",
        "when": {"kind": "net.connection.new",
                 "actor.name_not_in": sorted(SAFE_PROCS),
                 "target.port_not_in": sorted(SAFE_PORTS)},
        "severity": "medium", "action": "alert", "dedup": 900,
        "explain": "进程 {actor.name} 连接 {target.ip}:{target.port}（{data.status}）",
    }),
    # BASE-001 已移除：基线偏差是"配置建议"，写进报告即可，不作为安全告警弹窗。
]


_DEFAULT_BUS: Optional[EventBus] = None


def default_bus() -> EventBus:
    """进程内共享的事件总线（持久化告警到 alerts.json），保证 UI 扫描与桌宠后台监控一致。"""
    global _DEFAULT_BUS
    if _DEFAULT_BUS is None:
        _DEFAULT_BUS = EventBus(persist_path=ALERTS_PATH)
        _DEFAULT_BUS.add_alert_handler(_write_security_log)
    return _DEFAULT_BUS


class SecurityCenter:
    def __init__(self, bus: Optional[EventBus] = None, audit: Optional[AuditLog] = None,
                 rules_path: Optional[list] = None):
        self.bus = bus or default_bus()
        self.audit = audit or AuditLog()
        self.rule_errors: list = []
        self._lock = threading.RLock()
        self._state = self._load_state()
        self.reload_rules(rules_path)

    def reload_rules(self, rules_path: Optional[list] = None) -> None:
        """从 rules/*.yaml 加载规则；加载不到则回退内置 DEFAULT_RULES。"""
        rules, errors = load_yaml_rules(rules_path)
        self.rule_errors = list(errors or [])
        if not rules:
            rules = list(DEFAULT_RULES)
            self.rule_errors.append("YAML 无可用规则，已回退内置 5 条")
        if not self.bus.rules():
            for rule in rules:
                self.bus.add_rule(rule)
        else:
            self.bus.set_rules(rules)

    # ---- 状态（用于“新增”判定与网关 MAC 记账） ----
    def _load_state(self) -> dict:
        try:
            return json.loads(STATE_PATH.read_text(encoding="utf-8"))
        except Exception:
            return {"ports": [], "gateway_mac": ""}

    def _save_state(self) -> None:
        try:
            STATE_PATH.write_text(json.dumps(self._state, ensure_ascii=False, indent=1),
                                  encoding="utf-8")
        except Exception:
            pass

    # ---- 快照 ----
    def snapshot(self, *, active: bool = False, max_hosts: int = 48,
                 progress: Optional[Callable] = None) -> dict:
        ports = net.list_ports()
        connections = net.list_connections()
        scan = net.scan_devices(active=active, max_hosts=max_hosts, progress=progress)
        baseline = host.baseline_check()
        info = host.local_info()
        snap = {
            "generated": now_iso(),
            "mode": "passive+active" if active else "passive",
            "local": info.get("primary") or {},
            "host": {k: info.get(k) for k in ("hostname", "user", "os", "boot_time")},
            "ports": ports,
            "connections": connections,
            "devices": scan.get("devices", []),
            "stats": scan.get("stats", {}),
            "baseline": baseline,
            "risk_count": sum(1 for b in baseline if b["status"] == "risk")
                          + sum(1 for p in ports if p["risk"] == "高危暴露"),
        }
        self._emit_events(snap)
        self._save_state()
        self.audit.note("security_scan", mode=snap["mode"],
                        ports=len(ports), devices=len(snap["devices"]),
                        risks=snap["risk_count"])
        return snap

    def _emit_events(self, snap: dict) -> None:
        old_ports = {str(p) for p in self._state.get("ports", [])}
        cur_ports = set()
        for p in snap["ports"]:
            sig = "%s:%s:%s" % (p["port"], p["pid"], p["address"])
            cur_ports.add(sig)
            ev = make_event(
                "net.port.listen", "info",
                actor={"pid": p["pid"], "name": p["process"]},
                target={"ip": p["address"], "port": p["port"]},
                data={"service": p["service"], "risk": p["risk"],
                      "detail": "监听 %s:%s" % (p["address"], p["port"])},
                source="collector:net",
                dedup_key="port:%s" % sig,
            )
            self.bus.emit(ev)
            if sig not in old_ports:
                # 只有带风险标签的新端口才发 net.port.new，普通程序开端口不告警
                if p.get("risk"):
                    self.bus.emit(make_event(
                        "net.port.new", "low",
                        actor={"pid": p["pid"], "name": p["process"]},
                        target={"ip": p["address"], "port": p["port"]},
                        data={"service": p["service"], "risk": p["risk"]},
                        source="collector:net",
                        dedup_key="portnew:%s" % sig))
        self._state["ports"] = sorted(cur_ports)

        old_conns = set(self._state.get("connections", []))
        cur_conns = set()
        for c in snap["connections"]:
            ip = str(c.get("remote_ip") or "")
            # 回环 / 私有 / 链路本地 / 组播 / 保留地址都不是"外联"，直接跳过
            if not ip or _is_private_ip(ip):
                continue
            # 白名单进程 或 合法端口 的外联，视为正常（如微信、浏览器、DNS、NTP）
            proc_l = str(c.get("process") or "").lower()
            if proc_l in _SAFE_PROCS_LOW or int(c.get("remote_port") or 0) in SAFE_PORTS:
                continue
            sig = "%s:%s:%s" % (c["pid"], ip, c["remote_port"])
            cur_conns.add(sig)
            if sig in old_conns:
                continue
            self.bus.emit(make_event(
                "net.connection.new", "info",
                actor={"pid": c["pid"], "name": c["process"]},
                target={"ip": c["remote_ip"], "port": c["remote_port"]},
                data={"status": c["status"], "first_seen": c["first_seen"]},
                source="collector:net",
                dedup_key="conn:%s:%s:%s" % (c["pid"], c["remote_ip"], c["remote_port"])))
        self._state["connections"] = sorted(cur_conns)[-2000:]

        for d in snap["devices"]:
            self.bus.emit(make_event(
                "lan.device.new", "info",
                target={"ip": d.get("ip", ""), "mac": d.get("mac", "")},
                data={"name": d.get("name", ""), "type": d.get("type", ""),
                      "vendor": d.get("vendor", ""), "ports": d.get("ports", [])},
                source="collector:net", dedup_key="lan:%s" % d.get("ip", "")))

        for b in snap["baseline"]:
            if b["status"] == "risk":
                self.bus.emit(make_event(
                    "baseline.deviation", "info",
                    data={"id": b["id"], "title": b["title"],
                          "detail": b["detail"], "suggest": b["suggest"]},
                    source="collector:host", dedup_key="baseline:%s" % b["id"]))

        gateway_ip = (snap.get("local") or {}).get("gateway", "")
        arp = net.arp_devices()
        gw_mac = next((d["mac"] for d in arp if d["ip"] == gateway_ip), "")
        old_mac = self._state.get("gateway_mac", "")
        if gw_mac and old_mac and gw_mac != old_mac:
            self.bus.emit(make_event(
                "net.arp.gateway_change", "high",
                target={"ip": gateway_ip}, data={"mac": gw_mac, "old_mac": old_mac},
                source="collector:net", dedup_key="arp:%s" % gateway_ip))
        if gw_mac:
            self._state["gateway_mac"] = gw_mac

    # ---- 告警 ----
    def alerts(self, status: str = "") -> list:
        return self.bus.alerts(status)

    def ack(self, alert_id: str) -> bool:
        ok = self.bus.ack(alert_id)
        if ok:
            self.audit.note("alert_ack", alert_id=alert_id)
        return ok

    def close(self, alert_id: str) -> bool:
        ok = self.bus.close(alert_id)
        if ok:
            self.audit.note("alert_close", alert_id=alert_id)
        return ok

    # ---- 报告 ----
    def report(self, snap: dict, fmt: str = "json", path: Optional[str] = None) -> str:
        fmt = fmt.lower()
        if fmt not in ("json", "md", "markdown", "sarif"):
            raise ValueError("不支持的报告格式: %s" % fmt)
        text = render_report(snap, fmt, alerts=self.alerts())
        if path:
            p = Path(path)
        else:
            REPORT_DIR.mkdir(parents=True, exist_ok=True)
            ext = "md" if fmt in ("md", "markdown") else fmt
            p = REPORT_DIR / ("security-%s.%s" % (time.strftime("%Y%m%d-%H%M%S"), ext))
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        self.audit.note("export_report", format=fmt, path=str(p))
        return str(p)

    def evidence(self, snap: dict, name: str = "安全扫描") -> str:
        return self.audit.export_evidence(
            name, events=self.bus.recent(500), alerts=self.alerts(), snapshot=snap)


def render_report(snap: dict, fmt: str, *, alerts: Optional[list] = None) -> str:
    if fmt == "json":
        return json.dumps({"snapshot": snap, "alerts": alerts or []},
                          ensure_ascii=False, indent=2, default=str)
    if fmt in ("md", "markdown"):
        return _markdown(snap, alerts or [])
    return _sarif(snap, alerts or [])


def _markdown(snap: dict, alerts: list) -> str:
    L = ["# sollus · 安全中心报告", "",
         "- 生成时间：%s" % snap.get("generated", ""),
         "- 扫描模式：%s" % snap.get("mode", ""),
         "- 风险项：%s" % snap.get("risk_count", 0), ""]
    L += ["## 本机", ""]
    for k, v in (snap.get("local") or {}).items():
        L.append("- %s：%s" % (k, v))
    L += ["", "## 监听端口", "",
          "| 端口 | 协议 | 进程 | PID | 地址 | 服务 | 风险 |",
          "|---|---|---|---|---|---|---|"]
    for p in snap.get("ports", []):
        L.append("| %s | %s | %s | %s | %s | %s | %s |" % (
            p["port"], p["proto"], p["process"], p["pid"], p["address"],
            p["service"], p["risk"]))
    L += ["", "## 局域网设备", "", "| IP | 设备 | 类型 | 厂商 | 端口 |",
          "|---|---|---|---|---|"]
    for d in snap.get("devices", []):
        L.append("| %s | %s | %s | %s | %s |" % (
            d.get("ip", ""), d.get("name", ""), d.get("type", ""),
            d.get("vendor", ""), ", ".join(map(str, d.get("ports", [])))))
    L += ["", "## 基线检查", ""]
    for b in snap.get("baseline", []):
        L.append("- [%s] %s：%s%s" % (
            b["status"], b["title"], b["detail"],
            ("；建议：" + b["suggest"]) if b["suggest"] else ""))
    L += ["", "## 告警", ""]
    if alerts:
        for a in alerts:
            L.append("- [%s/%s] %s — %s" % (
                a.get("severity"), a.get("status"), a.get("title"), a.get("message")))
    else:
        L.append("- 无告警")
    L += ["", "---", "", "*仅限本人设备与已授权范围使用；报告含本机敏感信息，请妥善保存。*"]
    return "\n".join(L)


def _sarif(snap: dict, alerts: list) -> str:
    rules = []
    seen = set()
    results = []

    def add(rule_id, level, message, uri):
        if rule_id not in seen:
            seen.add(rule_id)
            rules.append({"id": rule_id, "name": rule_id,
                          "shortDescription": {"text": rule_id}})
        results.append({
            "ruleId": rule_id, "level": level,
            "message": {"text": message},
            "locations": [{"physicalLocation": {
                "artifactLocation": {"uri": uri},
                "region": {"startLine": 1, "startColumn": 1}}}],
        })

    for p in snap.get("ports", []):
        if p["risk"] == "高危暴露":
            add("NET-002", "warning",
                "高危端口 %s(%s) 监听 %s" % (p["port"], p["service"], p["address"]),
                "local://ports/%s" % p["port"])
    for b in snap.get("baseline", []):
        if b["status"] == "risk":
            add(b["id"], "warning", "%s：%s" % (b["title"], b["detail"]),
                "local://baseline/%s" % b["id"])
    for a in alerts:
        add("ALERT-%s" % a.get("rule", "UNKNOWN"),
            "error" if a.get("severity") in ("high", "critical") else "warning",
            a.get("message", ""), "local://alerts/%s" % a.get("id", "0"))

    return json.dumps({
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [{
            "tool": {"driver": {"name": "sollus Security Center",
                                "version": "0.1.0", "rules": rules}},
            "results": results,
            "invocations": [{"executionSuccessful": True,
                             "startTimeUtc": snap.get("generated", "")}],
        }],
    }, ensure_ascii=False, indent=2)
