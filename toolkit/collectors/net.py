# -*- coding: utf-8 -*-
"""网络采集：监听端口、实时连接、ARP 设备、局域网扫描。

底层复用 netguard（psutil 可选），本模块只做归一化与风险标注，不产生副作用。
"""
from __future__ import annotations

import time
from typing import Callable, Optional

try:
    import netguard
except ImportError:  # 允许从任意 cwd 导入
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
    import netguard

try:
    import psutil
except ImportError:
    psutil = None

# 高危服务端口：出现在监听里就值得关注（是否真的暴露看绑定地址）
SENSITIVE_PORTS = {21: "FTP", 23: "Telnet", 445: "SMB", 3389: "RDP",
                   3306: "MySQL", 1433: "MSSQL", 5432: "PostgreSQL",
                   6379: "Redis", 9200: "Elasticsearch"}
WILDCARD_ADDR = {"0.0.0.0", "::", "*"}

_CONN_FIRST_SEEN: dict = {}


def _service(port: int) -> str:
    return netguard.PORTS.get(port, (None, None))[0] or SENSITIVE_PORTS.get(port, "")


def _risk(port: int, addr: str) -> str:
    if port in SENSITIVE_PORTS and addr in WILDCARD_ADDR:
        return "高危暴露"
    if port in SENSITIVE_PORTS:
        return "敏感服务"
    if addr in WILDCARD_ADDR and port not in (80, 443):
        return "全网监听"
    return ""


def list_ports() -> list:
    """监听端口快照：端口/协议/进程/PID/地址/服务/风险标签。"""
    ports = []
    try:
        raw = netguard.local_info().get("listening", [])
    except Exception:
        raw = []
    seen = set()
    for c in raw:
        port = int(c.get("port") or 0)
        proc = c.get("process") or ""
        key = (port, c.get("pid"), proc)
        if key in seen:
            continue
        seen.add(key)
        addr = c.get("ip") or ""
        ports.append({"port": port, "proto": "TCP", "pid": int(c.get("pid") or 0),
                      "process": proc, "address": addr, "service": _service(port),
                      "risk": _risk(port, addr)})
    ports.sort(key=lambda x: x["port"])
    return ports


def list_connections(limit: int = 300) -> list:
    """当前 inet 连接（非 LISTEN），带进程名、远程地址、状态与首次出现时间。"""
    out = []
    if psutil is None:
        return out
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    try:
        conns = psutil.net_connections(kind="inet")
    except Exception:
        return out
    for c in conns:
        if getattr(c, "status", "") == psutil.CONN_LISTEN:
            continue
        raddr = getattr(c, "raddr", None)
        laddr = getattr(c, "laddr", None)
        remote_ip = raddr.ip if raddr else ""
        remote_port = raddr.port if raddr else 0
        pid = c.pid or 0
        pname = ""
        if pid:
            try:
                pname = psutil.Process(pid).name()
            except Exception:
                pass
        key = "%s:%s:%s:%s" % (pid, pname, remote_ip, remote_port)
        first = _CONN_FIRST_SEEN.setdefault(key, now)
        out.append({"pid": pid, "process": pname,
                    "local": "%s:%s" % (laddr.ip if laddr else "", laddr.port if laddr else ""),
                    "remote_ip": remote_ip, "remote_port": int(remote_port),
                    "status": getattr(c, "status", ""), "first_seen": first,
                    "service": _service(int(remote_port))})
        if len(out) >= limit:
            break
    return out


def arp_devices() -> list:
    try:
        return netguard.arp_devices()
    except Exception:
        return []


def scan_devices(*, active: bool = False, max_hosts: int = 48,
                 progress: Optional[Callable] = None) -> dict:
    try:
        return netguard.scan(passive=True, active=active, probe=True,
                             max_hosts=max_hosts, progress=progress)
    except Exception as e:
        return {"error": str(e), "devices": [], "stats": {}, "local": {}}
