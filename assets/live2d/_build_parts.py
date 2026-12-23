# -*- coding: utf-8 -*-
"""把 see-through 生成的 normal.psd 拆成 Live2D 友好的部件，并另存一份 PSD + 给网页皮套用的 PNG。

- 眼睛类图层（eyebrow / eyelash / eyewhite / irides）按面部中线左右拆开，方便眨眼/追视
- 其余图层原样保留；图层顺序沿用原 PSD（底→顶）
- 输出：live2d/parts/*.png（整幅 768×768，保留画布坐标）、live2d/normal_live2d.psd、live2d/model.json
"""
import io
import json
import os
import sys

from PIL import Image
from psd_tools import PSDImage

sys.stdout.reconfigure(encoding="utf-8")

SRC = r"D:\FreeTool\comfyUI-see-throufh\04_输出结果\normal.psd"
OUT = r"D:\FreeTool\comfyUI-see-throufh\04_输出结果\live2d"
PARTS = os.path.join(OUT, "parts")
os.makedirs(PARTS, exist_ok=True)

psd = PSDImage.open(SRC)
W, H = psd.size
SPLIT_X = 389          # 面部中线（左右眼 324..455 的中心）

LAYERS = list(psd)     # 自底向上

def to_full(layer):
    """把图层抠成整幅 768×768 RGBA（保留原坐标位置）。"""
    canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    img = layer.topil()
    if img is None:
        return canvas
    if img.mode != "RGBA":
        img = img.convert("RGBA")
    l, t, r, b = layer.bbox
    canvas.alpha_composite(img, (max(0, l), max(0, t)))
    return canvas

def split_lr(full, x):
    left = full.copy()
    right = full.copy()
    left.paste((0, 0, 0, 0), (x, 0, W, H))
    right.paste((0, 0, 0, 0), (0, 0, x, H))
    return left, right

EYES = {
    "eyebrow": "eyebrow",
    "eyelash": "eyelash",
    "eyewhite": "eyewhite",
    "irides": "irides",
}

parts = []   # 底 → 顶
layers_for_psd = []

for i, layer in enumerate(LAYERS):
    name = layer.name.strip()
    full = to_full(layer)
    if name in EYES:
        l, r = split_lr(full, SPLIT_X)
        for side, img in (("L", l), ("R", r)):
            fn = f"{name}_{side}.png"
            img.save(os.path.join(PARTS, fn))
            parts.append({"name": f"{name}_{side}", "file": fn, "base": name, "side": side})
            layers_for_psd.append((f"{name}_{side}", img))
    else:
        fn = name.replace(" ", "_") + ".png"
        full.save(os.path.join(PARTS, fn))
        parts.append({"name": fn[:-4], "file": fn, "base": name, "side": ""})
        layers_for_psd.append((fn[:-4], full))

# 另存一份 PSD（LAYER 顺序：psd-tools 的 create_pixel_layer 加在末尾=最上层）
new_psd = PSDImage.new("RGBA", (W, H))
for nm, img in layers_for_psd:
    new_psd.create_pixel_layer(img, name=nm)
new_psd.save(os.path.join(OUT, "normal_live2d.psd"))

meta = {"canvas": [W, H], "split_x": SPLIT_X, "parts": parts}
io.open(os.path.join(OUT, "model.json"), "w", encoding="utf-8").write(
    json.dumps(meta, ensure_ascii=False, indent=1))

print("图层数:", len(parts))
print("顺序(底→顶):", [p["name"] for p in parts])
print("输出目录:", OUT)
