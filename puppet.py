# -*- coding: utf-8 -*-
"""可动皮套：把 see-through 拆出来的部件按层叠起来，并叠加呼吸 / 眨眼 / 追视 / 说话 / 飘发。

单皮套换表情：身体 / 衣服 / 头发 / 脸永远用 normal 的 parts/，情绪只叠加
「腮红 / 眉 / 眼 / 嘴 / 眼泪」等对齐好的表情层（expressions/<mood>/expr.json + *.png），
不换姿势、不换衣装；normal 时保留原生睁眼、眨眼、追视（虹膜转动）和会说话的嘴型。
素材：assets/live2d/
  model.json                     {canvas, crop, moods, expressions}
  meta_normal.json / parts/*.png  normal 皮套（部件，眼睛左右拆开）
  expressions/<mood>/            表情叠加层（hide 隐藏的原生部件 + parts 叠加图）
"""
import json
import math
import os
import time

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QPainter, QPixmap

HEAD_PREFIX = ("face", "nose", "mouth", "eyebrow", "eyelash", "eyewhite",
               "irides", "front_hair")
HEAD_ONLY = {"face", "nose", "mouth", "front_hair"}
# 表情叠加层的绘制顺序（腮红垫底、眼泪盖在最上）
EXPR_ROLES = ("blush", "brow", "eyes", "mouth", "tear")


class MoodSet:
    """一套情绪的部件与几何信息。"""

    def __init__(self, folder, meta, parts_dir):
        self.folder = folder
        self.order = meta.get("order", [])
        self.boxes = meta.get("boxes", {})
        self.parts = {}
        for nm in self.order:
            pm = QPixmap(os.path.join(parts_dir, nm + ".png"))
            if not pm.isNull():
                self.parts[nm] = pm
        def is_head(n):
            return n in HEAD_PREFIX or n.split("_")[0] in HEAD_PREFIX
        self.head = [n for n in self.order if is_head(n)]
        self.body = [n for n in self.order if n not in self.head]
        self.hairback = [n for n in self.body if n.startswith("back_hair")]
        self.shawl = [n for n in self.body if n.startswith("shawl_")]
        self.body_rest = [n for n in self.body if n not in self.hairback and n not in self.shawl]
        self.eyes = [n for n in self.order if n.split("_")[0] in ("eyewhite", "irides", "eyelash")]
        self.irides = [n for n in self.order if n.startswith("irides")]
        self.has_split_eyes = any(n.startswith("irides") for n in self.order)

        def cbox(*names):
            x0 = y0 = 1e9
            x1 = y1 = -1
            for nm in names:
                b = self.boxes.get(nm)
                if not b:
                    continue
                x0 = min(x0, b[0]); y0 = min(y0, b[1])
                x1 = max(x1, b[2]); y1 = max(y1, b[3])
            if x1 < 0:
                return None
            return (x0, y0, x1, y1)

        fb = cbox(*self.head)
        self.o_head = ((fb[0] + fb[2]) / 2.0, (fb[1] + fb[3]) / 2.0) if fb else (384, 300)
        eb = cbox(*self.eyes) or fb
        self.o_eye = ((eb[0] + eb[2]) / 2.0, (eb[1] + eb[3]) / 2.0) if eb else self.o_head
        mb = cbox("mouth")
        self.o_mouth = ((mb[0] + mb[2]) / 2.0, (mb[1] + mb[3]) / 2.0) if mb else self.o_head
        bb = cbox(*self.hairback)
        self.o_hairb = ((bb[0] + bb[2]) / 2.0, (bb[1] + bb[3]) / 2.0) if bb else (384, 300)
        hf = cbox("front_hair")
        self.o_hairf = ((hf[0] + hf[2]) / 2.0, (hf[1] + hf[3]) / 2.0) if hf else (384, 200)
        # 披肩挂点：靠脖子那侧的顶部（左片右缘、右片左缘）
        sl = cbox("shawl_L")
        sr = cbox("shawl_R")
        self.o_shawlL = (sl[2], sl[1] + 6) if sl else (348, 300)
        self.o_shawlR = (sr[0], sr[1] + 6) if sr else (432, 300)
        ab = cbox(*self.order)
        self.foot_y = ab[3] if ab else 750
        self.o_body = (384.0, float(self.foot_y))


class Puppet:
    def __init__(self, folder):
        self.folder = folder
        self.sets = {}
        self.mood = "normal"
        self.look = (0.0, 0.0)
        self.mouth = 0.0
        self.next_blink = time.time() + 2.5
        self.blink_until = 0.0
        self.talk_until = 0.0
        self._cache = {}
        # 帧缓存：部件按当前高度预缩放/裁剪，避免每帧对 20 张 768px 大图做平滑缩放（卡顿主因）
        self._tiles = {}
        self._tiles_h = 0
        self._expr_tiles = {}
        self._expr_key = None
        self.exprs = {}
        self.load()

    # ---------------- 资源 ----------------
    def load(self):
        mp = os.path.join(self.folder, "model.json")
        model = json.load(open(mp, encoding="utf-8")) if os.path.exists(mp) else {}
        self.model = model
        self.canvas = tuple(model.get("canvas", [768, 768]))
        self.crop = tuple(model.get("crop", [130, 1, 637, 750]))
        self.crop_w = self.crop[2] - self.crop[0]
        self.crop_h = self.crop[3] - self.crop[1]
        moods = model.get("moods") or ["normal"]
        for m in moods:
            if m == "normal":
                meta_path = os.path.join(self.folder, "meta_normal.json")
                parts_dir = os.path.join(self.folder, "parts")
            else:
                meta_path = os.path.join(self.folder, "moods", m, "meta.json")
                parts_dir = os.path.join(self.folder, "moods", m, "parts")
            if not (os.path.exists(meta_path) and os.path.isdir(parts_dir)):
                continue
            meta = json.load(open(meta_path, encoding="utf-8"))
            ms = MoodSet(os.path.join(self.folder, m), meta, parts_dir)
            if ms.parts:
                self.sets[m] = ms
        if "normal" not in self.sets and self.sets:
            self.sets["normal"] = next(iter(self.sets.values()))
        self.mood = "normal"

        # 表情叠加层：expressions/<mood>/expr.json（hide 隐藏原生部件 + parts 叠加图）
        self.exprs = {}
        self.expr_order = []
        exp_names = model.get("expressions") or [m for m in moods if m != "normal"]
        for m in exp_names:
            d = os.path.join(self.folder, "expressions", m)
            ej = os.path.join(d, "expr.json")
            if not (os.path.isdir(d) and os.path.exists(ej)):
                continue
            try:
                cfg = json.load(open(ej, encoding="utf-8"))
            except Exception:
                continue
            parts = {}
            for role, fn in (cfg.get("parts") or {}).items():
                pm = QPixmap(os.path.join(d, fn))
                if not pm.isNull():
                    parts[role] = pm
            if parts:
                self.exprs[m] = {"hide": set(cfg.get("hide") or []), "parts": parts}
                self.expr_order.append(m)

    def moods(self):
        """可用的情绪名：normal + 已加载的表情叠加层（happy/angry/shy）。"""
        return ["normal"] + list(self.expr_order)

    def set_mood(self, mood):
        """切换表情（单皮套换脸）。成功返回 True；未知情绪返回 False 且不改当前表情。"""
        if mood == "normal":
            self.mood = "normal"
            return True
        if mood in self.exprs:
            self.mood = mood
            return True
        return False

    def _scaled_tiles(self, height):
        """把 normal 皮套部件按目标高度预缩放并裁到有效像素（按高度缓存，切换表情不用重算）。"""
        h = max(40, int(round(height)))
        if self._tiles_h != h or not self._tiles:
            s = h / float(self.crop_h)
            ms = self.skin()
            tiles = {}
            for n, pm in ms.parts.items():
                b = ms.boxes.get(n)
                if b:
                    pad = 2
                    x0 = max(0, int(b[0]) - pad)
                    y0 = max(0, int(b[1]) - pad)
                    x1 = min(pm.width(), int(b[2]) + pad)
                    y1 = min(pm.height(), int(b[3]) + pad)
                    if x1 <= x0 or y1 <= y0:
                        x0, y0, x1, y1 = 0, 0, pm.width(), pm.height()
                else:
                    x0, y0, x1, y1 = 0, 0, pm.width(), pm.height()
                sub = pm.copy(x0, y0, x1 - x0, y1 - y0)
                tw = max(1, int(round((x1 - x0) * s)))
                th = max(1, int(round((y1 - y0) * s)))
                tiles[n] = (sub.scaled(tw, th, Qt.IgnoreAspectRatio,
                                       Qt.SmoothTransformation), x0, y0)
            self._tiles = tiles
            self._tiles_h = h
        return self._tiles

    def _expr_tiles_for(self, height):
        """当前表情叠加层按目标高度缩放（表情/高度变化才重算）。"""
        dt = max(40, int(round(height)))
        key = (self.mood, dt)
        if self._expr_key != key:
            s = dt / float(self.crop_h)
            tw = max(1, int(round(self.canvas[0] * s)))
            th = max(1, int(round(self.canvas[1] * s)))
            cache = {}
            exp = self.expression()
            if exp:
                for role in EXPR_ROLES:
                    pm = exp["parts"].get(role)
                    if pm is not None:
                        cache[role] = pm.scaled(tw, th, Qt.IgnoreAspectRatio,
                                                Qt.SmoothTransformation)
            self._expr_tiles = cache
            self._expr_key = key
        return self._expr_tiles

    def expression(self):
        """当前表情的叠加层（normal 或未知情绪返回 None，走 normal 本体分支）。"""
        if self.mood == "normal":
            return None
        return self.exprs.get(self.mood)

    def size_for(self, height):
        h = max(40, int(height))
        w = max(1, int(round(h * self.crop_w / self.crop_h)))
        return w, h

    def current(self):
        return self.sets.get(self.mood) or self.sets.get("normal") or next(iter(self.sets.values()))

    # ---------------- 绘制 ----------------
    def skin(self):
        """永远是 normal 这一张皮套（身体/头/发不随情绪变）。"""
        return self.sets.get("normal") or self.current()

    def composite(self, height, mood=None):
        """静态合成一张：normal 皮套 + 当前表情叠加。"""
        if mood:
            self.set_mood(mood)
        ms = self.skin()
        exp = self.expression()
        hidden = exp["hide"] if exp else set()
        tw, th = self.size_for(height)
        pm = QPixmap(tw, th)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.scale(th / float(self.crop_h), th / float(self.crop_h))
        p.translate(-self.crop[0], -self.crop[1])
        for n in ms.order:
            if n in hidden:
                continue
            px = ms.parts.get(n)
            if px is not None:
                p.drawPixmap(0, 0, px)
        if exp:
            for role in EXPR_ROLES:
                px = exp["parts"].get(role)
                if px is not None:
                    p.drawPixmap(0, 0, px)
        p.end()
        return pm

    def draw(self, p, rect, now=None):
        now = time.time() if now is None else now
        ms = self.skin()                       # 永远 normal 皮套
        exp = self.expression()                # 当前表情叠加（normal 为 None）
        hidden = exp["hide"] if exp else set()
        height = max(40, int(round(rect.height())))
        s = height / float(self.crop_h)
        tiles = self._scaled_tiles(height)     # 预缩放后的部件
        etiles = self._expr_tiles_for(height)  # 预缩放后的表情叠加层

        p.save()
        p.translate(rect.left(), rect.top())
        p.setRenderHint(p.RenderHint.SmoothPixmapTransform, True)
        p.setRenderHint(p.RenderHint.Antialiasing, True)
        p.translate(-self.crop[0] * s, -self.crop[1] * s)

        def dr(n):
            t = tiles.get(n)
            if t is not None:
                # 整数坐标 1:1 绘制预缩放 tile，避免浮点坐标触发 subpixel 插值
                p.drawPixmap(int(round(t[1] * s)), int(round(t[2] * s)), t[0])

        def axy(a):
            return a[0] * s, a[1] * s

        lx, ly = self.look
        look_x = max(-1.0, min(1.0, lx))
        look_y = max(-1.0, min(1.0, ly))

        t = now
        breathe = math.sin(t * 1.6)
        # 头：底色小幅摆动 + 随鼠标轻轻侧过去（虹膜追视时脸也跟着偏一点）
        head_deg = math.sin(t * 0.9) * 0.9 + look_x * 3.2
        head_dy = (math.sin(t * 1.6 + 0.4) * 1.0 + look_y * 1.0) * s
        head_dx = look_x * 1.6 * s                  # 轻微左右平移，增强"侧脸"感
        hairb_deg = math.sin(t * 1.25) * 1.1 - look_x * 0.8
        hairf_deg = math.sin(t * 1.45 + 0.7) * 0.8 - look_x * 0.8
        # 披肩：各自绕脖子挂点轻轻摆，左右略错相位
        shawl_l_deg = math.sin(t * 0.85) * 0.25 + look_x * 0.35
        shawl_r_deg = math.sin(t * 0.85 + 0.45) * 0.25 + look_x * 0.35

        if now > self.next_blink:
            self.blink_until = now + 0.13
            self.next_blink = now + 2.6 + (int(now * 1000) % 1000) / 1000.0 * 3.2
        eye_sy = 0.08 if (now < self.blink_until and ms.has_split_eyes) else 1.0

        iris_dx = look_x * 3.2 * s
        iris_dy = look_y * 2.0 * s
        mouth_open = self.mouth

        # 身体（呼吸，绕着脚底）
        p.save()
        bx, by = axy(ms.o_body)
        p.translate(bx, by + breathe * 2.2 * s)
        p.scale(1.0, 1.0 + breathe * 0.006)
        p.translate(-bx, -by)
        # 后发
        if ms.hairback:
            p.save()
            hx, hy = axy(ms.o_hairb)
            p.translate(hx, hy); p.rotate(hairb_deg); p.translate(-hx, -hy)
            for n in ms.hairback:
                dr(n)
            p.restore()
        for n in ms.body_rest:
            dr(n)
        # 披肩两片：绕脖子挂点轻轻摆动（脖子上的叶纹/项链属于 topwear，保持不动）
        for n in ms.shawl:
            if n not in tiles:
                continue
            if n.endswith("_L"):
                sx, sy = axy(ms.o_shawlL); deg = shawl_l_deg
            else:
                sx, sy = axy(ms.o_shawlR); deg = shawl_r_deg
            p.save()
            p.translate(sx, sy); p.rotate(deg); p.translate(-sx, -sy)
            dr(n)
            p.restore()

        # 头（旋转 + 上下 + 随视线轻微侧移）
        p.save()
        hx, hy = axy(ms.o_head)
        p.translate(hx + head_dx, hy + head_dy)
        p.rotate(head_deg)
        p.translate(-hx, -hy)
        # 头底（脸/鼻等；眉、眼、嘴、前发另行处理）
        for n in ms.head:
            if (n in ms.eyes or n.split("_")[0] == "mouth"
                    or n.startswith("front_hair") or n.startswith("eyebrow")):
                continue                        # 眉/眼/嘴/前发下面单独画（normal 时只画一次）
            if n in hidden:                     # 表情态隐藏原生眉
                continue
            dr(n)

        if exp:
            # ---- 单皮套换表情：叠加对齐后的腮红 / 眉 / 闭眼 / 嘴 / 眼泪 ----
            for role in EXPR_ROLES:
                px = etiles.get(role)
                if px is not None:
                    p.drawPixmap(0, 0, px)
        else:
            # ---- normal：原生睁眼（眨眼 / 追视） + 会说话的嘴 ----
            for n in ms.head:                   # 眉毛
                if n.startswith("eyebrow") and n not in hidden:
                    dr(n)
            if ms.eyes:
                ex, ey = axy(ms.o_eye)
                p.save()
                p.translate(ex, ey)
                p.scale(1.0, eye_sy)
                p.translate(-ex, -ey)
                for n in ms.eyes:
                    if n not in tiles:
                        continue
                    if n.startswith("irides"):
                        p.save(); p.translate(iris_dx, iris_dy); dr(n); p.restore()
                    else:
                        dr(n)
                p.restore()
            # 嘴
            mx, my = axy(ms.o_mouth)
            p.save()
            p.translate(mx, my - mouth_open * 1.2 * s)
            p.scale(1.0, 1.0 + mouth_open * 0.45)
            p.translate(-mx, -my)
            for n in ms.head:
                if n.split("_")[0] == "mouth":
                    dr(n)
            p.restore()
        # 前发
        for n in ms.head:
            if n.startswith("front_hair"):
                if n not in tiles:
                    continue
                fxx, fyy = axy(ms.o_hairf)
                p.save()
                p.translate(fxx, fyy); p.rotate(hairf_deg); p.translate(-fxx, -fyy)
                dr(n)
                p.restore()
        p.restore()   # 头
        p.restore()   # 身体
        p.restore()   # 函数开头
