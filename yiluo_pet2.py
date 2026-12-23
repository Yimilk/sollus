# -*- coding: utf-8 -*-
"""sollus · 桌面伙伴（静态立绘版）

* 立绘：`assets/yiluo_body.png`（去背 PNG），显示高 560px
* 站着不动：只有飘雪 + 地面阴影 + 身后暖光；点击冒爱心、说一句
* 窗口紧贴人物：窗口按立绘宽高裁剪，并用 alpha 遮罩保证点到空白处是「穿透」的
* 设置：右键 → 设置…，可填本地 llama.cpp / Ollama / 任何 OpenAI 兼容 API（含 Key）

运行：python yiluo_pet2.py          截图：python yiluo_pet2.py --shot out.png
"""
import io
import json
import atexit
import math
import os
import random
import re
import signal
import socket
import subprocess
import sys
import time
import webbrowser

import requests
import threading
from PySide6.QtCore import (QEasingCurve, QPoint, QPointF, QPropertyAnimation, QRect,
                            QRectF, Qt, QThread, QTimer, Signal)
from PySide6.QtGui import (QAction, QBitmap, QColor, QCursor, QFont, QFontDatabase, QIcon, QImage,
                           QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient,
                           QRegion)
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QDialogButtonBox,
                               QFormLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMenu,
                               QMessageBox, QPushButton, QSystemTrayIcon,
                               QVBoxLayout, QWidget)

ROOT = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(ROOT, "assets")
CFG_PATH = os.path.join(ROOT, "pet_config.json")
CHARS_PATH = os.path.join(ROOT, "characters.json")
CHAR_DIR = os.path.join(ASSETS, "characters")
LOCK_PATH = os.path.join(ROOT, "pet.lock")
QUIT_FLAG = os.path.join(ROOT, "pet.quit")
LOG_PATH = os.path.join(ROOT, "pet_error.log")

# 主功能界面：浏览器版对话 aichat（Streamlit，端口 8601）。
# 右键「主界面…」会启动 aichat 服务（若未运行）并打开浏览器。
# 可用环境变量 AICHAT_DIR 指定；默认按相邻目录约定解析，避免硬编码本机路径
AICHAT_DIR = os.environ.get("AICHAT_DIR") or os.path.normpath(
    os.path.join(ROOT, "..", "..", "ai", "Mywork", "aichat"))
AICHAT_PY = os.path.join(AICHAT_DIR, ".venv", "Scripts", "python.exe")
AICHAT_PORT = 8601
AICHAT_URL = "http://127.0.0.1:%d" % AICHAT_PORT

SPRITE_H = 560
Q_SPRITE_H = 470          # 立绘显示高度
HEAD_ZONE = 140         # 头顶上方给气泡留的高度（长句要完整显示）
SHADOW = 26             # 脚底阴影区

DEFAULT_CFG = {
    "endpoint": "",                       # 空 = 自动探测
    "model": "",                          # 空 = 自动取 /models 第一个
    "api_key": "",                        # 远程 API 才需要
    "persona": (
        "你是sollus，住在对方电脑里的女孩子。说话短、口语、有点小脾气但心软，"
        "一次回一到两句，不用列表、不用 markdown、不加表情符号。"
    ),
    "openers": ["在呢。", "又熬夜啦？", "外面下雪了，你那边呢。", "别老盯着屏幕。", "有事说事，我听着。"],
    "dnd": False,                         # 手动勿扰
    "auto_dnd": True,                     # 全屏应用自动勿扰
    "dnd_apps": "",                       # 额外勿扰的应用（进程名，逗号分隔）
    "clipboard_ask": True,                # 复制文本时她提一句
    "hotkeys": True,                      # 全局热键
    "memory_on": True,                    # 长期记忆
    "ui_style": "white_gothic",           # 面板风格：white_gothic / dark / light
    "scale": 0.5,                         # 默认大小 50%
    "weather_auto": True,                 # 自动按本机 IP 定位天气
    # 主动陪伴（都很克制，可自行调大/调小或关掉）
    "observe_on": True,                   # 看一眼前台窗口，低频吐槽/关心
    "observe_min_minutes": 10,
    "observe_max_minutes": 20,
    "observe_idle_skip_seconds": 240,     # 空闲超过这么久 = 人不在，不偷看
    "observe_retry_minutes": 4,           # 窗口不合适（全屏/隐私/离开）时过几分钟再看
    "notify_on": True,                     # 主动消息同时发系统托盘通知
    "mailbox_on": True,                   # 主动写信到信箱
    "mail_min_hours": 12,
    "mail_max_hours": 36,
    "desktop_notes_on": True,             # 主动在桌面写 txt 便签
    "note_per_day_min": 0,                # 每天随机 0~6 封，时间点当天随机
    "note_per_day_max": 6,
    "note_start_hour": 8,                 # 便签只在 8:00-23:00 随机出现
    "note_end_hour": 23,
}

# 常见本地推理服务的 OpenAI 兼容入口（8081 是你这台 llama-server 的端口）
PROBES = [
    ("http://127.0.0.1:8081/v1", "llama.cpp:8081"),
    ("http://127.0.0.1:8099/v1", "llama.cpp:8099"),
    ("http://127.0.0.1:11434/v1", "Ollama"),
    ("http://127.0.0.1:1234/v1", "LM Studio"),
    ("http://127.0.0.1:8000/v1", "vLLM"),
]

PRESETS = [
    ("本地 AI（自动探测 8081 / 8099）", ""),
    ("自定义 API（OpenAI 兼容）", "https://"),
]


def _load_font():
    for path in (r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\msyhbd.ttc"):
        if os.path.exists(path):
            QFontDatabase.addApplicationFont(path)


def load_cfg():
    cfg = dict(DEFAULT_CFG)
    if os.path.exists(CFG_PATH):
        try:
            with open(CFG_PATH, "r", encoding="utf-8-sig") as f:
                cfg.update(json.load(f) or {})
        except Exception:
            pass
    for k in ("endpoint", "model"):
        if str(cfg.get(k, "")).strip().lower() == "auto":
            cfg[k] = ""
    return cfg


HIST_FILE = os.path.join(ROOT, "history.json")


def load_history():
    try:
        with io.open(HIST_FILE, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, list) else []
    except Exception:
        return []


def add_history(who, text):
    text = (text or "").strip()
    if not text:
        return
    try:
        d = load_history()
        d.append({"t": time.time(), "who": who, "text": text[:2000]})
        d = d[-600:]
        tmp = HIST_FILE + ".tmp"
        with io.open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        os.replace(tmp, HIST_FILE)
    except Exception:
        pass


SESSION_FILE = os.path.join(ROOT, "session.json")
SESSION_LIMIT = 8          # 重启后接上的最近上下文条数（用户+她）


def load_session(limit=SESSION_LIMIT):
    """读取上次没说完的会话上下文（role/content），重启后她还能接着聊。"""
    try:
        with io.open(SESSION_FILE, encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        return []
    out = []
    if isinstance(d, list):
        for m in d:
            if (isinstance(m, dict) and m.get("role") in ("user", "assistant")
                    and isinstance(m.get("content"), str) and m["content"].strip()):
                out.append({"role": m["role"], "content": m["content"][:2000]})
    return out[-limit:]


def save_session(history):
    """把会话上下文落盘，重启不丢（完整可读记录仍在 history.json）。"""
    try:
        items = [{"role": m.get("role"), "content": str(m.get("content") or "")[:2000]}
                 for m in (history or [])[-SESSION_LIMIT:]
                 if isinstance(m, dict) and m.get("role") in ("user", "assistant")]
        tmp = SESSION_FILE + ".tmp"
        with io.open(tmp, "w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False, indent=1)
        os.replace(tmp, SESSION_FILE)
    except Exception:
        pass


def save_cfg(cfg):
    try:
        with open(CFG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=1)
    except Exception:
        pass


# ---------------------------------------------------------------- IP 定位城市
# 旧做法是直接把 wttr.in 的 nearest_area 当城市，但它用的是境外 IP 库：
# 国内 IPv6 出口经常被解析成「Yenchuang / Henan」这类音译地名，基本没法用。
# 现在拆成两步：先用国内可达的 IP 库定到中文城市，再拿城市名去 wttr.in 查天气。
IP_CITY_TTL = 6 * 3600          # 定位结果缓存 6 小时

# 拼音 / 英文 → 中文，用来把 ipinfo、ip.sb 之类的英文结果对回中文城市名
CITY_ALIASES = {
    "beijing": "北京", "shanghai": "上海", "tianjin": "天津", "chongqing": "重庆",
    "guangzhou": "广州", "shenzhen": "深圳", "hangzhou": "杭州", "nanjing": "南京",
    "suzhou": "苏州", "wuxi": "无锡", "ningbo": "宁波", "wenzhou": "温州",
    "chengdu": "成都", "wuhan": "武汉", "xian": "西安", "zhengzhou": "郑州",
    "changsha": "长沙", "qingdao": "青岛", "jinan": "济南", "yantai": "烟台",
    "weifang": "潍坊", "linyi": "临沂", "zibo": "淄博", "hefei": "合肥",
    "fuzhou": "福州", "xiamen": "厦门", "quanzhou": "泉州", "nanchang": "南昌",
    "shenyang": "沈阳", "dalian": "大连", "changchun": "长春", "harbin": "哈尔滨",
    "haerbin": "哈尔滨", "shijiazhuang": "石家庄", "taiyuan": "太原", "lanzhou": "兰州",
    "guiyang": "贵阳", "kunming": "昆明", "nanning": "南宁", "haikou": "海口",
    "dongguan": "东莞", "foshan": "佛山", "zhuhai": "珠海", "zhongshan": "中山",
    "huizhou": "惠州", "langfang": "廊坊", "baoding": "保定", "tangshan": "唐山",
    "handan": "邯郸", "cangzhou": "沧州", "zhangjiakou": "张家口", "chengde": "承德",
    "qinhuangdao": "秦皇岛", "xingtai": "邢台", "hengyang": "衡阳", "jiuquan": "酒泉",
}

# 中文行政区后缀：只削这些，不削「区/县」，免得把「朝阳区」削成不存在的「朝阳」
_CITY_SUFFIX = ("特别行政区", "自治州", "地区", "市", "省", "盟")


def _clean_city(raw):
    """把各来源给的城市名洗成中文城市名；认不出来（音译地名）就返回空。"""
    s = str(raw or "").strip()
    if not s:
        return ""
    s = re.sub(r"[（(].*?[)）]", " ", s)           # "Jingshan (Dongcheng District)" -> Jingshan
    s = re.sub(r"\s+", " ", s).strip()
    if not s:
        return ""
    # 有的源一次给整串「中国 北京 北京 移动」，逐段找出城市那一段
    if " " in s:
        for part in s.split(" "):
            if part in ("中国", "移动", "联通", "电信", "铁通", "教育网", "广电网", "长城宽带"):
                continue
            c = _clean_city(part)
            if c:
                return c
        return ""
    low = s.lower().replace(" ", "").replace("'", "").replace("-", "")
    if low in CITY_ALIASES:
        return CITY_ALIASES[low]
    if re.fullmatch(r"[a-zA-Z' \-]+", s):
        return ""                                   # 纯英文音译（Yenchuang 之类）不可靠，宁可丢弃
    for suf in _CITY_SUFFIX:
        if s.endswith(suf) and len(s) - len(suf) >= 2:
            s = s[: -len(suf)]
            break
    return s if s not in ("中国", "中华", "全国") else ""


def _wx_val(x):
    """wttr.in 的字段都是 [{"value": ...}] 这种包一层，取里面的 value。"""
    try:
        return x[0]["value"]
    except Exception:
        return ""


def _ip_session(direct=True):
    s = requests.Session()
    s.headers.update({"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
    if direct:
        # 本地定位不该走代理：代理出口可能在别的城市，会把结果带偏
        s.trust_env = False
        s.proxies = {"http": None, "https": None}
    return s


def _ip_get(url, timeout=5, direct=True):
    s = _ip_session(direct)
    try:
        return s.get(url, timeout=timeout)
    finally:
        s.close()


def detect_ip_city(timeout=5):
    """按本机出口 IP 猜城市，返回 (城市, 来源)；都失败返回 ("", "")。

    顺序按国内 IPv6 的精度排：ipip.net > ipinfo > ip.sb > wttr.in。
    每个源先直连（本地位置不该被代理带偏），失败再退回系统代理。
    只认中国境内的结果，避免开了代理时把城市指到境外。
    """
    # 1) ipip.net：中文、IPv6 覆盖好，实测最稳
    for direct in (True, False):
        try:
            txt = _ip_get("https://myip.ipip.net", timeout, direct).text or ""
            m = re.search(r"来自于[:：]\s*(\S+)\s+(\S+)\s*(\S*)", txt)
            if not m:
                continue
            if "中国" in m.group(1):
                for g in (m.group(3), m.group(2)):
                    c = _clean_city(g)
                    if c:
                        return c, "ipip"
            break
        except Exception:
            continue

    # 2) ipinfo.io：英文城市名，直连和代理都能通
    for direct in (True, False):
        try:
            j = _ip_get("https://ipinfo.io/json", timeout, direct).json()
            if str(j.get("country", "")).upper() == "CN":
                c = _clean_city(j.get("city")) or _clean_city(j.get("region"))
                if c:
                    return c, "ipinfo"
            break
        except Exception:
            continue

    # 3) ip.sb：region 比 city 可靠（city 常带区名）
    for direct in (True, False):
        try:
            j = _ip_get("https://api.ip.sb/geoip", timeout, direct).json()
            if str(j.get("country", "")).upper() in ("CN", "CHINA"):
                c = _clean_city(j.get("region")) or _clean_city(j.get("city"))
                if c:
                    return c, "ip.sb"
            break
        except Exception:
            continue

    # 4) wttr.in 兜底：GeoIP 较差，只在前面全挂时碰运气
    try:
        j = _ip_get("https://wttr.in/?format=j1&lang=zh", timeout + 3, False).json()
        a = (j.get("nearest_area") or [{}])[0]
        c = _clean_city(_wx_val(a.get("areaName"))) or _clean_city(_wx_val(a.get("region")))
        if c:
            return c, "wttr"
    except Exception:
        pass
    return "", ""


# wttr.in 的 j1 只给英文描述（lang=zh 对 j1 无效），这里自己转中文
_WEATHER_ZH = (
    ("smoky haze", "烟霾"), ("thunder", "雷阵雨"), ("blizzard", "暴雪"),
    ("sleet", "雨夹雪"), ("freezing", "冻雨"), ("drizzle", "毛毛雨"),
    ("shower", "阵雨"), ("snow", "雪"), ("rain", "雨"), ("mist", "薄雾"),
    ("fog", "雾"), ("haze", "霾"), ("smoke", "烟霾"), ("dust", "浮尘"),
    ("sand", "扬沙"), ("overcast", "阴"), ("partly", "晴间多云"),
    ("cloudy", "多云"), ("sunny", "晴"), ("clear", "晴"), ("wind", "大风"),
)


def _weather_zh(desc):
    low = str(desc or "").lower()
    for k, zh in _WEATHER_ZH:
        if k in low:
            return zh
    return str(desc or "").strip()


WEATHER_LINES = {
    "snow": ["下雪了。", "外面在飘雪，记得加件衣服。", "雪落得慢，正好发会儿呆。"],
    "rain": ["下雨了。", "窗上有水珠，你听见了吗。", "雨声有点吵，不过我喜欢。"],
}

PROACTIVE = {
    "清晨": ["这么早就起了？", "早。别空腹喝咖啡。"],
    "上午": ["上午过半了，起来走两步。", "在忙？我不吵你。"],
    "中午": ["到饭点了，别又忘了吃。", "中午了，歇一会儿。"],
    "下午": ["下午容易犯困，喝点水。", "眼睛酸不酸？看看远处。"],
    "傍晚": ["天黑了，开灯。", "忙完了吗，说句话。"],
    "夜里": ["夜里静，适合做点想做的事。", "还不睡？我陪你一会儿。"],
    "深夜": ["很晚了，睡吧。", "再熬下去明天就废了。"],
}


def time_bucket(h=None):
    h = time.localtime().tm_hour if h is None else h
    if 5 <= h < 8:
        return "清晨"
    if 8 <= h < 11:
        return "上午"
    if 11 <= h < 13:
        return "中午"
    if 13 <= h < 17:
        return "下午"
    if 17 <= h < 19:
        return "傍晚"
    if 19 <= h < 23:
        return "夜里"
    return "深夜"


DEFAULT_CHAR = {
    "id": "yiluo",
    "name": "sollus",
    "image": "assets/yiluo_body_tight.png",
    "persona": (
        "你是sollus，住在对方电脑里的女孩子。说话短、口语、有点小脾气但心软，"
        "一次回一到两句，不用列表、不用 markdown、不加表情符号。"
    ),
    "openers": ["在呢。", "又熬夜啦？", "外面下雪了，你那边呢。", "别老盯着屏幕。"],
}


def load_chars():
    data = None
    if os.path.exists(CHARS_PATH):
        try:
            with open(CHARS_PATH, "r", encoding="utf-8-sig") as f:
                data = json.load(f)
        except Exception:
            data = None
    if not data or not data.get("list"):
        data = {"active": DEFAULT_CHAR["id"], "list": [dict(DEFAULT_CHAR)]}
        save_chars(data)
    ids = [c.get("id") for c in data["list"]]
    if data.get("active") not in ids:
        data["active"] = ids[0]
    return data


def save_chars(data):
    try:
        os.makedirs(CHAR_DIR, exist_ok=True)
        with open(CHARS_PATH, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
    except Exception:
        pass


def cur_char(data):
    for c in data["list"]:
        if c.get("id") == data.get("active"):
            return c
    return data["list"][0]


class RoseMenu(QMenu):
    """白玫瑰菜单：白底为主，右下角一朵白色玫瑰像烙印一样印在底纹上。"""

    WHITE_QSS = """
        QMenu{background:transparent;color:#2E2A27;border:none;padding:8px 6px;}
        QMenu::item{padding:7px 26px 7px 30px;border-radius:8px;margin:1px 2px;
                    background:transparent;}
        QMenu::item:selected{background:rgba(199,160,147,0.16);color:#241F1C;}
        QMenu::item:disabled{color:#B7AFA8;}
        QMenu::separator{height:1px;background:#ECE6E0;margin:5px 12px;}
        QMenu::indicator{width:14px;height:14px;border-radius:4px;
                         border:1px solid #DCD3CC;background:#FFFFFF;}
        QMenu::indicator:checked{background:#C7A093;border-color:#C7A093;}
    """

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.setStyleSheet(self.WHITE_QSS)
        self.setAttribute(Qt.WA_TranslucentBackground, True)

    @staticmethod
    def _petal_path(d):
        path = QPainterPath()
        path.moveTo(0, 0)
        path.cubicTo(-0.62 * d, -0.28 * d, -0.56 * d, -1.02 * d, 0, -1.06 * d)
        path.cubicTo(0.56 * d, -1.02 * d, 0.62 * d, -0.28 * d, 0, 0)
        return path

    @classmethod
    def _paint_rose(cls, p, cx, cy, R):
        """在 (cx, cy) 画一朵俯视的白玫瑰：白瓣 + 淡灰描边 + 柔和投影（烙印感）。"""
        if R <= 2:
            return
        layers = ((7, 1.0, 0.0), (6, 0.74, 26.0), (5, 0.50, 12.0))
        for n, scale, offset in layers:
            d = R * scale
            shape = cls._petal_path(d)
            for i in range(n):
                ang = offset + i * 360.0 / n
                p.save()
                p.translate(cx, cy)
                p.rotate(ang)
                # 柔和投影（右下偏移），让白玫瑰像压印在纸上
                p.save()
                p.translate(0.9, 1.4)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(150, 130, 128, 46))
                p.drawPath(shape)
                p.restore()
                p.setPen(QPen(QColor(190, 174, 170, 150), 0.9))
                p.setBrush(QColor(255, 255, 255, 236))
                p.drawPath(shape)
                p.restore()
        # 花心螺旋
        sp = QPainterPath()
        for i in range(64):
            t = i / 63.0
            ang = t * 2.35 * 2 * math.pi + 0.6
            rr = R * (0.30 - 0.26 * t)
            x, y = rr * math.cos(ang), rr * math.sin(ang)
            if i == 0:
                sp.moveTo(cx + x, cy + y)
            else:
                sp.lineTo(cx + x, cy + y)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(178, 158, 154, 165), 1.2))
        p.drawPath(sp)
        # 花心一点淡影
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(178, 158, 154, 42))
        p.drawEllipse(QPointF(cx, cy), R * 0.045, R * 0.045)

    def paintEvent(self, e):
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.Antialiasing, True)
            w, h = self.width(), self.height()
            r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
            shape = QPainterPath()
            shape.addRoundedRect(r, 12, 12)
            # 白色为主：象牙白 → 极淡玫瑰灰的纵向渐变
            g = QLinearGradient(0, 0, 0, h)
            g.setColorAt(0.0, QColor(255, 255, 255, 253))
            g.setColorAt(0.6, QColor(253, 252, 251, 253))
            g.setColorAt(1.0, QColor(249, 246, 244, 253))
            p.fillPath(shape, g)
            p.save()
            p.setClipPath(shape)
            R = max(30.0, min(w * 0.42, h * 0.28, 92.0))
            self._paint_rose(p, w - R * 0.52, h - R * 0.62, R)
            # 左上角一小片落瓣，呼应烙印
            p.save()
            p.translate(w * 0.16, h * 0.13)
            p.rotate(-28)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(190, 174, 170, 34))
            p.drawPath(self._petal_path(R * 0.22))
            p.restore()
            p.restore()
            pen = QPen(QColor(224, 214, 208, 235))
            pen.setWidthF(1.0)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(r, 12, 12)
        finally:
            p.end()
        super().paintEvent(e)


class ChatWorker(QThread):
    done = Signal(str)
    fail = Signal(str)
    tool_used = Signal(str)

    def __init__(self, base, model, key, messages, parent=None, use_tools=True):
        super().__init__(parent)
        self.base, self.model, self.key, self.messages = base, model, key, messages
        self.use_tools = use_tools

    def _post(self, body, headers):
        return requests.post(self.base.rstrip("/") + "/chat/completions",
                             json=body, headers=headers, timeout=(8, 120))

    def run(self):
        try:
            headers = {"Content-Type": "application/json"}
            if self.key:
                headers["Authorization"] = "Bearer " + self.key
            body = {
                "model": self.model or "local",
                "messages": self.messages,
                "temperature": 0.85,
                "max_tokens": 320,
                "stream": False,
                "chat_template_kwargs": {"enable_thinking": False},
            }
            if self.use_tools:
                try:
                    import netguard_tools
                    body["tools"] = netguard_tools.TOOLS
                    body["tool_choice"] = "auto"
                except Exception:
                    pass

            r = self._post(body, headers)
            if r.status_code != 200 and self.use_tools and "tools" in body:
                # 模型/接口不支持 tools：去掉工具字段重试（兼容降级）
                body.pop("tools", None); body.pop("tool_choice", None)
                r = self._post(body, headers)

            if r.status_code != 200:
                self.fail.emit("接口回了 %d：%s" % (r.status_code, r.text[:110]))
                return
            j = r.json()
            choice = (j.get("choices") or [{}])[0]
            msg = choice.get("message", {}) or {}
            calls = msg.get("tool_calls") or []

            if calls:
                import json as _json
                import netguard_tools
                follow = list(self.messages) + [msg]
                for tc in calls:
                    fn = (tc.get("function") or {})
                    name = fn.get("name", "")
                    raw = fn.get("arguments") or "{}"
                    try:
                        args = _json.loads(raw) if isinstance(raw, str) else raw
                    except Exception:
                        args = {}
                    result = netguard_tools.call_tool(name, args)
                    self.tool_used.emit(name)
                    follow.append({"role": "tool",
                                   "tool_call_id": tc.get("id", "call_0"),
                                   "name": name, "content": result})
                body2 = dict(body)
                body2["messages"] = follow
                body2.pop("tools", None); body2.pop("tool_choice", None)
                body2["max_tokens"] = 320
                r2 = self._post(body2, headers)
                if r2.status_code == 200:
                    j2 = r2.json()
                    txt = ((j2.get("choices") or [{}])[0].get("message", {})
                           .get("content", "") or "").strip()
                    if txt:
                        self.done.emit(txt)
                        return
                # 第二轮失败：直接把工具结果念出来
                self.done.emit("\n".join(m["content"] for m in follow
                                         if m.get("role") == "tool") or "……查到了，但没组织好语言。")
                return

            txt = msg.get("content", "") or ""
            self.done.emit(txt.strip() or "……我没想好说什么。")
        except Exception as e:
            self.fail.emit("www~好像还没有给我连接上大模型~ ")


class SettingsDialog(QDialog):
    """设置：服务地址 / 模型 / Key / 人设。"""

    def __init__(self, cfg, parent=None):
        super().__init__(parent)
        self.setWindowTitle("sollus · 设置")
        self.setWindowIcon(app_icon())
        self.setMinimumWidth(520)
        self.setObjectName("root")
        from toolkit.ui.theme import THEMES, active_qss, active_theme, tokens
        self._tt = tokens(active_theme())
        self.setStyleSheet(active_qss() + "\nQLabel{font-size:13px;}")
        self.cfg = dict(cfg)
        self._persona_text = str(self.cfg.get("persona", ""))

        lay = QVBoxLayout(self)
        form = QFormLayout()
        form.setSpacing(10)

        self.cb = QComboBox()
        for name, url in PRESETS:
            self.cb.addItem(name, url)
        ep = str(self.cfg.get("endpoint") or "")
        local_ep = (not ep) or ("127.0.0.1" in ep) or ("localhost" in ep)
        self.cb.setCurrentIndex(0 if local_ep else 1)
        self.cb.currentIndexChanged.connect(self._on_preset)

        self.ed_url = QLineEdit(self.cfg.get("endpoint", ""))
        self.ed_url.setPlaceholderText("http://127.0.0.1:8081/v1")
        self.ed_model = QLineEdit(self.cfg.get("model", ""))
        self.ed_model.setPlaceholderText("留空 = 用服务里的第一个模型")
        self.ed_key = QLineEdit(self.cfg.get("api_key", ""))
        self.ed_key.setEchoMode(QLineEdit.Password)
        self.ed_key.setPlaceholderText("本地服务不用填哦~")

        self.b_persona = QPushButton("人设 · 点击查看 / 编辑")
        self.b_persona.setCursor(Qt.PointingHandCursor)
        self.b_persona.setToolTip("点击查看人设详情")
        self.b_persona.clicked.connect(self._open_persona)

        form.addRow("常用服务", self.cb)
        form.addRow("接口地址", self.ed_url)
        form.addRow("模型名", self.ed_model)
        form.addRow("API Key", self.ed_key)
        self.cb_style = QComboBox()
        cur_style = active_theme()
        for key, label in THEMES.items():
            self.cb_style.addItem(label, key)
        idx = list(THEMES).index(cur_style) if cur_style in THEMES else 0
        self.cb_style.setCurrentIndex(idx)
        self.cb_style.setToolTip("面板风格：白哥特 = 象牙白/旧金/衬线标题；深夜 = 原暗色。")

        form.addRow("人设", self.b_persona)
        form.addRow("界面风格", self.cb_style)
        lay.addLayout(form)

        self.tip = QLabel("")
        self.tip.setWordWrap(True)
        self.tip.setStyleSheet("color:%s;font-size:12px;" % self._tt.get("ok", "#4E7F63"))
        lay.addWidget(self.tip)
        self._sync_hint()

        row = QVBoxLayout()
        btns = QDialogButtonBox()
        self.btn_test = QPushButton("测试连接")
        self.btn_test.clicked.connect(self.test)
        btns.addButton(self.btn_test, QDialogButtonBox.ActionRole)
        btns.addButton("保存", QDialogButtonBox.AcceptRole)
        btns.addButton("取消", QDialogButtonBox.RejectRole)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        row.addWidget(btns)
        lay.addLayout(row)

    def _sync_hint(self):
        if self.cb.currentIndex() == 0:
            self.tip.setText("会自动探测 8081 / 8099 等本地服务，不用填地址。")
            self.ed_key.setPlaceholderText("本地服务不用填")
        else:
            self.tip.setText("填完整的 OpenAI 兼容地址，例如 https://api.deepseek.com/v1")
            self.ed_key.setPlaceholderText("远程服务需要填 sk-…")

    def _on_preset(self, idx):
        url = self.cb.itemData(idx)
        if url:
            self.ed_url.setText(url)          # 自定义：给 https:// 让用户接着写
            self.ed_key.clear()
        else:                                  # 本地：清空地址，交给自动探测
            self.ed_url.clear()
            self.ed_model.clear()
            self.ed_key.clear()
        self._sync_hint()

    def test(self):
        base = self.ed_url.text().strip()
        if not base:
            for cand in ("http://127.0.0.1:8081/v1", "http://127.0.0.1:8099/v1"):
                try:
                    r = requests.get(cand + "/models", timeout=3)
                    if r.status_code == 200:
                        self.ed_url.setText(cand)
                        base = cand
                        break
                except Exception:
                    continue
            if not base:
                self.tip.setText("没探测到本地服务（8081 / 8099 都没开）。")
                return
        key = self.ed_key.text().strip()
        h = {"Authorization": "Bearer " + key} if key else {}
        try:
            r = requests.get(base.rstrip("/") + "/models", headers=h, timeout=4)
            if r.status_code == 200:
                data = r.json().get("data") or []
                names = [d.get("id", "?") for d in data[:4]]
                self.tip.setText("连接成功 · 模型：" + (", ".join(names) if names else "（没列出来，也能用）"))
                if names and not self.ed_model.text().strip():
                    self.ed_model.setText(names[0])
            else:
                self.tip.setText("接口回了 %d：%s" % (r.status_code, r.text[:100]))
        except Exception as e:
            self.tip.setText("连不上：" + str(e)[:90])

    def _open_persona(self, *_a):
        import syspanel
        dlg = syspanel.PersonaDialog(self._persona_text, self)
        if dlg.exec():
            self._persona_text = dlg.text()

    def result_cfg(self):
        c = dict(self.cfg)
        c["endpoint"] = self.ed_url.text().strip()
        c["model"] = self.ed_model.text().strip()
        c["api_key"] = self.ed_key.text().strip()
        c["persona"] = self._persona_text
        try:
            c["ui_style"] = self.cb_style.currentData() or "white_gothic"
        except Exception:
            pass
        return c




MOOD_LINES = {
    "normal": [
        "在呢，有事说事，没事也可以待着。",
        "嗯？我听着。",
        "别老戳我，头发都要乱了。",
        "你忙你的，我不吵。",
        "窗外的雪好像小了点。",
        "……你刚才是不是偷看我。",
        "电脑风扇在响，你在跑什么？",
        "我不困，只是眼睛想休息。",
    ],
    "happy": [
        "今天心情不错，勉强让你多看两眼。",
        "你一来我这儿就暖和了，奇怪。",
        "嘿嘿，被你发现我笑了。",
        "再夸一句，我还能更开心。",
        "这样挺好，就这样待着。",
        "我笑点很低，你别得意。",
    ],
    "shy": [
        "别、别盯着我看……",
        "说这种话，我会当真的。",
        "脸有点热，是屋里太暖了。",
        "你再这样，我可要躲起来了。",
        "……就当没听见。",
    ],
    "angry": [
        "哼，不理你了。",
        "再戳我就咬你。",
        "你手是不是太闲了？",
        "我数三个数，你最好停手。",
        "讨厌，别闹。",
        "行，你赢了，我记着。",
    ],
}

# 情绪只保留：平静 / 开心 / 生气 / 害羞（难过、困惑已删）
MOOD_RULES = [
    ("angry", ("生气", "气死", "气炸", "气呼呼", "火大", "恼火", "烦死", "烦人", "讨厌",
               "过分", "不许", "别闹", "再闹", "不理你", "哼", "闭嘴", "欺负", "欠揍", "滚开")),
    ("shy", ("害羞", "脸红", "不好意思", "别夸", "别看我", "别看", "别盯着", "盯着我看",
             "心跳", "别这样", "讨厌啦", "捂脸", "扭捏", "羞")),
    ("happy", ("开心", "高兴", "快乐", "太好了", "好棒", "棒极了", "喜欢", "嘿嘿", "哈哈",
               "嘻嘻", "好呀", "当然", "谢谢", "幸福", "美滋滋", "得意", "好耶", "满意")),
]

# 否定前缀：『不生气』『别夸我』『没开心』这类说法不该被判成对应情绪
_NEG_PREFIX = ("不", "没", "别", "莫", "未", "非", "哪有", "谁", "才不", "并不", "不太",
               "一点都不", "一点也不", "没有", "没那么")
# 长词优先，避免『讨厌啦』（害羞）被『讨厌』（生气）抢先匹配
_MOOD_WORDS = sorted(
    [(mood, w) for mood, words in MOOD_RULES for w in words],
    key=lambda t: -len(t[1]),
)


def mood_of(text):
    """从一句话里猜她该是什么表情（开心 / 害羞 / 生气，猜不到返回 None）。

    带否定检查与最长词优先；同时命中多个情绪时按命中次数取最多者，
    同分按 生气 > 害羞 > 开心 的顺序。
    """
    if not text:
        return None
    text = str(text)
    masked = [False] * len(text)
    scores = {"angry": 0, "shy": 0, "happy": 0}
    for mood, w in _MOOD_WORDS:
        start = 0
        while True:
            i = text.find(w, start)
            if i < 0:
                break
            start = i + len(w)
            j = i + len(w)
            if any(masked[i:j]):
                continue
            for k in range(i, j):
                masked[k] = True
            before = text[max(0, i - 4):i]
            if any(neg in before for neg in _NEG_PREFIX):
                continue
            scores[mood] += 1
    best, top = None, 0
    for mood in ("angry", "shy", "happy"):
        if scores[mood] > top:
            best, top = mood, scores[mood]
    return best


EMOJI_RULES = [
    ("speechless", ("无语", "呵呵", "随便", "你猜", "不想说", "打扰了", "算了", "哦")),
    ("serious", ("生气", "严肃", "认真", "不许", "别闹", "警告", "过分", "再说一遍")),
    ("cute", ("可爱", "喜欢你", "想你", "抱抱", "亲亲", "乖", "么么", "爱你", "晚安")),
]


def pick_emoji(text):
    """从一段话里挑一张表情包，没有就返回 None。"""
    if not text:
        return None
    for name, words in EMOJI_RULES:
        for w in words:
            if w in text:
                return name
    return None


# 情绪的中文名与展示顺序（和网页端的情绪切换一致；难过/困惑已删除）
MOOD_LABELS = {"normal": "平静", "happy": "开心", "angry": "生气", "shy": "害羞"}
MOOD_ORDER = ("normal", "happy", "angry", "shy")


class InputBar(QWidget):
    """常驻她身侧的一张信笺输入条：象牙底、金线与酒红细边、右侧酒红「发送」。"""

    submitted = Signal(str)

    def __init__(self):
        super().__init__(None, Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setFixedSize(356, 54)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(40, 10, 10, 10)
        lay.setSpacing(8)

        self.edit = QLineEdit()
        self.edit.setPlaceholderText("说点什么…（Enter 发送）")
        self.edit.setStyleSheet("""
            QLineEdit{background:rgba(255,253,249,235);border:1px solid rgba(122,31,43,70);
                border-radius:12px;padding:5px 10px;color:#2b241c;font-size:12.5px;
                selection-background-color:rgba(122,31,43,170);selection-color:#fff8ea;}
            QLineEdit:focus{border:1px solid rgba(178,140,86,215);background:#fffdf9;}
        """)
        self.edit.returnPressed.connect(self._submit)

        self.btn = QPushButton("发送")
        self.btn.setCursor(Qt.PointingHandCursor)
        self.btn.setFixedSize(52, 34)
        self.btn.setStyleSheet("""
            QPushButton{background:qlineargradient(x1:0,y1:0,x2:1,y2:1,
                stop:0 #7a1f2b,stop:1 #5c1420);color:#f3e7cf;
                border:1px solid rgba(178,140,86,190);border-radius:16px;
                font-size:12px;letter-spacing:1px;}
            QPushButton:hover{background:qlineargradient(x1:0,y1:0,x2:1,y2:1,
                stop:0 #8c2734,stop:1 #6b1a27);border-color:rgba(206,172,115,230);}
            QPushButton:pressed{background:#5c1420;}
        """)
        self.btn.clicked.connect(self._submit)

        lay.addWidget(self.edit, 1)
        lay.addWidget(self.btn)
        self.shown_at = 0.0
        self.owner = None            # Pet 实例，用来判断「点的是不是她自己」
        self.hide()
        # 全局点击监听：点到输入栏和桌宠之外，就自动收起
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
        # 其他程序窗口上的点击不会进 Qt 事件过滤器，再轮询一次全局鼠标按键
        self._left_down = False
        self._right_down = False
        self._click_timer = QTimer(self)
        self._click_timer.setInterval(50)
        self._click_timer.timeout.connect(self._poll_outside_click)

    def showEvent(self, e):
        super().showEvent(e)
        try:
            self._sync_mouse_state()
            self._click_timer.start()
        except Exception:
            pass

    def hideEvent(self, e):
        try:
            self._click_timer.stop()
        except Exception:
            pass
        super().hideEvent(e)

    def _sync_mouse_state(self):
        try:
            import ctypes
            u = ctypes.windll.user32
            self._left_down = bool(u.GetAsyncKeyState(0x01) & 0x8000)
            self._right_down = bool(u.GetAsyncKeyState(0x02) & 0x8000)
        except Exception:
            self._left_down = self._right_down = False

    def _poll_outside_click(self):
        """全局鼠标轮询：点击输入条外的任何地方（包括别的程序窗口）立即隐藏；
        输入框里有文字时不隐藏。"""
        if not self.isVisible():
            return
        try:
            import ctypes
            u = ctypes.windll.user32
            ls = u.GetAsyncKeyState(0x01)
            rs = u.GetAsyncKeyState(0x02)
            ldown = bool(ls & 0x8000)
            rdown = bool(rs & 0x8000)
            # 0x0001 = 自上次查询以来按过：快速点一下（按下到松开不到一个轮询周期）也能抓到
            pressed = bool(ls & 0x0001) or bool(rs & 0x0001) \
                or (ldown and not self._left_down) or (rdown and not self._right_down)
            self._left_down, self._right_down = ldown, rdown
            if not pressed:
                return
            if self.edit.text().strip():
                return
            if not self.frameGeometry().contains(QCursor.pos()):
                self.hide()
        except Exception:
            pass

    def _submit(self):
        t = self.edit.text().strip()
        if not t:
            return
        self.edit.clear()
        self.submitted.emit(t)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(2.5, 3.5, -2.5, -2.5)
        # 轻投影
        for i, a in enumerate((14, 9, 5)):
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(30, 16, 14, a))
            p.drawRoundedRect(
                r.adjusted(-i * 0.6, -i * 0.5 + 3, i * 0.6, i * 0.6 + 3),
                15 + i, 15 + i)
        # 象牙底 + 金色外线 + 酒红内线
        p.setBrush(QColor(251, 247, 239, 246))
        p.setPen(QPen(QColor(150, 118, 60, 215), 1.2))
        p.drawRoundedRect(r, 15, 15)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(122, 31, 43, 70), 1.0))
        p.drawRoundedRect(r.adjusted(3.5, 3.5, -3.5, -3.5), 12, 12)
        # 左侧白玫瑰徽记（三层椭圆花瓣 + 金心）
        p.save()
        p.translate(QPointF(21.5, r.center().y()))
        for rr, a in ((8.2, 70), (5.6, 95), (3.1, 120)):
            p.setPen(QPen(QColor(150, 118, 60, a), 1.0))
            p.setBrush(QColor(255, 253, 248, 235))
            n = 3 if rr > 7 else (4 if rr > 4 else 3)
            for k in range(n):
                p.save()
                p.rotate(k * 360.0 / n + rr * 6)
                p.drawEllipse(QPointF(0, -rr * 0.72), rr * 0.62, rr * 0.82)
                p.restore()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(178, 140, 86, 240))
        p.drawEllipse(QPointF(0, 0), 1.7, 1.7)
        p.restore()
        p.end()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.hide()
            return
        super().keyPressEvent(e)

    def eventFilter(self, obj, ev):
        """全局点击：点到输入栏之外的任意位置就藏起来（里面有文字时保留）。"""
        from PySide6.QtCore import QEvent
        try:
            if (ev.type() == QEvent.MouseButtonPress
                    and ev.button() == Qt.LeftButton
                    and self.isVisible()):
                global_pos = ev.globalPosition().toPoint()
                in_self = self.frameGeometry().contains(global_pos)
                if not in_self and not self.edit.text().strip():
                    self.hide()
        except Exception:
            pass
        return super().eventFilter(obj, ev)

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        QTimer.singleShot(180, self._hide_if_idle)

    def _hide_if_idle(self):
        try:
            if self.hasFocus() or self.edit.hasFocus() or self.underMouse():
                return
            if self.edit.text().strip():
                return
            self.hide()
        except Exception:
            pass

    def dock_to(self, anchor_rect):
        """放在她身侧（胸口高度）：先左后右，都挤不下就放头顶。"""
        screen = QApplication.primaryScreen().geometry()
        w, h = self.width(), self.height()
        gap = 12

        y = int(anchor_rect.top() + anchor_rect.height() * 0.52 - h / 2)
        y = max(screen.top() + 8, min(y, screen.bottom() - h - 8))

        left_x = anchor_rect.left() - w - gap
        right_x = anchor_rect.right() + gap
        if left_x >= screen.left() + 8:
            x = left_x
        elif right_x + w <= screen.right() - 8:
            x = right_x
        else:                                  # 两边都没地方：放头顶
            x = anchor_rect.center().x() - w // 2
            x = max(screen.left() + 8, min(x, screen.right() - w - 8))
            y = max(screen.top() + 8, anchor_rect.top() - h - gap)

        self.move(int(x), int(y))
        self.raise_()

    def pop(self, anchor_rect, focus=False):
        """focus=False：只出现，不抢键盘焦点（她说话时绝不打扰你）。"""
        self.shown_at = time.time()
        self.dock_to(anchor_rect)
        self.show()
        self.raise_()
        if focus:
            self.activateWindow()
            self.edit.setFocus()


class StickerWindow(QWidget):
    """贴在她旁边的小卡片：白底圆角 + 轻阴影，点不到（透明输入）。"""

    PAD = 7

    def __init__(self):
        super().__init__(None, Qt.FramelessWindowHint | Qt.Tool
                         | Qt.WindowStaysOnTopHint | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.pm = None
        self._anim = None
        self.setWindowOpacity(0.0)
        self.hide()

    def _fade(self, start, end, ms, then_hide=False):
        if self._anim is not None:
            self._anim.stop()
        a = QPropertyAnimation(self, b"windowOpacity", self)
        a.setDuration(ms)
        a.setStartValue(float(start))
        a.setEndValue(float(end))
        a.setEasingCurve(QEasingCurve.OutCubic)
        if then_hide:
            a.finished.connect(self.hide)
        self._anim = a
        a.start()

    def show_pixmap(self, pm):
        self.pm = pm
        self.resize(pm.width() + self.PAD * 2, pm.height() + self.PAD * 2)
        was = self.isVisible()
        self.show()
        self.raise_()
        self.update()
        self._fade(self.windowOpacity() if was else 0.0, 1.0, 220)

    def hide_soft(self):
        if not self.isVisible():
            return
        self._fade(self.windowOpacity(), 0.0, 180, then_hide=True)

    def paintEvent(self, _):
        if self.pm is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(self.rect()).adjusted(2.5, 2.5, -2.5, -2.5)
        for i, a in enumerate((16, 11, 7)):
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(30, 16, 14, a))
            p.drawRoundedRect(r.adjusted(-i, -i + 2, i, i + 2), 15 + i, 15 + i)
        # 象牙卡片 + 金色外线 + 酒红内细线（白哥特信笺感）
        p.setBrush(QColor(253, 250, 246))
        p.setPen(QPen(QColor(150, 118, 60, 190), 1.2))
        p.drawRoundedRect(r, 15, 15)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(122, 31, 43, 70), 1.0))
        p.drawRoundedRect(r.adjusted(2.6, 2.6, -2.6, -2.6), 12, 12)
        p.drawPixmap(int(self.PAD), int(self.PAD), self.pm)
        p.end()


class Snow:
    __slots__ = ("x", "y", "r", "s", "p", "a")

    def __init__(self, w, h, first=False):
        self.reset(w, h, first)

    def reset(self, w, h, first=False):
        self.x = random.uniform(-4, w + 4)
        self.y = random.uniform(-h * 0.2, h) if first else random.uniform(-30, -4)
        self.r = random.uniform(0.8, 2.4)
        self.s = random.uniform(12, 40)
        self.p = random.uniform(0, 6.28)
        self.a = random.uniform(0.35, 0.9)


class Pet(QWidget):
    sec_alert = Signal(dict)

    def __init__(self):
        super().__init__()
        self.cfg = load_cfg()
        # 旧版把 wttr.in 的音译地名（如 Yenchuang）当城市存了下来，直接作废重探
        if self.cfg.get("weather_city_auto") and not _clean_city(self.cfg["weather_city_auto"]):
            self.cfg["weather_city_auto"] = ""
            self.cfg["weather_auto_at"] = 0
        # 城市改为只按 IP 识别，旧的「手动城市」键作废
        self.cfg.pop("weather_city", None)
        self.base = None
        self.model = None
        self.probe_state = "未连接"

        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)

        self.chars = load_chars()
        self.cur = cur_char(self.chars)
        self.persona = self.cur.get("persona") or self.cfg.get("persona", "")

        self.form = self.cur.get("form") or "stand"
        self.mood = "normal"
        self.mood_until = 0.0
        self.said = {}
        self.jelly_t0 = 0.0
        self._fade_prev = None
        self._fade_t0 = 0.0
        self._fade_dur = 0.26
        self.weather = None
        self.rain = None
        self.weather_hint = ""
        self._pending_weather = None
        self._weather_at = 0.0
        self.next_talk = time.time() + random.uniform(150, 300)
        self.last_touch = time.time()
        try:
            self.scale = min(2.2, max(0.4, float(self.cfg.get("scale", 0.5))))
        except Exception:
            self.scale = 1.0
        self.pm = self._load_sprite()
        if self.pm.isNull():
            raise SystemExit("找不到角色素材（看 characters.json 的 forms）")
        self._layout_for_sprite()

        # 状态（静止：只留飘雪）
        self.dragging = False
        self.drag_off = QPoint()
        self.bubble_text = ""
        self.typed = 0
        self.bubble_until = 0.0
        self.bubble_box = QRect()
        self.hearts = []
        self.sticker = StickerWindow()
        self.sticker_until = 0.0
        self._sticker_cache = {}
        self.next_auto = time.time() + random.uniform(6, 12)
        self.snow = [Snow(self.W, self.H, first=True) for _ in range(26)]
        if hasattr(self, "sticker"):
            self._place_sticker()
        self.snow_on = True
        self.history = load_session()
        self.busy = False
        self.thread = None
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.tick)
        self._timer.start(50)   # 20fps：呼吸/飘发/追视足够顺滑，CPU 比 30fps 降约 1/3

        self.panel = None

        self._quit_timer = QTimer(self)
        self._quit_timer.setInterval(800)
        self._quit_timer.timeout.connect(self._check_quit)
        self._quit_timer.timeout.connect(self._sync_panel)
        self._quit_timer.start()
        # 天气统一由 weather 决定，snow_all 只做旧配置的默认值
        if "weather" not in self.cfg and self.cfg.get("snow_all"):
            self.cfg["weather"] = "snow"
        # 构造完成后第一件事就恢复天气，再去抓实时天气；
        # 用 0ms 定时器避免在 __init__ 里做重活阻塞窗口创建，
        # 同时仍保证异步天气回填不会先跑、覆盖掉菜单里的选择。
        self._restored = False
        QTimer.singleShot(0, self._restore_weather)

        self._weather_refresh()
        QTimer.singleShot(2600, self._hello_by_time)
        self.input_bar = InputBar()
        self.input_bar.owner = self
        self.input_bar.submitted.connect(self.send_text)

        self.place_default()
        self._apply_mask()
        QTimer.singleShot(300, self.probe_ai)
        self._init_extras()

    # ---------------- 扩展：记忆 / 待办 / 场景 / 热键 / 剪贴板 ----------------
    def _init_extras(self):
        self.memory = None
        self.todo = None
        self.scene = None
        self.hotkeys = None
        self.clip_watcher = None
        self._clip_text = ""
        self._clip_until = 0.0
        self._scene_info = {}
        self._scene_dnd = False
        self._last_todo_chk = 0.0
        try:
            import pet_memory
            self.memory = pet_memory.MemoryStore(ROOT)
        except Exception:
            pass
        try:
            import pet_todo
            self.todo = pet_todo.TodoStore(ROOT)
        except Exception:
            pass
        try:
            import pet_scene
            self.scene = pet_scene.SceneWatcher(ignore_pids=(os.getpid(),))
            self.scene.changed.connect(self._on_scene)
            self.scene.start()
        except Exception:
            self.scene = None
        if self.cfg.get("hotkeys", True):
            try:
                import pet_scene
                self.hotkeys = pet_scene.HotkeyManager(int(self.winId()), self)
                self.hotkeys.pressed.connect(self._on_hotkey)
                self.hotkeys.register(1, 0x0003, 0x51, "说话")      # Ctrl+Alt+Q
                self.hotkeys.register(2, 0x0003, 0x44, "勿扰")      # Ctrl+Alt+D
                self.hotkeys.register(3, 0x0003, 0x43, "看剪贴板")  # Ctrl+Alt+C
                self.hotkeys.register(4, 0x0003, 0x54, "待办")      # Ctrl+Alt+T
                self.hotkeys.register(5, 0x0003, 0x53, "赛博空间")  # Ctrl+Alt+S
                self.hotkeys.register(6, 0x0003, 0x42, "工具箱")    # Ctrl+Alt+B
                self.hotkeys.register(7, 0x0003, 0x4B, "知识库")    # Ctrl+Alt+K
                self.hotkeys.start()
            except Exception:
                self.hotkeys = None
        try:
            import pet_scene
            self.clip_watcher = pet_scene.ClipboardWatcher(8, 4000, self)
            self.clip_watcher.text_copied.connect(self._on_clipboard)
        except Exception:
            self.clip_watcher = None
        # 主动陪伴：看电脑 / 信箱 / 桌面便签（低频、可开关）
        self.companion = None
        try:
            import pet_companion
            self.companion = pet_companion.CompanionFeatures(
                self.cfg,
                get_ai=lambda: (self.base, self.model, self.cfg.get("api_key", "")),
                should_pause=lambda: bool(self.busy) or self.is_dnd(),
                parent=self)
            self.companion.say.connect(self._companion_say)
            self.companion.notice.connect(self._companion_notice)
        except Exception:
            self.companion = None
        # M2：后台周期巡检（安全中心事件总线 → 告警气泡）
        self._sec_worker = None
        self._sec_timer = None
        self._unread_alerts = 0
        try:
            self.sec_alert.connect(self._on_security_alert)
        except Exception:
            pass
        self._init_security_monitor()

    def _init_security_monitor(self):
        if not self.cfg.get("security_monitor", True):
            return
        try:
            from toolkit.security_center import default_bus
            from toolkit.ui.security_center_dialog import ScanWorker
        except Exception:
            return
        try:
            default_bus().add_alert_handler(self._emit_security_alert)
        except Exception:
            pass
        try:
            self._sec_timer = QTimer(self)
            self._sec_timer.timeout.connect(self._security_tick)
            self._sec_timer.start(120 * 1000)
            QTimer.singleShot(15000, self._security_tick)
        except Exception:
            self._sec_timer = None

    def _emit_security_alert(self, alert):
        """在巡检线程里被事件总线回调，转到 UI 线程。"""
        try:
            self.sec_alert.emit(dict(alert))
        except Exception:
            pass

    def _security_tick(self):
        if self._sec_worker is not None and self._sec_worker.isRunning():
            return
        try:
            from toolkit.ui.security_center_dialog import ScanWorker
            w = ScanWorker(False, self)
            w.finished.connect(self._on_sec_scan_finished)
            self._sec_worker = w
            w.start()
        except Exception:
            self._sec_worker = None

    def _on_sec_scan_finished(self):
        worker = self._sec_worker
        self._sec_worker = None
        try:
            if worker is not None:
                worker.deleteLater()
        except Exception:
            pass

    def _on_security_alert(self, alert):
        try:
            title = str(alert.get("title") or "安全告警")
            msg = str(alert.get("message") or title)
            sev = str(alert.get("severity") or "info")
            self._unread_alerts = int(getattr(self, "_unread_alerts", 0)) + 1
            if sev == "high":
                self.set_mood("angry", 3)
                self.show_sticker("serious", 2.6)
            elif sev in ("medium", "low"):
                self.set_mood("normal", 2)
            # 安全告警落一条到安全消息日志（她接下来要说的话会被自动去重）
            try:
                import security_messages
                security_messages.record_alert(alert)
            except Exception:
                pass
            # 安全告警不受勿扰限制：气泡 + 系统通知 + 历史
            self.notify_user(("⚠ %s：%s" % (title, msg))[:120],
                             title="sollus · 安全告警", secs=6.0, ignore_dnd=True)
        except Exception:
            pass

    def is_dnd(self):
        return bool(self.cfg.get("dnd")) or bool(self._scene_dnd)

    def _on_scene(self, info):
        self._scene_info = dict(info or {})
        auto = False
        if self.cfg.get("auto_dnd", True):
            try:
                import pet_scene
                auto = pet_scene.dnd_auto_for(self._scene_info,
                                              self.cfg.get("dnd_apps", ""))
            except Exception:
                auto = False
        if auto != self._scene_dnd:
            self._scene_dnd = auto
            self._sync_panel()

    def _on_hotkey(self, hid):
        if hid == 1:
            if self.input_bar.isVisible():
                self.input_bar.hide()
            else:
                self.open_input()
        elif hid == 2:
            self.toggle_dnd()
        elif hid == 3:
            self._look_clipboard()
        elif hid == 4:
            self.open_todo()
        elif hid == 5:
            self.open_cyber()
        elif hid == 6:
            self.open_toolbox()
        elif hid == 7:
            self.open_knowledge()

    def _on_clipboard(self, text):
        self._clip_text = text or ""
        self._clip_until = time.time() + 8
        if not self.cfg.get("clipboard_ask", True) or self.is_dnd() or self.busy:
            return
        self.say("复制了东西，要我看看吗？", 3.5)

    def _look_clipboard(self):
        t = (self._clip_text or "").strip()
        if not t:
            try:
                t = (QApplication.clipboard().text() or "").strip()
            except Exception:
                t = ""
        if not t:
            self.say("剪贴板里没字。", 3)
            return
        self._clip_text = t
        self.send_text("帮我看看这段内容，用一两句话概括：\n" + t[:1200])

    def toggle_dnd(self, *_a):
        self.cfg["dnd"] = not bool(self.cfg.get("dnd"))
        save_cfg(self.cfg)
        self.say("勿扰开了，我不主动吵你。" if self.cfg["dnd"] else "勿扰关了。", 3.5)
        self._sync_panel()

    def open_memory(self, *_a):
        if self.memory is None:
            return
        try:
            import pet_memory
            d = pet_memory.MemoryDialog(self.memory, self)
            d.exec()
        except Exception:
            pass

    def open_mailbox(self, *_a):
        if self.companion is None:
            return
        try:
            import pet_companion
            d = pet_companion.MailboxDialog(self.companion, self)
            d.exec()
        except Exception:
            pass

    def ask_write_note(self, *_a):
        """你主动让她写桌面便签（菜单项已移除，方法保留）：静默写入。"""
        if self.companion is None:
            return False
        return bool(self.companion.ask_write_note())

    def ask_write_letter(self, *_a):
        """你主动让她写信（菜单项已移除，方法保留）。"""
        if self.companion is None:
            return False
        return bool(self.companion.ask_write_letter())

    def _companion_say(self, txt, secs=4.0):
        try:
            self.say(txt, secs)
        except Exception:
            pass

    def _toast(self, title, msg, timeout=5000, ignore_dnd=False, urgent=False):
        """发一条系统托盘通知（勿扰 / 关了通知就静默；6 秒内不连发）。"""
        if not self.cfg.get("notify_on", True):
            return False
        if not ignore_dnd and self.is_dnd():
            return False
        now = time.time()
        if not urgent and now - getattr(self, "_toast_at", 0.0) < 6.0:
            return False
        try:
            tray = getattr(QApplication.instance(), "_tray", None)
            if tray is None or not hasattr(tray, "showMessage"):
                return False
            tray.showMessage(str(title or "sollus"), " ".join(str(msg).split())[:180],
                             QSystemTrayIcon.Information, int(timeout))
            self._toast_at = now
            return True
        except Exception:
            return False

    def notify_user(self, msg, title="sollus", secs=None, bubble=True, toast=True,
                    record=True, ignore_dnd=False):
        """她对你说一句话：桌宠气泡 + 系统通知 + 写进历史，三处同步。"""
        msg = " ".join(str(msg or "").split())
        if not msg:
            return
        if bubble:
            self.say(msg, secs if secs else max(4.0, min(12.0, len(msg) * 0.12 + 3.0)))
        if record:
            try:
                add_history((self.cur or {}).get("name", "sollus"), msg)
            except Exception:
                pass
        if toast:
            self._toast(title, msg, timeout=5000, ignore_dnd=ignore_dnd, urgent=ignore_dnd)

    def _companion_notice(self, msg):
        """主动陪伴的消息（看电脑吐槽 / 来信 / 便签）：气泡 + 通知 + 历史。"""
        try:
            self.notify_user(msg, title="sollus")
        except Exception:
            pass

    def toggle_observe(self, checked=False):
        """右键开关「看电脑」：打开后很快先瞄一眼，不用等 10~20 分钟。"""
        self.cfg["observe_on"] = bool(checked)
        save_cfg(self.cfg)
        if checked:
            try:
                if self.companion is not None:
                    self.companion.reset_observe(15)
            except Exception:
                pass
            self.say("好，我偶尔瞄一眼你在忙什么。", 3.0)
        else:
            self.say("好，不偷看你了。", 3.0)

    def open_todo(self, *_a):
        if self.todo is None:
            return
        try:
            import pet_todo
            d = pet_todo.ReminderDialog(self.todo, self)
            d.exec()
        except Exception:
            pass
        self._sync_panel()

    # ---------------- 角色 ----------------
    def pick_line(self, mood):
        """按情绪挑一句，尽量不重样。"""
        pool = MOOD_LINES.get(mood) or MOOD_LINES["normal"]
        if mood == "normal":
            pool = pool + list(self.cur.get("openers") or [])
        seen = self.said.get(mood) or []
        left = [x for x in pool if x not in seen]
        if not left:                       # 都说完了就清空重来
            seen = []
            left = list(pool)
        line = random.choice(left)
        seen.append(line)
        self.said[mood] = seen[-len(pool):]
        return line

    def _puppet_obj(self):
        """按需加载 assets/live2d 的分层皮套。"""
        if getattr(self, "_puppet_obj_cache", None) is None:
            try:
                from puppet import Puppet
                self._puppet_obj_cache = Puppet(os.path.join(ASSETS, "live2d"))
            except Exception:
                self._puppet_obj_cache = False
        return self._puppet_obj_cache or None

    def _form_moods(self):
        """当前形态能演哪些情绪：皮套读 Puppet.moods()，Q版/立绘读 characters.json。"""
        if self.form == "puppet":
            pu = self._puppet_obj()
            return set(pu.moods()) if pu is not None else {"normal"}
        table = (self.cur.get("forms") or {}).get(self.form) or {}
        return set(table.keys())

    def pick_mood(self, mood, hold=None):
        """手动选一个情绪（右键菜单 / 网页情绪按钮都走这里）。换情绪只换脸，头不弹。"""
        self.set_mood(mood, hold)
        self.say(self.pick_line(self.mood), 3.0)
        self.update()

    def _sprite_rel(self):
        """当前形态下该用哪张图：先说情绪，缺这个表情就用该形态的 normal。"""
        forms = self.cur.get("forms") or {}
        table = forms.get(self.form) or {}
        rel = table.get(self.mood) or table.get("normal")
        if rel:
            return rel
        # 老格式兜底（q / image）
        if self.form == "q":
            q = self.cur.get("q") or {}
            rel = q.get(self.mood) or q.get("normal")
            if rel:
                return rel
        return self.cur.get("image") or ""

    def _load_sprite(self, rel=None):
        if self.form == "puppet":
            pu = self._puppet_obj()
            if pu is None:
                return QPixmap()
            h = max(60, int(SPRITE_H * getattr(self, "scale", 1.0)))
            return pu.composite(h, mood=self.mood)
        rel = self._sprite_rel() if rel is None else rel
        if not rel:
            return QPixmap()
        path = rel if os.path.isabs(rel) else os.path.join(ROOT, rel)
        base = SPRITE_H if self.form == "stand" else Q_SPRITE_H
        k = getattr(self, "scale", 1.0)
        h = max(60, int(base * k))
        wide = int(470 * max(0.5, k))
        # 缓存：立绘来自磁盘 + 高质量缩放，情绪切换很频繁，重复读盘/缩放是主要卡顿源
        cache = self.__dict__.setdefault("_sprite_cache", {})
        ck = (path, h, wide, getattr(self, "scale", 1.0), self.form)
        hit = cache.get(ck)
        if hit is not None:
            return hit
        pm = QPixmap(path)
        if pm.isNull():
            return pm
        if pm.width() * h / max(1, pm.height()) > wide:      # 太宽就按宽度收
            out = pm.scaledToWidth(wide, Qt.SmoothTransformation)
        else:
            out = pm.scaledToHeight(h, Qt.SmoothTransformation)
        if len(cache) > 24:                                   # 角色/尺寸组合有限，设个上限
            cache.clear()
        cache[ck] = out
        return out

    def apply_sprite(self):
        """重新载入当前形象，保持右下角锚点、重建雪、重算遮罩。"""
        pm = self._load_sprite()
        if pm.isNull():
            return
        right, bottom = self.x() + self.W, self.y() + self.H
        old = getattr(self, "pm", None)
        if (old is not None and not old.isNull()
                and abs(old.height() - pm.height()) <= 1):
            self._fade_prev = old
            self._fade_t0 = time.time()
        else:
            self._fade_prev = None
        self.pm = pm
        self._layout_for_sprite()
        self.move(min(max(0, right - self.W), 10000), max(0, bottom - self.H))
        self.snow = [Snow(self.W, self.H, first=True) for _ in range(26)]
        if hasattr(self, "sticker"):
            self._place_sticker()
        if getattr(self, "input_bar", None) and self.input_bar.isVisible():
            self.input_bar.pop(self.frameGeometry())
        self._apply_mask()
        self.update()

    def max_scale(self):
        scr = QApplication.primaryScreen().availableGeometry()
        base_h = SPRITE_H if self.form in ("stand", "puppet") else Q_SPRITE_H
        room = max(120, scr.height() - 24 - HEAD_ZONE - SHADOW)
        return min(2.2, room / float(base_h))

    def set_scale(self, v, quiet=False):
        scr = QApplication.primaryScreen().availableGeometry()
        v_max = self.max_scale()
        v = min(v_max, max(0.4, round(float(v), 3)))
        if abs(v - getattr(self, "scale", 1.0)) < 1e-3:
            return
        self.scale = v
        self.apply_sprite()
        # 别让她跑出屏幕
        nx = min(max(scr.left() - 20, self.x()), scr.right() - 40)
        ny = min(max(scr.top() - 10, self.y()), scr.bottom() - 40)
        self.move(int(nx), int(ny))
        if getattr(self, "input_bar", None) and self.input_bar.isVisible():
            self.input_bar.pop(self.frameGeometry())
        self.cfg["scale"] = v
        save_cfg(self.cfg)
        if not quiet:
            self.say("这么大，行吗？", 1.6)

    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:
            d = e.angleDelta().y()
            if d:
                self.set_scale(self.scale * (1.06 if d > 0 else 0.94), quiet=True)
            e.accept()
            return
        super().wheelEvent(e)

    def jelly(self, strength=1.0):
        """轻点回弹。连点时不重置计时，避免反复叠加形变把角色挤变形。"""
        now = time.time()
        if self.jelly_t0 and (now - self.jelly_t0) < 0.42:
            return
        self.jelly_t0 = now
        self.jelly_k = min(1.0, strength)
        self.update()

    def jelly_scale(self):
        """轻微挤压回弹（0.42 秒，单次阻尼），返回 (sx, sy)。

        窗口遮罩按原始立绘 alpha 裁切、左右不留余量，所以横向只收缩不膨胀，
        纵向振幅也控制在安全范围，保证快速连点时角色始终完整、不被裁切。
        """
        if not self.jelly_t0:
            return 1.0, 1.0
        t = (time.time() - self.jelly_t0) / 0.42
        if t >= 1:
            self.jelly_t0 = 0.0
            return 1.0, 1.0
        k = getattr(self, "jelly_k", 1.0)
        # 起手轻压一下，随后平滑回弹一次，不再来回大幅抖动
        env = math.exp(-4.0 * t) * (1 - t)
        wave = math.cos(t * math.pi * 2.0) * env
        press = max(0.0, wave)       # 只取压扁分量，不产生向外膨胀
        sy = 1.0 - 0.08 * k * press
        sx = 1.0 - 0.03 * k * press
        return sx, sy

    def jelly_tilt(self):
        """去掉摇摆：旋转会让角色边缘超出窗口遮罩，快速点击时出现缺口。"""
        return 0.0

    def set_mood(self, mood, hold=None):
        """心情 → 皮套换表情（单皮套换脸）；Q 版/立绘换图。"""
        if self.form == "puppet":
            pu = self._puppet_obj()
            if pu is None:
                return
            if not pu.set_mood(mood):
                pu.set_mood("normal")
                mood = "normal"
            changed = (mood != getattr(self, "mood", None))
            self.mood = mood
            self.mood_until = (time.time() + hold) if hold else 0.0
            if changed:
                # 换表情时先别转 0.45s，头保持原样，只让脸变
                self._look_freeze = time.time() + 0.45
            # 皮套每帧自绘（pu.draw）：换表情只换叠加层，不重合成、不重建遮罩、不闪
            self.update()
            return
        table = (self.cur.get("forms") or {}).get(self.form) or {}
        if mood not in table:
            mood = "normal" if "normal" in table else next(iter(table), "normal")
        changed = (mood != getattr(self, "mood", None))
        self.mood = mood
        self.mood_until = (time.time() + hold) if hold else 0.0
        # 情绪没变就别重载立绘（tick 里 mood 到期会重复调用 normal）
        if changed:
            self.apply_sprite()

    def _layout_for_sprite(self):
        self.W = self.pm.width() + 26
        self.H = HEAD_ZONE + self.pm.height() + SHADOW
        self.setFixedSize(self.W, self.H)
        self.feet_y = HEAD_ZONE + self.pm.height()
        self.spr_x = (self.W - self.pm.width()) // 2

    # ---------------- 布局 / 遮罩 ----------------
    def place_default(self):
        scr = QApplication.primaryScreen().availableGeometry()
        pos = self.cfg.get("pos")
        if isinstance(pos, list) and len(pos) == 2:
            x, y = int(pos[0]), int(pos[1])
            if (scr.left() - 40 <= x <= scr.right() - 60
                    and scr.top() - 40 <= y <= scr.bottom() - 60):
                self.move(x, y)
                return
        self.move(scr.right() - self.W - 16, scr.bottom() - self.H - 2)
        if getattr(self, "input_bar", None) and self.input_bar.isVisible():
            self.input_bar.pop(self.frameGeometry())

    def sprite_rect(self):
        return QRect(self.spr_x, HEAD_ZONE, self.pm.width(), self.pm.height())

    def _apply_mask(self, force=False):
        """窗口 = 立绘 alpha + 头顶气泡区（常驻）；其余地方点击穿透。

        注意：setMask() 每次都会让 Windows 重建窗口区域，而半透明窗口在这瞬间会闪一下黑底。
        所以只在「换了形象 / 尺寸变了」时重算，气泡出现与消失不再动遮罩。
        """
        sig = (id(self.pm), self.W, self.H, self.spr_x)
        if not force and getattr(self, "_mask_sig", None) == sig:
            return
        bmp: QBitmap = self.pm.mask()
        region = QRegion(bmp) if not bmp.isNull() else QRegion(self.sprite_rect())
        region = region.translated(self.spr_x, HEAD_ZONE)
        region = region.united(QRegion(QRect(0, 0, self.W, HEAD_ZONE)))
        self.setMask(region)
        self._mask_sig = sig
        self._mask_key = (True,)

    # ---------------- AI ----------------
    def _headers(self):
        key = self.cfg.get("api_key") or ""
        return {"Authorization": "Bearer " + key} if key else {}

    def probe_ai(self):
        ep = (self.cfg.get("endpoint") or "").strip()
        if ep.lower() == "auto":
            ep = ""
        if ep:
            self.base = ep.rstrip("/")
            self.model = (self.cfg.get("model") or "").strip() or None
            if self.model and self.model.lower() == "auto":
                self.model = None
            if not self.model:
                try:
                    r = requests.get(self.base + "/models", headers=self._headers(), timeout=4)
                    d = r.json().get("data") or []
                    if d:
                        self.model = d[0].get("id")
                except Exception:
                    pass
            self.model = self.model or "local"
            self.probe_state = "已连接 · " + (self.cfg.get("model") or self.model)
            return
        for base, name in PROBES:
            try:
                r = requests.get(base + "/models", timeout=1.0)
                if r.status_code == 200:
                    d = r.json().get("data") or []
                    self.base, self.model = base, (d[0].get("id") if d else "local")
                    self.probe_state = "已连接 · " + name
                    return
            except Exception:
                continue
        self.probe_state = "未连接（右键 → 设置）"

    # ---------------- 交互 ----------------
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.dragging = True
            self.drag_off = e.position().toPoint()
            self._press_gpos = e.globalPosition().toPoint()
            self.jelly()   # 每次点击都来一下果冻 Q 弹
            if self.busy:
                # 她正在想事情：只弹一下 Q 弹，不换表情、不弹台词
                self.spawn_hearts(e.position().toPoint(), 3)
                e.accept()
                return
            self.spawn_hearts(e.position().toPoint(), 7)
            pool = [md for md in self._form_moods()
                    if md != "normal" and md in MOOD_ORDER] or ["normal"]
            if random.random() < 0.55:        # 一半概率换个情绪（像网页点她一下），只换脸不弹头
                self.set_mood(random.choice(pool), 4.0)
            self.say(self.pick_line(self.mood), 3.0)
            if not self.input_bar.isVisible():
                self.input_bar.pop(self.frameGeometry())
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self.dragging:
            self.move(self.pos() + e.position().toPoint() - self.drag_off)
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        was_drag = (e.globalPosition().toPoint() - getattr(self, "_press_gpos", e.globalPosition().toPoint())).manhattanLength() > 6
        self.dragging = False
        self._save_pos()
        if was_drag:
            self.jelly(1.25)   # 拖动放下时再弹一下，更像果冻
        if getattr(self, "input_bar", None) and self.input_bar.isVisible():
            self.input_bar.dock_to(self.frameGeometry())
        super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e):
        self.open_input()
        super().mouseDoubleClickEvent(e)

    def contextMenuEvent(self, e):
        self.build_menu().exec(e.globalPos())

    def build_menu(self):
        m = RoseMenu(self)
        a_talk = QAction("主界面…", self); a_talk.triggered.connect(self.open_main_ui)
        _unread = self.companion.mail.unread() if self.companion is not None else 0
        a_mail = QAction("信箱…" + (" · 未读 %d" % _unread if _unread else ""), self)
        a_mail.triggered.connect(self.open_mailbox)
        a_obs = QAction("看电脑", self)
        a_obs.setCheckable(True)
        a_obs.setChecked(bool(self.cfg.get("observe_on", True)))
        a_obs.triggered.connect(self.toggle_observe)
        a_hist = QAction("历史对话…", self)
        a_hist.triggered.connect(self.open_history)
        a_toolbox = QAction("◈ 工具箱（隐写 / 编码 / 文件 / 审计）", self)
        a_toolbox.triggered.connect(self.open_toolbox)
        a_kb = QAction("◈ 知识库（记学到的东西 / 复习）", self)
        a_kb.triggered.connect(self.open_knowledge)
        a_mem = QAction("长期记忆…", self)
        a_mem.triggered.connect(self.open_memory)
        a_todo = QAction("待办与提醒…", self)
        a_todo.triggered.connect(self.open_todo)
        a_clip = QAction("看看剪贴板…", self)
        a_clip.triggered.connect(self._look_clipboard)
        a_dnd = QAction("勿扰模式", self)
        a_dnd.setCheckable(True)
        a_dnd.setChecked(bool(self.cfg.get("dnd", False)))

        wx = RoseMenu("天气", m)
        m.addMenu(wx)
        self._wx_menu = wx
        cur = str(self.cfg.get("weather", "snow"))
        a_snow2 = wx.addAction("下雪（全屏）")
        a_snow2.setCheckable(True)
        a_snow2.setChecked(cur == "snow")
        a_rain = wx.addAction("下雨（全屏）")
        a_rain.setCheckable(True)
        a_rain.setChecked(cur == "rain")
        can_fx = (self._fx_overlay() is not None)
        fx_acts = {}
        for _k, _cn in (("petal", "樱花"), ("leaf", "落叶"), ("firefly", "萤火虫"),
                        ("meteor", "流星"), ("firework", "烟花")):
            _a = wx.addAction(_cn + "（全屏）")
            _a.setCheckable(True)
            _a.setChecked(cur == _k)
            _a.setEnabled(can_fx)
            fx_acts[_k] = _a
        a_stop2 = wx.addAction("停雪 / 停雨")
        wx.addSeparator()
        a_auto = wx.addAction("自动跟随本地天气")
        a_auto.setCheckable(True)
        a_auto.setChecked(bool(self.cfg.get("weather_auto", True)))
        wx.addSeparator()
        if getattr(self, "_weather_desc", ""):
            wtxt = "读到的：%s · %s %s°C" % (
                getattr(self, "_weather_where", "") or "未知地点",
                self._weather_desc, getattr(self, "_weather_temp", ""))
            a_info = wx.addAction(wtxt)
            a_info.setEnabled(False)
        a_now = wx.addAction("立即读一次天气")
        a_now.triggered.connect(self.weather_refresh_now)
        wx.addSeparator()
        a_wipe = wx.addAction("清空积雪")
        a_wball = wx.addAction("清空雪球")
        a_sman = wx.addAction("堆个雪人")

        a_snow2.triggered.connect(lambda: self.weather_apply("snow", manual=True))
        a_rain.triggered.connect(lambda: self.weather_apply("rain", manual=True))
        for _k, _a in fx_acts.items():
            _a.triggered.connect(lambda _=False, k=_k: self.weather_apply(k, manual=True))
        a_stop2.triggered.connect(lambda: self.weather_apply("off", manual=True))
        a_auto.triggered.connect(self.set_weather_auto)
        a_wipe.triggered.connect(self.weather_clear)
        a_wball.triggered.connect(self.weather_clear_balls)
        a_sman.triggered.connect(self.weather_build_snowman)

        a_set = QAction("设置…（服务 / 模型 / Key）", self); a_set.triggered.connect(self.open_settings)
        a_snow = QAction(("关掉飘雪" if self.snow_on else "打开飘雪"), self)
        a_snow.triggered.connect(self.toggle_snow)
        zm = RoseMenu("大小", m)
        m.addMenu(zm)
        vmax = int(self.max_scale() * 100)
        for pct in (50, 60, 75, 90, 100, 120, 150, 200):
            if pct > vmax:
                continue
            a = zm.addAction(("● " if abs(self.scale * 100 - pct) < 3 else "　") + "%d%%" % pct)
            a.triggered.connect(lambda _=False, v=pct / 100.0: self.set_scale(v))
        if vmax not in (50, 60, 75, 90, 100, 120, 150, 200):
            a = zm.addAction("　最大（%d%%）" % vmax)
            a.triggered.connect(lambda _=False, v=vmax / 100.0: self.set_scale(v))
        zm.addSeparator()
        a_zc = zm.addAction("自定义…")
        a_zc.triggered.connect(self.ask_scale)
        a_home = QAction("回到右下角", self); a_home.triggered.connect(self.place_default)
        st = QAction("AI：%s" % self.probe_state, self); st.setEnabled(False)
        a_quit = QAction("退出", self); a_quit.triggered.connect(self.close)
        a_dnd.triggered.connect(self.toggle_dnd)
        for a in (a_talk, a_mail, a_obs, a_hist, a_mem,
                  a_todo, a_clip, a_dnd, a_toolbox, a_kb, a_set, a_snow, a_home, st, a_quit):
            m.addAction(a)
        return m

    def _restore_weather(self):
        mode = str(self.cfg.get("weather", "snow"))
        if mode not in ("snow", "rain", "off", "petal", "leaf", "firefly",
                        "meteor", "firework"):
            mode = "snow"
        self.weather_apply(mode, quiet=True)
        self._restored = True

    def _save_pos(self):
        try:
            self.cfg["pos"] = [int(self.x()), int(self.y())]
            save_cfg(self.cfg)
        except Exception:
            pass

    def float_up(self):
        """从托盘唤回来：置顶、带到前台。"""
        self.show()
        self.raise_()
        self.activateWindow()
        if getattr(self, "input_bar", None):
            self.input_bar.pop(self.frameGeometry(), focus=True)

    def hideEvent(self, e):
        if hasattr(self, "sticker"):
            self.sticker.hide()
        if getattr(self, "input_bar", None):
            self.input_bar.hide()
        super().hideEvent(e)

    def toggle_snow(self):
        self.snow_on = not self.snow_on
        if self.snow_on:
            self.snow = [Snow(self.W, self.H, first=True) for _ in range(26)]
        if hasattr(self, "sticker"):
            self._place_sticker()

    def _wx(self):
        """天气窗口（第一次用到才创建）。"""
        if self.weather is None:
            import snow_overlay
            self.weather = snow_overlay.SnowOverlay()
            self.weather.hide()
        return self.weather

    def _fx_overlay(self):
        """扩展天气层（樱花/落叶/萤火/流星/烟花），第一次用到才创建。"""
        if getattr(self, "_fx", None) is None:
            try:
                import weather_fx
                self._fx = weather_fx.WeatherFXOverlay()
                self._fx.hide()
            except Exception:
                self._fx = False
        return self._fx or None

    def _season_fx(self):
        """按月份挑一个轻量天气（晴/多云时用）。"""
        m = time.localtime().tm_mon
        if m in (3, 4):
            return "petal"
        if m in (9, 10, 11):
            return "leaf"
        if m in (6, 7, 8):
            return "firefly"
        return ""

    # ---------------- 天气 ----------------
    def _rain(self):
        if getattr(self, "rain", None) is None:
            from snow_overlay import RainOverlay
            self.rain = RainOverlay()
        return self.rain

    def weather_apply(self, mode, quiet=False, manual=False):
        # 手动选过天气后，就不再让实时天气偷偷改回来。
        if manual:
            self.cfg["weather_auto"] = False
        fx_modes = ("petal", "leaf", "firefly", "meteor", "firework")
        fx_cn = {"petal": "樱花", "leaf": "落叶", "firefly": "萤火虫",
                 "meteor": "流星", "firework": "烟花"}
        if mode == "off":
            if self.weather is not None:
                self.weather.stop()
            if getattr(self, "rain", None) is not None:
                self.rain.stop()
            fx = getattr(self, "_fx", None)
            if fx not in (None, False):
                try:
                    fx.stop()
                except Exception:
                    pass
            self.cfg["weather"] = "off"
            self._pending_weather = None
            save_cfg(self.cfg)
            if not quiet:
                self.say("天晴了。", 2.0)
            return
        if mode in fx_modes:
            if self.weather is not None:
                self.weather.stop()
            if getattr(self, "rain", None) is not None:
                self.rain.stop()
            fx = self._fx_overlay()
            if fx is not None:
                fx.start(mode)
            self.raise_()
            if not quiet:
                self.say("%s落了一屏幕。" % fx_cn.get(mode, "天气"), 2.6)
        elif mode == "rain":
            if self.weather is not None:
                self.weather.stop()
            fx = getattr(self, "_fx", None)
            if fx not in (None, False):
                try:
                    fx.stop()
                except Exception:
                    pass
            self._rain().start()
            self.raise_()
            if not quiet:
                self.say("下雨了，窗户上全是水。", 2.6)
        else:
            mode = "snow"
            if getattr(self, "rain", None) is not None:
                self.rain.stop()
            fx = getattr(self, "_fx", None)
            if fx not in (None, False):
                try:
                    fx.stop()
                except Exception:
                    pass
            self._wx().start()
            self.raise_()
            if not quiet:
                self.say("下雪了，慢慢看。", 2.6)
        self.cfg["weather"] = mode
        if manual:
            self._pending_weather = None
        save_cfg(self.cfg)

    def set_weather_auto(self, checked=False):
        self.cfg["weather_auto"] = bool(checked)
        save_cfg(self.cfg)
        if checked:
            self._weather_refresh(force_city=True)
        else:
            self._pending_weather = None

    def _auto_city(self, force=False):
        """总是按本机出口 IP 实时定位天气（本机天气），失败才回退缓存城市。"""
        city, src = detect_ip_city()
        if city:
            return city, src
        cached = _clean_city(self.cfg.get("weather_city_auto", ""))
        return cached, "cache"          # 探测失败就沿用上次的结果，别把城市丢了

    def _weather_refresh(self, force_city=False):
        """后台抓一次本地天气：先定位城市，再按城市名去 wttr.in 查。"""
        def work():
            try:
                city, src = self._auto_city(force_city)
                url = "https://wttr.in/%s?format=j1&lang=zh" % (
                    requests.utils.quote(city) if city else "")
                r = requests.get(url, timeout=8,
                                 headers={"User-Agent": "Mozilla/5.0"})
                j = r.json()
                cur = (j.get("current_condition") or [{}])[0]
                area = (j.get("nearest_area") or [{}])[0]

                where = " ".join(p for p in (_wx_val(area.get("areaName")),
                                             _wx_val(area.get("region"))) if p)
                en = _wx_val(cur.get("weatherDesc"))
                zh = cur.get("lang_zh") or cur.get("weatherDesc") or [{}]
                desc = _weather_zh((zh[0] or {}).get("value", "") if zh else "")
                code = str(cur.get("weatherCode", ""))
                # 中英混着判，desc 已经转中文，英文原词也留着兜底
                low = (desc + " " + en + " " + code).lower()
                kind = None
                if any(k in low for k in ("雪", "snow", "sleet", "blizzard", "326", "329", "332")):
                    kind = "snow"
                elif any(k in low for k in ("雨", "rain", "drizzle", "shower", "thunder")):
                    kind = "rain"
                self._pending_weather = {"kind": kind, "text": desc,
                                         "temp": cur.get("temp_C", ""), "where": where,
                                         # area 用定位到的中文城市，别再存英文音译
                                         "area": city or _clean_city(_wx_val(area.get("areaName"))),
                                         "src": src}
            except Exception:
                self._pending_weather = {"kind": None, "text": "", "temp": ""}
        threading.Thread(target=work, daemon=True).start()

    def _apply_fetched(self, d):
        self._weather_at = time.time()
        if not getattr(self, "_restored", False):
            return                      # 还没恢复用户设置，先别应用实时天气
        kind = (d or {}).get("kind")
        desc = (d or {}).get("text") or ""
        self._weather_desc = desc
        self._weather_where = (d or {}).get("where") or ""
        self._weather_temp = (d or {}).get("temp") or ""
        # 只有 IP 自动定位这一条路：把定到的中文城市记下来，6 小时内不再重探，
        # 之后每次刷新直接按城市名查天气，比让 wttr 自己按 IP 猜准得多
        area = _clean_city((d or {}).get("area"))
        src = str((d or {}).get("src") or "")
        if area and src and src != "cache":
            self.cfg["weather_city_auto"] = area
            self.cfg["weather_auto_at"] = time.time()
            self.cfg["weather_auto_src"] = src
            try:
                save_cfg(self.cfg)
            except Exception:
                pass
        # 手动选过天气时 weather_auto 会被关掉，这里就完全不动。
        if not self.cfg.get("weather_auto", True):
            return
        cur = self.cfg.get("weather")
        active = ("snow", "rain", "petal", "leaf", "firefly", "meteor", "firework")
        if kind in ("snow", "rain"):
            if cur != kind:
                self.weather_apply(kind, quiet=True)
                self.say(random.choice(WEATHER_LINES[kind]), 3.4)
        elif cur in active:
            season = self._season_fx()
            if season and cur != season:
                self.weather_apply(season, quiet=True)
            elif not season:
                self.weather_apply("off", quiet=True)
                if desc:
                    self.say("外面%s了，雪先停一停。" % desc, 3.0)

    def _hello_by_time(self):
        if not self.bubble_text:
            self.say(random.choice(PROACTIVE[time_bucket()]), 3.0)

    def weather_refresh_now(self):
        self.say("我看看外面什么天…", 2.0)
        self._weather_refresh(force_city=True)

    def weather_clear(self):
        if self.weather is not None:
            self.weather.clear_snow()
        self.say("雪扫干净了。", 2.2)

    def weather_clear_balls(self):
        if self.weather is not None:
            self.weather.clear_balls()
        self.say("雪球都收了。", 2.0)

    def weather_build_snowman(self, _checked=False):
        # 堆雪人要有雪：当前不是下雪就先切过去，再在地面雪堆上叠三颗球
        if str(self.cfg.get("weather", "snow")) != "snow":
            self.weather_apply("snow", quiet=True, manual=True)
        if self._wx().build_snowman():
            self.say("给你堆了个雪人，帽子围巾都齐了。", 3.0)

    def ask_scale(self):
        try:
            vmax = round(self.max_scale(), 2)
            v, ok = QInputDialog.getDouble(self, "角色大小", "缩放倍数（0.4 – %.2f）" % vmax,
                                           self.scale, 0.4, vmax, 2)
        except Exception:
            return
        if ok:
            self.set_scale(v)

    def open_history(self, *_a):
        try:
            import syspanel
            dlg = syspanel.HistoryDialog(self)
            dlg.exec()
        except Exception as e:
            self.say("历史打不开：%s" % e, 5)

    def open_cyber(self, *_a):
        """打开赛博空间面板（010101 接入动画 + 本机/局域网/拓扑）。"""
        try:
            import cyber_panel
            if getattr(self, "_cyber", None) is None or not self._cyber.isVisible():
                self._cyber = cyber_panel.CyberPanel(None)
            self._cyber.show()
            self._cyber.raise_()
            self._cyber.activateWindow()
            self.say("正在接入本地网络节点…", 3)
        except Exception as e:
            self.say("赛博空间启动失败：%s" % e, 5)

    def open_toolbox(self, *_a, section="", prefill=None):
        """M3：打开工具箱面板（隐写 / 编码 / 文件 / 审计）。"""
        try:
            from toolkit.ui import open_toolbox
            open_toolbox(self, section=section, prefill=prefill)
            self.say("工具箱已打开。", 2.5)
        except Exception as e:
            self.say("工具箱启动失败：%s" % e, 5)

    def open_knowledge(self, *_a, query=""):
        """M4：打开知识库面板（检索 / 编辑 / 关联 / 复习 / 导入导出）。"""
        try:
            from toolkit.ui import open_knowledge
            open_knowledge(self, query=query)
            self.say("知识库已打开。", 2.5)
        except Exception as e:
            self.say("知识库启动失败：%s" % e, 5)

    def _toolkit_route(self, text):
        """关键词直通：查端口 / 安全中心 / 工具箱 / base64 xxx / 藏文件 / 提取 / 检测。

        返回 True 表示已处理，主程序不再走模型。任何异常都静默回退到原流程。
        """
        try:
            from toolkit import Router, build_registry, get_audit
            reg = build_registry()
            router = Router(reg)
            hit = router.route(text)
            if not hit:
                return False
            audit = get_audit()
            if hit.tool in ("check_ports", "security_center"):
                section = hit.params.get("section") or (
                    "ports" if hit.tool == "check_ports" else "overview")
                try:
                    from toolkit.ui import open_security_center
                    open_security_center(self, section)
                except Exception:
                    r = reg.call(hit.tool, hit.params, source="pet", audit=audit)
                    msg = r.data.get("message", "") if isinstance(r.data, dict) else str(r.data or "")
                    self.say(str(msg)[:90] or "已执行", 4)
                self.set_mood("happy", 2)
                return True
            if hit.tool == "toolbox":
                self.open_toolbox(section=hit.params.get("section", ""))
                self.set_mood("happy", 2)
                return True
            # M4：知识库关键词直通——执行后打开面板并定位，而不只回一句摘要
            if hit.tool.startswith("kb_"):
                return self._route_kb(hit, audit, reg)
            if hit.tool in ("stego_hide", "stego_extract", "stego_detect"):
                p = hit.params or {}
                need = ("carrier", "payload") if hit.tool == "stego_hide" else ("path",)
                if not all(str(p.get(k) or "").strip() for k in need):
                    # 没有给全参数：打开工具箱，能预填的就预填
                    pre = {}
                    if hit.tool == "stego_hide":
                        if p.get("carrier"):
                            pre["carrier"] = p["carrier"]
                        if p.get("payload"):
                            pre["payload"] = p["payload"]
                    elif p.get("path"):
                        pre["carrier"] = p["path"]
                    if p.get("password"):
                        pre["password"] = p["password"]
                    if p.get("method"):
                        pre["method"] = p["method"]
                    self.open_toolbox(section="stego", prefill=pre)
                    self.set_mood("happy", 2)
                    return True
                r = reg.call(hit.tool, p, confirm=True, source="pet", audit=audit,
                             ctx={"confirm": True})
                if r.ok:
                    msg = r.message or ""
                    self.say(("结果：" + str(msg))[:120] or "已完成", 5)
                else:
                    self.say("执行失败：" + str(r.message)[:90], 5)
                self.set_mood("happy", 2)
                return True
            r = router.execute(text, source="pet", audit=audit)
            if r.ok:
                msg = r.message or ""
                if isinstance(r.data, dict):
                    msg = str(r.data.get("result") or r.data.get("message") or msg)
                self.say(("结果：" + str(msg))[:120] or "已完成", 5)
            else:
                self.say("执行失败：" + str(r.message)[:90], 5)
            self.set_mood("happy", 2)
            return True
        except Exception:
            return False

    def _route_kb(self, hit, audit, reg):
        """kb_* 专用直通：执行工具 + 打开面板 / 定位条目 / 切复习视图。"""
        tool, params = hit.tool, hit.params or {}
        try:
            from toolkit.ui import open_knowledge
            if tool == "kb_open":
                open_knowledge(self, section=params.get("section", ""))
                self.say("知识库已打开。", 3)
            elif tool == "kb_add":
                r = reg.call(tool, params, source="pet", audit=audit)
                if not r.ok:
                    self.say("写入失败：" + str(r.message)[:90], 5)
                    return True
                eid = r.data.get("id") if isinstance(r.data, dict) else None
                open_knowledge(self, entry_id=eid)
                self.say("已记进知识库 #%s，面板里已定位。" % eid, 4)
            elif tool == "kb_search":
                r = reg.call(tool, params, source="pet", audit=audit)
                rows = r.data.get("items", []) if isinstance(r.data, dict) else []
                open_knowledge(self, query=params.get("query", ""))
                self.say("找到 %d 条知识，面板里已列出。" % len(rows), 4)
            elif tool == "kb_due":
                r = reg.call(tool, params, source="pet", audit=audit)
                cnt = r.data.get("count", 0) if isinstance(r.data, dict) else 0
                open_knowledge(self, section="due")
                self.say("有 %d 条待复习，面板里已筛选。" % cnt, 4)
            elif tool == "kb_review":
                r = reg.call(tool, params, source="pet", audit=audit)
                open_knowledge(self, entry_id=params.get("id", 0))
                self.say(str(r.message)[:90], 4)
            elif tool == "kb_stats":
                r = reg.call(tool, params, source="pet", audit=audit)
                open_knowledge(self)
                self.say(str(r.message)[:90], 4)
            else:
                open_knowledge(self)
        except Exception as e:
            self.say("知识库操作失败：%s" % e, 5)
        self.set_mood("happy", 2)
        return True

    def open_settings(self):
        dlg = SettingsDialog(self.cfg, self)
        if dlg.exec():
            self.cfg = dlg.result_cfg()
            self.persona = self.cfg.get("persona", "")
            self.cur["persona"] = self.persona
            save_chars(self.chars)
            save_cfg(self.cfg)
            if getattr(self, "panel", None) is not None:
                self.panel.set_persona_text(self.persona)
            self.probe_ai()
            self.say("设置好了。", 2.5)

    # ---------------- 输入 / 对话 ----------------
    @staticmethod
    def _aichat_running():
        """端口 8601 是否已在监听（aichat 服务是否已启动）。"""
        try:
            with socket.create_connection(("127.0.0.1", AICHAT_PORT), timeout=0.4):
                return True
        except OSError:
            return False

    def open_main_ui(self, *_a):
        """打开主界面 = 浏览器版对话（aichat / Streamlit）。

        若 aichat 服务未运行则先启动它，再打开浏览器；已运行则直接打开浏览器。
        """
        try:
            if not self._aichat_running():
                if not os.path.isdir(AICHAT_DIR):
                    self.say("找不到 aichat 目录：%s" % AICHAT_DIR, 6)
                    return
                python = AICHAT_PY if os.path.isfile(AICHAT_PY) else "python"
                args = [python, "-m", "streamlit", "run", "app.py",
                        "--server.port", str(AICHAT_PORT),
                        "--server.headless", "true",
                        "--browser.gatherUsageStats", "false"]
                creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                subprocess.Popen(args, cwd=AICHAT_DIR, creationflags=creationflags,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL)
                self.say("正在启动浏览器对话，稍候…", 4)
                self._aichat_wait = 0
                self._aichat_timer = QTimer(self)
                self._aichat_timer.timeout.connect(self._wait_aichat)
                self._aichat_timer.start(500)
            else:
                webbrowser.open(AICHAT_URL)
        except Exception as e:
            self.say("浏览器对话启动失败：%s" % e, 6)

    def _wait_aichat(self):
        """等待 aichat 服务就绪后打开浏览器（最多约 30 秒）。"""
        self._aichat_wait += 1
        if self._aichat_running():
            self._aichat_timer.stop()
            webbrowser.open(AICHAT_URL)
        elif self._aichat_wait >= 60:
            self._aichat_timer.stop()
            self.say("浏览器对话启动较慢，请手动打开 %s" % AICHAT_URL, 6)

    def open_input(self):
        self.input_bar.pop(self.frameGeometry(), focus=True)
        self._apply_mask()

    def input_rect(self):  # 兼容旧调用
        return self.input_bar.geometry()
        return QRect(8, HEAD_ZONE - 46, self.W - 16, 34)

    def eventFilter(self, obj, ev):
        from PySide6.QtCore import QEvent
        return super().eventFilter(obj, ev)

    def send_text(self, text):
        text = (text or "").strip()
        self.last_touch = time.time()
        if not text:
            return
        # 自然语言提醒：先本地解析，成功就不走模型
        if self.todo is not None:
            try:
                hit = self.todo.parse_and_add(text)
                if hit:
                    _label = hit.get("label") or ""
                    if _label:
                        self.say("好，%s，我记着了：%s" % (_label, hit.get("task", "")), 4.5)
                    else:
                        self.say("记到待办里了：%s" % hit.get("task", ""), 4.0)
                    self.set_mood("happy", 3)
                    self._sync_panel()
                    return
            except Exception:
                pass
        # 工具箱关键词直通（无 AI / 无外网也可用）
        if self._toolkit_route(text):
            return
        if self.busy:
            self.say('等我说完这句。', 2.5)
            return
        self._last_user_text = text
        if not self.base:
            self.probe_ai()
        if not self.base:
            self.say("还没连上模型。右键 → 设置，填一下服务地址。", 6)
            return
        # 关键词兜底：本地模型若不支持 function calling，也让她能回答本机/网络问题
        tool_hint = None
        try:
            import netguard_tools
            hit = netguard_tools.match_keywords(text)
            if hit:
                tool_hint = (hit[0], netguard_tools.call_tool(hit[0], hit[1]))
        except Exception:
            pass

        msgs = [{"role": "system", "content": self.persona or self.cfg.get("persona", "")}]
        if self.memory is not None and self.cfg.get("memory_on", True):
            try:
                blk = self.memory.prompt_block(text, recent=6)
                if blk:
                    msgs.append({"role": "system", "content": blk})
            except Exception:
                pass
        if tool_hint:
            msgs.append({"role": "system", "content":
                         "【实时系统数据 · 回答时请据此作答，不要在用户没问时主动透露】\n"
                         + tool_hint[1]})
        # 她“看”一眼你此刻的屏幕：只在非隐私窗口时，附一句当前前台窗口给她参考
        try:
            import pet_companion as _pc
            import pet_scene as _ps
            _fg = _ps._foreground_info() or {}
            _p = (_fg.get("proc") or "").strip()
            _t = " ".join((_fg.get("title") or "").split())[:100]
            if (_p and _t and _p.lower() not in _pc.IGNORE_PROCS
                    and not _p.lower().startswith("python")
                    and not _pc._is_sensitive(_p, _t)):
                msgs.append({"role": "system", "content":
                             "【他现在的屏幕】前台程序 %s，窗口标题「%s」。"
                             "只在你自然的时候顺带提一句，不要硬提，也别念英文进程名。"
                             % (_p[:40], _t)})
        except Exception:
            pass
        msgs += self.history[-6:]
        msgs.append({"role": "user", "content": text})
        self.history.append({"role": "user", "content": text})
        add_history("我", text)
        save_session(self.history)
        self.busy = True
        self.set_mood("normal")
        self.say("……正在接入本地节点…" if tool_hint else "……", 40)
        self.thread = ChatWorker(self.base, self.model, self.cfg.get("api_key", ""), msgs,
                                 self, use_tools=True)
        self.thread.done.connect(self.on_reply)
        self.thread.fail.connect(lambda m: self._on_fail_with_hint(m, tool_hint))
        self.thread.tool_used.connect(lambda n: self.say("[TOOL] " + n + " 已调用", 2.0))
        # 线程跑完自动释放，避免每次聊天都新建一个 QThread 对象累积
        self.thread.finished.connect(self.thread.deleteLater)
        self.thread.start()

    def _on_fail_with_hint(self, msg, tool_hint):
        # 模型不可用但抓到了实时数据：直接把数据念给用户
        if tool_hint and tool_hint[1]:
            self.busy = False
            self.say(tool_hint[1], max(8.0, min(20.0, len(tool_hint[1]) * 0.09)))
            self.history.append({"role": "assistant", "content": tool_hint[1]})
            add_history((self.cur or {}).get("name", "sollus"), tool_hint[1])
            save_session(self.history)
        else:
            self.on_fail(msg)

    def on_fail(self, msg):
        self.busy = False
        self.set_mood("normal", 6)
        self.say(msg, 6)
        self.show_sticker("speechless", 4.0)

    def on_reply(self, txt):
        self.busy = False
        last_user = ""
        for _m in reversed(self.history):
            if _m.get("role") == "user":
                last_user = _m.get("content", "")
                break
        # 情绪来源：优先她自己这句话，其次看这句是在回什么（更跟得上语境）
        m = mood_of(txt) or mood_of(last_user)
        if m and m in self._form_moods():
            self.set_mood(m, 5.0)
        else:
            self.set_mood("normal")
        self.history.append({"role": "assistant", "content": txt})
        add_history((self.cur or {}).get("name", "sollus"), txt)
        self.history = self.history[-8:]
        save_session(self.history)
        if self.memory is not None and self.cfg.get("memory_on", True):
            try:
                self.memory.add_from_text(getattr(self, "_last_user_text", ""))
            except Exception:
                pass
        self.say(txt, max(4.0, min(16.0, len(txt) * 0.12 + 3)))
        # 桌宠被藏起来时气泡看不见，补一条系统通知（输入条聊天不算）
        try:
            if not self.isVisible():
                self._toast((self.cur or {}).get("name", "sollus"), txt, timeout=6000)
        except Exception:
            pass
        name = pick_emoji(txt) or pick_emoji(last_user)
        if name is None and random.random() < 0.18:
            name = random.choice(("cute", "speechless"))
        if name:
            QTimer.singleShot(random.randint(500, 900), lambda n=name: self.show_sticker(n))

    def say(self, txt, secs=4.0):
        # 她说出口的网络风险 / 安全警告 → 归档到安全消息日志（普通聊天不记）
        try:
            import security_messages
            security_messages.record_speech(txt)
        except Exception:
            pass
        self.bubble_text = txt
        self.typed = 0
        self.bubble_until = time.time() + secs + len(txt) * 0.02
        self._apply_mask()


    # ---------------- 表情包 ----------------
    def _sticker_pix(self, name):
        pm = self._sticker_cache.get(name)
        if pm is None:
            path = os.path.join(ASSETS, "emoji", name + ".png")
            raw = QPixmap(path)
            if raw.isNull():
                return None
            w = min(176, raw.width())
            pm = raw.scaledToWidth(w, Qt.SmoothTransformation)
            self._sticker_cache[name] = pm
        return pm

    def show_sticker(self, name, secs=3.2):
        pm = self._sticker_pix(name)
        if pm is None:
            return
        self.sticker.show_pixmap(pm)
        self.sticker_until = time.time() + secs
        mood_map = {"cute": "happy", "serious": "angry"}
        md = mood_map.get(name)
        if md:
            self.set_mood(md, secs)
        self._place_sticker()

    def _place_sticker(self):
        if not self.sticker.isVisible():
            return
        sw, sh = self.sticker.width(), self.sticker.height()
        head_y = self.y() + HEAD_ZONE + int(self.pm.height() * 0.10)
        x = self.x() - sw - 6
        if x < 8:
            x = self.x() + self.W + 6
        y = head_y - sh // 2
        scr = QApplication.primaryScreen().availableGeometry()
        x = max(scr.left() + 4, min(x, scr.right() - sw - 4))
        y = max(scr.top() + 4, min(y, scr.bottom() - sh - 4))
        self.sticker.move(int(x), int(y))

    # ---------------- 粒子 ----------------
    def spawn_hearts(self, p, n=6):
        for _ in range(n):
            self.hearts.append({
                "x": p.x() + random.uniform(-14, 14), "y": p.y() + random.uniform(-8, 8),
                "vx": random.uniform(-0.6, 0.6), "vy": random.uniform(-1.5, -0.6),
                "life": 1.0, "s": random.uniform(3, 6),
            })

    # ---------------- 帧循环 ----------------
    def _sync_panel(self):
        if self.panel is not None:
            try:
                self.panel.pet_state = self.probe_state
                self.panel.cfg = self.cfg
                desc = getattr(self, "_weather_desc", "") or ""
                tmp = getattr(self, "_weather_temp", "") or ""
                self.panel.weather_text = ("%s %s°C" % (desc, tmp)).strip() if desc else ""
                self.panel.weather_auto_city = str(self.cfg.get("weather_city_auto", "") or "")
                if self.is_dnd():
                    info = self._scene_info or {}
                    proc = info.get("proc") or ""
                    self.panel.scene_text = "勿扰中" + (("（%s）" % proc) if proc else "")
                else:
                    self.panel.scene_text = ""
                self.panel._refresh_wx_label()
            except Exception:
                pass

    def _check_quit(self):
        try:
            if os.path.exists(QUIT_FLAG):
                os.remove(QUIT_FLAG)
                QApplication.instance().quit()
        except Exception:
            pass

    def tick(self):
        if getattr(self, "_pending_weather", False) not in (None, False):
            w = self._pending_weather
            self._pending_weather = None
            self._apply_fetched(w)
        now = time.time()
        dt = 1 / 20

        for h in self.hearts[:]:
            h["x"] += h["vx"]
            h["y"] += h["vy"]
            h["vy"] += dt * 0.5
            h["life"] -= dt * 0.9
            if h["life"] <= 0:
                self.hearts.remove(h)

        if self.snow_on:
            for f in self.snow:
                f.y += f.s * dt
                f.p += dt * 0.8
                f.x += math.sin(f.p) * 0.35 + 0.12
                if f.y > self.H + 4:
                    f.reset(self.W, self.H)

        if now - self._weather_at > 1800:
            self._weather_at = now
            self._weather_refresh()

        # 到点提醒（来自待办 / 自然语言「X 点提醒我」）
        if self.todo is not None and now - self._last_todo_chk > 1.0:
            self._last_todo_chk = now
            try:
                for it in self.todo.check_due(now):
                    self.notify_user("到点了：%s" % it.get("t", ""),
                                     title="sollus提醒", secs=6.0, ignore_dnd=True)
                    self.set_mood("happy", 4.0)
                    self._sync_panel()
            except Exception:
                pass

        if (now > self.next_talk and not self.busy and not self.bubble_text
                and not self.is_dnd()
                and not self.sticker.isVisible() and now - self.last_touch > 120):
            self.next_talk = now + random.uniform(180, 420)
            self.say(random.choice(PROACTIVE[time_bucket()]), 3.6)

        if self.mood_until and now > self.mood_until:
            self.set_mood("normal")

        if self.bubble_text:
            if self.typed < len(self.bubble_text):
                self.typed = min(len(self.bubble_text), self.typed + 2)
            if now > self.bubble_until:
                self.bubble_text = ""
                self._apply_mask()

        # 表情包：到期收起；闲着的时候自己冒一张
        try:
            bar = self.input_bar
            if (bar.isVisible() and not bar.edit.hasFocus() and not bar.edit.text().strip()
                    and now - getattr(bar, "shown_at", 0) > 30):
                bar.hide()
        except Exception:
            pass

        if self._fade_prev is not None and now - self._fade_t0 > self._fade_dur:
            self._fade_prev = None
        if self.sticker.isVisible() and now > self.sticker_until:
            self.sticker.hide_soft()
        if (not self.busy and not self.sticker.isVisible() and now > self.next_auto
                and now > self.bubble_until and not self.is_dnd()):
            self.show_sticker(random.choice(("cute", "speechless", "serious")), 3.0)
            self.next_auto = now + random.uniform(10, 15)

        if self.form == "puppet":
            pu = self._puppet_obj()
            if pu is not None:
                try:
                    pu.set_mood(self.mood)
                    if now >= getattr(self, "_look_freeze", 0.0) and now - getattr(self, "_look_at", 0.0) > 0.1:
                        self._look_at = now
                        cur = QCursor.pos()
                        c = self.mapFromGlobal(cur)
                        cx = self.spr_x + self.pm.width() * 0.5
                        cy = HEAD_ZONE + self.pm.height() * 0.30
                        pu.look = ((c.x() - cx) / max(1.0, self.W * 0.5),
                                   (c.y() - cy) / max(1.0, self.H * 0.5))
                    pu.mouth = 1.2 if (self.bubble_text and self.typed < len(self.bubble_text)) else 0.0
                except Exception:
                    pass

        # 没东西在动就别重绘：满屏「闪」有一半是它在 30fps 空转
        if (self.hearts or self.snow_on or self._fade_prev is not None
                or self.jelly_t0 or self.form == "puppet"
                or (self.bubble_text and self.typed < len(self.bubble_text))):
            self.update()

    # ---------------- 绘制 ----------------
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        cx = self.W / 2

        # 地面阴影：只依赖尺寸，缓存渐变对象，避免 30fps 每帧重建
        # （之前还有一团身后暖光 glow，在透明/浅色背景上会显出一大块黄色底，已去掉）
        gc = self.__dict__.setdefault("_grad_cache", {})
        gkey = (self.W, self.feet_y)
        sh = gc.get(gkey)
        if sh is None:
            sh = QRadialGradient(QPointF(cx, self.feet_y), 78)
            sh.setColorAt(0, QColor(0, 0, 0, 100))
            sh.setColorAt(1, QColor(0, 0, 0, 0))
            if len(gc) > 8:
                gc.clear()
            gc[gkey] = sh
        p.setPen(Qt.NoPen)
        p.setBrush(sh)
        p.drawEllipse(QPointF(cx, self.feet_y), self.pm.width() * 0.5, 16)

        # 立绘 / Q 版（点击时 Q 弹；换情绪时交叉淡入）
        sx, sy = self.jelly_scale()
        tilt = self.jelly_tilt()
        k = 1.0
        if self._fade_prev is not None:
            k = (time.time() - self._fade_t0) / max(0.01, self._fade_dur)
            k = max(0.0, min(1.0, k))
        p.save()
        if abs(sx - 1) > 0.002 or abs(sy - 1) > 0.002 or abs(tilt) > 0.01:
            p.translate(cx, self.feet_y)
            p.rotate(tilt)
            p.scale(sx, sy)
            p.translate(-cx, -self.feet_y)
        if self._fade_prev is not None and k < 1.0:
            p.setOpacity(1.0 - k)
            dx = (self.pm.width() - self._fade_prev.width()) // 2
            p.drawPixmap(self.spr_x + dx, HEAD_ZONE, self._fade_prev)
            p.setOpacity(k)
        if self.form == "puppet":
            pu = self._puppet_obj()
            if pu is not None:
                pu.draw(p, QRectF(self.spr_x, HEAD_ZONE, self.pm.width(), self.pm.height()))
            else:
                p.drawPixmap(self.spr_x, HEAD_ZONE, self.pm)
        else:
            p.drawPixmap(self.spr_x, HEAD_ZONE, self.pm)
        p.restore()

        # 雪花（落在人物范围内）
        if self.snow_on:
            p.setPen(Qt.NoPen)
            for f in self.snow:
                p.setBrush(QColor(236, 244, 255, int(f.a * 185)))
                p.drawEllipse(QPointF(f.x, f.y), f.r, f.r)

        # 爱心
        for h in self.hearts:
            p.setBrush(QColor(255, 120, 150, int(200 * h["life"])))
            p.setPen(Qt.NoPen)
            self._heart(p, QPointF(h["x"], h["y"]), h["s"])

        # 气泡
        if self.bubble_text:
            self._bubble(p, self.bubble_text[: self.typed])

        p.end()

    def _heart(self, p, c, s):
        path = QPainterPath()
        path.moveTo(c.x(), c.y() + s * 0.7)
        path.cubicTo(c.x() - s * 1.6, c.y() - s * 0.4, c.x() - s * 0.5, c.y() - s * 1.3, c.x(), c.y() - s * 0.4)
        path.cubicTo(c.x() + s * 0.5, c.y() - s * 1.3, c.x() + s * 1.6, c.y() - s * 0.4, c.x(), c.y() + s * 0.7)
        p.drawPath(path)

    def _bubble(self, p, text):
        if not text:
            return
        f = self.__dict__.get("_bubble_font")
        if f is None:
            f = self._bubble_font = QFont("Microsoft YaHei", 10)
        p.setFont(f)
        fm = p.fontMetrics()
        max_w = self.W - 8

        lines, cur = [], ""
        for ch in text.replace("\n", " "):
            if fm.horizontalAdvance(cur + ch) > max_w - 24:
                lines.append(cur)
                cur = ch
            else:
                cur += ch
            if len(lines) >= 6:
                break
        if cur and len(lines) < 6:
            lines.append(cur)
        if len(lines) >= 6 and len("".join(lines)) < len(text):
            lines[-1] = lines[-1][:-2] + "…"

        lh = fm.height()
        bw = max(60, min(max_w, max(fm.horizontalAdvance(s) for s in lines) + 24))
        bh = lh * len(lines) + 18
        bx = (self.W - bw) / 2
        by = max(2, HEAD_ZONE - bh - 10)

        path = QPainterPath()
        path.addRoundedRect(QRectF(bx, by, bw, bh), 10, 10)
        tail = QPainterPath()
        tail.moveTo(self.W / 2 - 7, by + bh - 2)
        tail.lineTo(self.W / 2 + 7, by + bh - 2)
        tail.lineTo(self.W / 2, by + bh + 10)
        tail.closeSubpath()
        path = path.united(tail)

        try:
            from toolkit.ui import theme as _ui_theme
            _gothic_bubble = _ui_theme.active_theme() == "white_gothic"
        except Exception:
            _gothic_bubble = False
        if _gothic_bubble:
            p.setPen(QPen(QColor(150, 118, 60, 200), 1.2))
            p.setBrush(QColor(251, 247, 239, 246))
            p.drawPath(path)
            # 酒红内细线 + 两粒金点（和网站上白哥特卡片的双线角饰呼应）
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(122, 31, 43, 75), 1.0))
            p.drawRoundedRect(QRectF(bx + 3.2, by + 3.2, bw - 6.4, bh - 6.4), 8, 8)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(178, 140, 86, 220))
            p.drawEllipse(QPointF(bx + 9.5, by + 9.5), 1.6, 1.6)
            p.drawEllipse(QPointF(bx + bw - 9.5, by + bh - 9.5), 1.6, 1.6)
            p.setPen(QColor(43, 36, 32))
        else:
            p.setPen(QPen(QColor(226, 196, 142, 130), 1.2))
            p.setBrush(QColor(16, 20, 28, 232))
            p.drawPath(path)
            p.setPen(QColor(245, 233, 215))
        p.drawText(QRectF(bx + 11, by + 9, bw - 22, bh - 18),
                   Qt.TextWordWrap | Qt.AlignLeft | Qt.AlignVCenter, "\n".join(lines))

        self.bubble_box = QRect(int(bx), int(by), int(bw), int(bh + 10))


def snapshot(path):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication(sys.argv)
    _load_font()
    w = Pet()
    w.bubble_text = "在呢，外面下雪了。"
    w.typed = len(w.bubble_text)
    w.bubble_until = time.time() + 60
    for _ in range(20):
        w.tick()
    pm = w.grab()
    pm.save(path)
    print("saved", path, pm.size())


def _alive(pid):
    try:
        import subprocess
        # 中文 Windows 的 tasklist 输出是 GBK，text=True 用 UTF-8 解码会抛
        # UnicodeDecodeError（单实例判断失效，桌宠启动即退出）。直接按字节找 PID。
        out = subprocess.run(["tasklist", "/FI", "PID eq %d" % pid],
                             capture_output=True).stdout
        return str(pid).encode("ascii") in out
    except Exception:
        return False


def _single_instance():
    """已有实例在跑就返回 False（并把它提示出来）。"""
    if os.path.exists(LOCK_PATH):
        try:
            old = int(open(LOCK_PATH, encoding="utf-8").read().strip() or 0)
        except Exception:
            old = 0
        if old and old != os.getpid() and _alive(old):
            return False
    with open(LOCK_PATH, "w", encoding="utf-8") as f:
        f.write(str(os.getpid()))
    return True


def app_icon():
    """程序图标（设置窗口 / 任务栏 / 托盘通用）：assets/icon.png。"""
    for p in (os.path.join(ASSETS, "icon.png"),
              os.path.join(ASSETS, "stand", "normal.png")):
        if os.path.exists(p):
            pm = QPixmap(p)
            if not pm.isNull():
                return QIcon(pm)
    return QIcon()


def _tray(app, w):
    # 以前这里直接加载 q/normal.png（5120×7680、26MB），建托盘要卡一下，换小图标
    icon = app_icon()
    if icon.isNull():
        icon = app.style().standardIcon(app.style().StandardPixmap.SP_ComputerIcon)
    tray = QSystemTrayIcon(icon, app)
    tray.setToolTip("sollus · 桌面伙伴")
    menu = RoseMenu()
    act_show = menu.addAction("显示她")
    act_hide = menu.addAction("藏起来")
    menu.addSeparator()
    act_cyber = menu.addAction("◈ 赛博空间（本机/网络）")
    act_set = menu.addAction("设置…")
    menu.addSeparator()
    act_quit = menu.addAction("退出")
    act_show.triggered.connect(w.float_up)
    act_hide.triggered.connect(w.hide)
    act_cyber.triggered.connect(w.open_cyber)
    act_set.triggered.connect(w.open_settings)
    act_quit.triggered.connect(app.quit)
    tray.setContextMenu(menu)
    tray.activated.connect(
        lambda why: w.float_up() if why == QSystemTrayIcon.Trigger else None)
    # 点系统通知就把她叫回前台（之前只弹通知，点了没反应）
    tray.messageClicked.connect(w.float_up)
    tray.show()
    return tray


def main():
    if "--quit" in sys.argv:
        try:
            open(QUIT_FLAG, "w", encoding="utf-8").write("1")
        except Exception:
            pass
        print("已通知正在运行的sollus退出（她会自己摘掉托盘图标）。")
        return

    app = QApplication(sys.argv)
    app.setWindowIcon(app_icon())
    _load_font()
    app.setQuitOnLastWindowClosed(False)

    if not _single_instance():
        QMessageBox.information(None, "sollus已经在跑",
                                "她已经在你桌面右下角了（托盘里也有图标）。\n"
                                "找不到就点托盘里的「显示她」；要关就右键她 → 退出，或托盘 → 退出。\n\n"
                                "如果托盘里看到好几个一样的小头像：那是以前进程被强杀留下的死图标，"
                                "鼠标从上面扫一遍就会消失。")
        return

    tray = None
    try:
        w = Pet()
        w.show()
        tray = app._tray = _tray(app, w)      # 防止被回收

        def _clean_exit(*_a):
            """退出前先把托盘图标摘掉，否则 Explorer 会留一个死图标。"""
            try:
                tray.hide()
                tray.setVisible(False)
            except Exception:
                pass

        app.aboutToQuit.connect(_clean_exit)
        atexit.register(_clean_exit)
        for _sig in (signal.SIGTERM, signal.SIGINT):
            try:
                signal.signal(_sig, lambda *a: app.quit())
            except Exception:
                pass
        code = app.exec()
    except Exception:
        import traceback
        tb = traceback.format_exc()
        try:
            with open(LOG_PATH, "w", encoding="utf-8") as f:
                f.write(tb)
        except Exception:
            pass
        box = QMessageBox()
        box.setWindowTitle("sollus启动失败")
        box.setText("启动时出错了，详情写进了 pet_error.log：")
        box.setDetailedText(tb)
        box.exec()
        code = 1
    finally:
        try:
            if getattr(w, "hotkeys", None) is not None:
                w.hotkeys.stop()
        except Exception:
            pass
        try:
            if getattr(w, "scene", None) is not None:
                w.scene.stop()
        except Exception:
            pass
        try:
            if getattr(w, "clip_watcher", None) is not None:
                w.clip_watcher.stop()
        except Exception:
            pass
        try:
            if getattr(w, "thread", None) is not None and w.thread.isRunning():
                w.thread.wait(800)
        except Exception:
            pass
        try:
            if getattr(w, "panel", None) is not None:
                w.panel.close()
        except Exception:
            pass
        try:
            if tray is not None:
                tray.hide()
                tray.setVisible(False)
        except Exception:
            pass
        try:
            os.remove(LOCK_PATH)
        except Exception:
            pass
    sys.exit(code)


if __name__ == "__main__":
    if "--shot" in sys.argv:
        snapshot(sys.argv[sys.argv.index("--shot") + 1])
    else:
        main()
