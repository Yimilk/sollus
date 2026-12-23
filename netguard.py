# -*- coding: utf-8 -*-
"""netguard —— 本地电脑信息 + 局域网设备发现（纯本地，无需 MCP / 无需授权）。

给桌宠“赛博空间”面板与 AI 工具调用共用。只依赖标准库 + psutil，
 ICMP 用系统 ping（避免原始套接字的管理员权限要求），TCP 用 socket.connect。

主要接口：
  local_info()                 本机配置（系统/CPU/内存/磁盘/网卡/网关/监听端口）
  arp_devices()                被动：解析 ARP 缓存里已出现的设备
  ping_sweep(subnet, ...)      主动：ping 扫网段存活主机
  probe_ports(ip, ports)       主动：tcp connect 探测端口
  scan(passive=True, active=False, ...)  聚合扫描 + 设备类型识别 + 拓扑
  topology_text(result)        把扫描结果渲染成赛博风纯文本（给面板/AI 用）

设备类型：电脑 / 手机 / 服务器 / 摄像头 / 路由器/网关 / 网络设备 / 未知。
识别顺序：OUI 厂商 -> 随机MAC(手机私有地址) -> 端口指纹 -> NetBIOS 名称。
"""
import ipaddress
import os
import platform
import re
import socket
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

try:
    import psutil
except ImportError:
    psutil = None

IS_WIN = os.name == "nt"

# ---------------------------------------------------------------------------
# OUI 库：前缀(去分隔符,大写) -> (厂商, 类别)
# 类别：phone / computer / server / camera / network / appliance / unknown
# ---------------------------------------------------------------------------
OUI = {}
def _reg(prefix, vendor, category):
    for p in prefix.split():
        OUI[p.replace(":", "").replace("-", "").upper()] = (vendor, category)

# 摄像头厂商
_reg("44:19:B6 28:31:52 E0:DA:5A 3C:EF:8C 9C:EA:1B 24:26:42", "Hikvision/海康威视", "camera")
_reg("00:40:8C 00:50:DA AC:CC:8E", "Axis/安讯士", "camera")
_reg("EC:FA:BC 50:C7:BF 14:CF:92 98:DA:C4 E4:95:E6", "TP-Link/普联(含IPC)", "camera")
_reg("00:12:6F 00:1E:58 00:21:57", "Uniview/宇视", "camera")
_reg("00:11:67 00:13:49 00:30:F1", "Vivotek/晶睿", "camera")
_reg("00:1F:3F 00:23:45", "D-Link/友讯(含IPC)", "camera")
# 手机厂商
_reg("3C:22:FB A4:83:E7 F0:18:98 8C:29:37 D8:30:62 84:38:35 F4:F5:D8", "Apple/苹果", "phone")
_reg("44:80:EB 5C:51:4F 38:2C:4A 08:EA:44 98:90:96", "Samsung/三星", "phone")
_reg("28:6C:07 4C:49:E3 7C:DF:A1 68:DF:DD A8:5E:45", "Xiaomi/小米", "phone")
_reg("0C:28:AF 48:4D:7E 8C:1F:64 F0:DC:E2", "Huawei/华为", "phone")
_reg("1C:BF:16 68:3B:8D D4:63:FE", "OPPO/欧珀", "phone")
_reg("20:11:6B 4C:49:E3 10:C7:EB", "vivo/维沃", "phone")
# 电脑 / 笔记本
_reg("00:14:22 B8:CA:3A 5C:C9:D3 00:12:3F", "Dell/戴尔", "computer")
_reg("54:05:DB 68:F7:28 00:1E:65 3C:7C:3F", "Lenovo/联想", "computer")
_reg("00:1F:29 3C:52:82 2C:27:D7 00:24:2B", "HP/惠普", "computer")
_reg("00:11:32 10:A5:D0 88:D7:F6 00:26:18", "ASUS/华硕", "computer")
_reg("00:22:69 00:1E:65 00:23:5B", "Acer/宏碁", "computer")
_reg("00:0D:3A 7C:1E:52 28:6A:AE", "Microsoft Surface/微软", "computer")
# 服务器 / 虚拟化 / 网络
_reg("00:0C:29 00:50:56 00:05:69", "VMware/虚拟机", "server")
_reg("08:00:27", "VirtualBox/虚拟机", "server")
_reg("00:15:5D", "Hyper-V/微软虚拟交换机", "server")
_reg("00:25:90 0C:C4:7A 00:25:B5", "Supermicro/HP服务器", "server")
_reg("00:1B:0D 00:1E:14 74:83:EF 00:A0:C9", "Cisco/思科", "network")
_reg("00:E0:4C 00:1B:21 00:D2:B6", "Realtek/Intel(通用网卡)", "appliance")

CATEGORY_CN = {
    "phone": "手机", "computer": "电脑", "server": "服务器",
    "camera": "摄像头", "network": "路由器/网关", "appliance": "智能设备",
    "unknown": "未知设备",
}
# 端口 -> (服务名, 提示类别)
PORTS = {
    21: ("FTP", "server"), 22: ("SSH", "server"), 23: ("Telnet", "appliance"),
    53: ("DNS", "network"), 80: ("HTTP", None), 110: ("POP3", "server"),
    135: ("MS-RPC", "computer"), 139: ("NetBIOS", "computer"),
    143: ("IMAP", "server"), 443: ("HTTPS", None), 445: ("SMB", "computer"),
    554: ("RTSP", "camera"), 1433: ("MSSQL", "server"), 1883: ("MQTT", "appliance"),
    1900: ("UPnP", "network"), 3306: ("MySQL", "server"), 3389: ("RDP", "computer"),
    37777: ("Dahua-P2P", "camera"), 5432: ("PostgreSQL", "server"),
    8000: ("Hikvision", "camera"), 8080: ("HTTP-ALT", None), 8443: ("HTTPS-ALT", None),
    9000: ("Camera", "camera"), 9200: ("Elasticsearch", "server"),
}
COMMON_SCAN_PORTS = [21, 22, 23, 53, 80, 135, 139, 443, 445, 554, 1900,
                     3306, 3389, 8000, 8080, 8443, 9000]

# 名称关键字 -> 类别
NAME_HINTS = [
    (re.compile(r"hikvision|ipc|cam|camera|dvr|nvr|海康|摄像头", re.I), "camera"),
    (re.compile(r"dahua|大华", re.I), "camera"),
    (re.compile(r"iphone|ipad|android|galaxy|mi\s?\d|huawei|oppo|vivo", re.I), "phone"),
    (re.compile(r"server|srv|nas|synology|群晖|vmware|hyper-v", re.I), "server"),
    (re.compile(r"router|gateway|ap_|bridge|路由|网关", re.I), "network"),
    (re.compile(r"desktop|laptop|pc-|win-|笔记本|电脑", re.I), "computer"),
]

# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------
def _run(cmd, timeout=4):
    """执行命令并返回文本（Windows 用 gbk 解码）。"""
    try:
        out = subprocess.check_output(cmd, shell=IS_WIN, stderr=subprocess.STDOUT,
                                      timeout=timeout)
        for enc in ("gbk", "utf-8"):
            try:
                return out.decode(enc)
            except UnicodeDecodeError:
                continue
        return out.decode("utf-8", "replace")
    except Exception:
        return ""


def _is_local_mac(mac):
    """本地管理位（随机/私有 MAC）：第 2 个十六进制位为 2/6/A/E。"""
    m = mac.replace(":", "").replace("-", "").upper()
    return len(m) >= 2 and m[1] in "26AE"


def _oui(mac):
    m = mac.replace(":", "").replace("-", "").upper()[:6]
    return OUI.get(m, (None, None))


def primary_iface():
    """返回 (名称, IPv4地址, 掩码, 网络对象) —— 取有默认网关的那块网卡。"""
    gateway = None
    if IS_WIN:
        txt = _run(["route", "print", "0.0.0.0"])
        for line in txt.splitlines():
            c = line.split()
            if len(c) >= 5 and c[0] == "0.0.0.0":
                gateway = c[2]
                break
    if not psutil:
        return None
    candidates = []
    for name, addrs in psutil.net_if_addrs().items():
        for a in addrs:
            if a.family == socket.AF_INET and not a.address.startswith("127.") \
                    and not a.address.startswith("169.254."):
                try:
                    net = ipaddress.IPv4Network(f"{a.address}/{a.netmask}", strict=False)
                except ValueError:
                    continue
                candidates.append((name, a.address, a.netmask, net))
    if not candidates:
        return None
    # 选“默认网关落在它的子网里”的那块网卡
    chosen = candidates[0]
    if gateway:
        try:
            gip = ipaddress.IPv4Address(gateway)
            chosen = next((c for c in candidates if gip in c[3]), candidates[0])
        except ValueError:
            pass
    return (*chosen, gateway)


# ---------------------------------------------------------------------------
# 本机信息
# ---------------------------------------------------------------------------
def local_info():
    info = {"hostname": socket.gethostname(), "user": os.environ.get("USERNAME", ""),
            "os": sys.platform, "interfaces": [], "listening": []}
    if psutil:
        try:
            info["os"] = platform_ver()
            info["boot_time"] = time.strftime("%Y-%m-%d %H:%M:%S",
                                              time.localtime(psutil.boot_time()))
            info["cpu"] = {"model": psutil.cpu_count() and _cpu_model() or "",
                           "cores": psutil.cpu_count(logical=False),
                           "threads": psutil.cpu_count(), "usage": psutil.cpu_percent(0.2)}
            vm = psutil.virtual_memory()
            info["memory"] = {"total": vm.total, "used": vm.used,
                              "percent": vm.percent}
            info["disks"] = []
            for p in psutil.disk_partitions():
                try:
                    u = psutil.disk_usage(p.mountpoint)
                    info["disks"].append({"device": p.device, "mount": p.mountpoint,
                                          "total": u.total, "used": u.used,
                                          "percent": u.percent})
                except Exception:
                    pass
            for name, addrs in psutil.net_if_addrs().items():
                row = {"name": name, "mac": "", "ipv4": [], "ipv6": []}
                for a in addrs:
                    if a.family == psutil.AF_LINK:
                        row["mac"] = a.address or ""
                    elif a.family == socket.AF_INET:
                        row["ipv4"].append(a.address)
                    elif a.family == socket.AF_INET6:
                        row["ipv6"].append(a.address)
                if row["ipv4"] or row["mac"]:
                    info["interfaces"].append(row)
            conns = []
            for c in psutil.net_connections(kind="inet"):
                if c.status == psutil.CONN_LISTEN:
                    pname = ""
                    if c.pid:
                        try:
                            pname = psutil.Process(c.pid).name()
                        except Exception:
                            pass
                    conns.append({"ip": c.laddr.ip if c.laddr else "",
                                  "port": c.laddr.port if c.laddr else 0,
                                  "pid": c.pid or 0, "process": pname})
            conns.sort(key=lambda x: x["port"])
            info["listening"] = conns
        except Exception as e:
            info["error"] = str(e)
    ic = primary_iface()
    info["primary"] = {"iface": ic[0], "ip": ic[1], "mask": ic[2],
                       "cidr": str(ic[3]), "gateway": ic[4]} if ic else None
    return info


def _cpu_model():
    if IS_WIN:
        try:
            import winreg
            k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                               r"HARDWARE\DESCRIPTION\System\CentralProcessor\0")
            v, _ = winreg.QueryValueEx(k, "ProcessorNameString")
            winreg.CloseKey(k)
            return (v or "").strip()
        except Exception:
            return platform.processor() or ""
    try:
        for line in open("/proc/cpuinfo", encoding="utf-8", errors="replace"):
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except Exception:
        pass
    return ""


def platform_ver():
    import platform
    return platform.platform()


# ---------------------------------------------------------------------------
# 被动：ARP 缓存
# ---------------------------------------------------------------------------
def arp_devices(include_multicast=False):
    txt = _run(["arp", "-a"])
    out, seen = [], set()
    for line in txt.splitlines():
        m = re.match(r"\s*(\d+\.\d+\.\d+\.\d+)\s+([0-9a-fA-F-]{17})", line)
        if not m:
            continue
        ip, mac = m.group(1), m.group(2).upper().replace("-", ":")
        if not include_multicast and (mac.startswith("FF:FF") or mac.startswith("01:00")
                                      or mac.startswith("01:80") or ip.endswith(".255")):
            continue
        if ip in seen:
            continue
        seen.add(ip)
        out.append({"ip": ip, "mac": mac, "source": "arp"})
    return out


# ---------------------------------------------------------------------------
# 主动：ping 扫网段 / TCP 端口探测 / NetBIOS 名称
# ---------------------------------------------------------------------------
def ping_host(ip, timeout_ms=400, retries=1):
    flag = "-n" if IS_WIN else "-c"
    wflag = "-w" if IS_WIN else "-W"
    w = timeout_ms if IS_WIN else max(1, timeout_ms // 1000)
    cmd = ["ping", flag, str(retries), wflag, str(w), ip]
    try:
        out = subprocess.check_output(cmd, shell=IS_WIN, stderr=subprocess.STDOUT,
                                      timeout=max(2, timeout_ms // 1000 + 2))
        text = out.decode("gbk", "replace") if IS_WIN else out.decode("utf-8", "replace")
        return ("TTL=" in text.upper() or "ttl=" in text.lower())
    except Exception:
        return False


def ping_sweep(subnet=None, hosts=None, max_workers=48, timeout_ms=400,
               progress=None):
    """扫一个 /24（默认取本机所在 /24）或指定 IP 列表。"""
    if hosts is None:
        ic = primary_iface()
        if not ic:
            return []
        net24 = ipaddress.IPv4Network(f"{ic[1]}/24", strict=False)
        hosts = [str(h) for h in net24.hosts()]
    alive = []
    done = [0]
    lock = threading.Lock()

    def work(ip):
        ok = ping_host(ip, timeout_ms)
        with lock:
            done[0] += 1
            if progress and done[0] % 16 == 0:
                progress(done[0], len(hosts))
        return ip if ok else None

    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        for r in ex.map(work, hosts):
            if r:
                alive.append(r)
    return alive


def probe_ports(ip, ports=None, timeout=0.35, max_workers=16):
    ports = ports or COMMON_SCAN_PORTS
    found = []

    def one(port):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(timeout)
        try:
            if s.connect_ex((ip, port)) == 0:
                return port
        except Exception:
            pass
        finally:
            s.close()
        return None

    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        for p in ex.map(one, ports):
            if p:
                found.append(p)
    return sorted(found)


def netbios_name(ip):
    """Windows nbtstat 查 NetBIOS 计算机名；失败返回空。"""
    if not IS_WIN:
        return ""
    txt = _run(["nbtstat", "-A", ip], timeout=3)
    for line in txt.splitlines():
        m = re.match(r"\s*([A-Za-z0-9_\-]{1,15})\s+<00>\s+UNIQUE", line)
        if m:
            return m.group(1).strip()
    return ""


# ---------------------------------------------------------------------------
# 设备类型识别
# ---------------------------------------------------------------------------
def classify_device(dev, gateway_ip=None, local_ip=None):
    mac = dev.get("mac", "") or ""
    ip = dev.get("ip", "")
    ports = dev.get("ports") or []
    name = dev.get("name", "") or ""

    vendor, cat = _oui(mac)
    reasons = []
    if vendor:
        reasons.append(f"OUI:{vendor}")
    if _is_local_mac(mac) and not vendor:
        # 随机/私有 MAC——绝大多数是手机/平板的私有地址
        cat, vendor = "phone", "随机MAC(手机私有地址)"
        reasons.append("随机MAC")

    # 端口指纹
    port_cats = [PORTS.get(p, (None, None))[1] for p in ports]
    port_cats = [c for c in port_cats if c]
    if port_cats:
        from collections import Counter
        pc = Counter(port_cats).most_common(1)[0][0]
        if cat in (None, "unknown") or (pc == "camera" and cat != "camera"):
            cat = pc
            reasons.append("端口特征")

    # 名称关键字
    for rx, c in NAME_HINTS:
        if rx.search(name):
            cat = c
            reasons.append("名称")
            break

    if ip and gateway_ip and ip == gateway_ip:
        cat, vendor = "network", vendor or "默认网关"
        reasons.append("网关")

    return {"type": CATEGORY_CN.get(cat, "未知设备"), "type_key": cat or "unknown",
            "vendor": vendor or "未知厂商", "reason": " / ".join(reasons) or "无特征"}


def _mac_vendor(mac):
    v, _ = _oui(mac or "")
    return v or ("私有地址" if _is_local_mac(mac or "") else "未知")


# ---------------------------------------------------------------------------
# 聚合扫描
# ---------------------------------------------------------------------------
def scan(passive=True, active=False, subnet24=None, probe=True,
         ports=None, max_hosts=64, progress=None):
    """返回统一结构：{local, devices, topology, stats, generated}。"""
    ic = primary_iface()
    local_ip = ic[1] if ic else ""
    gateway_ip = ic[4] if ic else ""
    devices = {}

    if passive:
        for d in arp_devices():
            if d["ip"] in (local_ip, gateway_ip):
                continue
            devices[d["ip"]] = dict(d)

    if active:
        if subnet24:
            hosts = [str(h) for h in ipaddress.IPv4Network(f"{subnet24}/24",
                                                           strict=False).hosts()]
        else:
            hosts = [str(h) for h in ipaddress.IPv4Network(
                f"{local_ip}/24" if local_ip else "192.168.1.0/24", strict=False).hosts()]
        hosts = [h for h in hosts if h != local_ip][:max_hosts]
        for ip in ping_sweep(hosts=hosts, progress=progress):
            if ip not in devices:
                devices[ip] = {"ip": ip, "mac": "", "source": "ping"}
            devices[ip]["alive"] = True
        # 主动扫到的补 MAC（同网段 ARP 缓存通常已更新）
        for d in arp_devices():
            if d["ip"] in devices and not devices[d["ip"]].get("mac"):
                devices[d["ip"]]["mac"] = d["mac"]

    if probe:
        targets = list(devices.values())[:max_hosts]
        # 主动模式：ARP 已知设备(含网关) + ping 存活设备都要探端口，不能漏掉网关等
        # 不在扫描网段内的节点。
        # 所有设备并行探测（端口扫描本身已并发；设备间再并行，避免串行等待超时）。
        # 不调用 netbios_name：nbtstat 在受管网络里常要等十几秒且多半查不到，
        # 设备名改用 MAC 厂商 + IP 尾段，既快又可读。
        def probe_one(d):
            d["ports"] = probe_ports(d["ip"], ports, timeout=0.22, max_workers=24)
            return d

        with ThreadPoolExecutor(max_workers=max(1, min(len(targets), 8))) as ex:
            list(ex.map(probe_one, targets))

    # 网关作为节点
    nodes = []
    if gateway_ip:
        gw = devices.pop(gateway_ip, {"ip": gateway_ip, "mac": "", "source": "route"})
        gw["name"] = gw.get("name") or "网关 / Gateway"
        gw.update(classify_device(gw, gateway_ip, local_ip))
        nodes.append(gw)

    counts = {}
    for ip, d in devices.items():
        d.setdefault("ports", [])
        info = classify_device(d, gateway_ip, local_ip)
        d.update(info)
        if not d.get("name"):
            # 名称优先级：厂商名 > 端口服务 > 类型 + IP尾段
            vend = d.get("vendor", "")
            svc = ""
            for p in d.get("ports", []):
                if PORTS.get(p, (None, None))[0] in ("SSH", "RDP", "HTTP", "RTSP", "SMB"):
                    svc = PORTS[p][0] + "设备"
                    break
            tail = ip.split(".")[-1]
            if vend and vend not in ("未知厂商", "随机MAC(手机私有地址)", "私有地址"):
                d["name"] = "%s·%s" % (vend.split("/")[0], tail)
            elif svc:
                d["name"] = "%s·%s" % (svc, tail)
            else:
                d["name"] = "%s·%s" % (d["type"], tail)
        counts[info["type"]] = counts.get(info["type"], 0) + 1
        nodes.append(d)

    result = {
        "local": {"ip": local_ip, "gateway": gateway_ip, "hostname": socket.gethostname()},
        "devices": nodes,
        "topology": {"center": local_ip, "gateway": gateway_ip,
                     "links": [n["ip"] for n in nodes]},
        "stats": {"total": len(nodes), "by_type": counts,
                  "with_ports": sum(1 for n in nodes if n.get("ports"))},
        "generated": time.strftime("%Y-%m-%d %H:%M:%S"),
        "mode": "passive+active" if active else "passive",
    }
    return result


# ---------------------------------------------------------------------------
# 赛博风文本渲染（面板 / AI 工具输出共用）
# ---------------------------------------------------------------------------
def topology_text(result):
    L = []
    L.append("[SYSTEM] 本机 %s | IP %s | 网关 %s" % (
        result["local"]["hostname"], result["local"]["ip"], result["local"]["gateway"]))
    L.append("[SCAN] 模式=%s 时间=%s 设备数=%d" % (
        result["mode"], result["generated"], result["stats"]["total"]))
    L.append("-" * 56)
    for d in result["devices"]:
        ports = ", ".join("%d(%s)" % (p, PORTS.get(p, ("?",))[0]) for p in d.get("ports", []))
        L.append("  %-15s %-8s %-16s %s" % (
            d["ip"], d["type"], d.get("name", "")[:16], ports))
    L.append("-" * 56)
    by = " | ".join("%s:%d" % (k, v) for k, v in result["stats"]["by_type"].items())
    L.append("[SUM] " + (by or "无设备"))
    return "\n".join(L)


def human_size(n):
    try:
        n = float(n)
    except Exception:
        return str(n)
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return "%d%s" % (round(n), u)
        n /= 1024
    return "%.1fPB" % n


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "passive"
    if mode == "info":
        import json
        print(json.dumps(local_info(), ensure_ascii=False, indent=1, default=str))
    elif mode == "arp":
        for d in arp_devices():
            print(d)
    else:
        active = mode in ("active", "full")
        r = scan(passive=True, active=active, probe=True)
        print(topology_text(r))
        if active:
            import json
            print(json.dumps(r, ensure_ascii=False, indent=1, default=str))
