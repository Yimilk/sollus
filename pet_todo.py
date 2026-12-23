# -*- coding: utf-8 -*-
"""pet_todo —— 待办 / 提醒 + 自然语言解析。

解析示例：
    明天下午3点提醒我交作业
    提醒我明天上午10点开会
    30分钟后提醒我关火
    今晚8点提醒我吃药
    每天9点提醒我喝水
    下周一 9 点半 提醒我开组会
"""
import datetime as _dt
import io
import json
import os
import re
import time
import unicodedata

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QPushButton,
                               QVBoxLayout)

TODO_FILE = "todo.json"
MAX_ITEMS = 200

_CN_NUM = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
           "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def _num(s):
    s = (s or "").strip()
    if s.isdigit():
        return int(s)
    if s == "十":
        return 10
    if "十" in s:
        a, _, b = s.partition("十")
        return (_CN_NUM.get(a, 1) if a else 1) * 10 + (_CN_NUM.get(b, 0) if b else 0)
    return _CN_NUM.get(s, -1)


def _norm(text):
    return unicodedata.normalize("NFKC", text or "").replace("：", ":").strip()


_TIME_HINT = re.compile(r"(点|时|分钟|小时后|钟头后|中午|晚上|上午|下午|早上|凌晨|傍晚)")
_REL_RE = re.compile(
    r"(\d+|[零一二两三四五六七八九十]+)\s*"
    r"(分钟|分|小时|钟头|秒钟|秒|天|日|周|星期|礼拜|个月)\s*(?:之?后|以后)")
_REL_FIXED = {
    "一个半小时": 90 * 60, "半个小时": 30 * 60, "半小时": 30 * 60,
    "一刻钟": 15 * 60, "一个钟头": 60 * 60,
}
_REL_FIXED_RE = re.compile(
    r"(一个半小时|半个小时|半小时|一刻钟|一个钟头)\s*(?:之?后|以后|后)?")
# 口语相对时间词：说了就当成提醒（等会 / 一会儿 / 待会 / 马上 / 稍后 …）
_REL_WORD_MIN = dict(sorted({
    "过一会儿": 15 * 60, "过一会": 15 * 60, "过会儿": 15 * 60,
    "等一会儿": 10 * 60, "等会儿": 10 * 60, "等一会": 10 * 60,
    "等一下子": 10 * 60, "等一阵子": 15 * 60,
    "待会儿": 10 * 60, "呆会儿": 10 * 60,
    "等一下": 5 * 60, "等下": 5 * 60, "稍等": 5 * 60,
    "等会": 10 * 60, "待会": 10 * 60, "呆会": 10 * 60,
    "一会儿": 10 * 60, "一会": 10 * 60, "一阵子": 15 * 60,
    "马上": 60, "立刻": 60, "立马": 60,
    "稍后": 30 * 60, "晚一点": 30 * 60, "晚点": 30 * 60,
}.items(), key=lambda kv: -len(kv[0])))
_REL_WORD_RE = re.compile("|".join(re.escape(w) for w in _REL_WORD_MIN))
_DAY_WORDS = ("今天", "今晚", "今早", "明天", "明早", "明晚", "后天", "大后天")
_WEEK_MAP = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}
_PREFIX = re.compile(r"^(?:请|帮我|麻烦|记得|记一下|记住|到时候|到点|设置|设个|定个|设定|别忘了|提醒我|提醒)"
                     r"[\s，,:：]*")
_SUFFIX = re.compile(r"(?:提醒我|提醒|的提醒|叫我|喊我)[\s，,。]*$")


def _clean_task(text):
    t = _norm(text)
    t = re.sub(r"(?:提醒我|提醒|叫我|喊我)[\s，,:：]*", " ", t)
    t = re.sub(r"(?:请|帮我|麻烦|记得|记一下|记住|别忘了)[\s，,:：]*", " ", t)
    t = re.sub(r"^(?:在|于|到)\s*", "", t)
    # 去掉时间短语
    t = re.sub(r"(每天|每日)?(?:\d+|[零一二两三四五六七八九十]+)\s*(?:点|时)(?:\s*(?:半|\d+|[零一二两三四五六七八九十]+)\s*分?)?", " ", t)
    for w in _REL_WORD_MIN:
        t = t.replace(w, " ")
    t = re.sub(r"(?:一个半小时|半个小时|半小时|一刻钟|一个钟头)\s*(?:之?后|以后|后)?", " ", t)
    t = re.sub(r"(?:\d+|[零一二两三四五六七八九十]+)\s*(?:分钟|秒钟|小时|钟头|天|日|周|星期|礼拜|个月)\s*(?:之后|以后|后)?", " ", t)
    t = re.sub(r"(?:\d+|[零一二两三四五六七八九十]+)\s*分\s*(?:之后|以后|后)", " ", t)
    for w in _DAY_WORDS:
        t = t.replace(w, " ")
    t = re.sub(r"(?:[下上本这])?(?:星期|周|礼拜)[一二三四五六日天]", " ", t)
    t = re.sub(r"(上午|下午|中午|晚上|早上|凌晨|傍晚|半夜|夜里)", " ", t)
    t = re.sub(r"^[\s，,:：和就]+|[\s，,。]+$", "", t)
    t = re.sub(r"\s+", " ", t)
    return t[:60] or "（未命名提醒）"


def parse_reminder(text, now=None):
    """把一句中文解析成提醒；没有时间线索返回 None。

    返回 {"task","due","label","repeat"}。
    """
    raw = _norm(text)
    if not raw:
        return None
    now = now or time.time()
    dt_now = _dt.datetime.fromtimestamp(now)

    repeat = ""
    m_rep = re.search(r"(每天|每日)", raw)
    if m_rep:
        repeat = "daily"

    # 1) 相对时间：半小时后 / 一刻钟后
    m_fix = _REL_FIXED_RE.search(raw)
    if m_fix:
        due = now + _REL_FIXED[m_fix.group(1)]
        return {"task": _clean_task(raw), "due": due,
                "label": _label(due), "repeat": ""}

    # 1.1) 口语相对时间词：等会 / 一会儿 / 待会 / 马上 / 稍后 …
    m_word = _REL_WORD_RE.search(raw)
    if m_word:
        due = now + _REL_WORD_MIN.get(m_word.group(0), 10 * 60)
        return {"task": _clean_task(raw), "due": due,
                "label": _label(due), "repeat": ""}

    # 1.2) 数字 + 单位相对时间：30分钟后 / 两小时后 / 3天后
    m_rel = _REL_RE.search(raw)
    if m_rel:
        n = _num(m_rel.group(1))
        unit = m_rel.group(2)
        if n >= 0:
            if unit.startswith("秒"):
                delta = n
            elif unit.startswith("分"):
                delta = n * 60
            elif unit in ("小时", "钟头"):
                delta = n * 3600
            elif unit in ("天", "日"):
                delta = n * 86400
            elif unit in ("周", "星期", "礼拜"):
                delta = n * 7 * 86400
            else:
                delta = n * 30 * 86400
            due = now + delta
            return {"task": _clean_task(raw), "due": due,
                    "label": _label(due), "repeat": ""}

    # 2) 绝对时间
    hour = minute = None
    m_h = re.search(r"(上午|下午|中午|晚上|今晚|明晚|早上|今早|明早|凌晨|傍晚|半夜)?\s*"
                    r"(\d+|[零一二两三四五六七八九十]+)\s*(?:点|时)\s*"
                    r"(半|\d+|[零一二两三四五六七八九十]+)?\s*分?", raw)
    if m_h:
        period = m_h.group(1) or ""
        hour = _num(m_h.group(2))
        mm = m_h.group(3)
        if mm is None or mm == "":
            minute = 0
        elif mm == "半":
            minute = 30
        else:
            minute = _num(mm)
        if hour is None or hour < 0 or hour > 24 or minute is None or minute > 59:
            hour = minute = None
        else:
            if period in ("下午", "晚上", "今晚", "明晚", "傍晚", "半夜") and hour < 12:
                hour += 12
            if period == "中午" and hour < 12:
                hour = 12 if hour in (0,) else hour + 12 if hour < 12 else hour
            if period == "凌晨" and hour == 12:
                hour = 0
            if hour == 24:
                hour = 0
    else:
        # 只写了时段：上午/下午/晚上...
        m_p = re.search(r"(上午|下午|中午|晚上|今晚|明晚|早上|今早|明早|凌晨|傍晚)", raw)
        if m_p:
            hour = {"上午": 9, "早上": 8, "今早": 8, "明早": 8, "中午": 12, "下午": 15,
                    "傍晚": 18, "晚上": 20, "今晚": 20, "明晚": 20, "凌晨": 3}.get(m_p.group(1), 9)
            minute = 0

    if not _TIME_HINT.search(raw) and not any(w in raw for w in _DAY_WORDS) \
            and not re.search(r"(星期|周|礼拜)[一二三四五六日天]", raw) and not repeat:
        # 没写时间的纯待办：只有明显「提醒我 / 记一下 / 待办」意图时才接
        if re.search(r"(提醒我|提醒|待办|记一下|记住|记得|别忘了)", raw) \
                and not re.search(r"(吗|？|\?)\s*$", raw):
            task = _clean_task(raw)
            if task and task != "（未命名提醒）":
                return {"task": task, "due": None, "label": "", "repeat": ""}
        return None
    if hour is None:
        # 只写了日期/星期没说几点：默认早上 9 点
        hour, minute = 9, 0

    # 日期
    day = dt_now.date()
    day_word = next((w for w in ("大后天", "后天", "明天", "明晚", "明早", "今天", "今晚", "今早")
                     if w in raw), "")
    if day_word:
        day = dt_now.date() + _dt.timedelta(days={"今天": 0, "今晚": 0, "今早": 0, "明天": 1,
                                                   "明早": 1, "明晚": 1, "后天": 2, "大后天": 3}[day_word])
    m_w = re.search(r"(下)?(?:星期|周|礼拜)([一二三四五六日天])", raw)
    if m_w:
        target = _WEEK_MAP[m_w.group(2)]
        cur = dt_now.weekday()
        delta = (target - cur) % 7
        if delta == 0:
            delta = 7
        if m_w.group(1):
            delta += 7 if delta <= 0 else 0
        day = dt_now.date() + _dt.timedelta(days=delta)

    try:
        due_dt = _dt.datetime.combine(day, _dt.time(hour, minute or 0))
    except Exception:
        return None

    if repeat == "daily":
        if due_dt <= dt_now:
            due_dt = due_dt + _dt.timedelta(days=1)
    else:
        if not day_word and not m_w and due_dt <= dt_now:
            due_dt = due_dt + _dt.timedelta(days=1)

    due = due_dt.timestamp()
    return {"task": _clean_task(raw), "due": due, "label": _label(due),
            "repeat": repeat}


def _label(ts):
    try:
        d = _dt.datetime.fromtimestamp(float(ts))
        today = _dt.date.today()
        if d.date() == today:
            pre = "今天"
        elif d.date() == today + _dt.timedelta(days=1):
            pre = "明天"
        elif d.date() == today + _dt.timedelta(days=2):
            pre = "后天"
        else:
            pre = d.strftime("%m-%d")
        return "%s %02d:%02d" % (pre, d.hour, d.minute)
    except Exception:
        return ""


def describe_due(ts):
    return _label(ts) if ts else ""


class TodoStore:
    def __init__(self, root):
        self.path = os.path.join(root, TODO_FILE)
        self.items = []
        self.load()

    def load(self):
        try:
            with io.open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            out = []
            for d in data if isinstance(data, list) else []:
                if isinstance(d, dict) and str(d.get("t", "")).strip():
                    out.append({
                        "t": str(d["t"]).strip()[:120],
                        "d": bool(d.get("d")),
                        "due": float(d.get("due") or 0) or None,
                        "repeat": str(d.get("repeat") or ""),
                        "fired": float(d.get("fired") or 0) or 0,
                        "created": float(d.get("created") or 0) or time.time(),
                    })
            self.items = out[-MAX_ITEMS:]
            self._upgrade_plain()
        except Exception:
            self.items = []

    def _upgrade_plain(self):
        """旧版本存下的纯待办里若含「等会 / 半小时后 / 明天3点」等时间词，补成真正的提醒。"""
        changed = False
        for it in self.items:
            if it.get("d") or it.get("due"):
                continue
            parsed = parse_reminder(it.get("t", ""))
            if parsed and parsed.get("due"):
                it["t"] = parsed["task"]
                it["due"] = parsed["due"]
                it["repeat"] = parsed.get("repeat", "")
                it["fired"] = 0
                changed = True
        if changed:
            self.save()

    def save(self):
        try:
            tmp = self.path + ".tmp"
            with io.open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.items[-MAX_ITEMS:], f, ensure_ascii=False, indent=1)
            os.replace(tmp, self.path)
        except Exception:
            pass

    def add(self, text, due=None, repeat=""):
        t = (text or "").strip()
        if not t:
            return None
        it = {"t": t[:120], "d": False, "due": due, "repeat": repeat or "",
              "fired": 0, "created": time.time()}
        self.items.append(it)
        self.save()
        return it

    def parse_and_add(self, text, now=None):
        parsed = parse_reminder(text, now=now)
        if not parsed:
            return None
        it = self.add(parsed["task"], parsed["due"], parsed["repeat"])
        return parsed

    def check_due(self, now=None):
        """返回本次到点要提醒的条目（并标记 fired / 每日任务顺延）。"""
        now = now or time.time()
        fired = []
        changed = False
        for it in self.items:
            if it.get("d") or not it.get("due"):
                continue
            if it["due"] <= now <= it["due"] + 3600 * 6:
                if it.get("fired") and abs(now - it["fired"]) < 60:
                    continue
                fired.append(it)
                it["fired"] = now
                if it.get("repeat") == "daily":
                    it["due"] = it["due"] + 86400
                    it["fired"] = 0
                changed = True
        if changed:
            self.save()
        return fired

    def snapshot(self):
        return list(self.items)


class ReminderDialog(QDialog):
    """待办 / 提醒管理：自然语言添加、查看时间、删除。"""

    def __init__(self, store, parent=None):
        super().__init__(parent)
        self.store = store
        self.setWindowTitle("待办与提醒")
        self.resize(580, 580)
        self._fade_done = False
        self._flash = ""
        try:
            import pet_panel_style
            pet_panel_style.polish(self)
        except Exception:
            pass
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(10)

        tip = QLabel("直接说就行，例如「等会提醒我睡觉」「30分钟后提醒我关火」"
                     "「明天下午3点提醒我交作业」「每天9点提醒我喝水」。")
        tip.setObjectName("hint")
        tip.setWordWrap(True)
        lay.addWidget(tip)

        self.ls = QListWidget()
        self.ls.setSelectionMode(QListWidget.ExtendedSelection)
        self.ls.setSpacing(3)
        self.ls.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.ls.setUniformItemSizes(True)
        self.ls.itemChanged.connect(self._toggled)
        lay.addWidget(self.ls, 1)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.ed = QLineEdit()
        self.ed.setPlaceholderText("输入待办或带时间的提醒（等会 / 一会儿 / 30分钟后 / 明天3点），回车加入")
        self.ed.returnPressed.connect(self._add)
        b_add = QPushButton("加入")
        b_add.setObjectName("primary")
        b_add.clicked.connect(self._add)
        row.addWidget(self.ed, 1)
        row.addWidget(b_add)
        lay.addLayout(row)

        row2 = QHBoxLayout()
        self.l_cnt = QLabel("")
        self.l_cnt.setObjectName("dim")
        row2.addWidget(self.l_cnt, 1)
        b_del = QPushButton("删除所选")
        b_del.setObjectName("ghost")
        b_del.clicked.connect(self._del)
        b_clr = QPushButton("清除已完成")
        b_clr.setObjectName("ghost")
        b_clr.clicked.connect(self._clear_done)
        b_close = QPushButton("关闭")
        b_close.clicked.connect(self.accept)
        row2.addWidget(b_del)
        row2.addWidget(b_clr)
        row2.addWidget(b_close)
        lay.addLayout(row2)

        self._sig = None
        self.reload()

    def showEvent(self, e):
        super().showEvent(e)
        if not self._fade_done:
            self._fade_done = True
            try:
                import pet_panel_style
                pet_panel_style.fade_in(self)
            except Exception:
                pass

    def _sig_of(self):
        return [(it["t"], it.get("d"), it.get("due")) for it in self.store.items]

    def _load_sig(self):
        self._sig = self._sig_of()

    def reload(self):
        self.ls.blockSignals(True)
        self.ls.clear()
        for it in self.store.items:
            due = describe_due(it.get("due"))
            label = it["t"] + ("    ·    ⏰ " + due if due else "")
            if it.get("repeat") == "daily":
                label += "    ·    每天"
            item = QListWidgetItem(label)
            item.setToolTip(label)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if it.get("d") else Qt.Unchecked)
            if it.get("d"):
                f = item.font()
                f.setStrikeOut(True)
                item.setFont(f)
            items = self.store.items
            try:
                item.setData(Qt.UserRole, items[self.ls.count()]["t"])
            except Exception:
                pass
            self.ls.addItem(item)
        self.ls.blockSignals(False)
        done = sum(1 for x in self.store.items if x.get("d"))
        msg = "共 %d 条 · %d 已完成" % (len(self.store.items), done)
        if self._flash:
            msg += "    ·    " + self._flash
        self.l_cnt.setText(msg)
        self._load_sig()

    def _add(self):
        t = self.ed.text().strip()
        if not t:
            return
        parsed = parse_reminder(t)
        if parsed:
            self.store.add(parsed["task"], parsed["due"], parsed["repeat"])
            if parsed.get("due"):
                self._flash = "已设提醒：" + (parsed.get("label") or "")
            else:
                self._flash = "已加入待办"
        else:
            self.store.add(t)
            self._flash = "已加入待办（加个时间词，如「等会 / 一会儿 / 30分钟后」就会提醒你）"
        self.ed.clear()
        self.reload()

    def _toggled(self, item):
        if self._sig is None:
            self._sig = self._sig_of()
        if self._sig_of() != self._sig:
            return
        idx = self.ls.row(item)
        if 0 <= idx < len(self.store.items):
            self.store.items[idx]["d"] = (item.checkState() == Qt.Checked)
            self.store.save()
            self.reload()

    def _del(self):
        items = self.ls.selectedItems()
        if not items:
            return
        idxs = sorted({self.ls.row(it) for it in items}, reverse=True)
        for i in idxs:
            if 0 <= i < len(self.store.items):
                del self.store.items[i]
        self.store.save()
        self.reload()

    def _clear_done(self):
        self.store.items = [x for x in self.store.items if not x.get("d")]
        self.store.save()
        self.reload()
