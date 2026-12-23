# -*- coding: utf-8 -*-
r"""生成 live2d 表情叠加层（expressions/<mood>/*.png + expr.json）。

思路：只有一张 normal 皮套（parts/ + meta_normal.json），情绪只替换「眉 / 眼 / 嘴」
和一点腮红，不动身体、衣服、头发。

- happy：来自 see-through 拆出的表情分层
  （..\..\..\..\FreeTool\comfyUI-see-throufh\04_输出结果\happy），
  用双眼质心做相似变换（缩放+旋转+平移）把表情的 brow/eyelash/mouth 对齐到 normal 面部坐标。
- angry / shy：用 normal 的部件做轻微的程序化形变
  （眼睛压扁、眉毛内端上下旋、重画嘴弧）+ 程序化腮红。

用法：python _build_overlays.py
生成完成后 model.json 里的 expressions 列表也会一起更新。
"""
import json
import math
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
PARTS = os.path.join(HERE, "parts")
DEFAULT_SRC = r"D:\FreeTool\comfyUI-see-throufh\04_输出结果"
OUT = os.path.join(HERE, "expressions")
CANVAS = (768, 768)

# normal 面部部件：表情态下需要隐藏的原生零件
FACE_HIDE = ["eyebrow_L", "eyebrow_R", "eyelash_L", "eyelash_R",
             "eyewhite_L", "eyewhite_R", "irides_L", "irides_R", "mouth"]


def load_rgba(path):
    return Image.open(path).convert("RGBA")


def wcentroid(img, thr=40):
    a = np.array(img)[:, :, 3].astype(float)
    a[a < thr] = 0
    tot = a.sum()
    if tot <= 0:
        return (0.0, 0.0)
    ys, xs = np.mgrid[0:a.shape[0], 0:a.shape[1]]
    return (float((xs * a).sum() / tot), float((ys * a).sum() / tot))


def _label(mask):
    """4 邻域连通域标记（纯 Python，够用）。"""
    from collections import deque
    h, w = mask.shape
    lab = np.zeros((h, w), dtype=np.int32)
    comps = []
    cur = 0
    for y in range(h):
        row = mask[y]
        if not row.any():
            continue
        for x in range(w):
            if row[x] and lab[y, x] == 0:
                cur += 1
                q = deque([(x, y)])
                lab[y, x] = cur
                pts = []
                while q:
                    cx, cy = q.popleft()
                    pts.append((cx, cy))
                    for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                        if 0 <= nx < w and 0 <= ny < h and mask[ny, nx] and lab[ny, nx] == 0:
                            lab[ny, nx] = cur
                            q.append((nx, ny))
                xs = [p[0] for p in pts]
                ys = [p[1] for p in pts]
                comps.append({"n": len(pts), "pts": pts,
                              "cx": sum(xs) / len(xs), "cy": sum(ys) / len(ys)})
    comps.sort(key=lambda c: -c["n"])
    return comps


def keep_comps(img, min_area=60, thr=40):
    """只保留面积 >= min_area 的连通块（去掉透明噪点，保留左右两只眼）。"""
    arr = np.array(img)
    comps = _label(arr[:, :, 3] > thr)
    keep = np.zeros(arr.shape[:2], dtype=bool)
    for c in comps:
        if c["n"] >= min_area:
            for (x, y) in c["pts"]:
                keep[y, x] = True
    out = arr.copy()
    out[~keep] = 0
    return Image.fromarray(out)


def affine_map(img, sL, sR, tL, tR, size=CANVAS):
    """相似变换：把源平面里的两点 sL/sR 映射到目标两点 tL/tR。"""
    sv = (sR[0] - sL[0], sR[1] - sL[1])
    tv = (tR[0] - tL[0], tR[1] - tL[1])
    scale = math.hypot(*tv) / max(1e-6, math.hypot(*sv))
    th = math.atan2(tv[1], tv[0]) - math.atan2(sv[1], sv[0])
    c, s = math.cos(th), math.sin(th)
    M = np.array([[scale * c, -scale * s], [scale * s, scale * c]])
    t = np.array([tL[0], tL[1]]) - M @ np.array([sL[0], sL[1]])
    Minv = np.linalg.inv(M)
    a, b = Minv[0, 0], Minv[0, 1]
    d, e = Minv[1, 0], Minv[1, 1]
    cc = -(a * t[0] + b * t[1])
    ff = -(d * t[0] + e * t[1])
    return img.transform(size, Image.AFFINE, (a, b, cc, d, e, ff), resample=Image.BICUBIC)


def rotate_about(img, pivot, deg):
    """绕 pivot 旋转（PIL rotate，正角在屏幕上为逆时针）。"""
    return img.rotate(deg, center=pivot, resample=Image.BICUBIC, expand=False)


def shift(img, dx, dy):
    return img.transform(img.size, Image.AFFINE, (1, 0, -dx, 0, 1, -dy), resample=Image.BICUBIC)


def scale_part(img, kx, ky, dx=0, dy=0):
    """绕自身 bbox 中心缩放并平移。"""
    bbox = img.getbbox()
    if bbox is None:
        return img
    cx, cy = (bbox[0] + bbox[2]) / 2.0, (bbox[1] + bbox[3]) / 2.0
    return img.transform(img.size, Image.AFFINE,
                         (1 / kx, 0, cx - cx / kx - dx / kx,
                          0, 1 / ky, cy - cy / ky - dy / ky),
                         resample=Image.BICUBIC)


def blush_layer(strength=0.5, color=(255, 150, 165),
                centers=((338, 252), (430, 250)), rx=26, ry=15):
    """程序化腮红：两团柔和径向椭圆。"""
    arr = np.zeros((CANVAS[1], CANVAS[0], 4), dtype=np.float32)
    Y, X = np.mgrid[0:CANVAS[1], 0:CANVAS[0]]
    for (cx, cy) in centers:
        r = ((X - cx) / rx) ** 2 + ((Y - cy) / ry) ** 2
        al = np.clip(1.0 - r, 0, 1) ** 1.6 * strength * 255
        for i in range(3):
            arr[:, :, i] = np.where(al > arr[:, :, 3], color[i], arr[:, :, i])
        arr[:, :, 3] = np.maximum(arr[:, :, 3], al)
    return Image.fromarray(arr.astype(np.uint8))


def tear_layer(pts=((343, 251, 5.5), (428, 249, 5.5)),
               color=(140, 195, 245), alpha=190):
    """委屈眼泪：小水滴（上尖下圆），落在脸颊上（避开垂下的发丝）。"""
    im = Image.new("RGBA", CANVAS, (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    for (cx, cy, r) in pts:
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=color + (alpha,))
        d.polygon(((cx, cy - r * 2.1), (cx - r * 0.8, cy - r * 0.2),
                   (cx + r * 0.8, cy - r * 0.2)), fill=color + (alpha,))
        d.ellipse((cx - r * 0.35, cy - r * 0.3, cx + r * 0.05, cy + r * 0.1),
                  fill=(255, 255, 255, 210))
    return im


def drawn_mouth(kind):
    """重画 sad / angry 的嘴（normal 的浅笑弧不能靠缩放变成哭脸/抿嘴）。"""
    x0, y0, x1, y1 = 372, 254, 412, 282
    S = 8
    tile = Image.new("RGBA", ((x1 - x0) * S, (y1 - y0) * S), (0, 0, 0, 0))
    d = ImageDraw.Draw(tile)
    if kind == "sad":       # 下撇的小哭脸
        box = ((381 - x0) * S, (262 - y0) * S, (401 - x0) * S, (271 - y0) * S)
        a0, a1, lw, sw = 192, 348, 18, 9
    else:                   # angry：抿成一条小弧
        box = ((382 - x0) * S, (265 - y0) * S, (400 - x0) * S, (272 - y0) * S)
        a0, a1, lw, sw = 198, 342, 15, 8
    d.arc(box, start=a0, end=a1, fill=(236, 168, 168, 140), width=lw)
    d.arc(box, start=a0, end=a1, fill=(112, 72, 70, 240), width=sw)
    tile = tile.resize((x1 - x0, y1 - y0), Image.LANCZOS)
    img = Image.new("RGBA", CANVAS, (0, 0, 0, 0))
    img.paste(tile, (x0, y0))
    return img


def build_seethrough(mood, src_dir, target_L, target_R):
    """happy / confused：把 see-through 表情层的眉、闭眼、嘴对齐到 normal 脸部。"""
    eyel = load_rgba(os.path.join(src_dir, mood, "eyelash.png"))
    cs = _label(np.array(eyel)[:, :, 3] > 40)
    cs = [c for c in cs if c["n"] >= 60]
    if len(cs) < 2:
        raise RuntimeError("%s: 找不到两只闭眼连通块" % mood)
    cs = sorted(cs[:2], key=lambda c: c["cx"])
    sL = (cs[0]["cx"], cs[0]["cy"])
    sR = (cs[1]["cx"], cs[1]["cy"])

    brow = affine_map(keep_comps(load_rgba(os.path.join(src_dir, mood, "eyebrow.png")), 20),
                      sL, sR, target_L, target_R)

    # 嘴：只保留靠近脸中下方的主连通块（去掉表情层里残留的零星透明噪点）
    mraw = load_rgba(os.path.join(src_dir, mood, "mouth.png"))
    mcomps = _label(np.array(mraw)[:, :, 3] > 40)
    mcomps = [c for c in mcomps if c["n"] >= 12]
    if mcomps:
        midx = (sL[0] + sR[0]) / 2.0
        midy = (sL[1] + sR[1]) / 2.0 + 35
        mcomps.sort(key=lambda c: (abs(c["cx"] - midx) + abs(c["cy"] - midy) * 0.6) - c["n"] * 0.02)
        pts = set(mcomps[0]["pts"])
        arr = np.array(mraw).copy()
        keep = np.zeros(arr.shape[:2], dtype=bool)
        for (x, y) in pts:
            keep[y, x] = True
        arr[~keep] = 0
        mouth_src = Image.fromarray(arr)
    else:
        mouth_src = mraw
    mouth = affine_map(mouth_src, sL, sR, target_L, target_R)
    eyes = affine_map(keep_comps(eyel, 60), sL, sR, target_L, target_R)
    return brow, eyes, mouth


def build_procedural(mood, parts_dir, normal_boxes):
    """sad / angry / shy：用 normal 的眉眼嘴做形变。"""
    eyes = Image.new("RGBA", CANVAS, (0, 0, 0, 0))
    cfg = {
        "sad":   {"eye_k": 0.74, "eye_dy": 2.2, "iris_k": 0.86, "brow_deg": 20, "brow_dy": -2.0, "brow_in": 1.2,
                  "mouth": (0.80, 0.78, 0, 1.6), "blush": 0.32, "blush_r": (26, 15)},
        "angry": {"eye_k": 0.64, "eye_dy": 1.4, "iris_k": 0.72, "brow_deg": 21, "brow_dy": 2.4, "brow_in": 1.8,
                  "mouth": (0.86, 0.70, 0, 1.4), "blush": 0.44, "blush_r": (26, 15)},
        "shy":   {"eye_k": 0.86, "eye_dy": 0.8, "iris_k": 0.95, "brow_deg": 5, "brow_dy": -1.2, "brow_in": 0.4,
                  "mouth": (0.82, 0.85, 0, 0.8), "blush": 0.80, "blush_r": (27, 16)},
    }[mood]
    for nm in ("eyewhite_L", "eyewhite_R", "eyelash_L", "eyelash_R", "irides_L", "irides_R"):
        part = load_rgba(os.path.join(parts_dir, nm + ".png"))
        k = cfg["iris_k"] if nm.startswith("irides") else cfg["eye_k"]
        part = scale_part(part, 1.0, k, 0, cfg["eye_dy"])
        eyes.alpha_composite(part)

    brow = Image.new("RGBA", CANVAS, (0, 0, 0, 0))
    for nm in ("eyebrow_L", "eyebrow_R"):
        part = load_rgba(os.path.join(parts_dir, nm + ".png"))
        bb = part.getbbox()
        if bb is None:
            continue
        # 旋转方向已用对比图确认：
        #   眉头抬高（八眉、委屈）= 左眉逆时针 / 右眉顺时针（degL=-θ, degR=+θ）
        #   眉头压低（怒眉）     = 左眉顺时针 / 右眉逆时针（degL=+θ, degR=-θ）
        if nm == "eyebrow_L":          # 左眉（画面左侧）：内端在右边
            pivot = (bb[2], (bb[1] + bb[3]) / 2.0)
            deg = -cfg["brow_deg"] if mood in ("sad", "shy") else cfg["brow_deg"]
            dx = cfg["brow_in"]
        else:
            pivot = (bb[0], (bb[1] + bb[3]) / 2.0)
            deg = cfg["brow_deg"] if mood in ("sad", "shy") else -cfg["brow_deg"]
            dx = -cfg["brow_in"]
        r = rotate_about(part, pivot, deg)
        r = shift(r, dx, cfg["brow_dy"])
        brow.alpha_composite(r)

    if mood in ("sad", "angry"):
        mouth = drawn_mouth(mood)
    else:
        mpart = load_rgba(os.path.join(parts_dir, "mouth.png"))
        mx, my, mdx, mdy = cfg["mouth"]
        mouth = scale_part(mpart, mx, my, mdx, mdy)
    blush = blush_layer(cfg["blush"], rx=cfg["blush_r"][0], ry=cfg["blush_r"][1])
    return brow, eyes, mouth, blush


def main():
    src_dir = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_SRC
    meta = json.load(open(os.path.join(HERE, "meta_normal.json"), encoding="utf-8"))
    target_L = wcentroid(load_rgba(os.path.join(PARTS, "eyelash_L.png")))
    target_R = wcentroid(load_rgba(os.path.join(PARTS, "eyelash_R.png")))
    print("normal 目标眼位:", target_L, target_R)

    os.makedirs(OUT, exist_ok=True)
    written = []
    for mood in ("happy",):
        brow, eyes, mouth = build_seethrough(mood, src_dir, target_L, target_R)
        strength = 0.48
        blush = blush_layer(strength)
        d = os.path.join(OUT, mood)
        os.makedirs(d, exist_ok=True)
        for role, im in (("blush", blush), ("brow", brow), ("eyes", eyes), ("mouth", mouth)):
            im.save(os.path.join(d, role + ".png"))
        json.dump({"hide": FACE_HIDE,
                   "parts": {"blush": "blush.png", "brow": "brow.png",
                             "eyes": "eyes.png", "mouth": "mouth.png"}},
                  open(os.path.join(d, "expr.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=2)
        written.append(mood)
        print("已生成:", mood)

    for mood in ("angry", "shy"):
        brow, eyes, mouth, blush = build_procedural(mood, PARTS, meta.get("boxes", {}))
        d = os.path.join(OUT, mood)
        os.makedirs(d, exist_ok=True)
        for role, im in (("blush", blush), ("brow", brow), ("eyes", eyes), ("mouth", mouth)):
            im.save(os.path.join(d, role + ".png"))
        json.dump({"hide": FACE_HIDE,
                   "parts": {"blush": "blush.png", "brow": "brow.png",
                             "eyes": "eyes.png", "mouth": "mouth.png"}},
                  open(os.path.join(d, "expr.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=2)
        written.append(mood)
        print("已生成:", mood)

    # 更新 model.json
    mp = os.path.join(HERE, "model.json")
    model = json.load(open(mp, encoding="utf-8")) if os.path.exists(mp) else {"canvas": list(CANVAS), "crop": [130, 1, 637, 750]}
    order = ["happy", "angry", "shy"]
    model["moods"] = ["normal"] + [m for m in order if m in written]
    model["expressions"] = [m for m in order if m in written]
    json.dump(model, open(mp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("OK ->", OUT)
    print("moods:", model["moods"])


if __name__ == "__main__":
    main()
