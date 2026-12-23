# -*- coding: utf-8 -*-
"""weather_fx —— 扩展天气粒子层：樱花 / 落叶 / 萤火 / 流星 / 烟花。

跟 SnowOverlay / RainOverlay 一样：全屏透明、置顶、不接收鼠标事件。
"""
import math
import random
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (QColor, QLinearGradient, QPainter, QPen,
                           QRadialGradient)
from PySide6.QtWidgets import QApplication, QWidget

try:
    import ctypes
    _user32 = ctypes.windll.user32
except Exception:
    _user32 = None

MODES = ("petal", "leaf", "firefly", "meteor", "firework")
MODE_CN = {"petal": "樱花", "leaf": "落叶", "firefly": "萤火虫",
           "meteor": "流星", "firework": "烟花"}


class WeatherFXOverlay(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setGeometry(QApplication.primaryScreen().geometry())
        self.mode = ""
        self.on = False
        self.parts = []
        self.bursts = []
        self._next = 0.0
        self._last = time.time()
        self.timer = QTimer(self)
        self.timer.setInterval(16)
        self.timer.timeout.connect(self.tick)

    def _topmost(self):
        try:
            if _user32 is not None:
                _user32.SetWindowPos(int(self.winId()), ctypes.c_void_p(-1),
                                     0, 0, 0, 0, 0x0002 | 0x0001 | 0x0010)
        except Exception:
            pass

    def start(self, mode="petal"):
        if mode not in MODES:
            mode = "petal"
        self.mode = mode
        self.on = True
        self.parts = []
        self.bursts = []
        scr = QApplication.primaryScreen().geometry()
        self.setGeometry(scr)
        w, h = scr.width(), scr.height()
        now = time.time()
        self._next = now + random.uniform(0.3, 1.0)
        if mode == "petal":
            self.parts = [self._petal(w, h, first=True) for _ in range(70)]
        elif mode == "leaf":
            self.parts = [self._leaf(w, h, first=True) for _ in range(46)]
        elif mode == "firefly":
            self.parts = [self._fly(w, h, first=True) for _ in range(38)]
        elif mode == "meteor":
            self.parts = []
        elif mode == "firework":
            self.parts = []
        self.show()
        self.raise_()
        self._topmost()
        self._last = now
        self.timer.start()

    def stop(self):
        self.on = False
        self.timer.stop()
        self.parts = []
        self.bursts = []
        self.hide()

    def set_mode(self, mode):
        if mode == self.mode and self.on:
            return
        self.start(mode)

    # ---------- 粒子 ----------
    def _petal(self, w, h, first=False):
        return {"x": random.uniform(-40, w + 40),
                "y": random.uniform(-h * 0.2, h) if first else random.uniform(-60, -10),
                "vx": random.uniform(-16, 6), "vy": random.uniform(22, 60),
                "r": random.uniform(3.2, 7.0), "ph": random.uniform(0, 6.28),
                "sw": random.uniform(12, 34), "rot": random.uniform(0, 6.28),
                "vr": random.uniform(-1.8, 1.8),
                "c": random.choice(((255, 186, 206), (255, 205, 220), (250, 170, 196),
                                    (255, 226, 236))), "a": random.uniform(0.55, 0.95)}

    def _leaf(self, w, h, first=False):
        return {"x": random.uniform(-30, w + 30),
                "y": random.uniform(-h * 0.2, h) if first else random.uniform(-60, -10),
                "vx": random.uniform(-20, 12), "vy": random.uniform(34, 78),
                "r": random.uniform(4.5, 9.0), "ph": random.uniform(0, 6.28),
                "sw": random.uniform(14, 38), "rot": random.uniform(0, 6.28),
                "vr": random.uniform(-2.2, 2.2),
                "c": random.choice(((214, 128, 58), (232, 162, 74), (188, 88, 46),
                                    (243, 196, 96), (160, 104, 52))), "a": random.uniform(0.6, 0.95)}

    def _fly(self, w, h, first=False):
        return {"x": random.uniform(0, w),
                "y": random.uniform(0, h) if first else random.uniform(h * 0.3, h),
                "vx": random.uniform(-10, 10), "vy": random.uniform(-12, 4),
                "r": random.uniform(1.6, 3.2), "ph": random.uniform(0, 6.28),
                "sp": random.uniform(0.8, 2.0), "a": random.uniform(0.4, 1.0)}

    # ---------- 帧 ----------
    def tick(self):
        if not self.on:
            return
        now = time.time()
        dt = min(0.05, now - self._last)
        self._last = now
        w, h = self.width(), self.height()
        m = self.mode
        if m in ("petal", "leaf"):
            for p in self.parts:
                p["ph"] += dt * 1.2
                p["x"] += (p["vx"] + math.sin(p["ph"]) * p["sw"]) * dt
                p["y"] += p["vy"] * dt
                p["rot"] += p["vr"] * dt
                if p["y"] > h + 30 or p["x"] < -80 or p["x"] > w + 80:
                    fn = self._petal if m == "petal" else self._leaf
                    p.update(fn(w, h))
        elif m == "firefly":
            for p in self.parts:
                p["ph"] += dt * p["sp"]
                p["x"] += (p["vx"] + math.sin(p["ph"] * 0.7) * 8) * dt
                p["y"] += (p["vy"] + math.cos(p["ph"] * 0.5) * 6) * dt
                if p["x"] < -20:
                    p["x"] = w + 20
                elif p["x"] > w + 20:
                    p["x"] = -20
                if p["y"] < -20:
                    p["y"] = h + 20
                elif p["y"] > h + 20:
                    p["y"] = -20
        elif m == "meteor":
            if now >= self._next:
                self._next = now + random.uniform(0.7, 1.8)
                x0 = random.uniform(w * 0.15, w * 1.0)
                y0 = random.uniform(-20, h * 0.35)
                ang = random.uniform(2.55, 2.95)   # 左下方向
                sp = random.uniform(620, 980)
                self.parts.append({"x": x0, "y": y0,
                                   "vx": math.cos(ang) * sp, "vy": math.sin(ang) * sp,
                                   "life": random.uniform(0.55, 0.95), "t": 0.0,
                                   "ln": random.uniform(70, 150), "w": random.uniform(1.4, 2.6)})
            for p in list(self.parts):
                p["t"] += dt
                p["x"] += p["vx"] * dt
                p["y"] += p["vy"] * dt
                if p["t"] >= p["life"]:
                    self.parts.remove(p)
        elif m == "firework":
            if now >= self._next:
                self._next = now + random.uniform(0.9, 2.0)
                cx = random.uniform(w * 0.12, w * 0.88)
                cy = random.uniform(h * 0.12, h * 0.48)
                n = random.randint(36, 64)
                col = random.choice(((255, 196, 120), (140, 220, 255), (255, 150, 180),
                                     (180, 255, 170), (250, 240, 200)))
                for i in range(n):
                    ang = random.uniform(0, 6.28)
                    sp = random.uniform(70, 260)
                    self.bursts.append({"x": cx, "y": cy, "vx": math.cos(ang) * sp,
                                        "vy": math.sin(ang) * sp, "life": random.uniform(0.7, 1.4),
                                        "t": 0.0, "c": col, "r": random.uniform(1.2, 2.4)})
            for p in list(self.bursts):
                p["t"] += dt
                p["vy"] += 120 * dt
                p["vx"] *= 0.985
                p["x"] += p["vx"] * dt
                p["y"] += p["vy"] * dt
                if p["t"] >= p["life"]:
                    self.bursts.remove(p)
        self.update()

    def paintEvent(self, _):
        if not self.on:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        m = self.mode
        if m == "petal":
            for q in self.parts:
                r = q["r"]
                p.save()
                p.translate(q["x"], q["y"])
                p.rotate(math.degrees(q["rot"]))
                c = QColor(*q["c"])
                c.setAlpha(int(255 * q["a"]))
                g = QLinearGradient(-r, -r, r, r)
                g.setColorAt(0.0, QColor(255, 240, 246, c.alpha()))
                g.setColorAt(0.6, c)
                g.setColorAt(1.0, QColor(240, 140, 172, c.alpha()))
                p.setPen(Qt.NoPen)
                p.setBrush(g)
                p.drawEllipse(QPointF(0, 0), r, r * 0.62)
                p.setBrush(QColor(255, 255, 255, int(90 * q["a"])))
                p.drawEllipse(QPointF(-r * 0.25, -r * 0.2), r * 0.32, r * 0.2)
                p.restore()
        elif m == "leaf":
            for q in self.parts:
                r = q["r"]
                p.save()
                p.translate(q["x"], q["y"])
                p.rotate(math.degrees(q["rot"]))
                c = QColor(*q["c"])
                c.setAlpha(int(255 * q["a"]))
                p.setPen(Qt.NoPen)
                p.setBrush(c)
                p.drawEllipse(QPointF(0, 0), r, r * 0.45)
                p.setPen(QPen(QColor(120, 70, 30, int(150 * q["a"])), 1.0))
                p.drawLine(QPointF(-r * 0.8, 0), QPointF(r * 0.8, 0))
                p.restore()
        elif m == "firefly":
            for q in self.parts:
                pulse = 0.55 + 0.45 * math.sin(q["ph"] * 1.7)
                a = int(255 * q["a"] * pulse)
                r = q["r"]
                g = QRadialGradient(QPointF(q["x"], q["y"]), r * 5)
                g.setColorAt(0.0, QColor(255, 246, 170, a))
                g.setColorAt(0.35, QColor(250, 226, 120, int(a * 0.55)))
                g.setColorAt(1.0, QColor(230, 200, 90, 0))
                p.setPen(Qt.NoPen)
                p.setBrush(g)
                p.drawEllipse(QPointF(q["x"], q["y"]), r * 5, r * 5)
                p.setBrush(QColor(255, 255, 220, min(255, a + 40)))
                p.drawEllipse(QPointF(q["x"], q["y"]), r, r)
        elif m == "meteor":
            for q in self.parts:
                k = 1.0 - q["t"] / max(0.01, q["life"])
                vx, vy = q["vx"], q["vy"]
                sp = max(1.0, math.hypot(vx, vy))
                ux, uy = vx / sp, vy / sp
                x1, y1 = q["x"] - ux * q["ln"], q["y"] - uy * q["ln"]
                g = QLinearGradient(x1, y1, q["x"], q["y"])
                g.setColorAt(0.0, QColor(200, 225, 255, 0))
                g.setColorAt(0.7, QColor(220, 238, 255, int(120 * k)))
                g.setColorAt(1.0, QColor(255, 255, 255, int(255 * k)))
                p.setPen(QPen(g, q["w"]))
                p.drawLine(QPointF(x1, y1), QPointF(q["x"], q["y"]))
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(255, 255, 255, int(230 * k)))
                p.drawEllipse(QPointF(q["x"], q["y"]), 2.2, 2.2)
        elif m == "firework":
            p.setPen(Qt.NoPen)
            for q in self.bursts:
                k = 1.0 - q["t"] / max(0.01, q["life"])
                c = QColor(*q["c"])
                c.setAlpha(int(255 * k))
                p.setBrush(c)
                p.drawEllipse(QPointF(q["x"], q["y"]), q["r"] * (0.4 + 0.8 * k), q["r"] * (0.4 + 0.8 * k))
                # 短拖尾
                p.setPen(QPen(QColor(q["c"][0], q["c"][1], q["c"][2], int(120 * k)), 1.0))
                p.drawLine(QPointF(q["x"], q["y"]),
                           QPointF(q["x"] - q["vx"] * 0.05, q["y"] - q["vy"] * 0.05))
                p.setPen(Qt.NoPen)
        p.end()
