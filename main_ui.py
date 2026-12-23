# -*- coding: utf-8 -*-
"""主界面 —— 原生会话框（PySide6）。

交互形态参考桌面的会话窗：左侧深色栏（角色名/问候、模型、本地状态、新的对话、
会话列表、角色 / 接口 / 背景 / 记忆 四个弹层），右侧是带背景图的聊天区
（气泡、工具胶囊、头像、底部输入条、流式回复）。

数据全部走本目录下全新的 mainui_data/（见 chat_core），不读任何旧项目数据。
桌宠通过 `open_main_ui()` 打开它，也可以直接运行本文件单独预览。
"""

from __future__ import annotations

import os
import sys

from PySide6.QtCore import QEvent, QFileInfo, QSize, Qt, QThread, QTimer, Signal, QUrl
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QIcon, QLinearGradient,
                           QMovie, QPainter, QPainterPath, QPixmap)
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QFileDialog,
                               QFrame, QGridLayout, QHBoxLayout, QInputDialog,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMainWindow, QMenu, QMessageBox, QPlainTextEdit,
                               QPushButton, QScrollArea, QSizePolicy, QStackedWidget,
                               QTabWidget, QVBoxLayout, QWidget)

import chat_core as core

AVATAR_SIZE = 34

QSS = """
* { font-family: "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI"; }
QMainWindow, QDialog { background: #14131a; }
QLabel { color: #e6dcc8; font-size: 13px; background: transparent; }
QLabel#brand { color: #f2e7d4; font-size: 25px; font-weight: 600; letter-spacing: 1px; }
QLabel#brandSub { color: #9b8b72; font-size: 12px; }
QLabel#sideLabel { color: #8b7c65; font-size: 11px; letter-spacing: 1px; }
QLabel#status { color: #8b7f6c; font-size: 11px; }
QLabel#hint { color: #8b7f6c; font-size: 11px; }
QLabel#avaUser { background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #e9cb93, stop:1 #d2aa66); color: #2b2118; border-radius: %dpx; font-weight: 700; font-size: 13px; }
QLabel#avaBot { background: rgba(255,255,255,0.08); color: #f0e6d4; border-radius: %dpx; font-weight: 700; font-size: 14px; }
QLabel#avatarBig { background: rgba(255,255,255,0.06); border: 1px solid rgba(199,154,78,0.3); border-radius: 40px; }
QLabel#mlabel { color: #8b7f6c; font-size: 11px; background: #19181f; border: 1px solid rgba(199,154,78,0.2); border-radius: 8px; padding: 7px 10px; }
QFrame#side { background: rgba(16,15,21,0.93); border-right: 1px solid rgba(199,154,78,0.2); }
QWidget#bgLayer { background: transparent; }
QWidget#bgOverlay { background: rgba(12,10,14,140); }
QFrame#divider { background: rgba(199,154,78,0.18); max-height: 1px; min-height: 1px; border: none; }
QComboBox, QLineEdit, QPlainTextEdit, QSpinBox {
  background: rgba(255,255,255,0.055); border: 1px solid rgba(199,154,78,0.26);
  border-radius: 9px; padding: 7px 10px; color: #e6dcc8; font-size: 13px;
  selection-background-color: rgba(230,187,114,0.35); selection-color: #fff6e2;
}
QComboBox:focus, QLineEdit:focus, QPlainTextEdit:focus { border-color: rgba(230,187,114,0.75); }
QComboBox::drop-down { border: none; width: 22px; }
QComboBox QAbstractItemView { background: #1b1a21; color: #e6dcc8; border: 1px solid rgba(199,154,78,0.3); selection-background-color: rgba(230,187,114,0.22); outline: none; }
QListWidget { background: rgba(255,255,255,0.04); border: 1px solid rgba(199,154,78,0.18); border-radius: 10px; color: #d9cbb4; font-size: 12.5px; outline: none; }
QListWidget::item { padding: 8px 8px; border-radius: 8px; }
QListWidget::item:selected { background: rgba(230,187,114,0.18); color: #f4e7cf; }
QListWidget::item:hover { background: rgba(255,255,255,0.06); }
QListWidget::item:selected:active { background: rgba(230,187,114,0.28); }
QTabWidget::pane { border: 1px solid rgba(199,154,78,0.2); border-radius: 10px; background: rgba(255,255,255,0.03); margin-top: 4px; }
QTabBar::tab { background: rgba(255,255,255,0.04); color: #9b8b72; border: 1px solid rgba(199,154,78,0.18); border-bottom: none; border-top-left-radius: 8px; border-top-right-radius: 8px; padding: 8px 16px; margin-right: 2px; font-size: 12.5px; }
QTabBar::tab:selected { background: rgba(230,187,114,0.16); color: #f1d9a8; border-color: rgba(199,154,78,0.4); }
QTabBar::tab:hover { color: #f1d9a8; }
QPushButton { background: rgba(255,255,255,0.05); border: 1px solid rgba(199,154,78,0.26); border-radius: 9px; padding: 7px 10px; color: #d9cbb4; font-size: 12.5px; }
QPushButton:hover { background: rgba(230,187,114,0.13); border-color: #c9a25c; color: #f1d9a8; }
QPushButton:pressed { background: rgba(230,187,114,0.22); }
QPushButton:disabled { color: #6d6252; border-color: rgba(199,154,78,0.12); }
QPushButton#gold { background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #e9cb93, stop:1 #d2aa66); color: #2b2118; font-weight: 700; border: none; padding: 8px 18px; border-radius: 11px; }
QPushButton#gold:hover { background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #f4d9a6, stop:1 #e0bb7c); }
QPushButton#gold:disabled { background: rgba(230,187,114,0.22); color: #6d6252; }
QPushButton#newChat { background: rgba(230,187,114,0.1); border: 1px solid rgba(199,154,78,0.34); color: #edcf99; font-size: 13px; padding: 9px 10px; }
QPushButton#newChat:hover { background: rgba(230,187,114,0.18); }
QPushButton#navBtn { padding: 9px 6px; }
QPushButton#mini { padding: 5px 8px; font-size: 11.5px; }
QFrame#bubbleRow { background: transparent; }
QFrame#bubbleHer { background: rgba(26,25,33,0.86); border: 1px solid rgba(199,154,78,0.34); border-radius: 16px; border-top-left-radius: 5px; }
QFrame#bubbleMine { background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #ecce97, stop:1 #d4ac68); border: 1px solid rgba(255,240,205,0.35); border-radius: 16px; border-top-right-radius: 5px; }
QLabel#bubbleText { color: #f0e6d4; font-size: 14px; }
QLabel#bubbleMineText { color: #2b2118; font-size: 14px; }
QLabel#chip { background: rgba(230,187,114,0.16); border: 1px solid rgba(230,187,114,0.42); border-radius: 10px; color: #e8cb94; font-size: 11px; padding: 2px 8px; }
QFrame#inputBox { background: rgba(18,17,23,0.78); border: 1px solid rgba(199,154,78,0.3); border-radius: 16px; }
QPlainTextEdit#chatInput { background: transparent; border: none; color: #f0e6d4; font-size: 14px; padding: 4px 2px; }
QScrollArea { background: transparent; border: none; }
QScrollArea > QWidget { background: transparent; }
QScrollArea > QWidget > QWidget { background: transparent; }
QScrollBar:vertical { background: transparent; width: 8px; margin: 4px 0; }
QScrollBar::handle:vertical { background: rgba(199,154,78,0.38); border-radius: 4px; min-height: 30px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal { height: 0; }
QMenu { background: #1b1a21; color: #e6dcc8; border: 1px solid rgba(199,154,78,0.3); padding: 4px; }
QMenu::item { padding: 6px 22px; border-radius: 6px; }
QMenu::item:selected { background: rgba(230,187,114,0.2); }
QMessageBox { background: #1a1920; }
""" % (AVATAR_SIZE // 2, AVATAR_SIZE // 2)


# ------------------------------------------------------------------ 小工具
def round_pixmap(path, size: int):
    if not path:
        return None
    pm = QPixmap(str(path))
    if pm.isNull():
        return None
    scaled = pm.scaled(size, size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    out = QPixmap(size, size)
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    rp = QPainterPath()
    rp.addEllipse(0, 0, size, size)
    p.setClipPath(rp)
    p.drawPixmap((size - scaled.width()) // 2, (size - scaled.height()) // 2, scaled)
    p.end()
    return out


def make_avatar(path, text: str, size: int = AVATAR_SIZE):
    lbl = QLabel()
    lbl.setFixedSize(size, size)
    lbl.setAlignment(Qt.AlignCenter)
    pm = round_pixmap(path, size)
    if pm is not None:
        lbl.setPixmap(pm)
        lbl.setStyleSheet("background: transparent;")
    else:
        lbl.setObjectName("avaBot")
        lbl.setText((text or "伊")[:1])
    return lbl


def make_user_avatar():
    lbl = QLabel("你")
    lbl.setObjectName("avaUser")
    lbl.setFixedSize(AVATAR_SIZE, AVATAR_SIZE)
    lbl.setAlignment(Qt.AlignCenter)
    return lbl


# ------------------------------------------------------------------ 会话气泡
class MessageBubble(QFrame):
    def __init__(self, role: str, text: str, name: str = "", avatar_path=None,
                 tools=None, parent=None):
        super().__init__(parent)
        self.setObjectName("bubbleRow")
        self.role = role
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)

        self.body = QFrame()
        self.body.setObjectName("bubbleMine" if role == "user" else "bubbleHer")
        bl = QVBoxLayout(self.body)
        bl.setContentsMargins(14, 10, 15, 11)
        bl.setSpacing(6)

        self.chipbox = QWidget()
        self.chiprow = QHBoxLayout(self.chipbox)
        self.chiprow.setContentsMargins(0, 0, 0, 0)
        self.chiprow.setSpacing(6)
        self.chipbox.hide()
        bl.addWidget(self.chipbox)

        self.txt = QLabel("")
        self.txt.setWordWrap(True)
        self.txt.setTextFormat(Qt.PlainText)
        self.txt.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.txt.setObjectName("bubbleMineText" if role == "user" else "bubbleText")
        self.txt.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)
        bl.addWidget(self.txt)

        if role == "user":
            row.addStretch(1)
            row.addWidget(self.body, 0)
            row.addWidget(make_user_avatar(), 0, Qt.AlignTop)
        else:
            row.addWidget(make_avatar(avatar_path, name), 0, Qt.AlignTop)
            row.addWidget(self.body, 0)
            row.addStretch(1)

        self._max_w = 640
        self.set_max_width(self._max_w)
        self.set_text(text or "")
        for t in tools or []:
            if isinstance(t, dict):
                self.add_chip(t.get("label", ""), t.get("detail", ""))
            else:
                self.add_chip(str(t))

    def set_max_width(self, w: int):
        self._max_w = max(220, int(w))
        self.body.setMaximumWidth(self._max_w)
        if self.txt.text():
            self._fit_text()

    def _fit_text(self):
        """让气泡宽度贴合文字（长句才在 max_w 处折行），短句不再被压成窄条。"""
        try:
            fm = QFontMetrics(self.txt.font())
            br = fm.boundingRect(0, 0, 2000, 100000, Qt.TextWordWrap, self.txt.text())
            cap = max(120, self._max_w - 36)
            self.txt.setMinimumWidth(min(cap, max(24, br.width() + 6)))
        except Exception:
            pass

    def set_text(self, text: str):
        self.txt.setText(text or "")
        self._fit_text()

    def add_chip(self, label: str, detail: str = ""):
        label = (label or "").strip()
        if not label:
            return
        chip = QLabel("🔧 " + label)
        chip.setObjectName("chip")
        if detail:
            chip.setToolTip(str(detail))
        self.chiprow.addWidget(chip)
        self.chipbox.show()


# ------------------------------------------------------------------ 背景面板
class BgImageLabel(QLabel):
    """等比铺满居中裁切显示的标签（用于静态图 / GIF 预览）。"""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAlignment(Qt.AlignCenter)
        self._src = None

    def set_pixmap(self, pm):
        self._src = pm
        self._rescale()

    def _rescale(self):
        if self._src is None or self._src.isNull():
            self.clear()
            return
        pm = self._src.scaled(self.size(), Qt.KeepAspectRatioByExpanding,
                              Qt.SmoothTransformation)
        super().setPixmap(pm)

    def resizeEvent(self, e):
        self._rescale()
        super().resizeEvent(e)


class BgView(QWidget):
    """可渲染 静态图 / GIF / 视频 / 网页 的背景视图（聊天区与预览共用）。"""

    def __init__(self, parent=None, with_overlay=True):
        super().__init__(parent)
        self._movie = None
        self._player = None
        self._audio = None
        self._kind = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.image = BgImageLabel(self)
        lay.addWidget(self.image)
        self.video = None
        self.web = None

        self.overlay = QWidget(self)
        self.overlay.setObjectName("bgOverlay")
        self.overlay.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        if not with_overlay:
            self.overlay.hide()

        self._audio = QAudioOutput(self)
        self._audio.setVolume(0)
        self._player = QMediaPlayer(self)
        self._player.setAudioOutput(self._audio)
        self._player.mediaStatusChanged.connect(self._on_media_status)

    def _ensure_video(self):
        if self.video is None:
            self.video = QVideoWidget(self)
            self.layout().insertWidget(1, self.video)
            self._player.setVideoOutput(self.video)

    def _ensure_web(self):
        if self.web is None:
            self.web = QWebEngineView(self)
            self.layout().addWidget(self.web)

    def show_media(self, path, kind="image"):
        self._hide_all()
        self._kind = kind
        if not path:
            return
        if kind == "video":
            self._ensure_video()
            self.video.show()
            self._player.setSource(QUrl.fromLocalFile(str(path)))
            self._player.play()
        elif kind == "web":
            self._ensure_web()
            self.web.show()
            self.web.load(QUrl.fromLocalFile(str(path)))
        elif kind == "gif":
            self.image.show()
            self._movie = QMovie(str(path))
            self._movie.frameChanged.connect(self._on_gif_frame)
            self.image.setMovie(self._movie)
            self._movie.start()
        else:
            self.image.show()
            self.image.set_pixmap(QPixmap(str(path)))
        self.overlay.show()
        self.update()

    def clear(self):
        self._hide_all()
        self.overlay.hide()
        self.update()

    def _hide_all(self):
        self.image.hide()
        if self.video is not None:
            self.video.hide()
        if self.web is not None:
            self.web.hide()
        if self._movie:
            self._movie.stop()
            self._movie = None
        if self._player:
            self._player.stop()

    def _on_gif_frame(self, _frame):
        if self._movie:
            self.image.set_pixmap(self._movie.currentPixmap())

    def _on_media_status(self, status):
        if status == QMediaPlayer.EndOfMedia:
            self._player.setPosition(0)
            self._player.play()

    def resizeEvent(self, e):
        self.overlay.setGeometry(self.rect())
        super().resizeEvent(e)

    def paintEvent(self, e):
        p = QPainter(self)
        g = QLinearGradient(0, 0, 0, self.height())
        g.setColorAt(0.0, QColor("#1d1b23"))
        g.setColorAt(1.0, QColor("#0d0c11"))
        p.fillRect(self.rect(), g)
        p.end()


class ChatPane(QWidget):
    """聊天区：底层是 BgView 背景层，上层是聊天内容。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_StyledBackground, False)
        self.bg_view = BgView(self)

    def set_background(self, info):
        """info: None 或 dict(path=..., kind=image/gif/video/web)。"""
        if not info:
            self.bg_view.clear()
            return
        self.bg_view.show_media(info.get("path"), info.get("kind") or "image")

    def resizeEvent(self, e):
        self.bg_view.setGeometry(self.rect())
        self.bg_view.lower()
        super().resizeEvent(e)


# ------------------------------------------------------------------ 后台线程
class ReplyWorker(QThread):
    chunk = Signal(str)
    tool = Signal(str, str)
    done = Signal(str)
    fail = Signal(str)

    def __init__(self, history, card, parent=None):
        super().__init__(parent)
        self.history = list(history or [])
        self.card = dict(card or {})

    def run(self):
        try:
            msgs, _saw = core.prepare(
                self.history, self.card,
                on_tool=lambda label, detail: self.tool.emit(label, detail),
            )
            buf = []
            for piece in core.stream(msgs):
                buf.append(piece)
                self.chunk.emit(piece)
            text = "".join(buf).strip()
            if not text:
                self.fail.emit("这次没有收到回复，重试一下。")
                return
            self.done.emit(text)
        except Exception as exc:
            self.fail.emit(str(exc))


class EngineWorker(QThread):
    done = Signal(str)

    def __init__(self, timeout: int = 150, parent=None):
        super().__init__(parent)
        self.timeout = timeout

    def run(self):
        try:
            self.done.emit(core.ensure_llama(self.timeout))
        except Exception:
            self.done.emit("fail")


class TestWorker(QThread):
    done = Signal(bool, str)

    def __init__(self, pid: str, parent=None):
        super().__init__(parent)
        self.pid = pid

    def run(self):
        try:
            ok, msg = core.test_provider(self.pid)
            self.done.emit(ok, msg)
        except Exception as exc:
            self.done.emit(False, f"失败：{exc}")


# ------------------------------------------------------------------ 角色卡弹层
class CharDialog(QDialog):
    def __init__(self, chat_id: str = "", parent=None):
        super().__init__(parent)
        self.chat_id = chat_id
        self.on_change = None
        self.cid = None
        self.avatar = ""
        self.bg = ""
        self.setWindowTitle("角色卡")
        self.resize(780, 540)
        self.setStyleSheet(QSS)

        root = QHBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(14)

        left = QVBoxLayout()
        left.setSpacing(8)
        tip = QLabel("角色卡（点一张就能改它）")
        tip.setObjectName("sideLabel")
        left.addWidget(tip)
        self.list = QListWidget()
        self.list.setFixedWidth(240)
        self.list.currentRowChanged.connect(self._on_pick)
        left.addWidget(self.list, 1)
        root.addLayout(left)

        form = QVBoxLayout()
        form.setSpacing(8)
        form.addWidget(QLabel("名字"))
        self.ed_name = QLineEdit()
        self.ed_name.setPlaceholderText("她叫什么")
        form.addWidget(self.ed_name)
        form.addWidget(QLabel("设定"))
        self.ed_desc = QPlainTextEdit()
        self.ed_desc.setPlaceholderText("性格、说话方式、和你的关系…")
        self.ed_desc.setFixedHeight(120)
        form.addWidget(self.ed_desc)
        form.addWidget(QLabel("开场白（新对话第一句）"))
        self.ed_greet = QLineEdit()
        self.ed_greet.setPlaceholderText("在呢。")
        form.addWidget(self.ed_greet)

        row = QHBoxLayout()
        row.setSpacing(10)
        self.ava_preview = QLabel()
        self.ava_preview.setObjectName("avatarBig")
        self.ava_preview.setFixedSize(80, 80)
        self.ava_preview.setAlignment(Qt.AlignCenter)
        row.addWidget(self.ava_preview)
        col = QVBoxLayout()
        col.setSpacing(6)
        btns = QHBoxLayout()
        b1 = QPushButton("换头像…")
        b1.clicked.connect(self._pick_avatar)
        b2 = QPushButton("清除")
        b2.clicked.connect(self._clear_avatar)
        btns.addWidget(b1)
        btns.addWidget(b2)
        btns.addStretch(1)
        col.addLayout(btns)
        b3 = QPushButton("选背景图…")
        b3.clicked.connect(self._pick_bg)
        b4 = QPushButton("清除背景")
        b4.clicked.connect(self._clear_bg)
        b5 = QHBoxLayout()
        b5.addWidget(b3)
        b5.addWidget(b4)
        b5.addStretch(1)
        col.addLayout(b5)
        row.addLayout(col, 1)
        form.addLayout(row)

        self.bg_label = QLabel("背景：无")
        self.bg_label.setObjectName("hint")
        form.addWidget(self.bg_label)
        form.addStretch(1)

        btns_row = QHBoxLayout()
        b_use = QPushButton("用这个角色")
        b_use.setObjectName("gold")
        b_use.clicked.connect(self._use)
        b_save = QPushButton("保存")
        b_save.clicked.connect(self._save)
        b_new = QPushButton("新建")
        b_new.clicked.connect(self._new)
        b_del = QPushButton("删除")
        b_del.clicked.connect(self._delete)
        b_close = QPushButton("关闭")
        b_close.clicked.connect(self.reject)
        for b in (b_use, b_save, b_new, b_del, b_close):
            btns_row.addWidget(b)
        form.addLayout(btns_row)

        self.msg = QLabel("")
        self.msg.setObjectName("hint")
        form.addWidget(self.msg)
        root.addLayout(form, 1)
        self._reload()

    # -- 列表
    def _reload(self, select_id=None):
        self.list.blockSignals(True)
        self.list.clear()
        for c in core.CHARS["list"]:
            item = QListWidgetItem(core.pub_char(c).get("name") or "未命名")
            item.setData(Qt.UserRole, c.get("id"))
            p = core.media_path(c.get("avatar"))
            if p:
                pm = round_pixmap(p, 34)
                if pm is not None:
                    item.setIcon(QIcon(pm))
            item.setSizeHint(QSize(0, 46))
            self.list.addItem(item)
        self.list.blockSignals(False)

        target = select_id or core.CHARS.get("active")
        row = 0
        for i in range(self.list.count()):
            if self.list.item(i).data(Qt.UserRole) == target:
                row = i
                break
        if self.list.count():
            self.list.setCurrentRow(row)
            self._on_pick(row)

    def _on_pick(self, row: int):
        if row < 0:
            return
        cid = self.list.item(row).data(Qt.UserRole)
        c = core.get_char(cid)
        self.cid = c.get("id")
        self.ed_name.setText(c.get("name") or "")
        self.ed_desc.setPlainText(c.get("desc") or "")
        self.ed_greet.setText(c.get("greeting") or "")
        self.avatar = c.get("avatar") or ""
        self.bg = c.get("bg") or ""
        self._update_preview()

    def _update_preview(self):
        pm = round_pixmap(core.media_path(self.avatar), 68)
        if pm is not None:
            self.ava_preview.setPixmap(pm)
        else:
            self.ava_preview.setPixmap(QPixmap())
            self.ava_preview.setText((self.ed_name.text() or "伊")[:1])
        self.bg_label.setText("背景：" + (self.bg or "无"))

    def _new(self):
        self.list.clearSelection()
        self.cid = None
        self.avatar = ""
        self.bg = ""
        self.ed_name.clear()
        self.ed_desc.clear()
        self.ed_greet.clear()
        self._update_preview()
        self.msg.setText("正在新建一张角色卡。")

    def _pick_avatar(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择头像", str(core.ROOT),
            "图片 (*.png *.jpg *.jpeg *.gif *.webp *.bmp)")
        if path:
            self.avatar = core.import_media(path)
            self._update_preview()

    def _clear_avatar(self):
        self.avatar = ""
        self._update_preview()

    def _pick_bg(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择背景图", str(core.ROOT),
            "图片 (*.png *.jpg *.jpeg *.gif *.webp *.bmp)")
        if path:
            self.bg = core.import_media(path)
            self._update_preview()

    def _clear_bg(self):
        self.bg = ""
        self.bg_label.setText("背景：无")

    def _save(self) -> bool:
        name = self.ed_name.text().strip()
        if not name:
            self.msg.setText("先给角色起个名字。")
            return False
        item = core.upsert_char({
            "id": self.cid or "",
            "name": name,
            "desc": self.ed_desc.toPlainText().strip(),
            "greeting": self.ed_greet.text().strip(),
            "avatar": self.avatar,
            "bg": self.bg,
        })
        self.cid = item["id"]
        self._reload(select_id=self.cid)
        self.msg.setText("已保存。")
        if self.on_change:
            self.on_change()
        return True

    def _use(self):
        if not self._save():
            return
        core.set_active_char(self.cid)
        if self.chat_id:
            core.set_chat_char(self.chat_id, self.cid)
        if self.on_change:
            self.on_change()
        self.accept()

    def _delete(self):
        if not self.cid:
            self.msg.setText("还没保存这张卡，删不了。")
            return
        if QMessageBox.question(self, "删除角色", "确定删掉这张角色卡吗？") != QMessageBox.Yes:
            return
        if not core.del_char(self.cid):
            self.msg.setText("至少要留一张角色卡。")
            return
        self.cid = None
        self._reload()
        self.msg.setText("已删除。")
        if self.on_change:
            self.on_change()


# ------------------------------------------------------------------ 接口弹层
class ProviderDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.on_change = None
        self.pid = None
        self.setWindowTitle("接口")
        self.resize(760, 470)
        self.setStyleSheet(QSS)

        root = QHBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(14)
        left = QVBoxLayout()
        tip = QLabel("模型接口（本地 / API）")
        tip.setObjectName("sideLabel")
        left.addWidget(tip)
        self.list = QListWidget()
        self.list.setFixedWidth(240)
        self.list.currentRowChanged.connect(self._on_pick)
        left.addWidget(self.list, 1)
        root.addLayout(left)

        form = QVBoxLayout()
        form.setSpacing(8)
        form.addWidget(QLabel("名称"))
        self.ed_name = QLineEdit()
        form.addWidget(self.ed_name)
        form.addWidget(QLabel("类型"))
        self.cb_kind = QComboBox()
        self.cb_kind.addItem("本地（ai_config 里的 llama-server）", "local")
        self.cb_kind.addItem("API（OpenAI 兼容）", "api")
        self.cb_kind.currentIndexChanged.connect(self._on_kind)
        form.addWidget(self.cb_kind)
        form.addWidget(QLabel("接口地址（API 用，形如 https://…/v1）"))
        self.ed_base = QLineEdit()
        form.addWidget(self.ed_base)
        form.addWidget(QLabel("模型名"))
        self.ed_model = QLineEdit()
        form.addWidget(self.ed_model)
        form.addWidget(QLabel("API Key（本地不用填，只存在本机 providers.json）"))
        self.ed_key = QLineEdit()
        self.ed_key.setEchoMode(QLineEdit.Password)
        form.addWidget(self.ed_key)
        form.addStretch(1)

        row = QHBoxLayout()
        b_test = QPushButton("测一下")
        b_test.clicked.connect(self._test)
        row.addWidget(b_test)
        row.addStretch(1)
        form.addLayout(row)

        btns = QHBoxLayout()
        b_use = QPushButton("用这个")
        b_use.setObjectName("gold")
        b_use.clicked.connect(self._use)
        b_save = QPushButton("保存")
        b_save.clicked.connect(self._save)
        b_new = QPushButton("添加")
        b_new.clicked.connect(self._new)
        b_del = QPushButton("删除")
        b_del.clicked.connect(self._delete)
        b_close = QPushButton("关闭")
        b_close.clicked.connect(self.reject)
        for b in (b_use, b_save, b_new, b_del, b_close):
            btns.addWidget(b)
        form.addLayout(btns)

        self.msg = QLabel("")
        self.msg.setObjectName("hint")
        form.addWidget(self.msg)
        root.addLayout(form, 1)
        self._reload()

    def _reload(self, select_id=None):
        self.list.blockSignals(True)
        self.list.clear()
        for p in core.PROV["list"]:
            tag = "本地" if p.get("kind") == "local" else "API"
            name = p.get("name") or "接口"
            sub = p.get("model") or "auto"
            item = QListWidgetItem(f"{name}\n{tag} · {sub}")
            item.setData(Qt.UserRole, p.get("id"))
            item.setSizeHint(QSize(0, 52))
            self.list.addItem(item)
        self.list.blockSignals(False)
        target = select_id or core.PROV.get("active")
        row = 0
        for i in range(self.list.count()):
            if self.list.item(i).data(Qt.UserRole) == target:
                row = i
                break
        if self.list.count():
            self.list.setCurrentRow(row)
            self._on_pick(row)

    def _on_kind(self, *_a):
        local = self.cb_kind.currentData() == "local"
        self.ed_base.setEnabled(not local)
        self.ed_key.setEnabled(not local)
        self.ed_base.setPlaceholderText(
            "自动：" + core.local_base() + "/v1" if local else "https://…/v1"
        )

    def _on_pick(self, row: int):
        if row < 0:
            return
        pid = self.list.item(row).data(Qt.UserRole)
        p = next((x for x in core.PROV["list"] if x.get("id") == pid), None)
        if not p:
            return
        self.pid = p.get("id")
        self.ed_name.setText(p.get("name") or "")
        self.cb_kind.setCurrentIndex(0 if p.get("kind") == "local" else 1)
        self.ed_base.setText(p.get("baseUrl") or "")
        self.ed_model.setText(p.get("model") or "")
        self.ed_key.setText(p.get("apiKey") or "")
        self._on_kind()
        self.msg.setText("")

    def _new(self):
        self.list.clearSelection()
        self.pid = None
        self.ed_name.clear()
        self.cb_kind.setCurrentIndex(1)
        self.ed_base.clear()
        self.ed_model.clear()
        self.ed_key.clear()
        self._on_kind()
        self.msg.setText("正在添加一个新接口。")

    def _save(self) -> bool:
        name = self.ed_name.text().strip()
        if not name:
            self.msg.setText("先给接口起个名字。")
            return False
        kind = self.cb_kind.currentData()
        if kind == "api" and not core.norm_base(self.ed_base.text()):
            self.msg.setText("API 接口要填地址。")
            return False
        item = core.upsert_prov({
            "id": self.pid or "",
            "name": name,
            "kind": kind,
            "baseUrl": self.ed_base.text().strip() if kind == "api" else "",
            "model": self.ed_model.text().strip(),
            "apiKey": self.ed_key.text().strip() if kind == "api" else "",
        })
        self.pid = item["id"]
        self._reload(select_id=self.pid)
        self.msg.setText("已保存。")
        if self.on_change:
            self.on_change()
        return True

    def _use(self):
        if not self._save():
            return
        core.set_active_prov(self.pid)
        if self.on_change:
            self.on_change()
        self.accept()

    def _delete(self):
        if not self.pid:
            self.msg.setText("还没保存，删不了。")
            return
        if not core.del_prov(self.pid):
            self.msg.setText("本地接口是内置的，不能删（至少要留一个接口）。")
            return
        self._reload()
        self.msg.setText("已删除。")
        if self.on_change:
            self.on_change()

    def _test(self):
        if not self._save():
            return
        self.msg.setText("正在测接口…")
        self._tw = TestWorker(self.pid, self)
        self._tw.done.connect(self._on_tested)
        self._tw.finished.connect(self._tw.deleteLater)
        self._tw.start()

    def _on_tested(self, ok: bool, text: str):
        self.msg.setText(("可用 · " if ok else "") + text)


# ------------------------------------------------------------------ 内嵌背景面板
class BgPanel(QWidget):
    """内嵌在右侧的背景选择面板：缩略图网格 + 实时内容预览，不弹新窗口。"""

    TAB_LOCAL = 0
    TAB_WP = 1

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setStyleSheet(QSS)
        self.rows_local = []
        self.rows_wp = []
        self.current = None  # dict(path, kind, label, rel, is_wp)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        # ---- 顶部标题 + 返回
        head = QHBoxLayout()
        title = QLabel("背景")
        title.setObjectName("brand")
        head.addWidget(title)
        head.addStretch(1)
        b_back = QPushButton("返回对话")
        b_back.clicked.connect(self._back)
        head.addWidget(b_back)
        root.addLayout(head)

        # ---- 主体：左侧选择 / 右侧预览
        body = QHBoxLayout()
        body.setSpacing(14)

        # 左侧：两个来源分区
        left = QVBoxLayout()
        left.setSpacing(8)
        self.tabs = QTabWidget()
        self.tabs.addTab(self._make_local_tab(), "导入本地")
        self.tabs.addTab(self._make_wp_tab(), "Wallpaper Engine")
        self.tabs.currentChanged.connect(lambda *_: self._on_tab())
        left.addWidget(self.tabs, 1)
        body.addLayout(left, 1)

        # 右侧：实时预览 + 操作
        right = QVBoxLayout()
        right.setSpacing(8)
        self.preview = BgView(self, with_overlay=False)
        self.preview.setMinimumSize(360, 230)
        self.preview.setStyleSheet(
            "background: rgba(255,255,255,0.04); border: 1px solid rgba(199,154,78,0.24);"
            " border-radius: 12px;")
        right.addWidget(self.preview, 1)
        self.info = QLabel("选一张壁纸，这里会直接显示背景内容")
        self.info.setObjectName("hint")
        self.info.setWordWrap(True)
        right.addWidget(self.info)
        self.msg = QLabel("")
        self.msg.setObjectName("hint")
        self.msg.setWordWrap(True)
        right.addWidget(self.msg)

        btns = QHBoxLayout()
        b_use = QPushButton("用这张作背景")
        b_use.setObjectName("gold")
        b_use.clicked.connect(self._use)
        b_clear = QPushButton("清除背景")
        b_clear.clicked.connect(self._clear)
        btns.addWidget(b_use)
        btns.addWidget(b_clear)
        right.addLayout(btns)
        body.addLayout(right, 1)
        root.addLayout(body, 1)

    # ---- 两个来源 tab
    def _make_local_tab(self):
        w = QWidget()
        l = QVBoxLayout(w)
        l.setContentsMargins(8, 8, 8, 8)
        l.setSpacing(8)
        b = QPushButton("导入本地图片/视频…")
        b.clicked.connect(self._pick_local)
        l.addWidget(b)
        tip = QLabel("media/ 与 assets/ 下的内容；也可导入本地图片或视频")
        tip.setObjectName("sideLabel")
        l.addWidget(tip)
        self.grid_local = QListWidget()
        self.grid_local.setViewMode(QListWidget.IconMode)
        self.grid_local.setIconSize(QSize(148, 92))
        self.grid_local.setResizeMode(QListWidget.Adjust)
        self.grid_local.setSpacing(10)
        self.grid_local.setUniformItemSizes(True)
        self.grid_local.itemClicked.connect(self._on_pick_local)
        l.addWidget(self.grid_local, 1)
        return w

    def _make_wp_tab(self):
        w = QWidget()
        l = QVBoxLayout(w)
        l.setContentsMargins(8, 8, 8, 8)
        l.setSpacing(8)
        bar = QHBoxLayout()
        b_dir = QPushButton("＋壁纸文件夹")
        b_dir.setToolTip("添加一个本地壁纸文件夹到扫描列表")
        b_dir.clicked.connect(self._add_dir)
        b_refresh = QPushButton("刷新")
        b_refresh.setToolTip("重新扫描壁纸库")
        b_refresh.clicked.connect(self.reload)
        bar.addWidget(b_dir)
        bar.addWidget(b_refresh)
        bar.addStretch(1)
        l.addLayout(bar)
        tip = QLabel("Wallpaper Engine 壁纸（创意工坊 / 内置 / 自定义）")
        tip.setObjectName("sideLabel")
        l.addWidget(tip)
        self.grid_wp = QListWidget()
        self.grid_wp.setViewMode(QListWidget.IconMode)
        self.grid_wp.setIconSize(QSize(148, 92))
        self.grid_wp.setResizeMode(QListWidget.Adjust)
        self.grid_wp.setSpacing(10)
        self.grid_wp.setUniformItemSizes(True)
        self.grid_wp.itemClicked.connect(self._on_pick_wp)
        l.addWidget(self.grid_wp, 1)
        return w

    # ---- 扫描
    def _scan_local(self):
        from pathlib import Path
        rows = []
        seen = set()

        def add(p, rel):
            try:
                key = str(Path(p).resolve()).lower()
            except Exception:
                key = str(p).lower()
            if key in seen:
                return
            seen.add(key)
            kind = core._kind_of_path(p)
            rows.append({"path": p, "rel": rel, "label": Path(rel).name,
                         "kind": kind, "is_wp": False})

        if core.MEDIA_DIR.exists():
            for item in sorted(core.MEDIA_DIR.iterdir()):
                if item.is_file() and (item.suffix.lower() in core.IMG_EXT or
                                       item.suffix.lower() in core.VIDEO_EXT):
                    add(item, "media/" + item.name)
        assets = core.ROOT / "assets"
        if assets.exists():
            for item in sorted(assets.rglob("*")):
                if item.is_file() and (item.suffix.lower() in core.IMG_EXT or
                                       item.suffix.lower() in core.VIDEO_EXT):
                    try:
                        rel = str(item.relative_to(core.ROOT)).replace("\\", "/")
                    except Exception:
                        rel = str(item)
                    add(item, rel)
        return rows

    def _scan_wp(self):
        rows = []
        for w in core.scan_wallpapers():
            rows.append({
                "path": w["content"],
                "preview": w["preview"],
                "rel": str(w["content"]),
                "label": "%s · %s [%s]" % (w["source"], w["title"], w["type_name"]),
                "kind": w["content_kind"],
                "is_wp": True,
            })
        return rows

    def _fill_grid(self, grid, rows):
        grid.clear()
        for r in rows:
            thumb = r.get("preview") or r["path"]
            pm = QPixmap(str(thumb))
            icon = QIcon(pm) if not pm.isNull() else QIcon()
            label = r["label"]
            if r["kind"] == "video":
                label = "▶ " + label
            elif r["kind"] == "web":
                label = "◇ " + label
            elif r["kind"] == "gif":
                label = "♻ " + label
            item = QListWidgetItem(icon, label)
            item.setToolTip(r["label"])
            grid.addItem(item)

    def reload(self, select_rel=None):
        self.rows_local = self._scan_local()
        self.rows_wp = self._scan_wp()
        self._fill_grid(self.grid_local, self.rows_local)
        self._fill_grid(self.grid_wp, self.rows_wp)
        cur = select_rel or core.load_bg().get("path") or ""
        # 默认选中当前背景所在分区
        tab = self.tabs.currentIndex()
        rows = self.rows_local if tab == self.TAB_LOCAL else self.rows_wp
        grid = self.grid_local if tab == self.TAB_LOCAL else self.grid_wp
        sel = next((i for i, r in enumerate(rows) if r["rel"] == cur), 0)
        if rows:
            grid.setCurrentRow(sel)
            self._select(rows[sel])
        else:
            self.preview.clear()
            self.info.setText("还没有可用内容")

    # ---- 选择 / 预览
    def _on_tab(self):
        rows = self.rows_local if self.tabs.currentIndex() == self.TAB_LOCAL else self.rows_wp
        grid = self.grid_local if self.tabs.currentIndex() == self.TAB_LOCAL else self.grid_wp
        if rows:
            grid.setCurrentRow(0)
            self._select(rows[0])
        else:
            self.preview.clear()

    def _on_pick_local(self, item):
        row = self.grid_local.row(item)
        if 0 <= row < len(self.rows_local):
            self._select(self.rows_local[row])

    def _on_pick_wp(self, item):
        row = self.grid_wp.row(item)
        if 0 <= row < len(self.rows_wp):
            self._select(self.rows_wp[row])

    def _select(self, r):
        self.current = r
        # 直接显示背景内容（图片/GIF/视频/网页）
        self.preview.show_media(r["path"], r["kind"])
        kind_cn = {"image": "图片", "gif": "动图", "video": "视频", "web": "网页"}.get(r["kind"], r["kind"])
        self.info.setText("%s\n类型：%s" % (r["label"], kind_cn))

    def _pick_local(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择本地内容", str(core.ROOT),
            "图片/视频 (*.png *.jpg *.jpeg *.gif *.webp *.bmp *.tif *.tiff *.ico"
            " *.mp4 *.webm *.mkv *.avi *.mov)")
        if not path:
            return
        rel = core.import_media(path)
        if rel:
            self.reload(select_rel=rel)
            self.msg.setText("已加入 media/。可直接用作背景。")

    def _add_dir(self):
        path = QFileDialog.getExistingDirectory(self, "选择本地壁纸文件夹", str(core.ROOT))
        if not path:
            return
        ok = core.add_wallpaper_dir(path)
        self.msg.setText("已添加文件夹。" if ok else "文件夹已在列表中或无效。")
        self.reload()

    def _use(self):
        if not self.current:
            self.msg.setText("先选一张。")
            return
        core.set_bg_path(self.current["rel"], self.current["kind"])
        self._back()

    def _clear(self):
        core.clear_bg_path()
        self._back()

    def _back(self):
        mw = self.window()
        if hasattr(mw, "_back_to_chat"):
            mw._back_to_chat()


# ------------------------------------------------------------------ 记忆弹层
class MemoryDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("记忆")
        self.resize(560, 460)
        self.setStyleSheet(QSS)
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(8)
        tip = QLabel("她会一直记得这里写下的内容（最多 50 条）。")
        tip.setObjectName("sideLabel")
        root.addWidget(tip)
        self.list = QListWidget()
        root.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.ed = QLineEdit()
        self.ed.setPlaceholderText("比如：我平时写 Python，喜欢简短的回答。")
        row.addWidget(self.ed, 1)
        b_add = QPushButton("添加")
        b_add.setObjectName("gold")
        b_add.clicked.connect(self._add)
        row.addWidget(b_add)
        root.addLayout(row)
        btns = QHBoxLayout()
        b_del = QPushButton("删除选中")
        b_del.clicked.connect(self._del)
        b_close = QPushButton("关闭")
        b_close.clicked.connect(self.accept)
        btns.addWidget(b_del)
        btns.addStretch(1)
        btns.addWidget(b_close)
        root.addLayout(btns)
        self.msg = QLabel("")
        self.msg.setObjectName("hint")
        root.addWidget(self.msg)
        self._reload()

    def _reload(self):
        self.list.clear()
        for m in core.memory_list():
            self.list.addItem(m)

    def _add(self):
        text = self.ed.text().strip()
        if not text:
            return
        if core.memory_add(text):
            self.ed.clear()
            self.msg.setText("记住了。")
            self._reload()
        else:
            self.msg.setText("这条已经记过或内容为空。")

    def _del(self):
        row = self.list.currentRow()
        if row < 0:
            self.msg.setText("先选一条。")
            return
        core.memory_del(self.list.item(row).text())
        self.msg.setText("已删掉。")
        self._reload()


# ------------------------------------------------------------------ 主窗口
class MainWindow(QMainWindow):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("sollus · 会话")
        self.resize(1140, 780)
        self.setMinimumSize(900, 580)
        self.setStyleSheet(QSS)
        self.worker = None
        self._engine_worker = None
        self._stream_bubble = None
        self._stream_text = ""
        self._pending_tools = []
        self._bubbles = []
        self.history = []
        self.card = core.active_char()
        self.chat = None

        self._build_ui()
        self._reload_provs()
        self._refresh_status()
        self._reload_chats()
        self._open_active_chat()

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._poll_status)
        self._timer.start(5000)

    # ---------------------------------------------------------- 界面搭建
    def _build_ui(self):
        central = QWidget()
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.setCentralWidget(central)

        # ---- 左侧栏
        side = QFrame()
        side.setObjectName("side")
        side.setFixedWidth(268)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(22, 20, 22, 16)
        sl.setSpacing(10)

        self.lbl_name = QLabel("sollus")
        self.lbl_name.setObjectName("brand")
        sl.addWidget(self.lbl_name)
        self.lbl_greet = QLabel("")
        self.lbl_greet.setObjectName("brandSub")
        self.lbl_greet.setWordWrap(True)
        sl.addWidget(self.lbl_greet)

        lab = QLabel("模型")
        lab.setObjectName("sideLabel")
        sl.addWidget(lab)
        self.cb_prov = QComboBox()
        self.cb_prov.currentIndexChanged.connect(self._on_prov_changed)
        sl.addWidget(self.cb_prov)

        srow = QHBoxLayout()
        srow.setSpacing(8)
        self.lbl_status = QLabel("")
        self.lbl_status.setTextFormat(Qt.RichText)
        self.lbl_status.setWordWrap(True)
        srow.addWidget(self.lbl_status, 1)
        self.btn_engine = QPushButton("启动本地引擎")
        self.btn_engine.setObjectName("mini")
        self.btn_engine.clicked.connect(self._start_engine)
        srow.addWidget(self.btn_engine)
        sl.addLayout(srow)

        div = QFrame()
        div.setObjectName("divider")
        sl.addWidget(div)

        self.btn_new = QPushButton("＋ 新的对话")
        self.btn_new.setObjectName("newChat")
        self.btn_new.clicked.connect(self._new_chat)
        sl.addWidget(self.btn_new)

        self.chat_list = QListWidget()
        self.chat_list.itemClicked.connect(self._on_chat_clicked)
        self.chat_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.chat_list.customContextMenuRequested.connect(self._chat_menu)
        sl.addWidget(self.chat_list, 1)

        crow = QHBoxLayout()
        crow.setSpacing(8)
        b_ren = QPushButton("重命名")
        b_ren.setObjectName("mini")
        b_ren.clicked.connect(self._rename_chat)
        b_delc = QPushButton("删除")
        b_delc.setObjectName("mini")
        b_delc.clicked.connect(self._delete_chat)
        crow.addWidget(b_ren)
        crow.addWidget(b_delc)
        sl.addLayout(crow)

        grid = QGridLayout()
        grid.setSpacing(8)
        for i, (text, cb) in enumerate((
                ("角色", self._open_chars),
                ("接口", self._open_providers),
                ("背景", self._open_bg),
                ("记忆", self._open_memory))):
            b = QPushButton(text)
            b.setObjectName("navBtn")
            b.clicked.connect(cb)
            grid.addWidget(b, i // 2, i % 2)
        sl.addLayout(grid)

        self.lbl_foot = QLabel("")
        self.lbl_foot.setObjectName("status")
        sl.addWidget(self.lbl_foot)
        root.addWidget(side)

        # ---- 右侧聊天区
        self.pane = ChatPane()
        pl = QVBoxLayout(self.pane)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(0)

        self.scroll = QScrollArea()
        self.scroll.setObjectName("chatScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.holder = QWidget()
        self.holder.setObjectName("chatHolder")
        self.hl = QVBoxLayout(self.holder)
        self.hl.setContentsMargins(28, 22, 28, 8)
        self.hl.setSpacing(14)
        self.hl.addStretch(1)
        self.scroll.setWidget(self.holder)
        pl.addWidget(self.scroll, 1)

        bar = QHBoxLayout()
        bar.setContentsMargins(24, 8, 24, 18)
        bar.setSpacing(8)
        self.input_box = QFrame()
        self.input_box.setObjectName("inputBox")
        ibl = QHBoxLayout(self.input_box)
        ibl.setContentsMargins(14, 4, 8, 4)
        ibl.setSpacing(8)
        self.ed = QPlainTextEdit()
        self.ed.setObjectName("chatInput")
        self.ed.setPlaceholderText("跟sollus说点什么…（Enter 发送 / Shift+Enter 换行）")
        self.ed.setFixedHeight(42)
        self.ed.setTabChangesFocus(True)
        self.ed.installEventFilter(self)
        ibl.addWidget(self.ed, 1)
        self.btn_send = QPushButton("发送")
        self.btn_send.setObjectName("gold")
        self.btn_send.clicked.connect(self.send)
        ibl.addWidget(self.btn_send)
        bar.addWidget(self.input_box, 1)
        pl.addLayout(bar)

        # 右侧用堆叠页：聊天区 / 内嵌背景面板（不弹新窗口）
        self.stack = QStackedWidget()
        self.stack.addWidget(self.pane)
        self.bg_panel = BgPanel(self)
        self.stack.addWidget(self.bg_panel)
        root.addWidget(self.stack, 1)

    # ---------------------------------------------------------- 事件
    def eventFilter(self, obj, ev):
        if obj is self.ed and ev.type() == QEvent.KeyPress:
            if ev.key() in (Qt.Key_Return, Qt.Key_Enter) and not (ev.modifiers() & Qt.ShiftModifier):
                self.send()
                return True
        return super().eventFilter(obj, ev)

    def resizeEvent(self, e):
        self._apply_bubble_widths()
        super().resizeEvent(e)

    def _apply_bubble_widths(self):
        w = int(self.scroll.viewport().width() * 0.72)
        for b in self._bubbles:
            b.set_max_width(w)

    # ---------------------------------------------------------- 状态 / 品牌
    def _refresh_brand(self):
        card = self.card or core.active_char()
        self.lbl_name.setText(card.get("name") or "sollus")
        self.lbl_greet.setText(card.get("greeting") or "")
        self.setWindowTitle(f"{card.get('name') or 'sollus'} · 会话")
        self._apply_bg()

    def _apply_bg(self):
        self.pane.set_background(core.current_bg(self.card))

    def _reload_provs(self):
        self.cb_prov.blockSignals(True)
        self.cb_prov.clear()
        for p in core.PROV["list"]:
            model = p.get("model") or "auto"
            tag = "本地" if p.get("kind") == "local" else "API"
            self.cb_prov.addItem(f"{p.get('name') or '接口'} · {tag} · {model}", p.get("id"))
        for i in range(self.cb_prov.count()):
            if self.cb_prov.itemData(i) == core.PROV.get("active"):
                self.cb_prov.setCurrentIndex(i)
                break
        self.cb_prov.blockSignals(False)

    def _on_prov_changed(self, *_a):
        pid = self.cb_prov.currentData()
        if pid:
            core.set_active_prov(str(pid))
            self._refresh_status()

    def _refresh_status(self):
        p = core.active_prov()
        if p.get("kind") == "local":
            state = core.local_state()
            text, color = {
                "ready": ("本地 · 已经就绪", "#7cd88a"),
                "starting": ("本地 · 准备中", "#e2b25f"),
                "down": ("本地 · 尚未启动", "#e07a6a"),
            }.get(state, ("本地 · 未知", "#9a8f7e"))
            self.lbl_status.setText(f'<span style="color:{color}">●</span> {text}')
            self.btn_engine.setVisible(state != "ready")
        else:
            model = p.get("model") or "auto"
            self.lbl_status.setText(f'<span style="color:#7cd88a">●</span> 接口 · {model}')
            self.btn_engine.setVisible(False)

    def _poll_status(self):
        if self.worker is not None and self.worker.isRunning():
            return
        self._refresh_status()

    def _start_engine(self):
        if self._engine_worker is not None and self._engine_worker.isRunning():
            return
        self.btn_engine.setEnabled(False)
        self.lbl_status.setText('<span style="color:#e2b25f">●</span> 正在拉起本地引擎…')
        self._engine_worker = EngineWorker(150, self)
        self._engine_worker.done.connect(self._on_engine_done)
        self._engine_worker.finished.connect(self._on_engine_finished)
        self._engine_worker.start()

    def _on_engine_done(self, result: str):
        self.btn_engine.setEnabled(True)
        if result == "ready":
            self.lbl_foot.setText("本地引擎已就绪。")
        elif result == "timeout":
            self.lbl_foot.setText("本地引擎还没起来，稍后再试或看 start_ai.py 的输出。")
        else:
            self.lbl_foot.setText("本地引擎启动失败（" + result + "）。")
        self._refresh_status()

    def _on_engine_finished(self):
        if self._engine_worker is not None:
            self._engine_worker.deleteLater()
            self._engine_worker = None

    # ---------------------------------------------------------- 会话列表
    def _reload_chats(self):
        active = core.CHATS.get("active")
        self.chat_list.blockSignals(True)
        self.chat_list.clear()
        row = -1
        for i, b in enumerate(core.brief_chats()):
            prefix = "● " if b["id"] == active else "   "
            item = QListWidgetItem(prefix + (b.get("title") or "新的对话"))
            item.setData(Qt.UserRole, b["id"])
            self.chat_list.addItem(item)
            if b["id"] == active:
                row = i
        self.chat_list.blockSignals(False)
        if row >= 0:
            self.chat_list.setCurrentRow(row)

    def _open_active_chat(self):
        if self.worker is not None and self.worker.isRunning():
            return
        chat = core.get_chat(core.CHATS.get("active"))
        if chat is None:
            chat = core.new_chat(self.card)
            self._reload_chats()
        self._load_chat(chat)

    def _on_chat_clicked(self, item):
        cid = item.data(Qt.UserRole)
        if cid:
            self._open_chat(str(cid))

    def _open_chat(self, cid: str):
        if self.worker is not None and self.worker.isRunning():
            return
        chat = core.get_chat(cid)
        if chat is None:
            return
        core.CHATS["active"] = cid
        core.save_chats()
        self._load_chat(chat)
        self._reload_chats()

    def _load_chat(self, chat: dict):
        self.chat = chat
        self.card = core.char_for_chat(chat)
        self.history = [core.plain_message(m) for m in (chat.get("messages") or [])]
        self._clear_bubbles()
        for m in self.history:
            self._add_bubble(
                "user" if m.get("role") == "user" else "bot",
                m.get("content") or "",
                tools=m.get("tools"),
            )
        if not self.history:
            greet = (self.card.get("greeting") or "").strip()
            if greet:
                self._add_bubble("bot", greet)
        self._refresh_brand()
        self._scroll_bottom()

    def _new_chat(self):
        if self.worker is not None and self.worker.isRunning():
            return
        card = self.card or core.active_char()
        core.new_chat(card)
        self._reload_chats()
        self._open_active_chat()

    def _rename_chat(self):
        cid = self._current_chat_id()
        if not cid:
            return
        chat = core.get_chat(cid)
        if chat is None:
            return
        title, ok = QInputDialog.getText(self, "重命名", "会话标题：", text=chat.get("title") or "")
        if ok:
            core.rename_chat(cid, title)
            self._reload_chats()

    def _delete_chat(self):
        cid = self._current_chat_id()
        if not cid:
            return
        if QMessageBox.question(self, "删除会话", "确定删掉当前这段对话吗？") != QMessageBox.Yes:
            return
        core.del_chat(cid)
        self._reload_chats()
        self._open_active_chat()

    def _chat_menu(self, pos):
        item = self.chat_list.itemAt(pos)
        if item is None:
            return
        menu = QMenu(self)
        act_ren = menu.addAction("重命名")
        act_del = menu.addAction("删除")
        act = menu.exec(self.chat_list.mapToGlobal(pos))
        if act is act_ren:
            self._rename_chat()
        elif act is act_del:
            self._delete_chat()

    def _current_chat_id(self):
        item = self.chat_list.currentItem()
        if item is not None:
            return item.data(Qt.UserRole)
        chat = core.get_chat(core.CHATS.get("active"))
        return chat.get("id") if chat else ""

    # ---------------------------------------------------------- 气泡
    def _clear_bubbles(self):
        for b in self._bubbles:
            b.setParent(None)
            b.deleteLater()
        self._bubbles = []
        self._stream_bubble = None
        self._stream_text = ""
        self._pending_tools = []

    def _add_bubble(self, role: str, text: str, tools=None, name: str = "", avatar_path=None):
        if role == "bot":
            if avatar_path is None:
                avatar_path = core.char_avatar_path(self.card)
            if not name:
                name = self.card.get("name") or "sollus"
        bubble = MessageBubble(role, text, name=name, avatar_path=avatar_path, tools=tools)
        self.hl.insertWidget(self.hl.count() - 1, bubble)
        self._bubbles.append(bubble)
        bubble.set_max_width(int(self.scroll.viewport().width() * 0.72))
        return bubble

    def _scroll_bottom(self):
        def go():
            sb = self.scroll.verticalScrollBar()
            sb.setValue(sb.maximum())
        QTimer.singleShot(40, go)

    def _set_stream_text(self, text: str):
        if self._stream_bubble is None:
            self._stream_bubble = self._add_bubble("bot", "")
        self._stream_bubble.set_text(text)
        self._scroll_bottom()

    # ---------------------------------------------------------- 发送 / 回复
    def _chat_for_send(self) -> dict:
        chat = self.chat
        if chat is None or core.get_chat(chat.get("id")) is None:
            chat = core.new_chat(self.card)
            self.chat = chat
            self.history = []
            self._reload_chats()
        return chat

    def send(self):
        text = self.ed.toPlainText().strip()
        if not text:
            return
        if self.worker is not None and self.worker.isRunning():
            self._set_foot("她还在回话，等这一句说完。")
            return
        self.ed.clear()
        chat = self._chat_for_send()
        self._pending_tools = []
        self._add_bubble("user", text)
        self.history.append({"role": "user", "content": text})
        core.touch_chat(chat.get("id"), self.history)
        self._reload_chats()
        self._scroll_bottom()

        self._stream_bubble = None
        self._stream_text = ""
        self.worker = ReplyWorker(list(self.history), dict(self.card), self)
        self.worker.chunk.connect(self._on_chunk)
        self.worker.tool.connect(self._on_tool)
        self.worker.done.connect(self._on_done)
        self.worker.fail.connect(self._on_fail)
        self.worker.finished.connect(self._on_worker_finished)
        self._busy(True)
        self.worker.start()

    def _busy(self, busy: bool):
        self.btn_send.setEnabled(not busy)
        self.chat_list.setEnabled(not busy)
        self.btn_new.setEnabled(not busy)
        self.ed.setEnabled(not busy)
        self._set_foot("正在回复…" if busy else "")

    def _set_foot(self, text: str):
        self.lbl_foot.setText(text or "")

    def _on_tool(self, label: str, detail: str):
        self._pending_tools.append({"label": label, "detail": detail})
        if self._stream_bubble is not None:
            self._stream_bubble.add_chip(label, detail)
        self._set_foot("她正在用工具：" + label)
        self._scroll_bottom()

    def _on_chunk(self, piece: str):
        self._stream_text += piece
        self._set_stream_text(self._stream_text)

    def _on_done(self, text: str):
        if self._stream_bubble is None:
            self._stream_bubble = self._add_bubble("bot", "")
        else:
            # 把尚未挂到气泡上的工具胶囊补上（少数情况下先出正文后到工具）
            shown = self._stream_bubble.chipbox.isVisible()
            if self._pending_tools and not shown:
                for t in self._pending_tools:
                    self._stream_bubble.add_chip(t.get("label", ""), t.get("detail", ""))
        self._stream_bubble.set_text(text)
        msg = {"role": "assistant", "content": text}
        if self._pending_tools:
            msg["tools"] = list(self._pending_tools)
        self.history.append(msg)
        chat = self.chat
        if chat is not None:
            core.touch_chat(chat.get("id"), self.history)
        self._reload_chats()
        self._stream_bubble = None
        self._stream_text = ""
        self._scroll_bottom()

    def _on_fail(self, text: str):
        if self._stream_bubble is None:
            self._stream_bubble = self._add_bubble("bot", "")
        self._stream_bubble.set_text("（这次没成：" + str(text) + "）")
        self._stream_bubble = None
        self._stream_text = ""
        self._set_foot("")

    def _on_worker_finished(self):
        if self.worker is not None:
            self.worker.deleteLater()
            self.worker = None
        self._busy(False)
        self._refresh_status()

    # ---------------------------------------------------------- 弹层入口
    def _chat_id(self):
        chat = self.chat
        return chat.get("id") if chat else ""

    def _after_dialog(self):
        self.card = core.char_for_chat(self.chat) if self.chat else core.active_char()
        self._reload_provs()
        self._refresh_status()
        self._refresh_brand()
        self._reload_chats()

    def _open_chars(self):
        dlg = CharDialog(self._chat_id(), self)
        dlg.on_change = self._after_dialog
        dlg.exec()
        self._after_dialog()

    def _open_providers(self):
        dlg = ProviderDialog(self)
        dlg.on_change = self._after_dialog
        dlg.exec()
        self._after_dialog()

    def _open_bg(self):
        self.bg_panel.reload()
        self.stack.setCurrentWidget(self.bg_panel)

    def _back_to_chat(self):
        self.stack.setCurrentWidget(self.pane)
        self._after_dialog()

    def _open_memory(self):
        dlg = MemoryDialog(self)
        dlg.exec()


# ------------------------------------------------------------------ 入口
def open_main_ui(*_args, **_kwargs):
    """桌宠右键「主界面」的入口：创建并显示会话窗。"""
    win = MainWindow()
    win.show()
    win.raise_()
    win.activateWindow()
    return win


if __name__ == "__main__":
    app = QApplication.instance() or QApplication(sys.argv)
    w = open_main_ui()
    sys.exit(app.exec())
