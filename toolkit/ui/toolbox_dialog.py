# -*- coding: utf-8 -*-
"""工具箱面板 v1（文档 9.3 / 9.6 / U2）。

左侧工具树 + 右侧工作区：隐写 / 编码 / 文件与哈希 / 审计。
长任务在 QThread 执行，结果统一走 ToolRegistry，写入审计。
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QApplication, QComboBox, QFileDialog, QFrame,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QPlainTextEdit, QProgressBar, QPushButton,
                               QStackedWidget, QVBoxLayout, QWidget)

from .. import stego
from ..audit import BASE_DIR
from ..encodings import CODECS, encode, decode, file_magic, hash_file
from ..registry import ConfirmationRequired
from ..tools import build_registry, get_audit
from .theme import active_qss, active_tokens, qss, tokens

CFG_PATH = BASE_DIR / "pet_config.json"
SECTIONS = [("stego", "隐写"), ("encode", "编码 / 解码"), ("files", "文件与哈希"),
            ("audit", "审计")]


class ToolWorker(QThread):
    done = Signal(dict)

    def __init__(self, tool: str, params: dict, parent=None):
        super().__init__(parent)
        self.tool = tool
        self.params = params

    def run(self):
        try:
            reg = build_registry()
            r = reg.call(self.tool, self.params, confirm=True, source="toolbox",
                         audit=get_audit(), ctx={"confirm": True})
            out = {"ok": bool(r.ok), "tool": r.tool, "message": r.message,
                   "data": r.data if isinstance(r.data, (dict, list, str, int, float, bool, type(None)))
                   else str(r.data),
                   "artifacts": list(r.artifacts or [])}
        except Exception as e:
            out = {"ok": False, "tool": self.tool, "message": str(e), "data": {}, "artifacts": []}
        self.done.emit(out)


def _load_geom() -> dict:
    try:
        cfg = json.loads(CFG_PATH.read_text(encoding="utf-8"))
        return cfg.get("panels", {}).get("toolbox", {}) or {}
    except Exception:
        return {}


def _save_geom(geo: dict):
    try:
        cfg = json.loads(CFG_PATH.read_text(encoding="utf-8"))
    except Exception:
        cfg = {}
    cfg.setdefault("panels", {})["toolbox"] = geo
    try:
        CFG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def _pretty(data) -> str:
    if isinstance(data, (dict, list)):
        return json.dumps(data, ensure_ascii=False, indent=2)
    return str(data or "")


class DropZone(QLabel):
    """文件拖放区：显示已选文件，接受拖入。"""
    dropped = Signal(str)

    def __init__(self, hint: str, parent=None):
        super().__init__(hint, parent)
        self.setAcceptDrops(True)
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumHeight(64)
        self._hint = hint
        self.setObjectName("drop")

    def set_text(self, text: str):
        self.setText(text or self._hint)

    def dragEnterEvent(self, ev):
        if ev.mimeData().hasUrls():
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        urls = ev.mimeData().urls()
        if urls:
            self.dropped.emit(urls[0].toLocalFile())
            ev.acceptProposedAction()


class ToolboxDialog(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("sollus · 工具箱")
        self.setWindowFlags(Qt.Window | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setMinimumSize(860, 580)
        self.setObjectName("root")
        self.setStyleSheet(active_qss())
        self.setAcceptDrops(True)
        self.worker = None
        self._result_paths: list[str] = []
        g = _load_geom()
        self.resize(int(g.get("w", 960) or 960), int(g.get("h", 660) or 660))
        if g.get("x") is not None and g.get("y") is not None:
            self.move(int(g["x"]), int(g["y"]))
        self._build()

    def apply_theme(self):
        self.setStyleSheet(active_qss())

    # ---------------- ui ----------------
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        shell = QFrame(self)
        shell.setObjectName("shell")
        root.addWidget(shell, 1)
        lay = QVBoxLayout(shell)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(10)

        head = QHBoxLayout()
        title = QLabel("工具箱")
        title.setObjectName("title")
        head.addWidget(title)
        sub = QLabel("隐写 / 编码 / 文件与哈希 / 审计 —— 本地离线，结果统一进审计")
        sub.setObjectName("dim")
        head.addWidget(sub, 1)
        lay.addLayout(head)

        body = QHBoxLayout()
        body.setSpacing(12)
        self.nav = QListWidget(self)
        self.nav.setObjectName("nav")
        self.nav.setFixedWidth(150)
        for key, label in SECTIONS:
            self.nav.addItem(label)
        body.addWidget(self.nav)

        self.stack = QStackedWidget(self)
        self.stack.addWidget(self._build_stego())
        self.stack.addWidget(self._build_encode())
        self.stack.addWidget(self._build_files())
        self.stack.addWidget(self._build_audit())
        body.addWidget(self.stack, 1)
        lay.addLayout(body, 1)

        self.status = QLabel("就绪 · 拖入文件可自动分配区域")
        self.status.setObjectName("hint")
        lay.addWidget(self.status)

        self.nav.currentRowChanged.connect(self._on_nav)
        self.nav.setCurrentRow(0)

    def _row(self, label: str, edit: QLineEdit | QComboBox, btn: QPushButton | None = None):
        h = QHBoxLayout()
        h.setSpacing(6)
        lab = QLabel(label)
        lab.setFixedWidth(72)
        h.addWidget(lab)
        h.addWidget(edit, 1)
        if btn is not None:
            h.addWidget(btn)
        return h

    def _build_stego(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        hint = QLabel("把要保护的文件藏进图片，或从图片里提取 / 检测隐藏数据。")
        hint.setObjectName("dim")
        v.addWidget(hint)

        self.carrier_edit = QLineEdit()
        self.carrier_edit.setPlaceholderText("载体图片（PNG/BMP/JPG）")
        b1 = QPushButton("选择…")
        b1.clicked.connect(lambda: self._pick_file(self.carrier_edit, "选择载体图片",
                                                   "图片 (*.png *.bmp *.jpg *.jpeg);;所有文件 (*.*)"))
        v.addLayout(self._row("载体", self.carrier_edit, b1))

        self.payload_edit = QLineEdit()
        self.payload_edit.setPlaceholderText("要藏的文件（任意类型）")
        b2 = QPushButton("选择…")
        b2.clicked.connect(lambda: self._pick_file(self.payload_edit, "选择要藏的文件"))
        v.addLayout(self._row("载荷", self.payload_edit, b2))

        self.method_combo = QComboBox()
        self.method_combo.addItem("LSB 加密容器（推荐，需口令可选）", "lsb")
        self.method_combo.addItem("PNG 文本块（仅文本）", "chunk")
        self.method_combo.addItem("尾部附加（图种）", "tail")
        v.addLayout(self._row("方式", self.method_combo))

        self.pwd_edit = QLineEdit()
        self.pwd_edit.setPlaceholderText("口令（LSB 容器可选；留空表示不加密）")
        self.pwd_edit.setEchoMode(QLineEdit.Password)
        v.addLayout(self._row("口令", self.pwd_edit))

        self.out_edit = QLineEdit()
        self.out_edit.setPlaceholderText("输出文件（留空自动生成 *_stego.png）")
        v.addLayout(self._row("输出", self.out_edit))

        btns = QHBoxLayout()
        self.btn_hide = QPushButton("开始隐藏")
        self.btn_hide.setObjectName("primary")
        self.btn_hide.clicked.connect(self._do_hide)
        self.btn_extract = QPushButton("提取隐藏数据")
        self.btn_extract.clicked.connect(self._do_extract)
        self.btn_detect = QPushButton("隐写检测")
        self.btn_detect.clicked.connect(self._do_detect)
        btns.addWidget(self.btn_hide)
        btns.addWidget(self.btn_extract)
        btns.addWidget(self.btn_detect)
        btns.addStretch(1)
        v.addLayout(btns)

        self.cap_label = QLabel("容量：选择载体后自动估算")
        self.cap_label.setObjectName("hint")
        v.addWidget(self.cap_label)
        self.carrier_edit.editingFinished.connect(self._update_capacity)
        self.carrier_edit.textChanged.connect(lambda *_: QTimer.singleShot(300, self._update_capacity))

        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.hide()
        v.addWidget(self.progress)

        self.result_edit = QPlainTextEdit()
        self.result_edit.setReadOnly(True)
        self.result_edit.setPlaceholderText("结果会显示在这里")
        v.addWidget(self.result_edit, 1)

        acts = QHBoxLayout()
        bcopy = QPushButton("复制结果")
        bcopy.clicked.connect(self._copy_result)
        bopen = QPushButton("打开输出位置")
        bopen.clicked.connect(self._open_result)
        acts.addWidget(bcopy)
        acts.addWidget(bopen)
        acts.addStretch(1)
        v.addLayout(acts)
        return w

    def _build_encode(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        hint = QLabel("编码 / 解码矩阵（Base64 / Hex / URL / ROT13 / 摩斯 / ASCII / Unicode）。")
        hint.setObjectName("dim")
        v.addWidget(hint)
        self.codec_combo = QComboBox()
        for c in CODECS:
            self.codec_combo.addItem(c, c)
        v.addLayout(self._row("编码", self.codec_combo))
        self.op_combo = QComboBox()
        self.op_combo.addItem("编码", "encode")
        self.op_combo.addItem("解码", "decode")
        v.addLayout(self._row("操作", self.op_combo))
        self.encode_in = QPlainTextEdit()
        self.encode_in.setPlaceholderText("输入要编码 / 解码的文本")
        self.encode_in.setMaximumHeight(120)
        v.addWidget(self.encode_in)
        b = QPushButton("执行")
        b.setObjectName("primary")
        b.clicked.connect(self._do_encode)
        v.addWidget(b)
        self.encode_out = QPlainTextEdit()
        self.encode_out.setReadOnly(True)
        self.encode_out.setPlaceholderText("输出")
        v.addWidget(self.encode_out, 1)
        return w

    def _build_files(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        hint = QLabel("文件魔数 / MIME 识别与 MD5 / SHA1 / SHA256 / SHA512 哈希。")
        hint.setObjectName("dim")
        v.addWidget(hint)
        self.file_edit = QLineEdit()
        self.file_edit.setPlaceholderText("选择要分析的文件")
        b1 = QPushButton("选择…")
        b1.clicked.connect(lambda: self._pick_file(self.file_edit, "选择文件"))
        v.addLayout(self._row("文件", self.file_edit, b1))
        btns = QHBoxLayout()
        bm = QPushButton("识别魔数")
        bm.clicked.connect(self._do_magic)
        bh = QPushButton("计算哈希")
        bh.setObjectName("primary")
        bh.clicked.connect(self._do_hash)
        btns.addWidget(bm)
        btns.addWidget(bh)
        btns.addStretch(1)
        v.addLayout(btns)
        self.file_out = QPlainTextEdit()
        self.file_out.setReadOnly(True)
        self.file_out.setPlaceholderText("结果")
        v.addWidget(self.file_out, 1)
        return w

    def _build_audit(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        hint = QLabel("最近审计记录（所有工具调用与文件操作都会写入 audit.jsonl）。")
        hint.setObjectName("dim")
        v.addWidget(hint)
        h = QHBoxLayout()
        h.addWidget(QLabel("条数"))
        self.audit_limit = QLineEdit("60")
        self.audit_limit.setFixedWidth(80)
        h.addWidget(self.audit_limit)
        b = QPushButton("刷新")
        b.clicked.connect(self._do_audit)
        h.addWidget(b)
        h.addStretch(1)
        v.addLayout(h)
        self.audit_out = QPlainTextEdit()
        self.audit_out.setReadOnly(True)
        v.addWidget(self.audit_out, 1)
        return w

    # ---------------- events ----------------
    def _pick_file(self, edit: QLineEdit, title: str, flt: str = "所有文件 (*.*)"):
        path, _ = QFileDialog.getOpenFileName(self, title, "", flt)
        if path:
            edit.setText(path)
            if edit is self.carrier_edit:
                self._update_capacity()
            elif edit is self.payload_edit:
                self._update_capacity()

    def _on_nav(self, row: int):
        if 0 <= row < self.stack.count():
            self.stack.setCurrentIndex(row)

    def go(self, section: str):
        keys = [k for k, _ in SECTIONS]
        if section in keys:
            self.nav.setCurrentRow(keys.index(section))

    def prefill_stego(self, carrier: str = "", payload: str = "", password: str = "",
                      method: str = "lsb"):
        self.go("stego")
        if carrier:
            self.carrier_edit.setText(carrier)
        if payload:
            self.payload_edit.setText(payload)
        if password:
            self.pwd_edit.setText(password)
        idx = self.method_combo.findData(method or "lsb")
        if idx >= 0:
            self.method_combo.setCurrentIndex(idx)
        self._update_capacity()

    def dragEnterEvent(self, ev):
        if ev.mimeData().hasUrls():
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        urls = ev.mimeData().urls()
        if not urls:
            return
        path = urls[0].toLocalFile()
        p = Path(path)
        ext = p.suffix.lower()
        if ext in (".png", ".bmp", ".jpg", ".jpeg", ".gif", ".webp"):
            self.go("stego")
            if not self.carrier_edit.text().strip():
                self.carrier_edit.setText(path)
            else:
                self.payload_edit.setText(path)
            self._update_capacity()
        elif ext in (".txt", ".md", ".json", ".log", ".csv"):
            if not self.payload_edit.text().strip():
                self.go("stego")
                self.payload_edit.setText(path)
            else:
                self.go("files")
                self.file_edit.setText(path)
        else:
            self.go("files")
            self.file_edit.setText(path)
        ev.acceptProposedAction()

    def _update_capacity(self):
        carrier = self.carrier_edit.text().strip()
        if not carrier:
            self.cap_label.setText("容量：选择载体后自动估算")
            return
        if not Path(carrier).exists():
            self.cap_label.setText("容量：文件不存在")
            return
        try:
            cap = stego.capacity(carrier, self.pwd_edit.text().strip())
            usable = int(cap.get("payload_capacity_bytes", 0)) if isinstance(cap, dict) else int(cap or 0)
            self.cap_label.setText("容量：%dx%d，最多可藏 %d 字节（LSB 容器，%s）" % (
                cap.get("width", 0), cap.get("height", 0), usable,
                "加密" if self.pwd_edit.text().strip() else "未加密"))
        except Exception as e:
            self.cap_label.setText("容量：%s" % e)

    def _set_busy(self, busy: bool):
        for b in (self.btn_hide, self.btn_extract, self.btn_detect):
            b.setEnabled(not busy)
        self.progress.setVisible(busy)

    def _run(self, tool: str, params: dict, target: QPlainTextEdit, on_done=None):
        self._set_busy(True)
        self.status.setText("执行中：%s …" % tool)
        w = ToolWorker(tool, params, self)
        self.worker = w

        def done(res):
            self._set_busy(False)
            self.status.setText(("完成" if res.get("ok") else "失败") + "：" + str(res.get("message", "")))
            data = res.get("data")
            text = str(res.get("message", ""))
            if data not in (None, {}, ""):
                text += "\n\n" + _pretty(data)
            if res.get("artifacts"):
                self._result_paths = [str(x) for x in res["artifacts"]]
                text += "\n\n产物：\n" + "\n".join(self._result_paths)
            target.setPlainText(text)
            if on_done:
                on_done(res)

        w.done.connect(done)
        w.start()

    def _do_hide(self):
        carrier = self.carrier_edit.text().strip()
        payload = self.payload_edit.text().strip()
        if not carrier or not payload:
            self.result_edit.setPlainText("请先选择载体图片与要藏的文件。")
            return
        params = {"carrier": carrier, "payload": payload,
                  "method": self.method_combo.currentData() or "lsb",
                  "password": self.pwd_edit.text().strip(),
                  "out": self.out_edit.text().strip()}
        self._run("stego_hide", params, self.result_edit)

    def _do_extract(self):
        carrier = self.carrier_edit.text().strip()
        if not carrier:
            self.result_edit.setPlainText("请先选择图片。")
            return
        self._run("stego_extract",
                  {"path": carrier, "password": self.pwd_edit.text().strip()},
                  self.result_edit)

    def _do_detect(self):
        carrier = self.carrier_edit.text().strip()
        if not carrier:
            self.result_edit.setPlainText("请先选择图片。")
            return
        self._run("stego_detect", {"path": carrier}, self.result_edit)

    def _do_encode(self):
        codec = self.codec_combo.currentData() or "base64"
        op = self.op_combo.currentData() or "encode"
        text = self.encode_in.toPlainText()
        if not text.strip():
            return
        try:
            out = decode(codec, text) if op == "decode" else encode(codec, text)
            self.encode_out.setPlainText(out)
        except Exception as e:
            self.encode_out.setPlainText("失败：%s" % e)

    def _do_magic(self):
        path = self.file_edit.text().strip()
        if not path:
            return
        try:
            self.file_out.setPlainText(_pretty(file_magic(path)))
        except Exception as e:
            self.file_out.setPlainText("失败：%s" % e)

    def _do_hash(self):
        path = self.file_edit.text().strip()
        if not path:
            return
        try:
            self.file_out.setPlainText(_pretty(hash_file(path)))
        except Exception as e:
            self.file_out.setPlainText("失败：%s" % e)

    def _do_audit(self):
        try:
            n = max(1, int(self.audit_limit.text().strip() or "60"))
        except Exception:
            n = 60
        try:
            items = get_audit().read(n)
            self.audit_out.setPlainText("\n".join(json.dumps(x, ensure_ascii=False) for x in items))
        except Exception as e:
            self.audit_out.setPlainText("失败：%s" % e)

    def _copy_result(self):
        cur = self.stack.currentIndex()
        target = (self.encode_out if cur == 1 else self.file_out if cur == 2
                  else self.audit_out if cur == 3 else self.result_edit)
        QApplication.clipboard().setText(target.toPlainText())

    def _open_result(self):
        paths = self._result_paths or [self.out_edit.text().strip()]
        for p in paths:
            if p and Path(p).exists():
                try:
                    os.startfile(str(Path(p).parent))
                except Exception:
                    pass
                return
        self.status.setText("还没有可打开的产物")

    # ---------------- window ----------------
    def _save_geometry(self):
        _save_geom({"x": self.x(), "y": self.y(), "w": self.width(), "h": self.height()})

    def closeEvent(self, ev):
        self._save_geometry()
        ev.ignore()
        self.hide()

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key_Escape:
            self.hide()
        else:
            super().keyPressEvent(ev)


_DLG = None


def open_toolbox(parent=None, section: str = "", prefill: dict | None = None):
    """供桌宠右键菜单 / 关键词路由调用；重复调用复用同一面板。"""
    global _DLG
    if _DLG is None:
        _DLG = ToolboxDialog(parent)
    _DLG.apply_theme()
    _DLG.show()
    _DLG.raise_()
    _DLG.activateWindow()
    if prefill:
        _DLG.prefill_stego(**(prefill or {}))
    if section:
        _DLG.go(section)
    return _DLG


if __name__ == "__main__":
    import sys
    app = QApplication(sys.argv)
    d = ToolboxDialog()
    d.show()
    sys.exit(app.exec())
