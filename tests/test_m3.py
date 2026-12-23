# -*- coding: utf-8 -*-
"""M3 隐写工具箱单元测试（标准库 unittest）。

运行：
  python -m unittest tests.test_m3 -v
"""
from __future__ import annotations

import random
import sys
import tempfile
import unittest
from pathlib import Path

SCENE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCENE))

from toolkit import Router, build_registry, stego
from toolkit import stego_extract

try:
    from PIL import Image
except Exception:  # pragma: no cover
    Image = None


def _make_png(path: Path, size=(64, 64)):
    rnd = random.Random(42)
    img = Image.new("RGB", size)
    px = img.load()
    for y in range(size[1]):
        for x in range(size[0]):
            px[x, y] = (rnd.randrange(256), rnd.randrange(256), rnd.randrange(256))
    img.save(path, format="PNG")
    return path


@unittest.skipIf(Image is None, "Pillow 不可用")
class TestStegoLsb(unittest.TestCase):
    def test_roundtrip_with_password(self):
        with tempfile.TemporaryDirectory() as d:
            cover = _make_png(Path(d) / "cover.png")
            payload = Path(d) / "secret.txt"
            data = b"hello yiluo stego \x00\x01\x02" + "内容".encode("utf-8")
            payload.write_bytes(data)
            cap = stego.capacity(cover, "pw123")
            self.assertGreater(cap["payload_capacity_bytes"], len(data))
            r = stego.lsb_hide(cover, payload, password="pw123")
            out = Path(r["out"])
            self.assertTrue(out.exists())
            got = stego.lsb_extract(out, "pw123")
            self.assertIsNotNone(got)
            self.assertEqual(got["payload"], data)
            with self.assertRaises(Exception):
                stego.lsb_extract(out, "wrong")
            det = stego.detect(out)
            self.assertTrue(det["suspicious"])
            self.assertTrue(any(f.get("method") == "lsb_container" for f in det["findings"]))
            ext = stego_extract.extract(out, "pw123")
            self.assertTrue(any(f.get("method") == "lsb_container" for f in ext["found"]))

    def test_no_password(self):
        with tempfile.TemporaryDirectory() as d:
            cover = _make_png(Path(d) / "c.png")
            r = stego.lsb_hide(cover, b"plain payload")
            got = stego.lsb_extract(r["out"])
            self.assertEqual(got["payload"], b"plain payload")
            self.assertFalse(got["meta"].get("encrypted"))

    def test_capacity_too_small(self):
        with tempfile.TemporaryDirectory() as d:
            cover = _make_png(Path(d) / "small.png", (8, 8))
            with self.assertRaises(ValueError):
                stego.lsb_hide(cover, b"x" * 500)


@unittest.skipIf(Image is None, "Pillow 不可用")
class TestStegoChunks(unittest.TestCase):
    def test_chunk_and_tail(self):
        with tempfile.TemporaryDirectory() as d:
            cover = _make_png(Path(d) / "c.png")
            r1 = stego.chunk_hide(cover, "hola-text")
            ext = stego_extract.extract(r1["out"])
            texts = [f.get("text", "") for f in ext["found"]]
            self.assertTrue(any("hola-text" in t for t in texts))
            payload = Path(d) / "p.bin"
            payload.write_bytes(b"TAIL-PAYLOAD-123")
            r2 = stego.tail_hide(cover, payload)
            ext2 = stego_extract.extract(r2["out"])
            self.assertTrue(any(f.get("method") == "tail_append" for f in ext2["found"]))

    def test_exif(self):
        with tempfile.TemporaryDirectory() as d:
            img = Image.new("RGB", (32, 32), (120, 200, 180))
            jpg = Path(d) / "x.jpg"
            img.save(jpg, format="JPEG")
            r = stego.exif_write(jpg, "exif-secret")
            rd = stego.exif_read(r["out"])
            self.assertIn("exif-secret", str(rd))


class TestRouterM3(unittest.TestCase):
    def setUp(self):
        self.router = Router(build_registry())

    def test_hide_route(self):
        hit = self.router.route("把 secret.txt 藏进 cover.png 密码 123")
        self.assertIsNotNone(hit)
        self.assertEqual(hit.tool, "stego_hide")
        self.assertEqual(hit.params.get("carrier"), "cover.png")
        self.assertEqual(hit.params.get("payload"), "secret.txt")
        self.assertEqual(hit.params.get("password"), "123")

    def test_extract_and_detect_route(self):
        hit = self.router.route("提取 cover.png 密码 123")
        self.assertEqual(hit.tool, "stego_extract")
        self.assertEqual(hit.params.get("path"), "cover.png")
        self.assertEqual(hit.params.get("password"), "123")
        hit2 = self.router.route("检测隐写 cover.png")
        self.assertEqual(hit2.tool, "stego_detect")

    def test_toolbox_route(self):
        hit = self.router.route("打开工具箱")
        self.assertEqual(hit.tool, "toolbox")


@unittest.skipIf(Image is None, "Pillow 不可用")
class TestToolsM3(unittest.TestCase):
    def test_registry_stego(self):
        with tempfile.TemporaryDirectory() as d:
            cover = _make_png(Path(d) / "cover.png")
            payload = Path(d) / "secret.txt"
            payload.write_bytes(b"registry-payload")
            reg = build_registry()
            out = Path(d) / "out.png"
            r = reg.call("stego_hide",
                        {"carrier": str(cover), "payload": str(payload),
                         "out": str(out), "password": "pw", "method": "lsb"},
                        confirm=True, source="test", ctx={"confirm": True})
            self.assertTrue(r.ok, r.message)
            r2 = reg.call("stego_extract", {"path": str(out), "password": "pw"},
                          source="test")
            self.assertTrue(r2.ok, r2.message)
            r3 = reg.call("stego_detect", {"path": str(out)}, source="test")
            self.assertTrue(r3.ok)
            self.assertTrue(r3.data.get("suspicious"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
