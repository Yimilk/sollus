# -*- coding: utf-8 -*-
"""M4 知识库面板：检索 / 浏览 / 编辑 / 版本 / 关联 / 复习 / 导入导出。"""
from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDoubleSpinBox,
                               QFileDialog, QFrame, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QPlainTextEdit, QPushButton,
                               QVBoxLayout, QWidget)

from ..audit import BASE_DIR
from ..knowledge import default_kb, now_iso
from .theme import active_qss, active_tokens, qss, tokens

CFG_PATH = BASE_DIR / "pet_config.json"
KINDS = [("note", "笔记"), ("howto", "做法"), ("term", "术语"),
         ("command", "命令"), ("reference", "资料")]


def _load_geom() -> dict:
    try:
        cfg = json.loads(CFG_PATH.read_text(encoding="utf-8"))
        return cfg.get("panels", {}).get("knowledge", {}) or {}
    except Exception:
        return {}


def _save_geom(geo: dict):
    try:
        cfg = json.loads(CFG_PATH.read_text(encoding="utf-8"))
    except Exception:
        cfg = {}
    cfg.setdefault("panels", {})["knowledge"] = geo
    try:
        CFG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def _panel_style():
    try:
        import pet_panel_style
        return pet_panel_style
    except Exception:
        import os
        import sys
        sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
        import pet_panel_style
        return pet_panel_style


class KnowledgeDialog(QWidget):
    def __init__(self, parent=None):
        super().__init__(None)
        self.setWindowTitle("sollus · 知识库")
        self.setWindowFlags(Qt.Window)
        self.setObjectName("petPanel")
        self._fade_done = False
        self.apply_theme()
        self.kb = default_kb()
        self.current_id = None
        self._dirty = False
        self._build()
        self._load_geom()
        self.refresh()

    def apply_theme(self):
        try:
            _panel_style().polish(self)
        except Exception:
            self.setStyleSheet(active_qss())

    def showEvent(self, e):
        super().showEvent(e)
        if not self._fade_done:
            self._fade_done = True
            try:
                _panel_style().fade_in(self)
            except Exception:
                pass

    # ---- UI ----
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)
        top = QHBoxLayout()
        top.setSpacing(10)
        title = QLabel("知识库")
        title.setObjectName("title")
        top.addWidget(title)
        self.stat = QLabel("")
        self.stat.setObjectName("dim")
        top.addWidget(self.stat)
        top.addStretch(1)
        root.addLayout(top)

        body = QHBoxLayout()
        body.setSpacing(12)

        left = QVBoxLayout()
        left.setSpacing(8)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索：BM25 + 向量混合检索（Ctrl+F）")
        self.search.textChanged.connect(self._schedule_search)
        left.addWidget(self.search)
        row = QHBoxLayout()
        self.kind_filter = QComboBox()
        self.kind_filter.addItem("全部类型", "")
        for k, cn in KINDS:
            self.kind_filter.addItem(cn, k)
        self.kind_filter.currentIndexChanged.connect(self.refresh)
        row.addWidget(self.kind_filter)
        self.tag_filter = QComboBox()
        self.tag_filter.currentIndexChanged.connect(self.refresh)
        row.addWidget(self.tag_filter)
        left.addLayout(row)
        self.due_only = QCheckBox("仅看待复习")
        self.due_only.setToolTip("只显示到期或未安排复习的条目（SM-2）")
        self.due_only.toggled.connect(lambda: self.refresh(keep=self.current_id))
        left.addWidget(self.due_only)
        self.list = QListWidget()
        self.list.setSpacing(3)
        self.list.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.list.setUniformItemSizes(True)
        self.list.currentItemChanged.connect(self._on_pick)
        left.addWidget(self.list, 1)
        btns = QHBoxLayout()
        btns.setSpacing(8)
        b_new = QPushButton("新建"); b_new.clicked.connect(self.new_entry)
        b_imp = QPushButton("导入"); b_imp.clicked.connect(self.import_json)
        b_exp = QPushButton("导出"); b_exp.clicked.connect(self.export_md)
        for b in (b_new, b_imp, b_exp):
            btns.addWidget(b)
        left.addLayout(btns)
        left_box = QWidget(); left_box.setLayout(left)
        left_box.setFixedWidth(270)
        body.addWidget(left_box)

        right = QVBoxLayout()
        right.setSpacing(8)
        self.e_title = QLineEdit(); self.e_title.setPlaceholderText("标题")
        right.addWidget(self.e_title)
        r1 = QHBoxLayout()
        r1.setSpacing(8)
        self.e_kind = QComboBox()
        for k, cn in KINDS:
            self.e_kind.addItem(cn, k)
        r1.addWidget(self.e_kind)
        self.e_tags = QLineEdit(); self.e_tags.setPlaceholderText("标签，逗号分隔")
        r1.addWidget(self.e_tags, 1)
        self.e_conf = QDoubleSpinBox()
        self.e_conf.setRange(0.0, 1.0); self.e_conf.setSingleStep(0.1)
        self.e_conf.setDecimals(2); self.e_conf.setValue(0.6)
        self.e_conf.setPrefix("置信 ")
        r1.addWidget(self.e_conf)
        right.addLayout(r1)
        self.e_body = QPlainTextEdit()
        self.e_body.setPlaceholderText("正文 / 笔记 / 命令……（Ctrl+S 保存）")
        right.addWidget(self.e_body, 1)
        self.e_links = QLabel("")
        self.e_links.setObjectName("dim")
        self.e_links.setWordWrap(True)
        right.addWidget(self.e_links)
        r2 = QHBoxLayout()
        r2.setSpacing(8)
        self.b_save = QPushButton("保存")
        self.b_save.setObjectName("primary")
        self.b_save.clicked.connect(self.save_entry)
        self.b_archive = QPushButton("归档")
        self.b_archive.clicked.connect(self.toggle_archive)
        self.b_del = QPushButton("删除")
        self.b_del.setObjectName("danger")
        self.b_del.clicked.connect(self.delete_entry)
        self.b_link = QPushButton("关联到…")
        self.b_link.clicked.connect(self.link_to)
        for b in (self.b_save, self.b_archive, self.b_del, self.b_link):
            r2.addWidget(b)
        r2.addStretch(1)
        right.addLayout(r2)
        r3 = QHBoxLayout()
        r3.setSpacing(8)
        _lbl_rev = QLabel("复习：")
        _lbl_rev.setObjectName("dim")
        r3.addWidget(_lbl_rev)
        for label, q in (("会了", 5), ("有点模糊", 3), ("忘了", 1)):
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, qq=q: self.review(qq))
            r3.addWidget(b)
        r3.addStretch(1)
        right.addLayout(r3)
        body.addLayout(right, 1)
        root.addLayout(body, 1)

        self.setMinimumSize(820, 560)

    def _load_geom(self):
        geo = _load_geom()
        self.resize(int(geo.get("w", 900)), int(geo.get("h", 620)))
        if geo.get("x") is not None and geo.get("y") is not None:
            self.move(int(geo["x"]), int(geo["y"]))

    def _save_geometry(self):
        _save_geom({"x": self.x(), "y": self.y(),
                    "w": self.width(), "h": self.height()})

    # ---- 数据 ----
    def refresh(self, keep=None):
        try:
            if keep is not None:
                self.current_id = keep
            self._reload_tags()
            q = self.search.text().strip()
            kind = self.kind_filter.currentData() or ""
            tag = self.tag_filter.currentData() or ""
            rows = self.kb.search(q, kind=kind, tag=tag, limit=80)
            now = now_iso()
            if self.due_only.isChecked():
                rows = [r for r in rows if not r.get("due") or str(r["due"]) <= now]
            self.list.blockSignals(True)
            self.list.clear()
            sel = -1
            for i, r in enumerate(rows):
                mark = "⏰ " if (not r.get("due") or str(r["due"]) <= now) else ""
                title = "%s%s" % (mark, r["title"])
                it = QListWidgetItem(title)
                it.setToolTip(r["body"][:300] or r["title"])
                it.setData(Qt.UserRole, r["id"])
                self.list.addItem(it)
                if r["id"] == self.current_id:
                    sel = i
            self.list.blockSignals(False)
            if sel >= 0:
                self.list.setCurrentRow(sel)
            elif rows:
                self.list.setCurrentRow(0)
            st = self.kb.stats()
            self.stat.setText("共 %d 条 · 待复习 %d · 关联 %d · 版本 %d" % (
                st["total"], st["due"], st["links"], st["revisions"]))
        except Exception as e:
            self.stat.setText("知识库读取失败：%s" % e)

    def _reload_tags(self):
        cur = self.tag_filter.currentData() if self.tag_filter.count() else ""
        self.tag_filter.blockSignals(True)
        self.tag_filter.clear()
        self.tag_filter.addItem("全部标签", "")
        for t in self.kb.tags():
            self.tag_filter.addItem("%s(%d)" % (t["tag"], t["count"]), t["tag"])
        idx = self.tag_filter.findData(cur)
        self.tag_filter.setCurrentIndex(idx if idx >= 0 else 0)
        self.tag_filter.blockSignals(False)

    def show_due(self, on: bool = True):
        """切到/退出「仅看待复习」视图，供 kb_due 关键词直接定位。"""
        self.due_only.setChecked(bool(on))
        self.refresh(keep=self.current_id)
        n = len(self.kb.due_reviews(limit=50))
        self.stat.setText("待复习 %d 条%s" % (
            n, " · 已筛选" if on else ""))

    def _schedule_search(self):
        QTimer.singleShot(180, lambda: self.refresh(keep=self.current_id))

    def _on_pick(self, cur, _prev=None):
        if cur is None:
            return
        eid = cur.data(Qt.UserRole)
        self.load_entry(eid)

    def load_entry(self, eid):
        d = self.kb.get(eid)
        if not d:
            return
        self.current_id = d["id"]
        self.e_title.setText(d["title"])
        self.e_body.setPlainText(d["body"])
        self.e_tags.setText("，".join(d["tags"]))
        idx = self.e_kind.findData(d.get("kind", "note"))
        self.e_kind.setCurrentIndex(idx if idx >= 0 else 0)
        self.e_conf.setValue(float(d.get("confidence", 0.6)))
        links = d.get("links") or []
        rels = []
        for l in links:
            rels.append("#%s(%s)" % (l["id"], l.get("rel", "related")))
        self.e_links.setText("关联：" + (" ".join(rels) if rels else "无") +
                             (" ｜ 待复习" if (not d.get("due") or d["due"] <= "") else ""))

    def new_entry(self):
        self.current_id = None
        self.e_title.clear(); self.e_body.clear(); self.e_tags.clear()
        self.e_conf.setValue(0.6)
        self.e_kind.setCurrentIndex(0)
        self.e_links.setText("")
        self.e_title.setFocus()

    def save_entry(self):
        title = self.e_title.text().strip()
        body = self.e_body.toPlainText().strip()
        if not title and not body:
            return
        tags = self.e_tags.text().strip()
        kind = self.e_kind.currentData() or "note"
        conf = float(self.e_conf.value())
        if self.current_id:
            self.kb.update(self.current_id, title=title or None, body=body,
                           tags=tags, kind=kind, confidence=conf,
                           reason="panel edit")
            eid = self.current_id
        else:
            eid = self.kb.add(title or body[:40], body, kind=kind, tags=tags,
                              confidence=conf, source="panel")
            self.current_id = eid
        self.refresh(keep=eid)

    def toggle_archive(self):
        if not self.current_id:
            return
        d = self.kb.get(self.current_id)
        if not d:
            return
        self.kb.archive(self.current_id, not d.get("archived"))
        self.refresh(keep=self.current_id)

    def delete_entry(self):
        if not self.current_id:
            return
        if QMessageBox.question(self, "删除", "确定删除这条知识？历史版本会保留。") != QMessageBox.Yes:
            return
        self.kb.delete(self.current_id)
        self.current_id = None
        self.new_entry()
        self.refresh()

    def link_to(self):
        if not self.current_id:
            return
        txt = (self.tag_filter.currentData() or "")
        # 用输入框里输入的 #id 或 标题关键词关联
        dlg_title = "关联到"
        q = QInputDialog_get_text(self, dlg_title, "输入目标 #编号 或 关键词：", "")
        if not q:
            return
        q = q.strip()
        if q.startswith("#") and q[1:].isdigit():
            dst = int(q[1:])
        else:
            hits = self.kb.search(q, limit=1)
            if not hits:
                QMessageBox.information(self, "关联", "没找到匹配的条目。")
                return
            dst = hits[0]["id"]
        if dst != self.current_id and self.kb.link(self.current_id, dst, "related"):
            self.kb.link(dst, self.current_id, "related")
        self.refresh(keep=self.current_id)

    def review(self, q: int):
        if not self.current_id:
            return
        r = self.kb.review(self.current_id, q)
        self.refresh(keep=self.current_id)
        if r:
            self.stat.setText(self.stat.text() + " ｜ 下次复习：%s" % r["due"][:16])

    def import_json(self):
        path, _ = QFileDialog.getOpenFileName(self, "导入知识库 JSON", str(BASE_DIR), "JSON (*.json)")
        if not path:
            return
        try:
            n = self.kb.import_json(path)
            QMessageBox.information(self, "导入", "已导入 %d 条。" % n)
            self.refresh()
        except Exception as e:
            QMessageBox.warning(self, "导入失败", str(e))

    def export_md(self):
        d = QFileDialog.getExistingDirectory(self, "导出到目录", str(BASE_DIR / "reports"))
        if not d:
            return
        try:
            md = self.kb.export_markdown(Path(d) / "knowledge.md")
            js = self.kb.export_json(Path(d) / "knowledge.json")
            QMessageBox.information(self, "导出", "已导出：\n%s\n%s" % (md, js))
        except Exception as e:
            QMessageBox.warning(self, "导出失败", str(e))

    # ---- 键盘 / 窗口 ----
    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key_Escape:
            self.hide()
        elif ev.key() == Qt.Key_S and (ev.modifiers() & Qt.ControlModifier):
            self.save_entry()
        elif ev.key() == Qt.Key_F and (ev.modifiers() & Qt.ControlModifier):
            self.search.setFocus()
        else:
            super().keyPressEvent(ev)

    def closeEvent(self, ev):
        self._save_geometry()
        ev.ignore()
        self.hide()


def QInputDialog_get_text(parent, title, label, text=""):
    from PySide6.QtWidgets import QInputDialog
    val, ok = QInputDialog.getText(parent, title, label, text=text)
    return val if ok else ""


_DLG = None


def open_knowledge(parent=None, entry_id=None, query: str = "", section: str = ""):
    """供桌宠菜单与 kb_* 关键词调用；section=due/review 切到待复习视图。"""
    global _DLG
    if _DLG is None:
        _DLG = KnowledgeDialog(parent)
    _DLG.apply_theme()
    _DLG.show(); _DLG.raise_(); _DLG.activateWindow()
    if section in ("due", "review", "复习", "待复习"):
        _DLG.show_due(True)
    elif section:
        _DLG.show_due(False)
    if query:
        _DLG.search.setText(query)
    if entry_id:
        _DLG.refresh(keep=entry_id)
        _DLG.load_entry(entry_id)
    else:
        _DLG.refresh(keep=_DLG.current_id)
    return _DLG


if __name__ == "__main__":
    import sys
    app = QApplication(sys.argv)
    d = KnowledgeDialog()
    d.show()
    sys.exit(app.exec())
