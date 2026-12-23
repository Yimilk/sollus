# -*- coding: utf-8 -*-
"""cyber_panel —— 桌宠的「赛博空间」接入面板。

010101 乱码启动动画 + 终端风本机信息 / 局域网设备表 / ASCII 拓扑。
数据来自 netguard 模块；扫描在后台线程执行，避免卡住桌宠 UI。

独立可用：
    python cyber_panel.py
作为模块：
    CyberPanel(parent).show()  # 自带启动动画
"""
import random
import sys
import time
from PySide6.QtCore import Qt, QThread, Signal, QTimer, QRectF
from PySide6.QtGui import (QFont, QColor, QPainter, QPen, QBrush, QTextCursor,
                           QCursor)
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                               QPushButton, QTextEdit, QApplication,
                               QSplitter, QProgressBar, QLineEdit, QTableWidget,
                               QTableWidgetItem, QHeaderView, QCheckBox,
                               QAbstractItemView)

import netguard

GREEN = "#5cff9d"
CYAN = "#4fe8ff"
AMBER = "#ffc861"
RED = "#ff6b6b"
DIM = "#2e6b4f"
BG = "#050e0a"
PANEL = "#08170f"
PANEL2 = "#0b1f15"

FONT_MONO = "Consolas, 'Courier New', monospace"


# ---------------------------------------------------------------------------
# 后台扫描线程
# ---------------------------------------------------------------------------
class ScanWorker(QThread):
    progress = Signal(int, int)
    done = Signal(dict)

    def __init__(self, active=False, parent=None):
        super().__init__(parent)
        self.active = active

    def run(self):
        try:
            r = netguard.scan(passive=True, active=self.active, probe=True,
                              max_hosts=48,
                              progress=lambda a, b: self.progress.emit(a, b))
            self.done.emit(r)
        except Exception as e:
            self.done.emit({"error": str(e)})


class InfoWorker(QThread):
    done = Signal(dict)

    def run(self):
        try:
            self.done.emit(netguard.local_info())
        except Exception as e:
            self.done.emit({"error": str(e)})


# ---------------------------------------------------------------------------
# 启动动画：字符雨 + 解码
# ---------------------------------------------------------------------------
class BootOverlay(QWidget):
    """覆盖在面板之上的接入动画，结束后自动隐藏并回调。"""
    finished = Signal()

    def __init__(self, parent, width=760, height=560):
        super().__init__(parent)
        self.setGeometry(0, 0, width, height)
        self.setAttribute(Qt.WA_TranslucentBackground, False)
        self.setStyleSheet(f"background:{BG};")
        self.setAutoFillBackground(True)
        self.w, self.h = width, height
        self.cols = 0
        self.columns = []
        self.tick = 0
        self.duration = 46          # ~ 3.2s @70ms
        self.lines = [
            "ESTABLISHING SECURE UPLINK ...",
            "ACCESSING LOCAL NODE .......... OK",
            "MAP ENUMERATION ............... OK",
            "ARP CACHE DUMP ................ OK",
            "PORT FINGERPRINT .............. OK",
            "DECRYPTING DEVICE SIGNATURES .. OK",
            "CYBERSPACE READY.",
        ]
        self.timer = QTimer(self)
        self.timer.setInterval(70)
        self.timer.timeout.connect(self._step)
        self._init_rain()

    def _init_rain(self):
        self.cols = max(1, self.w // 14)
        chars = "01アイウエオカキクケコサシスセソナニヌネノ01"
        for i in range(self.cols):
            n = random.randint(6, 26)
            self.columns.append({
                "y": random.randint(-self.h, 0),
                "speed": random.uniform(3, 11),
                "chars": [random.choice(chars) for _ in range(n)],
            })

    def start(self):
        self.show()
        self.raise_()
        self.timer.start()

    def stop(self):
        self.timer.stop()

    def _step(self):
        self.tick += 1
        for c in self.columns:
            c["y"] += c["speed"]
            if c["y"] - len(c["chars"]) * 16 > self.h:
                c["y"] = -random.randint(10, 200)
                c["speed"] = random.uniform(3, 11)
        self.update()
        if self.tick >= self.duration:
            self.timer.stop()
            self.finished.emit()
            self.hide()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(BG))
        font = QFont("Consolas", 11)
        p.setFont(font)
        # 字符雨
        for ci, c in enumerate(self.columns):
            x = ci * 14
            for i, ch in enumerate(c["chars"]):
                y = c["y"] - i * 16
                if 0 < y < self.h:
                    a = max(0, 220 - i * 8)
                    col = QColor(GREEN if i == 0 else DIM)
                    col.setAlpha(a)
                    p.setPen(col)
                    p.drawText(x, int(y), ch)
        # 解码进度面板
        phase = min(len(self.lines), int(self.tick / self.duration * len(self.lines)) + 1)
        box = QRectF(self.w * 0.5 - 250, self.h * 0.5 - 110, 500, 220)
        p.fillRect(box, QColor(4, 22, 13, 235))
        p.setPen(QPen(QColor(GREEN), 1))
        p.drawRect(box)
        p.setPen(QColor(GREEN))
        title = QFont("Consolas", 14, QFont.Bold)
        p.setFont(title)
        p.drawText(QRectF(box.x() + 18, box.y() + 12, box.width() - 36, 28),
                   Qt.AlignLeft, "> NETGUARD // CYBERSPACE LINK")
        p.setFont(QFont("Consolas", 11))
        y = box.y() + 52
        for i, line in enumerate(self.lines[:phase]):
            p.setPen(QColor(GREEN if i == phase - 1 else DIM))
            p.drawText(int(box.x() + 18), int(y), line)
            y += 22
        # 进度条
        frac = self.tick / float(self.duration)
        bar = QRectF(box.x() + 18, box.bottom() - 26, box.width() - 36, 8)
        p.fillRect(bar, QColor(10, 40, 24))
        p.fillRect(QRectF(bar.x(), bar.y(), bar.width() * frac, bar.height()),
                   QColor(GREEN))
        p.end()


# ---------------------------------------------------------------------------
# 主面板
# ---------------------------------------------------------------------------
class CyberPanel(QWidget):
    def __init__(self, parent=None, auto_boot=True):
        super().__init__(parent)
        self.setWindowTitle("NETGUARD // 赛博空间")
        self.setWindowFlags(Qt.Window | Qt.WindowStaysOnTopHint)
        self.resize(880, 640)
        self.setMinimumSize(760, 560)
        self.setStyleSheet(f"""
            QWidget#root {{ background:{BG}; }}
            QLabel {{ color:{GREEN}; font-family:{FONT_MONO}; }}
            QTextEdit {{ background:{PANEL}; color:{GREEN};
                        border:1px solid {DIM}; font-family:{FONT_MONO}; font-size:12px;
                        selection-background-color:#1b5c3c; selection-color:#eafff3; }}
            QLineEdit {{ background:{PANEL}; color:{CYAN}; border:1px solid {DIM};
                        padding:5px 8px; font-family:{FONT_MONO}; font-size:12px; }}
            QLineEdit:focus {{ border:1px solid {CYAN}; }}
            QPushButton {{ background:{PANEL}; color:{CYAN}; border:1px solid {DIM};
                          padding:6px 14px; font-family:{FONT_MONO}; font-size:12px; }}
            QPushButton:hover {{ background:#0d2b1c; color:{GREEN}; border-color:{GREEN}; }}
            QPushButton:pressed {{ background:#123a28; }}
            QPushButton:disabled {{ color:#3c6a54; border-color:#173828; }}
            QCheckBox {{ color:{GREEN}; font-family:{FONT_MONO}; font-size:12px; }}
            QTableWidget {{ background:{PANEL}; color:{GREEN}; gridline-color:#143024;
                           border:1px solid {DIM}; font-family:{FONT_MONO}; font-size:12px;
                           selection-background-color:#134a32; selection-color:#eaffee; }}
            QTableWidget::item {{ padding:4px 6px; }}
            QHeaderView::section {{ background:#0c2417; color:{CYAN}; border:0px;
                                   border-bottom:1px solid {DIM}; padding:6px 6px;
                                   font-family:{FONT_MONO}; font-size:12px; }}
            QProgressBar {{ background:{PANEL}; color:{GREEN}; border:1px solid {DIM}; }}
            QProgressBar::chunk {{ background:{GREEN}; }}
            QScrollBar:vertical {{ background:#07130c; width:10px; }}
            QScrollBar::handle:vertical {{ background:#1c4a33; min-height:24px; }}
            QSplitter::handle {{ background:{DIM}; }}
        """)
        self.setObjectName("root")
        self._build_ui()
        self.boot = BootOverlay(self, 880, 640)
        self.boot.hide()
        self.boot.finished.connect(self._on_booted)
        self.info_worker = None
        self.scan_worker = None
        self.result = None
        self._scanning = False
        self._booted = False
        self._last_scan_ts = 0.0
        # 自动刷新（被动扫描，45 秒）
        self.auto_timer = QTimer(self)
        self.auto_timer.setInterval(45000)
        self.auto_timer.timeout.connect(self._auto_tick)
        if auto_boot:
            QTimer.singleShot(60, self.boot.start)
            self.refresh_info()
            QTimer.singleShot(600, lambda: self.refresh_scan(active=False))

    # ---------- UI ----------
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 10)
        root.setSpacing(8)

        header = QHBoxLayout()
        self.title = QLabel("NETGUARD // LOCAL NODE MONITOR")
        self.title.setStyleSheet(f"color:{GREEN}; font-size:15px; font-weight:bold;")
        header.addWidget(self.title)
        header.addStretch()
        self.status = QLabel("● OFFLINE")
        self.status.setStyleSheet(f"color:{RED};")
        header.addWidget(self.status)
        self.ck_auto = QCheckBox("自动刷新(45s)")
        self.ck_auto.toggled.connect(self._on_auto_toggle)
        header.addWidget(self.ck_auto)
        root.addLayout(header)

        split = QSplitter(Qt.Horizontal)
        # 左：本机信息
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.addWidget(QLabel("> LOCAL NODE"))
        self.info = QTextEdit()
        self.info.setReadOnly(True)
        lv.addWidget(self.info, 1)

        # 右：设备表 + 详情 + 拓扑
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(6)

        bar = QHBoxLayout()
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("过滤：IP / 名称 / 类型 / 厂商 / 端口（Ctrl+F）")
        self.filter.textChanged.connect(self._apply_filter)
        bar.addWidget(self.filter, 1)
        self.b_copy = QPushButton("复制IP")
        self.b_copy.clicked.connect(self.copy_selected)
        bar.addWidget(self.b_copy)
        rv.addLayout(bar)

        rv.addWidget(QLabel("> LAN DEVICES"))
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["IP", "设备", "类型", "厂商", "端口"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setShowGrid(True)
        self.table.setAlternatingRowColors(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Interactive)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Interactive)
        self.table.setColumnWidth(1, 150)
        self.table.setColumnWidth(3, 150)
        self.table.itemSelectionChanged.connect(self._on_select)
        self.table.cellDoubleClicked.connect(lambda *_: self.copy_selected())
        rv.addWidget(self.table, 3)

        rv.addWidget(QLabel("> DEVICE DETAIL"))
        self.detail = QTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setMaximumHeight(92)
        self.detail.setPlaceholderText("选中一行查看设备详情；双击可复制 IP")
        rv.addWidget(self.detail)

        rv.addWidget(QLabel("> TOPOLOGY"))
        self.topo = QTextEdit()
        self.topo.setReadOnly(True)
        self.topo.setMaximumHeight(120)
        rv.addWidget(self.topo)

        split.addWidget(left)
        split.addWidget(right)
        split.setSizes([300, 540])
        root.addWidget(split, 1)

        btns = QHBoxLayout()
        self.b_passive = QPushButton("[F5] 被动刷新")
        self.b_active = QPushButton("[A] 主动扫描")
        self.b_copy_all = QPushButton("复制清单")
        self.b_close = QPushButton("[ESC] 断开")
        self.b_passive.clicked.connect(lambda: self.refresh_scan(False))
        self.b_active.clicked.connect(lambda: self.refresh_scan(True))
        self.b_copy_all.clicked.connect(self.copy_all)
        self.b_close.clicked.connect(self.close)
        btns.addWidget(self.b_passive)
        btns.addWidget(self.b_active)
        btns.addWidget(self.b_copy_all)
        btns.addStretch()
        btns.addWidget(self.b_close)
        root.addLayout(btns)
        self.prog = QProgressBar()
        self.prog.setVisible(False)
        self.prog.setTextVisible(True)
        root.addWidget(self.prog)

    # ---------- 数据 ----------
    def refresh_info(self):
        try:
            if self.info_worker is not None and self.info_worker.isRunning():
                return
            self.info_worker = InfoWorker()
            self.info_worker.done.connect(self._on_info)
            self.info_worker.start()
        except Exception as e:
            self.info.setPlainText("[ERR] " + str(e))

    def refresh_scan(self, active=False):
        if self._scanning:
            return
        self._scanning = True
        self.b_passive.setEnabled(False)
        self.b_active.setEnabled(False)
        self.status.setText("◐ SCANNING ...")
        self.status.setStyleSheet(f"color:{AMBER};")
        self.prog.setVisible(True)
        self.prog.setValue(0)
        self.topo.setPlainText("[SCAN] 正在枚举节点 ...")
        self.scan_worker = ScanWorker(active=active)
        self.scan_worker.progress.connect(self._on_progress)
        self.scan_worker.done.connect(self._on_scan)
        self.scan_worker.start()

    def _on_progress(self, a, b):
        try:
            self.prog.setValue(int(a * 100 / max(1, b)))
        except Exception:
            pass

    def _scan_finished_state(self):
        self._scanning = False
        self.b_passive.setEnabled(True)
        self.b_active.setEnabled(True)
        self.prog.setVisible(False)

    def _on_info(self, info):
        if not isinstance(info, dict):
            return
        if "error" in info:
            self.info.setPlainText("[ERR] " + str(info["error"]))
            return
        L = []
        L.append("=== LOCAL NODE ===")
        L.append("host  : " + str(info.get("hostname", "")))
        L.append("user  : " + str(info.get("user", "")))
        L.append("os    : " + str(info.get("os", "")))
        c = info.get("cpu") or {}
        L.append("cpu   : " + str(c.get("model", ""))[:34])
        L.append("        %s cores / %s threads  %.0f%%" % (
            c.get("cores"), c.get("threads"), c.get("usage", 0)))
        m = info.get("memory") or {}
        L.append("mem   : %s / %s  (%.0f%%)" % (
            netguard.human_size(m.get("used", 0)), netguard.human_size(m.get("total", 0)),
            m.get("percent", 0)))
        for d in info.get("disks", [])[:4]:
            L.append("disk  : %s %s/%s %.0f%%" % (
                d.get("mount"), netguard.human_size(d.get("used")),
                netguard.human_size(d.get("total")), d.get("percent", 0)))
        p = info.get("primary") or {}
        if p:
            L.append("net   : %s / %s" % (p.get("iface"), p.get("ip")))
            L.append("gw    : %s  cidr=%s" % (p.get("gateway"), p.get("cidr")))
        L.append("")
        L.append("=== LISTENING PORTS (top) ===")
        seen = set()
        for c in info.get("listening", []):
            key = (c.get("port"), c.get("process"))
            if key in seen:
                continue
            seen.add(key)
            L.append("  %-6s %-22s pid:%s" % (
                c.get("port"), (c.get("process") or "")[:22], c.get("pid")))
            if len(seen) >= 26:
                break
        self.info.setPlainText("\n".join(L))

    def _ports_text(self, ports):
        if not ports:
            return "—"
        out = []
        for p in ports:
            name = netguard.PORTS.get(p, (None, None))[0]
            out.append(("%d(%s)" % (p, name)) if name else str(p))
        return " ".join(out)

    def _on_scan(self, result):
        self._scan_finished_state()
        if not isinstance(result, dict):
            self._set_status_error("扫描返回异常")
            return
        if "error" in result:
            self._set_status_error(str(result["error"]))
            return
        self.result = result
        self._last_scan_ts = time.time()
        stats = result.get("stats") or {}
        self.status.setText("● ONLINE · %d 节点 · %s" % (
            int(stats.get("total", 0) or 0),
            str(result.get("mode", "passive"))))
        self.status.setStyleSheet(f"color:{GREEN};")
        self.detail.setPlainText("")
        self._fill_table(result)
        self._on_select()
        self._draw_topo(result)
        self.topo.append("\n[SUM] " + (self._type_summary(stats) or "无设备"))

    def _set_status_error(self, msg):
        self.status.setText("● ERROR")
        self.status.setStyleSheet(f"color:{RED};")
        self.topo.setPlainText("[ERR] " + msg)

    def _type_summary(self, stats):
        by = stats.get("by_type") or {}
        return " | ".join("%s:%d" % (k, v) for k, v in by.items())

    def _fill_table(self, result):
        devs = result.get("devices") or []
        self.table.setRowCount(0)
        for d in devs:
            r = self.table.rowCount()
            self.table.insertRow(r)
            ip = str(d.get("ip", ""))
            name = str(d.get("name") or d.get("hostname") or "")
            dtype = str(d.get("type", ""))
            vendor = str(d.get("vendor", ""))
            ports = self._ports_text(d.get("ports"))
            vals = (ip, name, dtype, vendor, ports)
            self.table.setItem(r, 0, QTableWidgetItem(vals[0]))
            self.table.setItem(r, 1, QTableWidgetItem(vals[1]))
            self.table.setItem(r, 2, QTableWidgetItem(vals[2]))
            self.table.setItem(r, 3, QTableWidgetItem(vals[3]))
            self.table.setItem(r, 4, QTableWidgetItem(vals[4]))
            # 存一份原始信息，选中时展示
            self.table.item(r, 0).setData(Qt.UserRole, d)
        # 选中第一行（如果有）
        if self.table.rowCount() > 0:
            self.table.selectRow(0)
        self._apply_filter(self.filter.text())

    def _apply_filter(self, text):
        t = (text or "").strip().lower()
        for r in range(self.table.rowCount()):
            if not t:
                self.table.setRowHidden(r, False)
                continue
            hit = False
            for c in range(self.table.columnCount()):
                it = self.table.item(r, c)
                if it and t in it.text().lower():
                    hit = True
                    break
            if not hit:
                try:
                    d = self.table.item(r, 0).data(Qt.UserRole) or {}
                    if t in str(d.get("reason", "")).lower() or t in str(d.get("mac", "")).lower():
                        hit = True
                except Exception:
                    pass
            self.table.setRowHidden(r, not hit)

    def selected_device(self):
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if not rows:
            return None
        it = self.table.item(rows[0].row(), 0)
        if it is None:
            return None
        d = it.data(Qt.UserRole)
        return d if isinstance(d, dict) else None

    def _on_select(self):
        d = self.selected_device()
        if not d:
            self.detail.setPlainText("")
            return
        ports = self._ports_text(d.get("ports"))
        L = []
        L.append("IP     : %s" % d.get("ip", ""))
        if d.get("name"):
            L.append("名称   : %s" % d.get("name"))
        L.append("类型   : %s" % d.get("type", ""))
        L.append("厂商   : %s" % d.get("vendor", ""))
        if d.get("mac"):
            L.append("MAC    : %s" % d.get("mac"))
        L.append("来源   : %s" % d.get("source", ""))
        if d.get("reason"):
            L.append("依据   : %s" % d.get("reason"))
        L.append("端口   : %s" % ports)
        self.detail.setPlainText("\n".join(L))

    def copy_selected(self):
        d = self.selected_device()
        if not d:
            return
        ip = str(d.get("ip", ""))
        try:
            QApplication.clipboard().setText(ip)
            self.status.setText("● COPIED %s" % ip)
            self.status.setStyleSheet(f"color:{CYAN};")
        except Exception:
            pass

    def copy_all(self):
        if not self.result:
            return
        try:
            QApplication.clipboard().setText(netguard.topology_text(self.result))
            self.status.setText("● COPIED LIST")
            self.status.setStyleSheet(f"color:{CYAN};")
        except Exception:
            pass

    def _draw_topo(self, result):
        """ASCII 拓扑：本机 -> 网关 -> 设备列表（带类型与端口数）。"""
        devs = result.get("devices") or []
        local = result.get("local") or {}
        L = []
        L.append("     [ %s  %s ]" % (local.get("ip", ""), local.get("hostname", "")))
        L.append("              |")
        L.append("       ( 网关 %s )" % (local.get("gateway", "") or "—"))
        L.append("       /        |        \\")
        shown = devs[:18]
        for i, d in enumerate(shown):
            branch = "  `--" if i == len(shown) - 1 else "  |--"
            pc = len(d.get("ports") or [])
            L.append("%s %-15s %-8s %s%s" % (
                branch, d.get("ip", ""), d.get("type", ""),
                (d.get("name", "") or "")[:18],
                ("  [%d ports]" % pc) if pc else ""))
        if len(devs) > len(shown):
            L.append("  `-- ... +%d more" % (len(devs) - len(shown)))
        self.topo.setPlainText("\n".join(L))

    def _on_booted(self):
        self._booted = True
        self.title.setText("NETGUARD // CYBERSPACE  [LINK ESTABLISHED]")

    # ---------- 自动刷新 / 显示生命周期 ----------
    def _on_auto_toggle(self, on):
        if on:
            self.auto_timer.start()
        else:
            self.auto_timer.stop()

    def _auto_tick(self):
        if not self.isVisible() or self._scanning:
            return
        self.refresh_scan(active=False)

    def showEvent(self, ev):
        super().showEvent(ev)
        if not self._booted and not self.boot.timer.isActive():
            # 重新打开且曾经播过动画时，别重复播；首次由构造里的单次定时启动
            pass
        if self._last_scan_ts and (time.time() - self._last_scan_ts > 30) and not self._scanning:
            QTimer.singleShot(0, lambda: self.refresh_scan(active=False))

    def closeEvent(self, ev):
        try:
            self.auto_timer.stop()
        except Exception:
            pass
        try:
            self.boot.stop()
        except Exception:
            pass
        super().closeEvent(ev)

    # ---------- 快捷键 ----------
    def keyPressEvent(self, ev):
        k = ev.key()
        mods = ev.modifiers()
        if k == Qt.Key_Escape:
            self.close()
        elif k == Qt.Key_F5:
            self.refresh_scan(False)
        elif k == Qt.Key_A and not (mods & Qt.ControlModifier):
            self.refresh_scan(True)
        elif k == Qt.Key_C and not (mods & Qt.ControlModifier):
            self.copy_selected()
        elif k == Qt.Key_F and (mods & Qt.ControlModifier):
            self.filter.setFocus()
        else:
            super().keyPressEvent(ev)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    w = CyberPanel()
    w.show()
    sys.exit(app.exec())
