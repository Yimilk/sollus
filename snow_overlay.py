# -*- coding: utf-8 -*-
"""全屏飘雪 + 积雪 + 堆雪球 / 堆雪人（无「模式」，鼠标靠近就能玩）。

设计要点
--------
* 雪：慢、分层、边落边长大（小 → 大），横向随风轻摆；
* 积：落在每层窗口上沿 / 任务栏，从零开始慢慢堆积，画成边缘清晰的雪脊，会往低处流；
* 散：会话框一移动，原先那堆积雪就在旧位置解散成雪花向下飘落，新位置重新慢慢积；
* 玩：鼠标靠近雪或雪球时这一层才接管鼠标，其余时间完全穿透；
* 球：按住拖动直接滚雪球，松手受重力落下，可以一个叠一个——为了堆雪人；
* 人：菜单「堆个雪人」一键在地面雪堆上叠好三颗球（帽子 / 围巾 / 笑脸）。
"""

import math
import os
import random
import time

import ctypes
from ctypes import wintypes

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (QColor, QCursor, QLinearGradient, QPainter, QPen,
                           QPainterPath, QRadialGradient)
from PySide6.QtWidgets import QApplication, QMenu, QWidget

CELL = 6             # 积雪按 6px 一格（细一点，边缘更顺）
MAX_DEPTH = 24       # 雪脊最厚
DEPOSIT = 0.055      # 一片雪落下来积多厚（很小 → 积得很慢）
FLAKES = 900
GRAVITY = 1250.0
GROUND_MAX = 22.0    # 地面积雪最大厚度（明显但不过分）
GROUND_INIT = 0.0    # 一开始是空的：积雪一定是慢慢形成的，不能凭空冒出来
GROUND_GROW = 0.030  # 一片雪落地给地面加多厚（约 20 秒长到看得见的一层）
WIN_DEPOSIT_MUL = 1.8  # 窗口上沿积雪速率倍率：慢慢隆起，十几秒才成型
WIN_CAP = 15.0         # 窗口上沿雪脊最大高度
RECT_INTERVAL = 0.18   # 平台刷新间隔（越短窗口移动越跟手）
SMOOTH_K = 12.0        # 雪脊位置逐帧插值速度（越大越跟手，越小越柔）
DIFFUSE = 3.0          # 雪面每帧扩散系数（连续抹平，不出突刺）
SHED_MAX = 420         # 解散雪花总量上限（防止疯狂开关窗口时粒子爆炸）

user32 = ctypes.windll.user32


def _smooth_path(pts):
    """把一串采样点连成连续切线的平滑曲线（二次贝塞尔走中点），
    避免折线那种一格一棱的锯齿感 —— 雪面才真正圆润顺滑。"""
    if len(pts) < 3:
        path = QPainterPath(pts[0])
        for pt in pts[1:]:
            path.lineTo(pt)
        return path
    path = QPainterPath(pts[0])
    for i in range(1, len(pts) - 1):
        mid = QPointF((pts[i].x() + pts[i + 1].x()) * 0.5,
                      (pts[i].y() + pts[i + 1].y()) * 0.5)
        path.quadTo(pts[i], mid)
    path.lineTo(pts[-1])
    return path

# ---------------------------------------------------------------- 贴到桌面
def _find_workerw():
    """找到壁纸后面那层 WorkerW（拿不到就返回 0）。"""
    u = ctypes.windll.user32
    res = ctypes.c_ulong()

    progman = u.FindWindowW("Progman", None)
    if progman:
        # 让 Explorer 把 WorkerW 生出来
        u.SendMessageTimeoutW(progman, 0x052C, 0xD, 0, 0, 1000, ctypes.byref(res))
        u.SendMessageTimeoutW(progman, 0x052C, 0, 0, 0, 1000, ctypes.byref(res))

    found = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def cb(hwnd, lp):
        cls = ctypes.create_unicode_buffer(64)
        u.GetClassNameW(hwnd, cls, 64)
        if cls.value != "WorkerW":
            return True
        if u.FindWindowExW(hwnd, None, "SHELLDLL_DefView", None):
            return True
        found.append(hwnd)
        return False

    u.EnumWindows(cb, 0)
    return found[0] if found else 0



_WIN_RECTS = []          # [(l, t, r, b), …] 逻辑像素，给绘制裁剪用



def _visible_region(w, h):
    """整屏减去所有窗口矩形：雪不会画到程序窗口上。"""
    from PySide6.QtGui import QRegion
    reg = QRegion(0, 0, int(w), int(h))
    for (l, t, r, b) in list(_WIN_RECTS):
        if r - l < 3 or b - t < 3:
            continue
        reg = reg.subtracted(QRegion(int(l), int(t), int(r - l), int(b - t)))
    return reg

def _ledge_exposed(hwnd, y, x1, x2, dpr):
    """窗口上沿是否真的露在最上层（没被别的窗口盖住）。
    被遮挡的窗口（例如开在后面/已被其他窗口盖住的「设置」）上沿不该画积水，
    否则就是一条悬在半空、下方却没有窗口的积水线。
    沿上沿取多点命中测试；只要有一点命中该窗口本身（或其同进程子窗口）就算暴露。
    WindowFromPoint 会穿透我们自己设了 TransparentForMouseEvents 的天气层。"""
    try:
        user32.WindowFromPoint.argtypes = [wintypes.POINT]
        user32.WindowFromPoint.restype = wintypes.HWND
        user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        user32.GetAncestor.restype = wintypes.HWND
    except Exception:
        pass
    span = x2 - x1
    if span <= 0:
        return False
    hpid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(hpid))
    for frac in (0.15, 0.5, 0.85):
        px = int((x1 + span * frac) * dpr)
        py = int((y + 6) * dpr)
        hit = user32.WindowFromPoint(wintypes.POINT(px, py))
        if not hit:
            continue
        root = user32.GetAncestor(hit, 2) or hit  # GA_ROOT
        if root == hwnd:
            return True
        # 命中同一进程的子/附属窗口也算这个窗口露出来了
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(root, ctypes.byref(pid))
        if pid.value and pid.value == hpid.value:
            return True
    return False


def _rects():
    """所有可见窗口的上边缘（平台 + 任务栏），坐标换算成 Qt 逻辑像素。
    返回 [(y, x1, x2, kind, hwnd)]，hwnd 用来跟踪窗口位移。"""
    out = []
    _WIN_RECTS.clear()
    try:
        dpr = QApplication.primaryScreen().devicePixelRatio() or 1.0
    except Exception:
        dpr = 1.0
    app_pid = os.getpid()

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        if user32.IsIconic(hwnd):          # 最小化的窗口不算平台，否则会在屏幕角落留下积水线
            return True
        r = wintypes.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(r)):
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == app_pid:
            return True
        w, h = (r.right - r.left) / dpr, (r.bottom - r.top) / dpr
        if w < 60:
            return True
        ex = user32.GetWindowLongW(hwnd, -20)
        if ex & 0x00000080 and w < 400:
            return True
        cls = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(hwnd, cls, 64)
        n = user32.GetWindowTextLengthW(hwnd)
        title = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, title, n + 1)
        if cls.value in ("Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Shell_TrayWndShadow"):
            if _ledge_exposed(hwnd, r.top / dpr, r.left / dpr, r.right / dpr, dpr):
                out.append((r.top / dpr, r.left / dpr, r.right / dpr, "taskbar", hwnd))
            return True
        if cls.value in ("Progman", "WorkerW", "Windows.UI.Core.CoreWindow"):
            return True
        # 标题为空的 UWP 框架壳窗口（开始菜单/锁屏容器，pid=explorer）：
        # 标记为可见但屏幕上没有内容，会在屏幕顶端留下一条悬空积水线，排除掉
        if cls.value == "ApplicationFrameWindow" and not title.value.strip():
            return True
        if h < 60:
            return True
        # 关键：被别的窗口盖住的上沿不算平台，避免悬空积水线
        if not _ledge_exposed(hwnd, r.top / dpr, r.left / dpr, r.right / dpr, dpr):
            return True
        out.append((r.top / dpr, r.left / dpr, r.right / dpr, cls.value, hwnd))
        _WIN_RECTS.append((r.left / dpr, r.top / dpr, r.right / dpr, r.bottom / dpr))
        return True

    user32.EnumWindows(cb, 0)
    scr = QApplication.primaryScreen().geometry()
    # 最大化窗口的上沿就是屏幕顶端（y≈0），也要算作能积雪的平台。
    out = [t for t in out if scr.top() - 1 <= t[0] < scr.bottom() - 2]
    # 去重：同一 y、区间几乎重合的，只留最宽的那条
    out.sort(key=lambda t: (t[0], -(t[2] - t[1])))
    uniq = []
    for t in out:
        if uniq and abs(uniq[-1][0] - t[0]) < 1.5 and t[1] >= uniq[-1][1] - 4 and t[2] <= uniq[-1][2] + 4:
            continue
        uniq.append(t)
    return uniq


def _taskbar_top():
    """任务栏上沿（Qt 逻辑像素）。

    地面积雪要贴着任务栏上沿铺，不能等「任务栏上沿露在最上层」才算平台：
    会话框底边常常压住任务栏，遮挡命中测试会把任务栏过滤掉，结果雪地基准
    掉到屏幕底、整条雪地都被任务栏盖住。这里直接读任务栏矩形。
    """
    try:
        hwnd = user32.FindWindowW("Shell_TrayWnd", None)
        if not hwnd or not user32.IsWindowVisible(hwnd):
            return None
        r = wintypes.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(r)):
            return None
        dpr = QApplication.primaryScreen().devicePixelRatio() or 1.0
        y = r.top / dpr
        scr = QApplication.primaryScreen().geometry()
        if y > scr.bottom() * 0.55:      # 只认贴在屏幕底部的任务栏
            return y
    except Exception:
        pass
    return None


class Flake:
    """一片雪：从很小开始，边落边长大；深度不同 → 远小近大，形成层次。"""
    __slots__ = ("x", "y", "r", "r0", "rmax", "vy", "phase", "sp", "amp", "a", "d", "cd")

    def __init__(self, w, h, first=False):
        self.reset(w, h, first)

    def reset(self, w, h, first=False):
        self.d = random.choice((0.3, 0.35, 0.45, 0.55, 0.7, 0.85, 1.0))
        self.r0 = (0.8 + random.random() * 0.7) * (0.7 + self.d * 0.55)
        self.rmax = self.r0 * (1.3 + random.random() * 0.4)
        self.r = self.r0 * (random.uniform(0.6, 1.0) if first else 0.6)
        self.x = random.uniform(-20, w + 20)
        self.y = random.uniform(-h * 0.35, h * 0.85) if first else random.uniform(-70, -4)
        self.vy = (14 + random.random() * 16) * (0.55 + self.d * 0.75)
        self.phase = random.uniform(0, 6.28)
        self.sp = random.uniform(0.35, 0.85)          # 摆动周期
        self.amp = (8 + random.random() * 20) * self.d
        self.a = 0.45 + self.d * 0.40
        self.cd = 0.0               # 刚积过雪的冷却，避免同一片雪在同一脊上反复计数


class ShedFlake:
    """积雪离开窗口后散开、向下飘落的一片雪。

    窗口关掉/移走时那堆雪不再凭空消失，而是从雪脊表面轻轻散开，
    受重力缓缓落下并淡出（画在置顶层，所以能飘过会话框上方）。
    """
    __slots__ = ("x", "y", "vx", "vy", "r", "a0", "life", "t", "phase")

    def __init__(self, x, y, amount):
        self.x = x + random.uniform(-CELL * 0.45, CELL * 0.45)
        self.y = y + random.uniform(-2.0, 2.0)
        self.vx = random.uniform(-26.0, 26.0)      # 轻轻向两侧散开，不是爆开
        self.vy = random.uniform(-16.0, 6.0)
        self.r = random.uniform(0.9, 2.1) * (0.85 + min(1.0, amount / 8.0))
        self.a0 = random.uniform(0.72, 1.0)
        self.life = random.uniform(1.2, 2.3)
        self.t = 0.0
        self.phase = random.uniform(0.0, 6.28)


class Ball:
    __slots__ = ("x", "y", "r", "vx", "vy", "held", "scoop", "img", "last_grow",
                 "hat", "scarf", "face", "resting")

    def __init__(self, x, y, r, held=False, scoop=False):
        self.x, self.y, self.r = x, y, r
        self.vx = self.vy = 0.0
        self.held = held
        self.scoop = scoop
        self.img = None            # 涂鸦（QImage，正方形）
        self.last_grow = 0.0
        self.hat = None            # 帽子：beanie / top / cap / santa / bucket
        self.scarf = None          # 围巾：red / green / long
        self.face = None           # 表情：smile / wow
        self.resting = False       # 已经落稳（在平台上或别的球顶上）


class SnowAccumLayer(QWidget):
    """积雪层：贴到桌面底层（WorkerW），在所有普通窗口下面 —— 不置顶。

    只画「窗口顶雪脊 + 地面雪地」。雪花和雪球仍画在置顶的 SnowOverlay 上，
    保证飘雪全屏可见、雪球可拖拽。绘制数据（cells / ground / ledges）从
    owner（SnowOverlay）读取，两层共用同一份状态。
    """
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setGeometry(QApplication.primaryScreen().geometry())

    def to_desktop(self):
        """把本层沉到所有普通程序窗口下面，不置顶、不激活。
        注意：不能用 SetParent 挂 WorkerW —— Qt 的半透明窗口挂上去后无法合成，
        内容不会显示。改成独立顶层窗口 + HWND_BOTTOM，Qt 正常合成、且在所有窗口之下。"""
        try:
            hwnd = int(self.winId())
            flags = 0x0001 | 0x0002 | 0x0010   # NOSIZE | NOMOVE | NOACTIVATE
            user32.SetWindowPos(hwnd, 1, 0, 0, 0, 0, flags)  # HWND_BOTTOM=1
        except Exception:
            pass

    def paintEvent(self, _):
        ov = self.owner
        if not ov.on:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        # 地面雪地 + 各平台上沿雪脊；都画在窗口下层，落进窗口内的部分会被窗口挡住
        ov._draw_ground(p, w, h)
        if ov._disp:
            for d in ov._disp.values():
                dy, dx1, dx2 = d["cur"]
                ov._draw_ridge(p, dy, dx1, dx2, d["key"])
        else:
            for (ly, x1, x2, kind) in ov.ledges:
                ov._draw_ridge(p, ly, x1, x2)
        p.end()


class SnowOverlay(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setGeometry(QApplication.primaryScreen().geometry())

        self.on = False
        self.flakes = []
        self.shed = []           # 从积雪解散出来、向下飘落的雪花
        self.ledges = []
        self._geo = {}
        self.cells = {}
        self.balls = []
        self.next_small_ball = time.time() + random.uniform(6, 12)
        self.drag_ball = None
        self.cursor = QPointF(-999, -999)
        self._hot = False
        self._last_rect = 0.0
        self._last_keep = 0.0
        self._last_t = time.time()
        self._menu = None
        self.ground = GROUND_INIT       # 地面积雪厚度（逐帧平滑趋近目标）
        self.ground_target = GROUND_INIT
        self.ground_y = None            # 地面基准 y（任务栏上沿；没有则用屏幕底）
        # hwnd -> {"cur":[y,x1,x2], "tgt":[y,x1,x2], "key":(ly,x1)}
        # 绘制位置逐帧插值追向真实位置：窗口拖动时雪脊平滑滑过去，不跳变。
        self._disp = {}

        self.timer = QTimer(self)
        self.timer.setInterval(16)
        self.timer.timeout.connect(self.tick)

        # 独立的积雪层：贴桌面底层，不置顶。飘雪/雪球仍在本窗口（置顶层）。
        self.accum = SnowAccumLayer(self)

    # ---------------- 开关 ----------------
    def _topmost(self):
        try:
            user32.SetWindowPos(int(self.winId()), ctypes.c_void_p(-1),
                                0, 0, 0, 0, 0x0002 | 0x0001 | 0x0010)
        except Exception:
            pass

    def start(self):
        self.on = True
        scr = QApplication.primaryScreen().geometry()
        self.setGeometry(scr)
        self.accum.setGeometry(scr)
        self.refresh_ledges()
        if not self.flakes:
            self.flakes = [Flake(self.width(), self.height(), True) for _ in range(FLAKES)]
        self.accum.show()
        self.accum.to_desktop()
        self.show()
        self._topmost()
        self.timer.start()

    def stop(self):
        self.on = False
        self.timer.stop()
        self.shed.clear()          # 别把解散雪花留到下次开雪时突然出现
        self.hide()
        self.accum.hide()

    def clear_snow(self):
        # 「清空积雪」也让现有积雪散成雪花落下，而不是一瞬间抹掉
        for (ly, x1, x2, kind) in self.ledges:
            self._shed_pile(ly, x1, self.cells.get((ly, x1), {}), max_n=140)
        self.cells.clear()
        self.balls.clear()
        self.ground = self.ground_target = GROUND_INIT
        self.drag_ball = None
        self.update()
        self.accum.update()

    def clear_balls(self):
        self.balls.clear()
        self.drag_ball = None
        self.update()
        self.accum.update()

    def build_snowman(self):
        """一键在地面雪堆上叠好一个雪人（大球 + 身子 + 头，带帽子围巾笑脸）。

        球仍是可拖拽的普通雪球，能继续往上叠、换装饰，也能被「清空雪球」收掉。
        """
        gy = getattr(self, "ground_y", None)
        if gy is None:
            gy = _taskbar_top() or self.height()
            for (ly, x1, x2, kind) in self.ledges:
                if kind == "taskbar":
                    gy = min(gy, ly)
            self.ground_y = gy
        w = self.width()
        x = min(w - 80, max(80, w * 0.90)) + random.uniform(-24, 24)
        r1, r2, r3 = 23.0, 16.0, 11.0
        y1 = gy - r1
        y2 = y1 - r1 - r2 + 3.0      # 稍微嵌进下面那颗，才「叠得住」
        y3 = y2 - r2 - r3 + 2.0
        base = Ball(x, y1, r1)
        body = Ball(x, y2, r2)
        head = Ball(x, y3, r3)
        body.scarf = "red"
        head.hat = "top"
        head.face = "smile"
        for b in (base, body, head):
            b.resting = True
            self.balls.append(b)
        self.update()
        return True

    # ---------------- 平台 / 积雪 ----------------
    def refresh_ledges(self):
        """重新枚举平台。

        会话框只要一移动（或改大小），旧位置上那堆积雪就原地解散成雪花飘落，
        新位置从 0 开始重新慢慢积 —— 不再把雪「搬」过去，也不会留下悬空雪脊。
        """
        rects = _rects()
        new_geo = {r[4]: r for r in rects}
        for hwnd, r in new_geo.items():
            old = self._geo.get(hwnd)
            if not old:
                continue
            oly, ox1, ox2 = old[0], old[1], old[2]
            ly, x1, x2 = r[0], r[1], r[2]
            # <1.5px 的抖动只是坐标换算误差，不算移动
            if (abs(oly - ly) < 1.5 and abs(ox1 - x1) < 1.5
                    and abs(ox2 - x2) < 1.5):
                continue
            pile = self.cells.pop((oly, ox1), None)
            if pile:
                # 从旧位置雪脊表面散开，向下飘落；不是跟着窗口滑过去
                self._shed_pile(oly, ox1, pile)
            # 新位置直接就位（空雪脊），别让位置插值把一条空壳拖过屏幕
            self._disp.pop(hwnd, None)

        for hwnd in (set(self._geo) - set(new_geo)):
            oly, ox1 = self._geo[hwnd][0], self._geo[hwnd][1]
            pile = self.cells.pop((oly, ox1), None)
            if pile:
                # 会话框关掉/最小化/被挡住：顶上那堆雪也散成雪花向下飘落
                self._shed_pile(oly, ox1, pile)
            self._disp.pop(hwnd, None)

        self.ledges = [(r[0], r[1], r[2], r[3]) for r in rects]
        self._geo = new_geo
        # 只保留当前平台的雪列；新平台一律空着，靠落雪一点点积起来。
        # 坐标有 <1.5px 的换算抖动时按键容差找回旧雪，别误判成「移动」把它吹散。
        new = {}
        for (y, x1, x2, kind) in self.ledges:
            cols = self.cells.get((y, x1))
            if cols is None:
                for (oy, ox1), old_cols in self.cells.items():
                    if abs(oy - y) < 1.5 and abs(ox1 - x1) < 1.5:
                        cols = old_cols
                        break
            new[(y, x1)] = cols or {}
        # 没有对应平台的残留雪（例如被遮挡检测踢出）也散成雪花落下
        for key, cols in self.cells.items():
            if key not in new and cols:
                self._shed_pile(key[0], key[1], cols, max_n=100)
        self.cells = new
        for b in self.balls:
            if not b.held and self._supported(b) is None:
                b.resting = False
        self._retarget_disp()
        self._last_rect = time.time()

    def _retarget_disp(self):
        """按窗口句柄更新雪脊的「目标位置」；新窗口直接就位，消失的窗口立刻移除。"""
        for hwnd, r in self._geo.items():
            tgt = [r[0], r[1], r[2]]
            d = self._disp.get(hwnd)
            if d is None:
                self._disp[hwnd] = {"cur": tgt[:], "tgt": tgt[:], "key": (r[0], r[1])}
            else:
                d["tgt"] = tgt
                d["key"] = (r[0], r[1])   # cells 的真实键立即跟上，绘制只用插值后的位置
        for hwnd in (set(self._disp) - set(self._geo)):
            del self._disp[hwnd]

    def _step_disp(self, dt):
        """每帧把显示位置平滑插值追向真实位置（连续、无跳变）。"""
        k = min(1.0, dt * SMOOTH_K)
        for d in self._disp.values():
            cur, tgt = d["cur"], d["tgt"]
            for i in range(3):
                cur[i] += (tgt[i] - cur[i]) * k

    def _cap(self, kind):
        return 12 if kind == "taskbar" else WIN_CAP   # 窗口上沿雪脊薄一点，精致不刺眼

    def _shed_pile(self, ly, x1, cols, max_n=170):
        """把一堆积雪散成向下飘落的雪花：按各列雪量加权采样，粒子数有上限。

        从雪脊表面（ly - 该列雪厚）生成，看起来就是整条雪脊松解散开。
        """
        if not cols:
            return
        items = [(c, v) for c, v in cols.items() if v > 0.4]
        if not items:
            return
        total = sum(v for _c, v in items)
        n = min(max_n, max(5, int(total * 0.85)))
        weights = [v for _c, v in items]
        for _ in range(n):
            c, v = random.choices(items, weights=weights, k=1)[0]
            x = x1 + c * CELL + CELL * 0.5
            y = ly - v * random.uniform(0.15, 0.95)
            self.shed.append(ShedFlake(x, y, v))
        if len(self.shed) > SHED_MAX:
            del self.shed[:len(self.shed) - SHED_MAX]

    def _step_shed(self, dt, gy):
        """逐帧更新解散雪花：轻轻散开 → 缓缓飘落 → 淡出 / 落地消失。"""
        if not self.shed:
            return
        w = self.width()
        out = []
        for s in self.shed:
            s.t += dt
            s.vy += 150.0 * dt                  # 比重力雪球小得多，飘落而非砸下
            s.vx *= (1.0 - 0.8 * dt)
            s.x += (s.vx + math.sin(s.phase + s.t * 2.4) * 9.0) * dt
            s.y += s.vy * dt
            if s.y > gy + 4:
                # 散开的雪落地后也堆进地面雪层：雪不凭空消失，越积越厚才够堆雪人
                self.ground_target = min(GROUND_MAX, self.ground_target + 0.02)
                continue
            if s.t >= s.life or s.x < -40 or s.x > w + 40:
                continue
            out.append(s)
        self.shed = out

    def deposit(self, x, y):
        """雪花落到它「刚穿过」的那条平台上（含程序窗口上沿）：取 y 之上最高的那条。
        雪脊画在不置顶的积雪层，落在窗口内的部分被窗口挡住，只露出窗口顶边外侧的雪。"""
        best = None
        for (ly, x1, x2, kind) in self.ledges:
            if ly <= y + 1 and x1 <= x <= x2:
                if best is None or ly > best[0]:
                    best = (ly, x1, x2, kind)
        if best is None:
            return None
        ly, x1, x2, kind = best
        cols = self.cells.setdefault((ly, x1), {})
        col = int((x - x1) // CELL)
        span = max(1, int((x2 - x1) // CELL))
        amount = DEPOSIT * (1.0 if kind == "taskbar" else WIN_DEPOSIT_MUL)
        cap = self._cap(kind)
        # 增量按高斯核摊到邻列，雪面缓缓隆起，不会有一格突然冒尖的突刺。
        for off, wgt in ((-2, 0.07), (-1, 0.20), (0, 0.46), (1, 0.20), (2, 0.07)):
            c = col + off
            if 0 <= c < span:
                cols[c] = min(cap, cols.get(c, 0.0) + amount * wgt)
        return ly

    def _relax(self, dt):
        """逐帧连续扩散：高处的雪按拉普拉斯流缓缓流向邻列，
        雪面时刻都被平滑，不会出现隔 0.7 秒一次性抹平的阶跃感。"""
        k = min(0.30, DIFFUSE * dt)   # k<=0.5 时扩散数值稳定
        if k <= 0.0:
            return
        limit = min(0.32, 20.0 * dt)  # 每帧单列最大变化：雪面变化柔和，不「唰」一下
        for (ly, x1, x2, kind) in self.ledges:
            cols = self.cells.get((ly, x1))
            if not cols:
                continue
            span = max(1, int((x2 - x1) // CELL))
            snap = [cols.get(c, 0.0) for c in range(span)]  # 快照，避免顺序依赖
            cap = self._cap(kind)
            for c in range(1, span - 1):
                lap = snap[c - 1] - 2.0 * snap[c] + snap[c + 1]
                if abs(lap) < 0.002:
                    continue
                delta = max(-limit, min(limit, k * lap))
                v = snap[c] + delta
                if v < 0.02:
                    cols.pop(c, None)
                else:
                    cols[c] = min(cap, max(0.0, v))

    def depth_at(self, x, y, reach=26):
        best = 0.0
        for (ly, x1, x2, kind) in self.ledges:
            if abs(ly - y) > reach:
                continue
            if not (x1 - 4 <= x <= x2 + 4):
                continue
            cols = self.cells.get((ly, x1)) or {}
            c = int((x - x1) // CELL)
            best = max(best, cols.get(c, 0.0))
        # 地面雪层也能刮雪滚球（但热区止于任务栏上沿，不挡任务栏点击）
        gy = getattr(self, "ground_y", None)
        if gy is not None and self.ground > 0.6 and gy - self.ground - 8 <= y <= gy - 1:
            best = max(best, self.ground)
        return best

    def scoop(self, x, y, radius=20):
        got = 0.0
        for (ly, x1, x2, kind) in self.ledges:
            if abs(ly - y) > 40:
                continue
            cols = self.cells.get((ly, x1))
            if not cols:
                continue
            for c in list(cols.keys()):
                cx = x1 + c * CELL + CELL / 2
                if abs(cx - x) <= radius and abs(ly - y) <= 40:
                    take = min(cols[c], 2.2)
                    cols[c] -= take
                    got += take
                    if cols[c] <= 0.05:
                        cols.pop(c, None)
        # 地面雪层：拖着球在雪地上滚也能刮到雪，慢慢滚大去堆雪人
        gy = getattr(self, "ground_y", None)
        if gy is not None and self.ground > 0.5 and gy - self.ground - 12 <= y <= gy + 2:
            take = min(self.ground, 1.2)
            self.ground = max(0.0, self.ground - take)
            self.ground_target = max(0.0, self.ground_target - take)
            got += take
        return got

    # ---------------- 雪球 ----------------
    def _ball_at(self, x, y):
        for b in reversed(self.balls):
            if (b.x - x) ** 2 + (b.y - y) ** 2 <= (b.r + 6) ** 2:
                return b
        return None

    def _supported(self, b):
        """现在站在什么上面：平台 / 地面雪层 / 另一颗球的顶部；没有就返回 None。"""
        gy = getattr(self, "ground_y", None)
        if gy is not None and abs((b.y + b.r) - gy) <= max(3.0, b.r * 0.6):
            return ("ground", gy)
        for (ly, x1, x2, _kind) in self.ledges:
            if x1 - 2 <= b.x <= x2 + 2 and abs((b.y + b.r) - ly) <= max(3.0, b.r * 0.6):
                return ("ledge", ly)
        for o in self.balls:
            if o is b or o.held:
                continue
            dx = b.x - o.x
            if abs(dx) > (b.r + o.r) * 0.55:
                continue                      # 太偏了，站不住
            gap = (b.y + b.r) - (o.y - o.r)
            if -2.0 <= gap <= 3.0 and b.y < o.y:
                return ("ball", o)
        return None

    def _rest_ball(self, b):
        """落到平台 / 地面雪层 / 别的球上；偏在一侧就顺着力往下滑，不会卡在边缘抖。"""
        gy = getattr(self, "ground_y", None)
        if gy is not None and abs(gy - (b.y + b.r)) <= max(3.5, b.r * 0.6):
            b.y = gy - b.r
            b.vy = 0.0
            b.vx *= 0.84
            if abs(b.vx) < 5:
                b.vx = 0.0
            b.resting = True
            return True
        for (ly, x1, x2, _kind) in self.ledges:
            if x1 - 2 <= b.x <= x2 + 2 and abs(ly - (b.y + b.r)) <= max(3.5, b.r * 0.6):
                b.y = ly - b.r
                b.vy = 0.0
                b.vx *= 0.84
                if abs(b.vx) < 5:
                    b.vx = 0.0
                b.resting = True
                return True

        for o in self.balls:
            if o is b or o.held:
                continue
            dx, dy = b.x - o.x, b.y - o.y
            dist = math.hypot(dx, dy)
            if dist <= 0.001 or dist >= b.r + o.r:
                continue
            nx, ny = dx / dist, dy / dist
            overlap = (b.r + o.r) - dist
            b.x += nx * overlap                 # 法向推开，不再硬吸到顶点
            b.y += ny * overlap
            vn = b.vx * nx + b.vy * ny
            if vn < 0:
                b.vx -= vn * nx * 1.15
                b.vy -= vn * ny * 1.15
            b.vy *= 0.55
            if abs(nx) <= 0.5 and b.y < o.y:     # 基本在正上方：坐稳
                b.vy = 0.0
                b.vx *= 0.6
                if abs(b.vx) < 5:
                    b.vx = 0.0
                b.resting = True
            else:                                # 压在边上：往坡下滚
                b.vx += nx * 26
                b.resting = False
            return True
        return False

    # ---------------- 主循环 ----------------
    def tick(self):
        if not self.on:
            return
        now = time.time()
        dt = min(0.05, now - self._last_t)
        self._last_t = now

        # 不再周期性 SetWindowPos：那会让整屏重新合成，看起来就是一直闪
        if now - self._last_rect > RECT_INTERVAL:
            scr = QApplication.primaryScreen().geometry()
            if self.geometry() != scr:
                self.setGeometry(scr)
            self.refresh_ledges()

        # 雪脊显示位置逐帧插值、雪面逐帧连续扩散 —— 两者都不跳变
        self._step_disp(dt)
        self._relax(dt)

        # 地面积雪逐帧平滑趋近目标（不会突然跳变，顺滑）
        self.ground += (self.ground_target - self.ground) * min(1.0, dt * 2.2)

        w, h = self.width(), self.height()
        # 地面基准 y：任务栏上沿；任务栏被挡/没有就贴屏幕底
        self.ground_y = h
        tb = _taskbar_top()
        if tb is not None:
            self.ground_y = min(self.ground_y, tb)
        for (ly, x1, x2, kind) in self.ledges:
            if kind == "taskbar":
                self.ground_y = min(self.ground_y, ly)
        gy = self.ground_y

        # 从积雪解散出来的雪花：轻轻散开、缓缓飘落后淡出
        self._step_shed(dt, gy)

        for f in self.flakes:
            f.r = min(f.rmax, f.r + 0.10 * dt)          # 由小变大
            if f.cd > 0:
                f.cd -= dt
            f.phase += f.sp * dt
            f.x += math.sin(f.phase) * f.amp * dt
            f.y += f.vy * dt
            if f.y > gy - 2 or f.x < -60 or f.x > w + 60:
                # 落到地面（任务栏上沿）：给地面雪层加一点点，缓慢长厚
                if f.y > gy - 2 and -60 <= f.x <= w + 60:
                    self.ground_target = min(GROUND_MAX, self.ground_target + GROUND_GROW)
                f.reset(w, h)
                continue
            if f.y > 0 and f.cd <= 0 and random.random() < 0.22:
                ly = self.deposit(f.x, f.y)
                if ly is not None:
                    # 在窗口上沿积一点后继续自然下落，冷却期间不再沉积；
                    # 窗口顶和地面都会积雪，且雪不会从窗口里「冒出来」。
                    f.cd = 0.8

        # 积雪上偶尔自己冒一颗小雪球
        if (len(self.balls) < 5 and time.time() > self.next_small_ball
                and self.ledges and self.cells):
            self.next_small_ball = time.time() + random.uniform(14, 26)
            try:
                # 只长在任务栏那种贴屏幕底的雪堆上，别长到别人窗口顶上
                cands = [L for L in self.ledges
                         if L[3] == "taskbar" and L[0] > self.height() * 0.6]
                if not cands:
                    raise ValueError("no ground ledge")
                ly, x1, x2, _kind = random.choice(cands)[:4]
                if x2 - x1 > 60 and (ly, x1) in self.cells:
                    r = random.uniform(6.0, 10.0)
                    bx = random.uniform(x1 + 20, max(x1 + 21, x2 - 20))
                    self.balls.append(Ball(bx, ly - r, r))
            except Exception:
                pass

        # 雪球物理
        for b in self.balls[:]:
            if b.held:
                b.resting = False
                continue
            if b.resting and self._supported(b):
                b.vy = 0.0
                b.vx *= 0.86
                if abs(b.vx) < 6:
                    b.vx = 0.0
                continue
            b.resting = False
            b.vy += GRAVITY * dt
            b.x += b.vx * dt
            b.y += b.vy * dt
            if b.y - b.r > h + 80:
                self.balls.remove(b)
                continue
            self._rest_ball(b)

        self._update_hot()
        self.update()
        self.accum.update()      # 积雪层（不置顶）也要跟着刷新

    def _update_hot(self):
        """鼠标靠近雪 / 雪球时才接管鼠标，平时完全穿透。"""
        p = QCursor.pos()
        self.cursor = QPointF(p)
        if self.drag_ball is not None:
            hot = True
        else:
            hot = self._ball_at(p.x(), p.y()) is not None or self.depth_at(p.x(), p.y()) > 0.6
        if hot != self._hot:
            self._hot = hot
            self.setAttribute(Qt.WA_TransparentForMouseEvents, not hot)
            self.setCursor(Qt.OpenHandCursor if hot else Qt.ArrowCursor)
            # 改窗口样式会把 z-order 打乱，立刻再顶一次
            self._topmost()

    # ---------------- 绘制 ----------------
    def paintEvent(self, _):
        if not self.on:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        # 不再把窗口矩形从绘制区里扣掉：用户的窗口经常铺满屏幕，
        # 一裁剪就只剩缝隙，看起来就是「雪不下 / 雨不落」。
        # 天气层本来就是全屏置顶且半透明，直接画满整屏即可。

        self._frames = getattr(self, "_frames", 0) + 1
        if self._frames % 30 == 0:
            try:
                with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "_snow_hb.txt"), "w") as f:
                    f.write("on=%s frames=%d flakes=%d ledges=%d size=%dx%d\n" % (
                        self.on, self._frames, len(self.flakes), len(self.ledges),
                        self.width(), self.height()))
            except Exception:
                pass

        # 积雪（地面 + 窗口顶雪脊）画在不置顶的 accum 层，不在这里画，
        # 否则会盖住用户的会话框内容。本层只画飘雪 + 雪球（需要交互、全屏可见）。

        for b in self.balls:
            self._draw_ball(p, b)

        p.setPen(Qt.NoPen)
        for f in self.flakes:
            p.setBrush(QColor(255, 255, 255, int(255 * f.a)))
            p.drawEllipse(QPointF(f.x, f.y), f.r, f.r)
            if f.r > 1.9:                        # 大一点的加个柔光
                p.setBrush(QColor(220, 236, 255, int(60 * f.a)))
                p.drawEllipse(QPointF(f.x, f.y), f.r * 2.1, f.r * 2.1)

        # 积雪解散出来的雪花：带淡出，画在置顶层才能飘过会话框上方
        p.setPen(Qt.NoPen)
        for s in self.shed:
            k = min(1.0, (s.life - s.t) / 0.55)
            if k <= 0.0:
                continue
            p.setBrush(QColor(255, 255, 255, int(235 * s.a0 * k)))
            p.drawEllipse(QPointF(s.x, s.y), s.r, s.r)
            if s.r > 1.6:
                p.setBrush(QColor(220, 236, 255, int(55 * s.a0 * k)))
                p.drawEllipse(QPointF(s.x, s.y), s.r * 2.0, s.r * 2.0)

        self._draw_scoop(p)
        p.end()

    def _draw_ground(self, p, w, h):
        """地面积雪：落在任务栏上沿（没任务栏就贴屏幕底），平滑起伏 + 柔光。"""
        g = self.ground
        if g <= 0.5:
            return
        # 地面基准：任务栏上沿；任务栏被挡/没有时用屏幕底
        ground_y = getattr(self, "ground_y", None)
        if ground_y is None:
            ground_y = _taskbar_top() or h
            for (ly, x1, x2, kind) in self.ledges:
                if kind == "taskbar":
                    ground_y = min(ground_y, ly)
        base = ground_y - g
        # 用几个不同频率的正弦叠加，雪面自然起伏；相位随时间缓慢流动 → 顺滑
        t = time.time() * 0.25
        step = 8
        pts = []
        for x in range(0, int(w) + step, step):
            yy = (base
                  + 1.6 * math.sin(x * 0.011 + t)
                  + 0.9 * math.sin(x * 0.027 - t * 0.7)
                  + 0.5 * math.sin(x * 0.053 + t * 1.3))
            pts.append(QPointF(x, yy))

        edge = _smooth_path(pts)

        # 雪体：顶部亮、底部偏冷；只铺到任务栏上沿，不盖住任务栏图标
        body = QPainterPath(edge)
        body.lineTo(w, ground_y + 2)
        body.lineTo(0, ground_y + 2)
        body.closeSubpath()
        gd = QLinearGradient(0, base - 3, 0, ground_y + 2)
        gd.setColorAt(0.0, QColor(255, 255, 255, 244))
        gd.setColorAt(0.5, QColor(244, 249, 255, 232))
        gd.setColorAt(1.0, QColor(212, 228, 246, 218))
        p.setPen(Qt.NoPen)
        p.setBrush(gd)
        p.drawPath(body)

        # 顶部高光一条，雪脊「立得住」
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 220), 1.4))
        p.drawPath(edge)

    def _draw_ridge(self, p, ly, x1, x2, key=None):
        # ly/x1/x2 是插值后的显示位置；key 指向真实的 cells 数据
        cols = self.cells.get(key if key is not None else (ly, x1))
        if not cols:
            return
        span = max(1, int((x2 - x1) // CELL))
        dens = [cols.get(c, 0.0) for c in range(span)]
        if max(dens) < 0.4:
            return

        # 3 点平滑 → 雪脊顶部顺滑，不是锯齿
        sm = []
        for c in range(span):
            a = dens[c - 1] if c > 0 else dens[c]
            b = dens[c]
            d = dens[c + 1] if c + 1 < span else dens[c]
            sm.append((a + b * 2 + d) / 4.0)

        def hgt(c):
            # 高度完全由已扩散平滑的数据决定，不再叠加逐列抖动
            return min(MAX_DEPTH, sm[c])

        # 找出连续的雪段，逐段画面
        runs, cur = [], None
        for c in range(span):
            if hgt(c) >= 0.5:
                if cur is None:
                    cur = c
            else:
                if cur is not None:
                    runs.append((cur, c - 1))
                    cur = None
        if cur is not None:
            runs.append((cur, span - 1))

        for (c0, c1) in runs:
            # 两端各加一个落地收口点，雪堆边缘自然贴回窗沿，不切出竖直断面
            left = x1 + (c0 - 0.5) * CELL
            right = x1 + (c1 + 0.5) * CELL
            pts = [QPointF(left, ly)]
            pts += [QPointF(x1 + c * CELL, ly - hgt(c)) for c in range(c0, c1 + 1)]
            pts.append(QPointF(right, ly))
            if len(pts) < 3:
                continue
            top = _smooth_path(pts)
            path = QPainterPath(top)
            path.lineTo(right, ly + 2)
            path.lineTo(left, ly + 2)
            path.closeSubpath()

            # 雪层投在窗口上的淡影，雪才「浮」在上面
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(150, 176, 208, 46))
            p.drawRect(QRectF(left, ly + 1, right - left, 2.4))

            g = QLinearGradient(0, ly - MAX_DEPTH, 0, ly + 2)
            g.setColorAt(0.0, QColor(255, 255, 255, 252))
            g.setColorAt(0.6, QColor(247, 251, 255, 240))
            g.setColorAt(1.0, QColor(212, 228, 247, 236))
            p.setPen(Qt.NoPen)
            p.setBrush(g)
            p.drawPath(path)

            # 顶部高光 + 底部冷影：描同一条平滑曲线，边缘才「立得住」
            p.setBrush(Qt.NoBrush)
            p.setPen(QColor(255, 255, 255, 240))
            p.drawPath(top)
            p.translate(0, 1.8)
            p.setPen(QColor(186, 208, 236, 80))
            p.drawPath(top)
            p.translate(0, -1.8)

    def _draw_ball(self, p, b):
        g = QRadialGradient(QPointF(b.x - b.r * 0.34, b.y - b.r * 0.38), b.r * 1.55)
        g.setColorAt(0.0, QColor(255, 255, 255, 252))
        g.setColorAt(0.62, QColor(243, 249, 255, 250))
        g.setColorAt(0.92, QColor(216, 231, 248, 246))
        g.setColorAt(1.0, QColor(196, 214, 236, 240))
        p.setPen(Qt.NoPen)
        p.setBrush(g)
        p.drawEllipse(QPointF(b.x, b.y), b.r, b.r)
        p.setBrush(QColor(255, 255, 255, 90))
        p.drawEllipse(QPointF(b.x - b.r * 0.32, b.y - b.r * 0.36), b.r * 0.38, b.r * 0.3)

        if b.img is not None:
            clip = QPainterPath()
            clip.addEllipse(QPointF(b.x, b.y), b.r - 0.6, b.r - 0.6)
            p.save()
            p.setClipPath(clip)
            p.drawImage(QRectF(b.x - b.r, b.y - b.r, b.r * 2, b.r * 2), b.img)
            p.restore()

        if b.scarf:
            self._draw_scarf(p, b, b.scarf)
        if b.face:
            self._draw_face(p, b, b.face)
        if b.hat:
            self._draw_hat(p, b, b.hat)


    # ---------------- 雪球装饰 ----------------
    def _draw_scarf(self, p, b, kind):
        x, y, r = b.x, b.y, b.r
        col = {"red": (198, 62, 58), "green": (62, 122, 88), "long": (86, 104, 150)}.get(kind, (198, 62, 58))
        base = QColor(*col)
        dark = QColor(int(col[0] * 0.72), int(col[1] * 0.72), int(col[2] * 0.72))
        p.setPen(Qt.NoPen)
        p.setBrush(base)
        band = QRectF(x - r * 0.94, y + r * 0.24, r * 1.88, r * 0.40)
        p.drawRoundedRect(band, r * 0.2, r * 0.2)
        p.setBrush(dark)
        p.drawRect(QRectF(x - r * 0.94, y + r * 0.46, r * 1.88, r * 0.10))
        # 两条尾巴
        tx = x + r * 0.34
        h = r * (1.05 if kind == "long" else 0.62)
        p.setBrush(base)
        p.drawRoundedRect(QRectF(tx, y + r * 0.46, r * 0.34, h), r * 0.12, r * 0.12)
        p.drawRoundedRect(QRectF(tx + r * 0.42, y + r * 0.46, r * 0.3, h * 0.82), r * 0.12, r * 0.12)
        if kind == "green":
            p.setBrush(QColor(232, 232, 220, 210))
            for i in range(3):
                p.drawRect(QRectF(x - r * 0.94, y + r * (0.30 + i * 0.10), r * 1.88, r * 0.032))

    def _draw_hat(self, p, b, kind):
        x, y, r = b.x, b.y - b.r * 0.70, b.r
        p.setPen(Qt.NoPen)
        if kind == "beanie":
            p.setBrush(QColor(196, 64, 62))
            p.drawChord(QRectF(x - r * 0.66, y - r * 0.52, r * 1.32, r * 1.0), 0, 180 * 16)
            p.setBrush(QColor(232, 232, 226))
            p.drawRoundedRect(QRectF(x - r * 0.70, y - r * 0.06, r * 1.40, r * 0.22), r * 0.1, r * 0.1)
            p.setBrush(QColor(248, 248, 244))
            p.drawEllipse(QPointF(x, y - r * 0.60), r * 0.15, r * 0.15)
        elif kind == "top":
            p.setBrush(QColor(34, 36, 44))
            p.drawRoundedRect(QRectF(x - r * 0.44, y - r * 0.78, r * 0.88, r * 0.62), r * 0.05, r * 0.05)
            p.setBrush(QColor(24, 26, 32))
            p.drawEllipse(QPointF(x, y - r * 0.16), r * 0.86, r * 0.17)
            p.setBrush(QColor(180, 46, 52))
            p.drawRect(QRectF(x - r * 0.44, y - r * 0.34, r * 0.88, r * 0.12))
        elif kind == "cap":
            p.setBrush(QColor(52, 92, 156))
            p.drawChord(QRectF(x - r * 0.64, y - r * 0.44, r * 1.28, r * 0.86), 0, 180 * 16)
            p.setBrush(QColor(40, 72, 126))
            p.drawEllipse(QPointF(x + r * 0.52, y - r * 0.06), r * 0.62, r * 0.16)
        elif kind == "santa":
            p.setBrush(QColor(200, 52, 52))
            p.drawPolygon([QPointF(x - r * 0.56, y - r * 0.02), QPointF(x + r * 0.10, y - r * 0.86),
                           QPointF(x + r * 0.56, y - r * 0.02)])
            p.setBrush(QColor(248, 248, 244))
            p.drawRoundedRect(QRectF(x - r * 0.62, y - r * 0.10, r * 1.24, r * 0.2), r * 0.09, r * 0.09)
            p.drawEllipse(QPointF(x + r * 0.14, y - r * 0.96), r * 0.16, r * 0.16)
        elif kind == "bucket":
            p.setBrush(QColor(150, 158, 170))
            p.drawPolygon([QPointF(x - r * 0.62, y - r * 0.40), QPointF(x + r * 0.62, y - r * 0.40),
                           QPointF(x + r * 0.44, y + r * 0.06), QPointF(x - r * 0.44, y + r * 0.06)])
            p.setBrush(QColor(128, 136, 150))
            p.drawRect(QRectF(x - r * 0.66, y - r * 0.46, r * 1.32, r * 0.12))

    def _draw_face(self, p, b, kind):
        x, y, r = b.x, b.y - b.r * 0.10, b.r
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(38, 40, 48))
        if kind == "smile":
            p.drawEllipse(QPointF(x - r * 0.28, y - r * 0.10), r * 0.075, r * 0.085)
            p.drawEllipse(QPointF(x + r * 0.28, y - r * 0.10), r * 0.075, r * 0.085)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(38, 40, 48), max(1.4, r * 0.055)))
            p.drawArc(QRectF(x - r * 0.26, y + r * 0.02, r * 0.52, r * 0.34), 200 * 16, 140 * 16)
        elif kind == "wow":
            p.drawEllipse(QPointF(x - r * 0.28, y - r * 0.12), r * 0.11, r * 0.13)
            p.drawEllipse(QPointF(x + r * 0.28, y - r * 0.12), r * 0.11, r * 0.13)
            p.setBrush(QColor(220, 120, 120))
            p.drawEllipse(QPointF(x, y + r * 0.22), r * 0.11, r * 0.14)

    def _draw_scoop(self, p):
        b = self.drag_ball
        if b is None or not b.scoop:
            return
        p.setPen(QColor(255, 255, 255, 70))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(b.x, b.y), b.r + 12, b.r + 12)

    # ---------------- 鼠标 ----------------
    def mousePressEvent(self, e):
        pos = e.position()
        if e.button() == Qt.LeftButton:
            b = self._ball_at(pos.x(), pos.y())
            if b is None:
                b = Ball(pos.x(), pos.y(), 7.0, held=True, scoop=True)
                self.balls.append(b)
            b.held = True
            self.drag_ball = b
            self.setCursor(Qt.ClosedHandCursor)
        elif e.button() == Qt.RightButton:
            b = self._ball_at(pos.x(), pos.y())
            if b is not None:
                self._ball_menu(b, e.globalPosition().toPoint())
        e.accept()

    def mouseMoveEvent(self, e):
        b = self.drag_ball
        if b is None:
            return
        pos = e.position()
        b.x, b.y = pos.x(), pos.y()
        b.vx = b.vy = 0.0
        # 只有把球拖到雪堆上，才会慢慢变大（刮走的雪变成球的一部分）
        now = time.time()
        if now - b.last_grow > 0.09 and self.depth_at(b.x, b.y, reach=34) > 1.2:
            got = self.scoop(b.x, b.y, radius=max(12.0, b.r * 0.55))
            if got > 0:
                b.r = min(70.0, b.r + got * 0.10)
                b.last_grow = now
        self.update()
        e.accept()

    def mouseReleaseEvent(self, e):
        b = self.drag_ball
        if b is None:
            return
        self.drag_ball = None
        b.held = False
        b.scoop = False
        b.vx = random.uniform(-40, 40)
        b.vy = 30
        self.setCursor(Qt.OpenHandCursor)
        e.accept()

    def _ball_menu(self, b, gpos):
        m = QMenu()
        a0 = m.addAction("画一画…")

        hm = QMenu("帽子", m)
        m.addMenu(hm)
        hats = [("不戴", None), ("毛线帽", "beanie"), ("礼帽", "top"),
                ("鸭舌帽", "cap"), ("圣诞帽", "santa"), ("小桶", "bucket")]
        for label, key in hats:
            a = hm.addAction(("● " if b.hat == key else "　") + label)
            a.triggered.connect(lambda _=False, k=key: self._decor(b, "hat", k))

        sm = QMenu("围巾", m)
        m.addMenu(sm)
        scarfs = [("不围", None), ("红围巾", "red"), ("绿格围巾", "green"), ("长围脖", "long")]
        for label, key in scarfs:
            a = sm.addAction(("● " if b.scarf == key else "　") + label)
            a.triggered.connect(lambda _=False, k=key: self._decor(b, "scarf", k))

        fm = QMenu("表情", m)
        m.addMenu(fm)
        faces = [("不画", None), ("微笑", "smile"), ("惊讶", "wow")]
        for label, key in faces:
            a = fm.addAction(("● " if b.face == key else "　") + label)
            a.triggered.connect(lambda _=False, k=key: self._decor(b, "face", k))

        m.addSeparator()
        a1 = m.addAction("变大一圈")
        a2 = m.addAction("变小一圈")
        a5 = m.addAction("卸掉所有装饰")
        m.addSeparator()
        a3 = m.addAction("清掉这个雪球")
        a4 = m.addAction("清空所有雪球")
        act = m.exec(gpos)
        if act is a0:
            dlg = BallEditor(self, b)
            if dlg.exec():
                b.img = dlg.result_image()
                self._topmost()
        elif act is a1:
            b.r = min(80.0, b.r * 1.25)
        elif act is a2:
            b.r = max(6.0, b.r / 1.25)
        elif act is a5:
            b.hat = b.scarf = b.face = None
        elif act is a3 and b in self.balls:
            self.balls.remove(b)
        elif act is a4:
            self.balls.clear()
        self.update()

    def _decor(self, b, field, key):
        setattr(b, field, key)
        self._topmost()
        self.update()

class BallEditor(QWidget):
    """在雪球上涂鸦：小画板，退出时把整张图交给球。"""

    W = 300

    def __init__(self, parent, ball):
        super().__init__(parent, Qt.Dialog | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.ball = ball
        self.setFixedSize(self.W, self.W + 52)
        self.canvas = QImage(self.W, self.W, QImage.Format_ARGB32_Premultiplied)
        self.canvas.fill(Qt.transparent)
        self.color = QColor(52, 48, 48)
        self.brush = 7
        self._pos = None
        self._drag = False
        self.saved = False
        self._btns = []
        self.setWindowTitle("在雪球上画点什么")

    def result_image(self):
        return self.canvas

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        # 球面
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(250, 252, 255, 250))
        p.drawEllipse(0, 0, self.W, self.W)
        p.setBrush(QColor(214, 230, 248, 120))
        p.drawEllipse(6, 6, self.W - 12, self.W - 12)
        p.drawImage(0, 0, self.canvas)
        p.setBrush(Qt.NoBrush)
        p.setPen(QColor(180, 200, 226, 200))
        p.drawEllipse(1, 1, self.W - 2, self.W - 2)

        # 底部工具条
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(28, 32, 42, 245))
        p.drawRoundedRect(0, self.W + 4, self.W, 46, 10, 10)
        for rect, col in (((12, self.W + 12, 26, 26), QColor(52, 48, 48)),
                          ((46, self.W + 12, 26, 26), QColor(20, 20, 22)),
                          ((80, self.W + 12, 26, 26), QColor(226, 138, 58))):
            p.setBrush(col)
            p.drawRoundedRect(*rect, 6, 6)
        p.setBrush(QColor(240, 240, 245))
        p.drawRoundedRect(self.W - 150, self.W + 14, 64, 24, 8, 8)
        p.drawRoundedRect(self.W - 78, self.W + 14, 64, 24, 8, 8)
        p.setPen(QColor(30, 30, 36))
        f = p.font(); f.setPointSize(9); p.setFont(f)
        p.drawText(QRectF(self.W - 150, self.W + 14, 64, 24), Qt.AlignCenter, "保存")
        p.drawText(QRectF(self.W - 78, self.W + 14, 64, 24), Qt.AlignCenter, "取消")
        p.end()

    def mousePressEvent(self, e):
        x, y = e.position().x(), e.position().y()
        if y > self.W + 4:
            if 12 <= x <= 38: self.color = QColor(52, 48, 48)
            elif 46 <= x <= 72: self.color = QColor(20, 20, 22)
            elif 80 <= x <= 106: self.color = QColor(226, 138, 58)
            elif self.W - 150 <= x <= self.W - 86:
                self.saved = True
                self.accept()
            elif self.W - 78 <= x <= self.W - 14:
                self.reject()
            self.update()
            return
        self._drag = True
        self._pos = (x, y)
        self._dot(x, y)

    def mouseMoveEvent(self, e):
        if not self._drag:
            return
        x, y = e.position().x(), e.position().y()
        if self._pos:
            p = QPainter(self.canvas)
            p.setPen(QPen(self.color, self.brush, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawLine(QPointF(*self._pos), QPointF(x, y))
            p.end()
        self._pos = (x, y)
        self.update()

    def mouseReleaseEvent(self, e):
        self._drag = False
        self._pos = None

    def _dot(self, x, y):
        p = QPainter(self.canvas)
        p.setPen(Qt.NoPen)
        p.setBrush(self.color)
        p.drawEllipse(QPointF(x, y), self.brush / 2, self.brush / 2)
        p.end()
        self.update()



# ---------------------------------------------------------------- 雨
class Drop:
    __slots__ = ("x", "y", "ln", "v", "a", "w")

    def __init__(self, w, h, first=False):
        self.reset(w, h, first)

    def reset(self, w, h, first=False):
        self.x = random.uniform(-40, w + 40)
        self.y = random.uniform(-h, h) if first else random.uniform(-160, -20)
        self.ln = random.uniform(14, 30)
        self.v = random.uniform(520, 900)
        self.a = random.uniform(0.40, 0.72)
        self.w = 1.2 if random.random() < 0.7 else 2.0


class Splash:
    __slots__ = ("x", "y", "t", "life")

    def __init__(self, x, y):
        self.x, self.y, self.t = x, y, 0.0
        self.life = random.uniform(0.22, 0.4)


class Ledge:
    """一条窗沿积水高光。按 hwnd 跟踪：目标是窗口真实位置，绘制位置逐帧追过去，
    这样窗口移动时积水线平滑跟随，窗口消失时线一起消失，不会留在原地。"""
    __slots__ = ("hwnd", "ty", "tx1", "tx2", "kind", "y", "x1", "x2", "miss")

    def __init__(self, hwnd, y, x1, x2, kind):
        self.hwnd = hwnd
        self.ty, self.tx1, self.tx2, self.kind = y, x1, x2, kind
        self.y, self.x1, self.x2 = y, x1, x2
        self.miss = 0


class RainOverlay(QWidget):
    """全屏下雨：雨丝 + 落点水花 + 窗沿积水 + 玻璃水珠（桌面看起来是湿的）。"""

    DROPS = 560

    def __init__(self):
        super().__init__()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setGeometry(QApplication.primaryScreen().geometry())

        self.on = False
        self.drops = []
        self.splashes = []
        self.ledges = {}              # hwnd -> Ledge（按窗口身份跟踪，不再按矩形）
        self.beads = []
        self._last_rect = 0.0
        self._last_t = time.time()

        self.timer = QTimer(self)
        self.timer.setInterval(16)
        self.timer.timeout.connect(self.tick)

    def _topmost(self):
        try:
            user32.SetWindowPos(int(self.winId()), ctypes.c_void_p(-1), 0, 0, 0, 0, 0x0002 | 0x0001 | 0x0010)
        except Exception:
            pass

    def _sync_ledges(self):
        """按 hwnd 更新窗沿：同一个窗口只改目标位置，消失了就移除。
        关键是窗口移动/关闭后，旧位置不再有一条滞留的积水高光。"""
        seen = {}
        for r in _rects():
            y, x1, x2, kind, hwnd = r[0], r[1], r[2], r[3], r[4]
            seen[hwnd] = (y, x1, x2, kind)
        for hwnd, (y, x1, x2, kind) in seen.items():
            led = self.ledges.get(hwnd)
            if led is None:
                self.ledges[hwnd] = Ledge(hwnd, y, x1, x2, kind)
            else:
                led.ty, led.tx1, led.tx2, led.kind = y, x1, x2, kind
                led.miss = 0
        # 消失的窗口：立即移除，不给旧积水留在屏幕上的机会
        for hwnd in list(self.ledges):
            if hwnd not in seen:
                del self.ledges[hwnd]

    def _interp_ledges(self, dt):
        """绘制位置逐帧平滑追向目标，窗口拖动时积水线跟着滑，而不是每秒跳一次。"""
        k = min(1.0, dt * 11.0)
        for led in self.ledges.values():
            led.y += (led.ty - led.y) * k
            led.x1 += (led.tx1 - led.x1) * k
            led.x2 += (led.tx2 - led.x2) * k

    def start(self):
        self.on = True
        self.setGeometry(QApplication.primaryScreen().geometry())
        self._sync_ledges()
        w, h = self.width(), self.height()
        if not self.drops:
            self.drops = [Drop(w, h, True) for _ in range(self.DROPS)]
        if not self.beads:
            for _ in range(70):
                self.beads.append([random.uniform(0, w), random.uniform(h * 0.25, h),
                                   random.uniform(1.6, 4.2), random.uniform(0.0, 6.28)])
        self.show()
        self._topmost()
        self._last_t = time.time()
        self.timer.start()

    def stop(self):
        self.on = False
        self.timer.stop()
        self.hide()

    def clear(self):
        self.splashes.clear()
        self.beads.clear()
        self.update()

    def tick(self):
        if not self.on:
            return
        now = time.time()
        dt = min(0.05, now - self._last_t)
        self._last_t = now

        if now - self._last_rect > 0.2:
            self._sync_ledges()
            self._last_rect = now
        self._interp_ledges(dt)

        w, h = self.width(), self.height()
        for d in self.drops:
            d.y += d.v * dt
            d.x -= d.v * 0.10 * dt
            if d.y > h + 20:
                d.reset(w, h)
                continue
            if d.x < -60:
                d.x = w + 40
            for led in self.ledges.values():
                if led.x1 <= d.x <= led.x2 and led.y - 12 <= d.y <= led.y:
                    self.splashes.append(Splash(d.x, led.y))
                    d.reset(w, h)
                    break
        for sp in list(self.splashes):
            sp.t += dt
            if sp.t > sp.life:
                self.splashes.remove(sp)
        if len(self.splashes) > 240:
            del self.splashes[:-200]

        for b in self.beads:
            b[3] += dt
            if math.sin(b[3] * 0.7) > 0.97:
                b[1] += 12 * dt
                if b[1] > h + 10:
                    b[1] = random.uniform(h * 0.25, h)

        self.update()

    def paintEvent(self, _):
        if not self.on:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        # 同 SnowOverlay：全屏绘制，不裁剪窗口区域，否则满屏窗口时看不到雨。

        p.setPen(Qt.NoPen)
        for d in self.drops:
            # 亮一点的白蓝色，深浅背景上都看得见；顶端渐隐更像雨丝
            g = QLinearGradient(d.x, d.y - d.ln, d.x, d.y)
            g.setColorAt(0.0, QColor(232, 242, 255, 0))
            g.setColorAt(1.0, QColor(224, 238, 255, int(255 * d.a)))
            p.setPen(QPen(g, d.w))
            p.drawLine(QPointF(d.x, d.y - d.ln), QPointF(d.x - d.ln * 0.10, d.y))

        p.setPen(Qt.NoPen)
        for sp in self.splashes:
            k = min(1.0, max(0.0, sp.t / sp.life))
            r = 1.0 + 7.0 * k
            p.setBrush(QColor(210, 230, 250, int(120 * (1 - k))))
            p.drawEllipse(QPointF(sp.x, sp.y), r, r * 0.42)

        for led in self.ledges.values():
            ly, x1, x2 = led.y, led.x1, led.x2
            if x2 <= x1:
                continue
            gg = QLinearGradient(0, ly - 3, 0, ly + 1)
            gg.setColorAt(0, QColor(200, 224, 250, 0))
            gg.setColorAt(1, QColor(200, 224, 250, 46))
            p.setBrush(gg)
            p.drawRect(QRectF(x1, ly - 3, x2 - x1, 4))

        for (x, y, r, ph) in self.beads:
            p.setBrush(QColor(226, 240, 255, 92))
            p.drawEllipse(QPointF(x, y), r, r * 1.12)
            p.setBrush(QColor(255, 255, 255, 190))
            p.drawEllipse(QPointF(x - r * 0.32, y - r * 0.36), r * 0.34, r * 0.3)
            p.setBrush(QColor(180, 206, 236, 40))
            p.drawEllipse(QPointF(x + r * 0.2, y + r * 0.45), r * 0.5, r * 0.42)

        p.end()
