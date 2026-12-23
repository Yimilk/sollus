# -*- coding: utf-8 -*-
"""sollus —— 人设编辑与历史对话对话框。

（原先的状态栏面板已移除，这里只保留仍在使用的 PersonaDialog / HistoryDialog。）
"""
import io
import json
import os
import time

from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QHBoxLayout, QLabel,
                               QPlainTextEdit, QPushButton, QTextBrowser, QVBoxLayout)


# ---------------------------------------------------------------- 人设详情
class PersonaDialog(QDialog):
    """点「人设」按钮才弹出的详情页，平时桌面上一行正文都不露。"""

    def __init__(self, text, parent=None):
        super().__init__(parent)
        self.setWindowTitle("人设详情")
        self.setMinimumSize(480, 260)
        self.setStyleSheet("""
            QDialog{background:#151a22;}
            QLabel{color:#e8dcc8;font-size:13px;}
            QPlainTextEdit{background:#0f141b;border:1px solid #3b3a32;
                border-radius:6px;padding:6px 8px;color:#f2e8d6;font-size:13px;}
            QPushButton{background:#20262f;border:1px solid #4a463a;
                border-radius:6px;padding:6px 14px;color:#f0e5d2;}
            QPushButton:hover{background:#2a323d;}
        """)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("她的人设（只有你能看到）："))
        self.ed = QPlainTextEdit(str(text or ""))
        lay.addWidget(self.ed, 1)
        btns = QDialogButtonBox()
        btns.addButton("保存", QDialogButtonBox.AcceptRole)
        btns.addButton("关闭", QDialogButtonBox.RejectRole)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def text(self):
        return self.ed.toPlainText().strip()


# ---------------------------------------------------------------- 历史对话
class HistoryDialog(QDialog):
    """正常智能体式的对话记录：按天分组，左右气泡，带角色名和时间。"""

    CSS = """
    <style>
      body{margin:0;}
      div.day{text-align:center;color:#a99f8e;font-size:11px;margin:10px 0 6px;}
      div.row{margin:7px 2px;}
      div.bubble{display:inline-block;max-width:80%;padding:8px 11px;
        border-radius:12px;font-size:12.5px;line-height:1.55;
        white-space:normal;word-wrap:break-word;}
      div.me{text-align:right;}
      div.me div.bubble{background:#e8bc6c;color:#2b2214;
        border-bottom-right-radius:3px;}
      div.her{text-align:left;}
      div.her div.bubble{background:#fff;color:#3b332a;
        border:1px solid #e6dcc9;border-bottom-left-radius:3px;}
      div.meta{font-size:10px;color:#a99f8e;margin:2px 5px;}
      div.me div.meta{text-align:right;}
      div.her div.meta{text-align:left;}
    </style>
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("历史对话")
        self.resize(560, 640)
        self.setStyleSheet(
            "QDialog{background:#fbf8f2;}"
            "QTextBrowser{background:#fff;border:1px solid #e3d9c8;"
            "border-radius:10px;padding:8px 10px;}"
            "QPushButton{background:#fff;border:1px solid #ddd3c2;border-radius:9px;"
            "padding:5px 16px;color:#3b332a;}"
            "QPushButton:hover{background:#f6efe2;}")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)

        self.browser = QTextBrowser()
        self.browser.setReadOnly(True)
        self.browser.setOpenExternalLinks(False)
        lay.addWidget(self.browser, 1)

        row = QHBoxLayout()
        self.l_cnt = QLabel("")
        self.l_cnt.setStyleSheet("color:#8b8171;font-size:10.5px;")
        row.addWidget(self.l_cnt)
        row.addStretch(1)
        b_clear = QPushButton("清空")
        b_close = QPushButton("关闭")
        b_clear.clicked.connect(self._clear)
        b_close.clicked.connect(self.accept)
        row.addWidget(b_clear)
        row.addWidget(b_close)
        lay.addLayout(row)

        self.reload()

    def _file(self):
        return os.path.join(os.path.dirname(os.path.abspath(__file__)), "history.json")

    def reload(self):
        import html as _html
        try:
            import json
            with io.open(self._file(), encoding="utf-8") as f:
                d = json.load(f)
        except Exception:
            d = []
        if not isinstance(d, list):
            d = []

        parts = [self.CSS]
        last_day = None
        for it in d[-400:]:
            try:
                tm = time.localtime(float(it.get("t", 0) or 0))
            except Exception:
                tm = time.localtime(0)
            day = time.strftime("%Y-%m-%d", tm)
            if day != last_day:
                parts.append('<div class="day">%s</div>' % day)
                last_day = day
            who = str(it.get("who") or "?")
            mine = who in ("我", "主人", "user", "User")
            cls = "me" if mine else "her"
            txt = _html.escape(str(it.get("text") or "")).replace("\n", "<br>")
            hm = time.strftime("%H:%M", tm)
            parts.append(
                '<div class="row %s"><div class="bubble">%s</div>'
                '<div class="meta">%s · %s</div></div>'
                % (cls, txt, _html.escape(who), hm))
        self.browser.setHtml("".join(parts))
        sb = self.browser.verticalScrollBar()
        sb.setValue(sb.maximum())
        self.l_cnt.setText("共 %d 条（最多保留 600 条）" % len(d))

    def _clear(self):
        try:
            with io.open(self._file(), "w", encoding="utf-8") as f:
                f.write("[]")
        except Exception:
            pass
        self.reload()
