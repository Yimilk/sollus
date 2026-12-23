# -*- coding: utf-8 -*-
"""主机采集与只读安全基线检查。

红线（文档第 5 节）：只读取状态并给出建议命令，绝不自动修改系统配置。
"""
from __future__ import annotations

import os
import subprocess
import time

try:
    import netguard
except ImportError:
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
    import netguard

from . import net

IS_WIN = os.name == "nt"
if IS_WIN:
    try:
        import winreg
    except ImportError:
        winreg = None
else:
    winreg = None


def local_info() -> dict:
    try:
        return netguard.local_info()
    except Exception as e:
        return {"error": str(e)}


def _run_readonly(cmd: list, timeout: int = 4) -> str:
    try:
        flags = subprocess.CREATE_NO_WINDOW if IS_WIN else 0
        out = subprocess.check_output(cmd, shell=IS_WIN, stderr=subprocess.STDOUT,
                                      timeout=timeout, creationflags=flags)
        for enc in ("gbk", "utf-8"):
            try:
                return out.decode(enc)
            except UnicodeDecodeError:
                continue
        return out.decode("utf-8", "replace")
    except Exception:
        return ""


def _reg_read(root, path: str, value: str):
    if not winreg or root is None:
        return None
    try:
        key = winreg.OpenKey(root, path)
        v, _ = winreg.QueryValueEx(key, value)
        winreg.CloseKey(key)
        return v
    except Exception:
        return None


def _autorun_count() -> int:
    if not winreg:
        return 0
    paths = [
        (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run"),
        (winreg.HKEY_LOCAL_MACHINE,
         r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Run"),
    ]
    total = 0
    for root, path in paths:
        try:
            key = winreg.OpenKey(root, path)
            total += winreg.QueryInfoKey(key)[1]
            winreg.CloseKey(key)
        except Exception:
            pass
    return total


def _item(rid, title, status, detail, suggest=""):
    return {"id": rid, "title": title, "status": status, "detail": detail,
            "suggest": suggest, "checked_at": time.strftime("%Y-%m-%d %H:%M:%S")}


def baseline_check() -> list:
    """返回检查项列表。status: pass / risk / unknown；suggest 为建议命令（不执行）。"""
    items = []

    # 1. 防火墙状态
    txt = _run_readonly(["netsh", "advfirewall", "show", "allprofiles", "state"])
    states = []
    for line in txt.splitlines():
        # 中文系统输出「状态 ... 启用/关闭」，英文系统输出「State ... ON/OFF」
        if "State" in line or "状态" in line:
            up = line.upper()
            if "ON" in up or "启用" in line:
                states.append("ON")
            elif "OFF" in up or "关闭" in line:
                states.append("OFF")
    if states:
        off = states.count("OFF")
        items.append(_item(
            "BASE-001", "系统防火墙", "risk" if off else "pass",
            "配置 %d 项，其中 %d 项关闭" % (len(states), off),
            "netsh advfirewall set allprofiles state on" if off else ""))
    else:
        items.append(_item("BASE-001", "系统防火墙", "unknown", "无法读取状态（可能无权限）"))

    # 2. 远程桌面
    deny = _reg_read(winreg.HKEY_LOCAL_MACHINE if winreg else None,
                     r"SYSTEM\CurrentControlSet\Control\Terminal Server",
                     "fDenyTSConnections")
    if deny is None:
        items.append(_item("BASE-002", "远程桌面 RDP", "unknown", "无法读取注册表状态"))
    elif int(deny) == 0:
        items.append(_item("BASE-002", "远程桌面 RDP", "risk", "RDP 已开启",
                           "如无需远程：sysdm.cpl → 远程 → 不允许远程连接"))
    else:
        items.append(_item("BASE-002", "远程桌面 RDP", "pass", "RDP 未开启"))

    # 3. SMB / 文件共享暴露
    exposed = [p for p in net.list_ports()
               if p["port"] == 445 and p["address"] in net.WILDCARD_ADDR]
    items.append(_item(
        "BASE-003", "SMB 文件共享", "risk" if exposed else "pass",
        "445 在 %s 监听" % (exposed[0]["address"] if exposed else "仅本地/未监听"),
        "如无需共享：关闭“文件和打印机共享”或限制防火墙规则" if exposed else ""))

    # 4. UAC
    lua = _reg_read(winreg.HKEY_LOCAL_MACHINE if winreg else None,
                    r"SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System",
                    "EnableLUA")
    items.append(_item(
        "BASE-004", "用户账户控制 UAC", "pass" if lua == 1 else ("risk" if lua == 0 else "unknown"),
        "EnableLUA=%s" % lua,
        "保持 UAC 开启" if lua == 0 else ""))

    # 5. 启动项（信息项，数量异常才提示）
    n = _autorun_count()
    items.append(_item(
        "BASE-005", "开机启动项", "risk" if n > 12 else "pass",
        "Run 键共 %d 项" % n,
        "任务管理器 → 启动 应用中逐项核对" if n > 12 else ""))

    return items
