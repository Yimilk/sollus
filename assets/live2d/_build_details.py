# -*- coding: utf-8 -*-
"""给单皮套补三处细节：
1) 重画 normal 嘴巴（原来是极淡的细线）→ 温柔的浅笑，清晰可见；
2) 把 topwear.png 拆成 topwear.png(身体+项链+叶纹) + shawl_L/R.png(披肩两片)，
   便于让披肩单独轻微摆动，而脖子上的叶纹与项链保持不动；
3) 输出同步到 FreeTool 输出目录的 live2d 副本。

原图备份为 parts/topwear_full.png / parts/mouth_original.png。
"""
import os, shutil, sys
from PIL import Image, ImageDraw

sys.stdout.reconfigure(encoding="utf-8")

SCENE = os.path.dirname(os.path.abspath(__file__))
COPY = r"D:/FreeTool/comfyUI-see-throufh/04_输出结果/live2d"
SPLIT_L, SPLIT_R = 348, 432


def make_mouth():
    """在 768 画布上画一个温柔的闭嘴浅笑（超采样，位置对齐原嘴）。"""
    S = 8
    x0, y0, x1, y1 = 378, 258, 404, 276
    tile = Image.new("RGBA", ((x1 - x0) * S, (y1 - y0) * S), (0, 0, 0, 0))
    d = ImageDraw.Draw(tile)
    # 弧线包围盒（超采样坐标）：嘴角约 (381,266)-(401,266)，最低约 y=270
    box = ((381 - x0) * S, (262 - y0) * S, (401 - x0) * S, (271 - y0) * S)
    d.arc(box, start=12, end=168, fill=(236, 168, 168, 150), width=20)   # 柔和唇色
    d.arc(box, start=12, end=168, fill=(112, 72, 70, 245), width=11)     # 描边
    tile = tile.resize((x1 - x0, y1 - y0), Image.LANCZOS)
    img = Image.open(os.path.join(SCENE, "parts", "mouth.png")).convert("RGBA")
    img.paste(tile, (x0, y0))
    return img


def split_topwear():
    src = Image.open(os.path.join(SCENE, "parts", "topwear.png")).convert("RGBA")
    W, H = src.size
    core = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    shl = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    shr = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    s, c, l, r = src.load(), core.load(), shl.load(), shr.load()
    for y in range(H):
        for x in range(W):
            px = s[x, y]
            if px[3] == 0:
                continue
            if x < SPLIT_L:
                l[x, y] = px
            elif x >= SPLIT_R:
                r[x, y] = px
            else:
                c[x, y] = px
    return core, shl, shr


def main():
    parts = os.path.join(SCENE, "parts")
    # 备份
    for fn, bak in (("topwear.png", "topwear_full.png"), ("mouth.png", "mouth_original.png")):
        p = os.path.join(parts, fn)
        b = os.path.join(parts, bak)
        if os.path.exists(p) and not os.path.exists(b):
            shutil.copy2(p, b)

    make_mouth().save(os.path.join(parts, "mouth.png"))
    core, shl, shr = split_topwear()
    core.save(os.path.join(parts, "topwear.png"))     # core 顶替 topwear（身体/项链/叶纹）
    shl.save(os.path.join(parts, "shawl_L.png"))
    shr.save(os.path.join(parts, "shawl_R.png"))
    print("scene parts updated: mouth, topwear(core), shawl_L, shawl_R")

    # 同步到输出副本
    cparts = os.path.join(COPY, "parts")
    os.makedirs(cparts, exist_ok=True)
    for fn in ("mouth.png", "mouth_original.png", "topwear.png", "topwear_full.png",
               "shawl_L.png", "shawl_R.png"):
        shutil.copy2(os.path.join(parts, fn), os.path.join(cparts, fn))
    print("copied to", cparts)


if __name__ == "__main__":
    main()
