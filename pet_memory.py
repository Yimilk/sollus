# -*- coding: utf-8 -*-
"""pet_memory —— 桌宠的长期记忆。

* MemoryStore：读写 memory.json（最多 80 条，自动去重）
* 规则提取：从用户的句子里抓「我叫… / 我喜欢… / 我讨厌… / 我叫… / 记住…」这类事实
* build_prompt()：生成注入 system 的记忆块（最近 + 与当前话题相关的）
* MemoryDialog：查看 / 添加 / 删除长期记忆
"""
import io
import json
import os
import re
import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QMessageBox, QPushButton,
                               QLineEdit, QVBoxLayout)

MEM_FILE = "memory.json"
MAX_ITEMS = 80

# 正则 → 标准化后的记忆（None 表示原句照抄）
_PATTERNS = [
    (re.compile(r"(?:我叫|我的名字是|我名字叫|叫我)\s*([^\s，。,.!?！？]{1,12})"), "对方叫%s"),
    (re.compile(r"我(?:住在|在)\s*([^\s，。,.!?！？]{1,16})"), "对方在%s"),
    (re.compile(r"我(?:喜欢|爱吃|爱看|爱听|爱玩|爱喝)\s*([^，。,.!?！？]{1,24})"), "对方喜欢%s"),
    (re.compile(r"我(?:讨厌|不喜欢|不爱|不吃|不喝|怕)\s*([^，。,.!?！？]{1,24})"), "对方讨厌%s"),
    (re.compile(r"我是\s*([^，。,.!?！？]{1,20})"), "对方是%s"),
    (re.compile(r"我的生日(?:是|在)?\s*([^，。,.!?！？]{1,16})"), "对方生日是%s"),
    (re.compile(r"我(?:每天|一般|习惯|经常|总是)\s*([^，。,.!?！？]{1,24})"), "对方%s"),
    (re.compile(r"(?:记住|记一下|记得)\s*[：:，,]?\s*([^。！？!?]{1,40})"), "对方提到：%s"),
]


def _clean(s):
    s = re.sub(r"[\s\u3000]+", "", (s or "")).strip("，。,.!?！？：: ")
    return s[:40]


def extract_facts(text):
    """从一句话里抽出可长期记住的事实，返回字符串列表。"""
    out = []
    if not text:
        return out
    for rx, fmt in _PATTERNS:
        m = rx.search(text)
        if not m:
            continue
        v = _clean(m.group(1))
        if not v:
            continue
        fact = fmt % v if fmt else v
        # 过滤太泛的句子
        if len(v) < 2 or v in ("什么", "这个", "那个", "你", "他", "她", "它"):
            continue
        if fact not in out:
            out.append(fact)
    return out[:3]


def _overlap(a, b):
    if not a or not b:
        return 0
    sa, sb = set(a), set(b)
    return len(sa & sb)


class MemoryStore:
    def __init__(self, root):
        self.path = os.path.join(root, MEM_FILE)
        self.items = []
        self.load()

    def load(self):
        try:
            with io.open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                data = data.get("items") or []
            out = []
            for d in data if isinstance(data, list) else []:
                if isinstance(d, dict):
                    t = _clean(d.get("t") or d.get("text") or "")
                    if t:
                        out.append({"t": t, "ts": float(d.get("ts") or 0)})
                elif isinstance(d, str) and d.strip():
                    out.append({"t": _clean(d), "ts": 0.0})
            self.items = out[-MAX_ITEMS:]
        except Exception:
            self.items = []

    def save(self):
        try:
            tmp = self.path + ".tmp"
            with io.open(tmp, "w", encoding="utf-8") as f:
                json.dump({"items": self.items[-MAX_ITEMS:]}, f,
                          ensure_ascii=False, indent=1)
            os.replace(tmp, self.path)
        except Exception:
            pass

    def add(self, text, source=""):
        t = _clean(text)
        if not t:
            return False
        for it in self.items:
            if t == it["t"] or t in it["t"] or it["t"] in t:
                return False
        self.items.append({"t": t, "ts": time.time(), "src": source or "auto"})
        self.items = self.items[-MAX_ITEMS:]
        self.save()
        return True

    def add_from_text(self, text, source="auto"):
        """从一句用户输入里抽事实并入库，返回新增条数。"""
        n = 0
        for fact in extract_facts(text or ""):
            if self.add(fact, source):
                n += 1
        return n

    def remove(self, idx):
        if 0 <= idx < len(self.items):
            del self.items[idx]
            self.save()

    def clear(self):
        self.items = []
        self.save()

    def snapshot(self):
        return list(self.items)

    def prompt_block(self, query="", recent=6, limit=12):
        """生成注入 system 的长期记忆块。"""
        if not self.items:
            return ""
        picked = self.items[-recent:]
        rest = self.items[:-recent]
        if query and rest:
            scored = sorted(rest, key=lambda it: -_overlap(it["t"], query))
            picked = [it for it in scored[:6]] + picked
        seen, lines = set(), []
        for it in picked:
            t = it["t"]
            if t not in seen:
                seen.add(t)
                lines.append("- " + t)
            if len(lines) >= limit:
                break
        if not lines:
            return ""
        return "【你长期记得的关于对方的事（自然使用，不要背出来）】\n" + "\n".join(lines)


class MemoryDialog(QDialog):
    """长期记忆管理：查看 / 添加 / 删除 / 清空。"""

    def __init__(self, store, parent=None):
        super().__init__(parent)
        self.store = store
        self.setWindowTitle("长期记忆")
        self.resize(540, 580)
        self._fade_done = False
        try:
            import pet_panel_style
            pet_panel_style.polish(self)
        except Exception:
            pass
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(10)

        tip = QLabel("她会在聊天时自然想起这些事；右键「长期记忆」可以随时查看、修改。")
        tip.setObjectName("hint")
        tip.setWordWrap(True)
        lay.addWidget(tip)

        self.ls = QListWidget()
        self.ls.setSelectionMode(QListWidget.ExtendedSelection)
        self.ls.setSpacing(3)
        self.ls.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.ls.setUniformItemSizes(True)
        lay.addWidget(self.ls, 1)

        row = QHBoxLayout()
        self.ed = QLineEdit()
        self.ed.setPlaceholderText("加一条她该记住的事，回车加入（如：叫阿星 / 喜欢喝冰美式）")
        self.ed.returnPressed.connect(self._add)
        b_add = QPushButton("加入")
        b_add.clicked.connect(self._add)
        row.addWidget(self.ed, 1)
        b_add.setObjectName("primary")
        row.addWidget(b_add)
        lay.addLayout(row)

        row2 = QHBoxLayout()
        self.l_cnt = QLabel("")
        self.l_cnt.setObjectName("dim")
        row2.addWidget(self.l_cnt)
        row2.addStretch(1)
        b_del = QPushButton("删除所选")
        b_del.setObjectName("ghost")
        b_del.clicked.connect(self._del)
        b_clear = QPushButton("清空")
        b_clear.setObjectName("ghost")
        b_clear.clicked.connect(self._clear)
        b_close = QPushButton("关闭")
        b_close.clicked.connect(self.accept)
        row2.addWidget(b_del)
        row2.addWidget(b_clear)
        row2.addWidget(b_close)
        lay.addLayout(row2)

        self.reload()

    def reload(self):
        self.ls.clear()
        for it in self.store.items:
            try:
                ts = time.strftime("%m-%d", time.localtime(float(it.get("ts") or 0))) \
                    if it.get("ts") else ""
            except Exception:
                ts = ""
            label = it["t"] + ("    · " + ts if ts else "")
            item = QListWidgetItem(label)
            item.setToolTip(label)
            item.setData(Qt.UserRole, it["t"])
            self.ls.addItem(item)
        self.l_cnt.setText("共 %d 条（最多 %d 条）" % (len(self.store.items), MAX_ITEMS))

    def showEvent(self, e):
        super().showEvent(e)
        if not self._fade_done:
            self._fade_done = True
            try:
                import pet_panel_style
                pet_panel_style.fade_in(self)
            except Exception:
                pass

    def _add(self):
        t = self.ed.text().strip()
        if not t:
            return
        facts = extract_facts(t)
        texts = facts if facts else [t]
        added = False
        for x in texts:
            if self.store.add(x, "manual"):
                added = True
        self.ed.clear()
        self.reload()
        if not added:
            QMessageBox.information(self, "长期记忆", "这条已经记过了。")

    def _del(self):
        items = self.ls.selectedItems()
        if not items:
            return
        texts = [it.data(Qt.UserRole) for it in items]
        self.store.items = [x for x in self.store.items if x["t"] not in texts]
        self.store.save()
        self.reload()

    def _clear(self):
        if not self.store.items:
            return
        r = QMessageBox.question(self, "长期记忆", "确定要清空全部长期记忆吗？")
        if r == QMessageBox.Yes:
            self.store.clear()
            self.reload()
