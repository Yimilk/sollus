# -*- coding: utf-8 -*-
"""安全中心面板（白话版 + 白哥特/暗色/浅色主题）。

给普通用户看的：每个页签都先用大白话解释「这一页是干什么的」，
表头、风险标签、告警规则、状态都翻译成日常中文；鼠标悬停可看原始技术值。
采集与报告仍在 QThread 工作线程执行，UI 线程只渲染。
"""
from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QFrame, QHBoxLayout,
                               QHeaderView, QLabel, QLineEdit, QListWidget, QMessageBox,
                               QProgressBar, QPushButton, QStackedWidget, QSplitter,
                               QTableWidget, QTableWidgetItem, QTextEdit, QVBoxLayout,
                               QWidget)

from ..audit import BASE_DIR
from ..security_center import SecurityCenter
from .theme import active_qss, active_tokens

CFG_PATH = BASE_DIR / "pet_config.json"
SECTIONS = ["总览", "端口", "连接", "设备", "告警", "基线", "报告"]
NAV_LABELS = {
    "总览": "① 一眼看懂",
    "端口": "② 对外开的门",
    "连接": "③ 正在连哪些",
    "设备": "④ 同网设备",
    "告警": "⑤ 异常提醒",
    "基线": "⑥ 安全习惯",
    "报告": "⑦ 体检报告",
}
PAGE_INTRO = {
    "总览": "这一页是总结果：先看「一句话结论」，再看下面「建议先做」；不懂的词点右上角「这些词是什么意思？」。",
    "端口": "「端口」就像电脑上的门。程序开着门，别的设备才可能连进来。看到「很危险」又用不到的门，建议关掉对应程序或在防火墙里拦住。",
    "连接": "这里列出电脑正在和外面说话的程序。大部分是浏览器、聊天软件正常联网；不认识的程序连到陌生地址时再留意。",
    "设备": "和您连在同一个路由器 / Wi-Fi 里的设备。如果出现不认识的设备，说明可能有别人在用您的网络。",
    "告警": "电脑发现可能不对劲的事会记在这里。点一条可以看细节；看完点「我知道了」就不会再算作新提醒。",
    "基线": "几条简单的安全习惯检查：防火墙开没开、远程桌面关没关、文件共享有没有暴露、启动项多不多。",
    "报告": "把这次体检结果导出成文件：普通报告给人看，JSON 给程序读，SARIF 给专业安全工具用。",
}
# 风险标签 → 大白话
RISK_PLAIN = {
    "高危暴露": ("🔴 很危险，建议处理",
               "这是最容易被陌生人盯上的服务（如文件共享/远程桌面/数据库），而且绑定在所有网卡上。"),
    "敏感服务": ("🟠 敏感，请确认",
               "这类服务常用于文件共享、远程控制或数据库。如果只是本机用，建议只绑定 127.0.0.1。"),
    "全网监听": ("🟠 别人能连",
               "程序在 0.0.0.0 或 :: 上等别人来连。如果它只是本地用的（如聊天软件、开发工具），可关掉或只允许本机。"),
    "": ("🟢 正常", "没有命中常见的高危规则。"),
}
SEV_PLAIN = {
    "critical": "🔴 严重",
    "high": "🔴 严重",
    "medium": "🟠 注意",
    "low": "🟡 小提醒",
    "info": "🟢 提示",
}
STATUS_PLAIN = {"open": "还没看", "ack": "我已看过", "closed": "已关闭"}
CONN_STATE = {
    "ESTABLISHED": "正在通信",
    "LISTEN": "等着别人来连",
    "TIME_WAIT": "刚断开、还在收尾",
    "CLOSE_WAIT": "等程序关闭",
    "SYN_SENT": "正在尝试连接",
    "SYN_RECV": "正在握手",
    "FIN_WAIT1": "正在断开",
    "FIN_WAIT2": "正在断开",
    "CLOSING": "正在断开",
    "LAST_ACK": "正在断开",
    "CLOSED": "已关闭",
}
BASE_PLAIN = {"pass": "✅ 正常", "risk": "⚠ 需要改善", "unknown": "❔ 没法判断"}
RULE_PLAIN = {
    "NET-001": "电脑新开了一扇对外通话的门（端口）",
    "NET-002": "一个很危险的端口，任何设备都能连进来",
    "NET-003": "路由器地址可能被冒名顶替（ARP 欺骗）",
    "NET-004": "有个程序连到了不太像正常的地址",
    "BASE-001": "有一项安全习惯没做好",
}
GLOSSARY = [
    ("端口 / 门牌号", "电脑上程序对外说话用的编号。就像房间门牌号，开着的门越多，能进来的路越多。"),
    ("监听 / 对外开门", "程序正在等别人来连接它，相当于「门开着」。"),
    ("所有设备都能连（0.0.0.0 / ::）", "表示同一网络甚至外网的人都可以尝试连接这扇门。"),
    ("只有本机能连（127.0.0.1）", "只有这台电脑自己能用，别人连不进来，通常比较安全。"),
    ("连接 / 正在连哪些", "电脑当前正在和别处通信的程序，比如浏览器访问网站。"),
    ("局域网 / 同网设备", "和您连在同一个路由器或 Wi-Fi 里的电脑、手机、电视等。"),
    ("网关 / 路由器", "家里上网的总入口。"),
    ("MAC / 硬件编号", "网卡的物理地址，像设备身份证号。"),
    ("ARP 欺骗", "有人在局域网里冒充路由器，试图把您的流量引到他那里。"),
    ("告警 / 异常提醒", "电脑发现可能不对劲的事情时记下的提醒。"),
    ("基线 / 安全习惯检查", "几条常见安全设置检查：防火墙、远程桌面、文件共享等。"),
    ("风险项 / 需要留意", "体检里被标记为「应该看一眼」的项目数量。"),
    ("主动扫描 / 深入扫一下", "会主动探测同网络里的其他设备，可能被对方防火墙记录。"),
    ("SARIF", "一种给专业安全工具看的报告格式，普通人看 Markdown 报告就行。"),
]


class ScanWorker(QThread):
    progress = Signal(int, int)
    done = Signal(dict)

    def __init__(self, active: bool = False, parent=None):
        super().__init__(parent)
        self.active = active

    def run(self):
        try:
            center = SecurityCenter()
            snap = center.snapshot(
                active=self.active, max_hosts=48,
                progress=lambda a, b: self.progress.emit(int(a), int(b)))
            self.done.emit({"ok": True, "snapshot": snap, "alerts": center.alerts(),
                            "center": center})
        except Exception as e:
            self.done.emit({"ok": False, "error": str(e)})


class RiskRing(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(96, 96)
        self.value = 0
        self.total = 1

    def set_value(self, value, total=1):
        self.value = max(0, int(value))
        self.total = max(1, int(total))
        self.update()

    def paintEvent(self, _ev):
        t = active_tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = self.rect().adjusted(6, 6, -6, -6)
        p.setPen(QPen(QColor(t["border"]), 8))
        p.drawEllipse(rect)
        frac = min(1.0, self.value / self.total)
        p.setPen(QPen(QColor(t["danger"] if self.value else t["ok"]), 8))
        p.drawArc(rect, 90 * 16, int(-360 * 16 * frac))
        p.setPen(QColor(t["text"]))
        f = QFont(t.get("font_serif", t["font_mono"]), 20, QFont.Bold)
        p.setFont(f)
        p.drawText(self.rect(), Qt.AlignCenter, str(self.value))
        p.end()


def _plain_addr(addr: str) -> str:
    a = (addr or "").strip()
    if a in ("0.0.0.0", "::", "*"):
        return "任何设备能连"
    if a in ("127.0.0.1", "::1", "localhost"):
        return "仅本机"
    if a:
        return "仅此网卡(%s)" % a
    return "未知"


def _plain_risk(risk: str) -> str:
    text, _explain = RISK_PLAIN.get(risk or "", RISK_PLAIN[""])
    return text


def _plain_sev(sev: str) -> str:
    return SEV_PLAIN.get(str(sev or "").lower(), str(sev or ""))


def _plain_rule(rule: str, fallback: str = "") -> str:
    return RULE_PLAIN.get(str(rule or ""), fallback or str(rule or ""))


class SecurityCenterDialog(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("sollus · 安全中心（电脑体检）")
        self.setWindowFlags(Qt.Window | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setMinimumSize(900, 600)
        self.setObjectName("root")
        self.setStyleSheet(active_qss())
        self.snapshots = {}
        self.snap = None
        self.alerts = []
        self.center = SecurityCenter()
        self.worker = None
        self._scanning = False
        self._build_ui()
        x, y, w, h = self._load_geometry()
        self.setGeometry(x, y, w, h)

    def apply_theme(self):
        self.setStyleSheet(active_qss())
        if hasattr(self, "ring"):
            self.ring.update()

    # ---------- UI ----------
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(8)

        shell = QFrame()
        shell.setObjectName("shell")
        sl = QVBoxLayout(shell)
        sl.setContentsMargins(14, 12, 14, 10)
        sl.setSpacing(8)
        root.addWidget(shell, 1)

        head = QHBoxLayout()
        title = QLabel("✦ 安全中心 · 电脑体检 ✦")
        title.setObjectName("title")
        title.setToolTip("这里用大白话帮您看：电脑有没有对外开门、同网都有谁、有没有异常。")
        head.addWidget(title)
        head.addStretch()
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("搜一搜：端口 / 程序 / 说明（Ctrl+F）")
        self.filter.setMaximumWidth(230)
        self.filter.setToolTip("在当前这一页里搜索文字；Esc 关闭窗口，F5 重新体检。")
        self.filter.textChanged.connect(self._apply_filter)
        head.addWidget(self.filter)
        b_help = QPushButton("这些词是什么意思？")
        b_help.setObjectName("b_help")
        b_help.setToolTip("不懂「端口 / 监听 / 网关」？点这里看白话解释。")
        b_help.clicked.connect(self._show_glossary)
        head.addWidget(b_help)
        b_export = QPushButton("导出体检报告")
        b_export.setToolTip("把这次体检结果导出成普通报告、数据文件或专业格式。")
        b_export.clicked.connect(self._export_current)
        head.addWidget(b_export)
        b_min = QPushButton("—")
        b_min.setFixedWidth(32)
        b_min.clicked.connect(self.showMinimized)
        head.addWidget(b_min)
        b_close = QPushButton("×")
        b_close.setFixedWidth(32)
        b_close.clicked.connect(self.hide)
        head.addWidget(b_close)
        sl.addLayout(head)

        sub = QLabel("不用懂技术：这里用大白话告诉您——电脑有没有对别人开门、同一个网络里都有谁、有没有异常。")
        sub.setObjectName("dim")
        sub.setWordWrap(True)
        sl.addWidget(sub)

        kpis = QHBoxLayout()
        self.kpi = {}
        self.kpi_tiles = {}
        for key, caption, tip in (
                ("risk", "需要留意", "体检里被标记为「应该看一眼」的项目数。点左边「⑥ 安全习惯」看详情。"),
                ("ports", "对外开的门", "电脑正在等别人来连接的门（专业叫「端口」）。数字越大不代表越危险，看「安全提示」一列。"),
                ("devices", "同网设备", "和您连在同一个路由器 / Wi-Fi 里的设备数量。"),
                ("alerts", "新提醒", "还没点「我知道了」的异常提醒。到「⑤ 异常提醒」里查看。"),):
            tile = QFrame()
            tile.setObjectName("kpi")
            tile.setToolTip(tip)
            v = QVBoxLayout(tile)
            v.setContentsMargins(12, 6, 12, 6)
            v.setSpacing(0)
            num = QLabel("—")
            num.setObjectName("kpiNum")
            num.setToolTip(tip)
            cap = QLabel(caption)
            cap.setObjectName("kpiCap")
            cap.setToolTip(tip)
            v.addWidget(num); v.addWidget(cap)
            kpis.addWidget(tile)
            self.kpi[key] = num
            self.kpi_tiles[key] = tile
        sl.addLayout(kpis)

        self.banner = QLabel(PAGE_INTRO["总览"])
        self.banner.setObjectName("banner")
        self.banner.setWordWrap(True)
        sl.addWidget(self.banner)

        self.progress = QProgressBar()
        self.progress.setVisible(False)
        sl.addWidget(self.progress)

        split = QSplitter(Qt.Horizontal)
        self.nav = QListWidget()
        self.nav.setObjectName("nav")
        self.nav.setFixedWidth(150)
        self.nav.addItems([NAV_LABELS[s] for s in SECTIONS])
        self.nav.currentRowChanged.connect(self._on_nav)
        split.addWidget(self.nav)

        self.stack = QStackedWidget()
        for name in SECTIONS:
            self.stack.addWidget(self._make_page(name))
        split.addWidget(self.stack)
        split.setSizes([150, 840])
        sl.addWidget(split, 1)

        status = QHBoxLayout()
        self.status = QLabel("准备好了 · 按 F5 或点「重新体检」开始")
        self.status.setObjectName("hint")
        status.addWidget(self.status)
        status.addStretch()
        hint = QLabel("F5 重新体检 · Ctrl+F 搜索 · Esc 关闭 · 不认识的字鼠标停上面看提示")
        hint.setObjectName("hint")
        status.addWidget(hint)
        sl.addLayout(status)

        self.nav.setCurrentRow(0)
        QTimer.singleShot(120, lambda: self.scan(False))

    def _make_page(self, name):
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(10, 4, 10, 4)
        v.setSpacing(8)

        if name == "总览":
            top = QHBoxLayout()
            self.ring = RiskRing()
            self.ring.setToolTip("圈里的数字 = 还没看的新提醒数量；圆环越满，积攒的提醒越多。")
            top.addWidget(self.ring)
            self.overview_text = QTextEdit()
            self.overview_text.setReadOnly(True)
            self.overview_text.setToolTip("先看「一句话结论」，再看「建议先做」。")
            top.addWidget(self.overview_text, 1)
            v.addLayout(top)
            v.addWidget(QLabel("最近的提醒（点左边「⑤ 异常提醒」看全部）"))
            self.overview_alerts = QTextEdit()
            self.overview_alerts.setReadOnly(True)
            v.addWidget(self.overview_alerts, 1)
            return page

        if name in ("端口", "连接", "设备", "告警", "基线"):
            bar = QHBoxLayout()
            lbl = QLabel(NAV_LABELS[name].split(" ", 1)[-1])
            lbl.setObjectName("dim")
            bar.addWidget(lbl)
            bar.addStretch()
            if name == "设备":
                a = QPushButton("深入扫一下")
                a.setToolTip("会主动探测同网络里的设备，可能被对方防火墙记录；普通查看用「重新体检」就够。")
                a.clicked.connect(lambda: self.scan(True))
                bar.addWidget(a)
            b = QPushButton("重新体检")
            b.setToolTip("重新采集一次这台电脑的网络和系统状态。")
            b.clicked.connect(lambda: self.scan(False))
            bar.addWidget(b)
            c = QPushButton("复制这一页")
            c.setToolTip("把当前这一页表格里的内容复制成文字。")
            c.clicked.connect(self._copy_current)
            bar.addWidget(c)
            if name == "告警":
                k = QPushButton("我知道了（标记已看）")
                k.setObjectName("primary")
                k.setToolTip("选中的提醒标记为已看过，不再算「新提醒」。")
                k.clicked.connect(self._ack_selected)
                bar.addWidget(k)
            v.addLayout(bar)
            headers = {
                "端口": ["门牌号（端口）", "协议", "哪个程序", "程序编号", "谁能连进来", "这通常是干嘛的", "安全提示"],
                "连接": ["哪个程序", "程序编号", "本机地址", "连到哪里", "现在状态", "第一次看到"],
                "设备": ["地址", "名字", "像什么", "品牌线索", "硬件编号", "开着哪些门"],
                "告警": ["严重程度", "时间", "哪条规则", "处理状态", "用大白话解释"],
                "基线": ["结果", "检查项", "说明", "建议怎么做"],
            }[name]
            table = QTableWidget(0, len(headers))
            table.setHorizontalHeaderLabels(headers)
            table.verticalHeader().setVisible(False)
            table.setSelectionBehavior(QAbstractItemView.SelectRows)
            table.setEditTriggers(QAbstractItemView.NoEditTriggers)
            table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
            table.setAlternatingRowColors(True)
            table.setWordWrap(True)
            table.setToolTip("鼠标停在格子上可以看到原始技术值；看不懂点右上角「这些词是什么意思？」")
            v.addWidget(table, 1)
            setattr(self, "table_" + name, table)
            return page

        # 报告
        tip = QLabel("导出三种格式：普通报告给人看；JSON 给程序读；SARIF 给专业安全工具。"
                     "点完会自动复制文件路径。")
        tip.setObjectName("dim")
        tip.setWordWrap(True)
        v.addWidget(tip)
        bar = QHBoxLayout()
        for fmt, label, help_text in (
                ("md", "导出普通报告（Markdown）", "一张能直接看懂的体检报告。"),
                ("json", "导出数据（JSON）", "给程序或以后对比用的原始数据。"),
                ("sarif", "导出给安全工具的（SARIF）", "专业静态分析工具通用格式，普通人不用看。")):
            b = QPushButton(label)
            b.setToolTip(help_text)
            b.clicked.connect(lambda _=False, f=fmt: self._make_report(f))
            bar.addWidget(b)
        bar.addStretch()
        v.addLayout(bar)
        self.report_text = QTextEdit()
        self.report_text.setReadOnly(True)
        v.addWidget(self.report_text, 1)
        return page

    # ---------- 数据 ----------
    def scan(self, active=False):
        if self._scanning:
            return
        self._scanning = True
        self.progress.setVisible(True)
        self.progress.setValue(0)
        self.status.setText("正在体检（%s）…" % ("深入探测同网设备" if active else "查看本机状态"))
        self.worker = ScanWorker(active=active, parent=self)
        self.worker.progress.connect(self._on_progress)
        self.worker.done.connect(self._on_done)
        self.worker.start()

    def _on_progress(self, a, b):
        self.progress.setValue(int(a * 100 / max(1, b)))

    def _on_done(self, payload):
        self._scanning = False
        self.progress.setVisible(False)
        if not payload.get("ok"):
            self.status.setText("体检失败：" + str(payload.get("error", ""))[:80])
            QMessageBox.warning(self, "体检失败", str(payload.get("error")))
            return
        self.snap = payload["snapshot"]
        self.alerts = payload.get("alerts", [])
        self.center = payload.get("center", self.center)
        self.status.setText("数据时间 %s · 体检完成" % self.snap.get("generated", ""))
        self._render()

    def _plain_summary(self):
        snap = self.snap or {}
        ports = snap.get("ports", [])
        devices = snap.get("devices", [])
        conns = snap.get("connections", [])
        baseline = snap.get("baseline", [])
        unread = [a for a in self.alerts if a.get("status") == "open"]
        high_unread = [a for a in unread if str(a.get("severity")).lower() in ("high", "critical")]
        dangerous = [p for p in ports if p.get("risk") == "高危暴露"]
        sensitive = [p for p in ports if p.get("risk") == "敏感服务"]
        wildcard = [p for p in ports if p.get("risk") == "全网监听"]
        risk_base = [b for b in baseline if b.get("status") == "risk"]
        unknown_base = [b for b in baseline if b.get("status") == "unknown"]
        all_clear = not (dangerous or risk_base or high_unread)

        lines = []
        if dangerous or high_unread:
            lines.append("【一句话】有 %d 项比较危险，建议先处理（见下面「建议先做」）。"
                         % (len(dangerous) + len(high_unread)))
        elif risk_base or sensitive or wildcard or unread:
            lines.append("【一句话】整体还能用，有 %d 项可以留意一下。" % len(risk_base + sensitive + wildcard + unread))
        else:
            lines.append("【一句话】目前没发现明显的问题，放心用。")

        lines.append("")
        lines.append("【怎么看】")
        if dangerous:
            detail = "、".join("端口 %s（%s）" % (p.get("port"), p.get("service") or p.get("process") or "未知程序")
                             for p in dangerous[:3])
            lines.append("· 对外开的门：%d 扇里藏着一个很危险的：%s —— 任何设备都能连进来。" % (len(ports), detail))
        else:
            lines.append("· 对外开的门：%d 扇，暂时没有最危险的那一类。" % len(ports))
        if wildcard:
            lines.append("· 其中 %d 扇门任何设备都能连进来；用不到的程序可以关掉，或只允许本机使用。" % len(wildcard))
        if sensitive:
            lines.append("· 另有 %d 个敏感服务（如文件共享/远程控制），确认是您自己开的那就没事。" % len(sensitive))
        lines.append("· 正在连出去的程序：%d 个（浏览器、聊天软件联网属于正常）。" % len(conns))
        if devices:
            lines.append("· 同一个网络里有 %d 台设备；如果有不认识的设备，建议改一下 Wi-Fi 密码。" % len(devices))
        if baseline:
            lines.append("· 安全习惯检查：%d 项正常，%d 项需要改善%s。" % (
                sum(1 for b in baseline if b.get("status") == "pass"), len(risk_base),
                "，%d 项没法判断" % len(unknown_base) if unknown_base else ""))
        lines.append("· 异常提醒：%d 条还没看%s。" % (
            len(unread), "，其中 %d 条比较严重" % len(high_unread) if high_unread else ""))

        actions = []
        for p in dangerous[:2]:
            actions.append("处理端口 %s（%s）：在 Windows 防火墙里拦住它，或关掉不用的文件共享/远程桌面功能。"
                           % (p.get("port"), p.get("service") or p.get("process") or "未知程序"))
        for p in sensitive[:1]:
            actions.append("确认端口 %s 是您自己开的；如果不是，关掉对应程序，或让它只对本机开放。"
                           % p.get("port"))
        for b in risk_base[:2]:
            actions.append("安全习惯「%s」：%s" % (b.get("title", ""), b.get("suggest") or "按说明调整一下"))
        if unread:
            actions.append("到「⑤ 异常提醒」看看那 %d 条新提醒，标红的优先看；看完点「我知道了」。" % len(unread))
        if not actions:
            actions.append("目前没有必须马上做的事；过一段时间再体检一次就好。")
        lines.append("")
        lines.append("【建议先做】")
        for i, a in enumerate(actions[:5], 1):
            lines.append("%d. %s" % (i, a))
        lines.append("")
        lines.append("看不懂的词（端口/监听/网关/ARP…）点右上角「这些词是什么意思？」。")
        return "\n".join(lines)

    def _render(self):
        snap = self.snap or {}
        self.kpi["risk"].setText(str(snap.get("risk_count", 0)))
        self.kpi["ports"].setText(str(len(snap.get("ports", []))))
        self.kpi["devices"].setText(str(len(snap.get("devices", []))))
        unread = sum(1 for a in self.alerts if a.get("status") == "open")
        self.kpi["alerts"].setText(str(unread))
        if hasattr(self, "ring"):
            self.ring.set_value(unread, max(1, len(self.alerts) or 1))

        self.overview_text.setPlainText(self._plain_summary())
        alert_lines = []
        sev_rank = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}
        for a in sorted(self.alerts, key=lambda x: sev_rank.get(str(x.get("severity")).lower(), 9))[:8]:
            alert_lines.append("%s  %s  %s  [%s]" % (
                _plain_sev(a.get("severity")), a.get("ts", ""),
                _plain_rule(a.get("rule"), a.get("title", "")), a.get("message", "")))
        self.overview_alerts.setPlainText("\n".join(alert_lines) or "目前没有异常提醒，挺好。")

        self._fill("端口", [[
            p["port"], p["proto"], p["process"], p["pid"],
            _plain_addr(p["address"]), p["service"] or "未知", _plain_risk(p["risk"]),
        ] for p in snap.get("ports", [])], tips={
            4: lambda p: "原始地址：%s（0.0.0.0/:: 表示监听所有网卡）" % p.get("address", ""),
            6: lambda p: "%s\n%s" % RISK_PLAIN.get(p.get("risk") or "", RISK_PLAIN[""]),
        })
        self._fill("连接", [[
            c["process"], c["pid"], c["local"],
            "%s:%s" % (c["remote_ip"], c["remote_port"]),
            CONN_STATE.get(str(c.get("status") or "").upper(), c.get("status") or ""),
            c["first_seen"],
        ] for c in snap.get("connections", [])], tips={
            4: lambda c: "原始状态：%s" % c.get("status", ""),
        })
        self._fill("设备", [[
            d.get("ip", ""), d.get("name", ""), d.get("type", ""),
            d.get("vendor", ""), d.get("mac", ""),
            ", ".join(map(str, d.get("ports", []))) or "—",
        ] for d in snap.get("devices", [])], tips={
            2: lambda d: "设备类型是系统根据厂商/端口推测的，不一定完全准确。",
        })
        self._alert_ids = [a.get("id", "") for a in self.alerts]
        self._fill("告警", [[
            _plain_sev(a.get("severity")), a.get("ts", ""),
            _plain_rule(a.get("rule"), a.get("title", "")),
            STATUS_PLAIN.get(a.get("status", ""), a.get("status", "")),
            a.get("message", ""),
        ] for a in self.alerts], tips={
            0: lambda a: "原始级别：%s" % a.get("severity", ""),
            2: lambda a: "原始规则：%s（%s）" % (a.get("rule", ""), a.get("title", "")),
            3: lambda a: "原始状态：%s" % a.get("status", ""),
        })
        self._fill("基线", [[
            BASE_PLAIN.get(b.get("status", ""), b.get("status", "")),
            b.get("title", ""), b.get("detail", ""), b.get("suggest", ""),
        ] for b in snap.get("baseline", [])], tips={
            0: lambda b: "原始结果：%s" % b.get("status", ""),
        })
        self._refresh_banner()

    def _fill(self, name, rows, tips=None):
        table = getattr(self, "table_" + name, None)
        if table is None:
            return
        raw = rows
        table.setRowCount(0)
        for r, row in enumerate(rows):
            table.insertRow(r)
            for c, val in enumerate(row):
                item = QTableWidgetItem(str(val))
                if name == "告警" and c == 0 and str(val).startswith("🔴"):
                    item.setForeground(QColor(active_tokens()["danger"]))
                if name == "基线" and c == 0 and str(val).startswith("⚠"):
                    item.setForeground(QColor(active_tokens()["danger"]))
                if name == "端口" and c == 6 and str(val).startswith("🔴"):
                    item.setForeground(QColor(active_tokens()["danger"]))
                if tips and c in tips:
                    try:
                        item.setToolTip(str(tips[c](raw[r])))
                    except Exception:
                        pass
                table.setItem(r, c, item)
        table.resizeRowsToContents()
        self._apply_filter(self.filter.text())

    def _apply_filter(self, text):
        t = (text or "").strip().lower()
        for name in ("端口", "连接", "设备", "告警", "基线"):
            table = getattr(self, "table_" + name, None)
            if table is None:
                continue
            for r in range(table.rowCount()):
                hit = not t or any(
                    t in (table.item(r, c).text().lower() if table.item(r, c) else "")
                    for c in range(table.columnCount()))
                table.setRowHidden(r, not hit)

    def _on_nav(self, row):
        self.stack.setCurrentIndex(max(0, row))
        self._refresh_banner()

    def _refresh_banner(self):
        try:
            name = SECTIONS[max(0, self.stack.currentIndex())]
            self.banner.setText(PAGE_INTRO.get(name, ""))
        except Exception:
            pass

    def go(self, section: str):
        alias = {"ports": "端口", "connections": "连接", "devices": "设备",
                 "alerts": "告警", "baseline": "基线", "report": "报告",
                 "overview": "总览", "总览": "总览"}
        name = alias.get(section, section)
        if name in SECTIONS:
            self.nav.setCurrentRow(SECTIONS.index(name))
        self.apply_theme()
        self.show(); self.raise_(); self.activateWindow()

    # ---------- 操作 ----------
    def _current_table(self):
        name = SECTIONS[self.stack.currentIndex()]
        return getattr(self, "table_" + name, None)

    def _copy_current(self):
        table = self._current_table()
        if table is None:
            return
        rows = []
        for r in range(table.rowCount()):
            if table.isRowHidden(r):
                continue
            rows.append("\t".join(table.item(r, c).text() if table.item(r, c) else ""
                                   for c in range(table.columnCount())))
        QApplication.clipboard().setText("\n".join(rows))
        self.status.setText("已复制这一页 %d 行" % len(rows))

    def _ack_selected(self):
        table = getattr(self, "table_告警", None)
        rows = table.selectionModel().selectedRows() if table and table.selectionModel() else []
        if not rows:
            self.status.setText("请先在「异常提醒」里选中一条")
            return
        row = rows[0].row()
        ids = getattr(self, "_alert_ids", [])
        aid = ids[row] if 0 <= row < len(ids) else ""
        if aid and self.center.ack(aid):
            self.status.setText("已标记为看过")
            self.scan(False)
        else:
            self.status.setText("没找到这条提醒（可能已经处理过了）")

    def _show_glossary(self):
        lines = ["下面这些词，是这页里最常出现的「行话」：", ""]
        for term, desc in GLOSSARY:
            lines.append("◆ %s" % term)
            lines.append("    %s" % desc)
            lines.append("")
        QMessageBox.information(self, "白话小词典", "\n".join(lines))

    def _export_current(self):
        if self.snap is None:
            self.status.setText("还没体检，先按 F5 或点「重新体检」")
            return
        self.nav.setCurrentRow(SECTIONS.index("报告"))
        self._make_report("md")

    def _make_report(self, fmt):
        if self.snap is None:
            self.status.setText("还没体检，先按 F5 或点「重新体检」")
            return
        try:
            path = self.center.report(self.snap, fmt)
            self.report_text.setPlainText(Path(path).read_text(encoding="utf-8"))
            self.status.setText("报告已生成，并复制了文件路径：" + path)
            QApplication.clipboard().setText(path)
        except Exception as e:
            QMessageBox.warning(self, "导出失败", str(e))

    # ---------- 几何记忆 ----------
    def _load_geometry(self):
        try:
            cfg = json.loads(CFG_PATH.read_text(encoding="utf-8"))
            g = (cfg.get("panels") or {}).get("security_center") or {}
            return (int(g.get("x", 120)), int(g.get("y", 90)),
                    int(g.get("w", 1020)), int(g.get("h", 700)))
        except Exception:
            return 120, 90, 1020, 700

    def _save_geometry(self):
        try:
            cfg = json.loads(CFG_PATH.read_text(encoding="utf-8"))
        except Exception:
            cfg = {}
        cfg.setdefault("panels", {})["security_center"] = {
            "x": self.x(), "y": self.y(), "w": self.width(), "h": self.height()}
        try:
            CFG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2),
                                encoding="utf-8")
        except Exception:
            pass

    def closeEvent(self, ev):
        self._save_geometry()
        try:
            if self.worker and self.worker.isRunning():
                self.worker.requestInterruption()
        except Exception:
            pass
        ev.ignore()
        self.hide()

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key_Escape:
            self.hide()
        elif ev.key() == Qt.Key_F5:
            self.scan(False)
        elif ev.modifiers() & Qt.ControlModifier and ev.key() == Qt.Key_F:
            self.filter.setFocus()
        elif ev.modifiers() & Qt.ControlModifier and ev.key() == Qt.Key_K:
            self.filter.setFocus()
        else:
            super().keyPressEvent(ev)


_DLG = None


def open_security_center(parent=None, section=""):
    """供桌宠右键菜单 / 关键词路由调用；重复调用复用同一面板。"""
    global _DLG
    if _DLG is None:
        _DLG = SecurityCenterDialog(parent)
    _DLG.apply_theme()
    _DLG.show()
    _DLG.raise_()
    _DLG.activateWindow()
    if section:
        _DLG.go(section)
    return _DLG


if __name__ == "__main__":
    import sys
    app = QApplication(sys.argv)
    d = SecurityCenterDialog()
    d.show()
    sys.exit(app.exec())
