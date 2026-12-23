# -*- coding: utf-8 -*-
"""pet_companion —— sollus的主动陪伴模块。

三件事，全部低频、可开关：
1. 看电脑：读前台窗口的进程名 + 标题，交给 AI 生成一句吐槽/关心（默认 10~20 分钟一次，且只在窗口变化时）。
   跳过：自己/系统壳窗口、全屏（游戏/视频/演示）、长时间空闲（人不在）、
   以及密码/支付/银行/无痕等隐私窗口——这些窗口的标题不会交给模型。
2. 信箱：AI 偶尔写一封信存进 mailbox.json，右键菜单可查看。
3. 桌面便签：AI 偶尔写一句吐槽/关心，存成桌面上的 txt 文件（随机时间，每天 0~6 封）。

频率和时间戳都持久化在 companion_state.json，重启不会重置。
"""
import io
import json
import os
import random
import re
import time

import requests
from PySide6.QtCore import QObject, QThread, QTimer, Signal
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QPushButton, QTextBrowser,
                               QVBoxLayout)

ROOT = os.path.dirname(os.path.abspath(__file__))
MAIL_FILE = os.path.join(ROOT, "mailbox.json")
STATE_FILE = os.path.join(ROOT, "companion_state.json")

MIN = 60
HOUR = 3600

DEFAULT = {
    "observe_on": True,
    "observe_min_minutes": 10,
    "observe_max_minutes": 20,
    "observe_idle_skip_seconds": 240,
    "observe_retry_minutes": 4,
    "notify_on": True,
    "mailbox_on": True,
    "mail_min_hours": 12,
    "mail_max_hours": 36,
    "desktop_notes_on": True,
    "note_per_day_min": 0,    # 每天封数下限（0 = 那天可能一封都不写）
    "note_per_day_max": 6,    # 每天封数上限
    "note_start_hour": 8,     # 便签只在白天这个时段随机出现
    "note_end_hour": 23,
}


# ---------------------------------------------------------------- 桌面路径
def desktop_path():
    """尽量拿到真实的 Windows 桌面（含 OneDrive 重定向）。"""
    candidates = []
    try:
        import winreg
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders")
        val, _ = winreg.QueryValueEx(key, "Desktop")
        candidates.append(os.path.expandvars(val))
    except Exception:
        pass
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(0, 0, 0, 0, buf) == 0:
            candidates.append(buf.value)
    except Exception:
        pass
    candidates.append(os.path.join(os.path.expanduser("~"), "Desktop"))
    for p in candidates:
        if p and os.path.isdir(p):
            return p
    return candidates[-1]


# ---------------------------------------------------------------- 存储
def _load_json(path, fallback):
    try:
        with io.open(path, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, (list, dict)) else fallback
    except Exception:
        return fallback


def _save_json(path, data):
    try:
        tmp = path + ".tmp"
        with io.open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    except Exception:
        pass


# ---------------------------------------------------------------- 看电脑：过滤与归一化
# 隐私窗口：标题/进程命中这些词就跳过，原文不交给模型
SENSITIVE_HINTS = (
    "password", "passwd", "1password", "keepass", "bitwarden", "lastpass",
    "bank", "网银", "网上银行", "支付宝", "alipay", "微信支付", "paypal",
    "支付", "收银", "incognito", "inprivate", "无痕", "隐私", "私密",
    "验证码", "助记词", "钱包", "wallet", "身份证", "id card", "idcard",
    "private browsing",
)

# 系统壳 / 桌宠自己等没有"在看什么"意义的窗口
IGNORE_PROCS = frozenset({
    "explorer.exe", "dwm.exe", "python.exe", "pythonw.exe", "conhost.exe",
    "textinputhost.exe", "searchhost.exe", "startmenuexperiencehost.exe",
    "shellexperiencehost.exe", "lockapp.exe", "applicationframehost.exe",
})


def _is_sensitive(proc, title):
    s = ("%s %s" % (proc or "", title or "")).lower()
    return any(k in s for k in SENSITIVE_HINTS)


def _norm_title(title):
    """标题归一化：压缩空白、小写、数字折叠为 #（时长/进度/百分比不再造成"新窗口"）。"""
    s = re.sub(r"\s+", " ", title or "").strip().lower()
    s = re.sub(r"\d+", "#", s)
    return s[:80]


def _sig_key(proc, title):
    return "%s|%s" % ((proc or "").strip().lower(), _norm_title(title))


def _time_period(now):
    h = time.localtime(now).tm_hour
    if h < 5 or h >= 23:
        return "深夜"
    if h < 8:
        return "清晨"
    if h < 11:
        return "上午"
    if h < 13:
        return "中午"
    if h < 17:
        return "下午"
    if h < 19:
        return "傍晚"
    return "晚上"


class MailStore:
    def __init__(self):
        self.items = _load_json(MAIL_FILE, [])


    def all(self):
        return list(self.items)

    def insert(self, title, body):
        self.items.insert(0, {
            "t": time.time(),
            "title": (title or "一封没写完的信")[:60],
            "body": (body or "")[:2000],
            "read": False,
        })
        self.items = self.items[:60]
        _save_json(MAIL_FILE, self.items)

    def mark_read(self, index):
        try:
            self.items[index]["read"] = True
            _save_json(MAIL_FILE, self.items)
        except Exception:
            pass

    def delete(self, indexes):
        for i in sorted(set(indexes), reverse=True):
            try:
                del self.items[i]
            except Exception:
                pass
        _save_json(MAIL_FILE, self.items)

    def unread(self):
        return sum(1 for m in self.items if not m.get("read"))


# ---------------------------------------------------------------- AI 调用
class AIWorker(QThread):
    """一次性文本生成，跑完自动释放。"""
    done = Signal(str)
    fail = Signal(str)

    def __init__(self, ai, messages, max_tokens=200, parent=None):
        super().__init__(parent)
        self.ai = ai
        self.messages = messages
        self.max_tokens = max_tokens

    def run(self):
        try:
            base, model, key = self.ai
            headers = {"Content-Type": "application/json"}
            if key:
                headers["Authorization"] = "Bearer " + key
            body = {
                "model": model or "local",
                "messages": self.messages,
                "temperature": 0.9,
                "max_tokens": self.max_tokens,
                "stream": False,
                "chat_template_kwargs": {"enable_thinking": False},
            }
            r = requests.post((base or "").rstrip("/") + "/chat/completions",
                              json=body, headers=headers, timeout=(8, 120))
            if r.status_code != 200:
                self.fail.emit("http %d" % r.status_code)
                return
            j = r.json()
            msg = ((j.get("choices") or [{}])[0].get("message") or {})
            txt = (msg.get("content") or "").strip()
            self.done.emit(txt)
        except Exception as e:
            self.fail.emit(str(e))


# ---------------------------------------------------------------- 信箱窗口
class MailboxDialog(QDialog):
    def __init__(self, features, parent=None):
        super().__init__(parent)
        self.features = features
        self.store = features.mail
        self.setWindowTitle("sollus的信箱")
        self.resize(560, 460)
        self.setStyleSheet(
            "QDialog{background:#fbf8f2;}"
            "QListWidget{background:#fff;border:1px solid #e3d9c8;border-radius:10px;"
            "padding:6px;font-size:12.5px;color:#3b332a;}"
            "QTextBrowser{background:#fff;border:1px solid #e3d9c8;border-radius:10px;"
            "padding:10px;font-size:13px;color:#3b332a;}"
            "QPushButton{background:#fff;border:1px solid #ddd3c2;border-radius:9px;"
            "padding:5px 14px;color:#3b332a;}"
            "QPushButton:hover{background:#f6efe2;}"
            "QLabel{color:#6f6556;font-size:11px;}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)

        tip = QLabel("她偶尔会给你写点东西。点开一封看内容，看完自动标记为已读。")
        tip.setWordWrap(True)
        lay.addWidget(tip)

        self.ls = QListWidget()
        self.ls.currentRowChanged.connect(self._show)
        lay.addWidget(self.ls, 1)

        self.view = QTextBrowser()
        self.view.setOpenExternalLinks(False)
        lay.addWidget(self.view, 2)

        row = QHBoxLayout()
        self.cnt = QLabel("")
        row.addWidget(self.cnt)
        row.addStretch(1)
        b_del = QPushButton("删除所选")
        b_del.clicked.connect(self._delete)
        b_close = QPushButton("关闭")
        b_close.clicked.connect(self.accept)
        row.addWidget(b_del)
        row.addWidget(b_close)
        lay.addLayout(row)

        self._reload()
        if self.ls.count():
            self.ls.setCurrentRow(0)

    def _reload(self):
        self.ls.clear()
        for m in self.store.all():
            ts = time.strftime("%m-%d %H:%M", time.localtime(float(m.get("t") or 0)))
            mark = "　" if m.get("read") else "● "
            self.ls.addItem(QListWidgetItem(mark + m.get("title", "") + "    " + ts))
        self.cnt.setText("共 %d 封 · %d 封未读" % (len(self.store.all()), self.store.unread()))

    def _show(self, row):
        if row < 0:
            self.view.clear()
            return
        m = self.store.all()[row]
        self.view.setPlainText(m.get("title", "") + "\n\n" + m.get("body", ""))
        self.store.mark_read(row)
        self._reload()
        self.ls.setCurrentRow(row)
        self.features.letters_changed.emit()

    def _delete(self):
        rows = [i.row() for i in self.ls.selectedItems()]
        if not rows:
            return
        self.store.delete(rows)
        self.view.clear()
        self._reload()
        self.features.letters_changed.emit()


# ---------------------------------------------------------------- 主类
class CompanionFeatures(QObject):
    """看电脑 / 写信 / 桌面便签，统一节流。"""
    say = Signal(str, float)
    notice = Signal(str)
    letters_changed = Signal()

    def __init__(self, cfg, get_ai, should_pause=None, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.get_ai = get_ai
        self.should_pause = should_pause or (lambda: False)
        self.mail = MailStore()
        self.ai_busy = False
        self._worker = None

        st = _load_json(STATE_FILE, {})
        now = time.time()
        self.next_observe = float(st.get("next_observe") or now + random.uniform(10, 20) * MIN)
        self.next_letter = float(st.get("next_letter") or now + random.uniform(12, 36) * HOUR)
        self.note_day = str(st.get("note_day") or "")
        self.note_times = [float(x) for x in (st.get("note_times") or []) if isinstance(x, (int, float))]
        self.last_observe_sig = str(st.get("last_observe_sig") or "")

        self._timer = QTimer(self)
        self._timer.timeout.connect(self.tick)
        self._timer.start(60 * 1000)
        QTimer.singleShot(30 * 1000, self.tick)

    def _save_state(self):
        _save_json(STATE_FILE, {
            "next_observe": self.next_observe,
            "next_letter": self.next_letter,
            "note_day": self.note_day,
            "note_times": self.note_times,
            "last_observe_sig": self.last_observe_sig,
        })

    def _ai(self):
        try:
            r = self.get_ai()
            if r and r[0]:
                return r
        except Exception:
            pass
        return None

    def _start_ai(self, messages, max_tokens, on_done):
        # 勿扰（手动 / 自动全屏）/ 正在聊天时：一律不调用模型
        if self.ai_busy or self.should_pause():
            return False
        ai = self._ai()
        if not ai:
            return False
        self.ai_busy = True
        w = AIWorker(ai, messages, max_tokens, self)
        w.done.connect(lambda t: self._on_done(t, on_done))
        w.fail.connect(self._on_fail)
        w.finished.connect(w.deleteLater)
        self._worker = w
        w.start()
        return True

    def _on_done(self, txt, on_done):
        self.ai_busy = False
        self._worker = None
        if txt:
            try:
                on_done(txt)
            except Exception:
                pass

    def _on_fail(self, msg):
        self.ai_busy = False
        self._worker = None

    def tick(self):
        now = time.time()
        if self.ai_busy or self.should_pause():
            return
        dnd = bool(self.cfg.get("dnd"))

        if (self.cfg.get("observe_on", True) and not dnd
                and now >= self.next_observe):
            self._observe(now)

        if self.ai_busy:
            return
        if self.cfg.get("mailbox_on", True) and now >= self.next_letter:
            self._write_letter(now)
        if self.ai_busy:
            return

        if self.cfg.get("desktop_notes_on", True) and not dnd:
            self._ensure_note_day(now)
            if self.note_times and now >= self.note_times[0]:
                self.note_times.pop(0)
                self._save_state()
                self._write_note(now)

    def reset_observe(self, delay_seconds=20):
        """刚打开「看电脑」时安排一次很快的观察，不用等一整个周期。"""
        self.next_observe = time.time() + max(3.0, float(delay_seconds))
        self._save_state()

    # ------------------------------------------------ 1. 看电脑
    def _observe(self, now):
        """瞄一眼前台窗口；不合适（离开/全屏/隐私/自己）就过几分钟再看。"""
        info, idle = {}, 0.0
        try:
            import pet_scene
            info = pet_scene._foreground_info() or {}
            idle = float(pet_scene.idle_seconds())
        except Exception:
            pass
        proc = (info.get("proc") or "").strip()
        title = info.get("title") or ""
        cls = (info.get("cls") or "")
        full = bool(info.get("fullscreen"))
        retry = max(1.0, float(self.cfg.get("observe_retry_minutes", 4))) * MIN
        idle_skip = max(30.0, float(self.cfg.get("observe_idle_skip_seconds", 240)))

        def postpone(seconds):
            self.next_observe = now + seconds
            self._save_state()

        # 无意义的窗口 / 自己家的窗口 → 过几分钟再看
        if (not proc or not title.strip() or proc.lower() in IGNORE_PROCS
                or cls.startswith("Qt")):
            postpone(retry)
            return
        # 人不在（锁屏 / 很久没动键鼠）→ 不偷看，等回来
        if idle > idle_skip:
            postpone(retry)
            return
        # 全屏（游戏 / 电影 / 演示）不打扰
        if full:
            postpone(retry)
            return
        # 密码 / 支付 / 银行 / 无痕等隐私窗口 → 不看，也不把标题交给模型
        if _is_sensitive(proc, title):
            postpone(retry)
            return

        sig = _sig_key(proc, title)
        if sig == self.last_observe_sig:
            postpone(retry)
            return

        lo = float(self.cfg.get("observe_min_minutes", 10))
        hi = float(self.cfg.get("observe_max_minutes", 20))
        delay = random.uniform(min(lo, hi), max(lo, hi)) * MIN
        self.last_observe_sig = sig
        postpone(delay)

        period = _time_period(now)
        extra = ""
        if idle > 120:
            extra += "他已经有一会儿没动键鼠了。"
        if period == "深夜":
            extra += "时间很晚了。"
        elif period == "晚上":
            extra += "时间不早了。"
        clean_title = " ".join(title.split())[:100]
        prompt = (
            "你在偷偷瞄一眼对方电脑。现在是%s，他正在用 %s，窗口标题是「%s」。%s"
            "用一到两句口语化中文，像住在他电脑里的女孩子那样，自然地吐槽或关心一句，"
            "40 字以内。别把进程名或英文技术词直接念出来；不要列表、不要 markdown、"
            "不要表情符号、别说教。"
            % (period, proc[:40], clean_title, extra)
        )
        msgs = [
            {"role": "system", "content": self.cfg.get("persona", "你是住在电脑里的女孩子，说话短。")},
            {"role": "user", "content": prompt},
        ]
        self._start_ai(msgs, 120, self._on_observe)

    def _on_observe(self, txt):
        txt = " ".join((txt or "").split())[:140]
        if not txt or self._refused(txt):
            return
        self.notice.emit(txt)

    # ------------------------------------------------ 主动写 / 拒绝判定
    @staticmethod
    def _refused(txt):
        """AI 表示"不想写"时不落盘；用 [[SKIP]] 标记或纯拒绝短句判定，避免误伤正文。"""
        t = (txt or "").strip()
        if not t or "[[SKIP]]" in t:
            return True
        plain = t.strip("。！!~～ ，,.、…")
        refuse = ("不想写", "不写", "没心情", "算了", "不说了", "懒得写",
                  "没劲", "今天不", "不要", "不想", "没什么想说的", "下次吧")
        if plain in refuse:
            return True
        if len(plain) <= 12 and any(w in plain for w in refuse):
            return True
        return False

    # 保留入口（菜单项已移除，供程序/脚本调用）：桌面便签静默写，不气泡也不通知
    def ask_write_note(self):
        """让她写一张桌面便签：静默写文件；勿扰 / 忙 / 已有任务时不调用模型。"""
        if self.ai_busy or self.should_pause():
            return False
        return bool(self._write_note(time.time(), force=True))

    def ask_write_letter(self):
        """让她写一封信到信箱；勿扰 / 忙 / 已有任务时不调用模型。"""
        if self.ai_busy or self.should_pause():
            return False
        return bool(self._write_letter(time.time(), force=True))

    # ------------------------------------------------ 2. 信箱
    def _write_letter(self, now, force=False):
        if not force:
            lo = float(self.cfg.get("mail_min_hours", 12))
            hi = float(self.cfg.get("mail_max_hours", 36))
            self.next_letter = now + random.uniform(min(lo, hi), max(lo, hi)) * HOUR
            self._save_state()
        prompt = (
            "给对方写一封简短的信，80~150 字。内容是吐槽、关心、撒娇或碎碎念都行，"
            "像住在电脑里的女孩子写的，口语、自然、有温度。\n"
            "严格按这个格式：第一行写标题（例如「今天也想说」），空一行，然后写正文。\n"
            "只输出标题和正文，不要其他任何说明。"
        )
        if not force:
            prompt += "\n如果你此刻实在不想写，就只回复 [[SKIP]]，不要写别的。"
        msgs = [
            {"role": "system", "content": self.cfg.get("persona", "你是住在电脑里的女孩子，说话短。")},
            {"role": "user", "content": prompt},
        ]
        return self._start_ai(msgs, 280, lambda t: self._on_letter(t, force))

    def _on_letter(self, txt, force=False):
        if not force and self._refused(txt):
            return
        lines = [l.strip() for l in txt.splitlines() if l.strip()]
        if not lines:
            return
        title = lines[0][:60]
        body = "\n".join(lines[1:])[:2000] or title
        self.mail.insert(title, body)
        self.letters_changed.emit()
        self.notice.emit("给你写了封信「%s」，右键看看信箱。" % title)

    # ------------------------------------------------ 3. 桌面便签
    def _ensure_note_day(self, now):
        """每天早上重新随机当天的封数（0~6）和各自的随机时间点。"""
        today = time.strftime("%Y-%m-%d", time.localtime(now))
        if self.note_day == today:
            return
        self.note_day = today
        lo = int(self.cfg.get("note_per_day_min", 0))
        hi = int(self.cfg.get("note_per_day_max", 6))
        count = random.randint(min(lo, hi), max(lo, hi))
        start_h = float(self.cfg.get("note_start_hour", 8))
        end_h = float(self.cfg.get("note_end_hour", 23))
        base = time.mktime(time.strptime(today, "%Y-%m-%d"))
        times = []
        for _ in range(count):
            sec = base + random.uniform(start_h, end_h) * HOUR
            if sec > now:          # 已经过去的时间点不补写
                times.append(sec)
        times.sort()
        self.note_times = times
        self._save_state()

    def _write_note(self, now, force=False):
        prompt = (
            "写一句贴在对方电脑桌面上的便签，20~50 字。吐槽或关心都行，口语化、"
            "像随手写下的小纸条。只输出这句话本身，不要标题、不要解释。"
        )
        if not force:
            prompt += "\n如果你此刻实在不想写，就只回复 [[SKIP]]，不要写别的。"
        msgs = [
            {"role": "system", "content": self.cfg.get("persona", "你是住在电脑里的女孩子，说话短。")},
            {"role": "user", "content": prompt},
        ]
        return self._start_ai(msgs, 120, lambda t: self._on_note(t, force))

    def _on_note(self, txt, force=False):
        if not force and self._refused(txt):
            return
        txt = " ".join(txt.split())[:200]
        if not txt:
            return
        d = desktop_path()
        name = "sollus的便签_%s.txt" % time.strftime("%Y%m%d_%H%M")
        path = os.path.join(d, name)
        try:
            with io.open(path, "w", encoding="utf-8") as f:
                f.write("sollus的便签\n\n" + txt + "\n\n—— sollus")
            # 桌面便签静默写入：不气泡、不托盘通知、不打扰
        except Exception:
            pass
