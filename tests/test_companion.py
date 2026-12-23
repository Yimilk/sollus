# -*- coding: utf-8 -*-
"""主动陪伴（看电脑）的筛选与去重逻辑测试：不联网、不调模型。"""
from __future__ import annotations

import os
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path

SCENE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCENE))

import pet_companion as pc  # noqa: E402

try:
    from PySide6.QtCore import QCoreApplication
except Exception:  # pragma: no cover
    QCoreApplication = None


class FakeScene(types.ModuleType):
    def __init__(self, info, idle=0.0):
        super().__init__("pet_scene")
        self._info = info
        self._idle = idle

    def _foreground_info(self):
        return dict(self._info)

    def idle_seconds(self):
        return self._idle


class TestFilters(unittest.TestCase):
    def test_sensitive_windows(self):
        self.assertTrue(pc._is_sensitive("1Password.exe", ""))
        self.assertTrue(pc._is_sensitive("chrome.exe", "Alipay - 支付宝"))
        self.assertTrue(pc._is_sensitive("msedge.exe", "InPrivate 浏览"))
        self.assertFalse(pc._is_sensitive("Code.exe", "main.py - Visual Studio Code"))

    def test_sig_ignores_dynamic_numbers(self):
        a = pc._sig_key("chrome.exe", "Bilibili - 1:23:45")
        b = pc._sig_key("Chrome.exe", "bilibili - 2:34:56")
        self.assertEqual(a, b)
        self.assertNotEqual(pc._sig_key("chrome.exe", "知乎"),
                            pc._sig_key("code.exe", "知乎"))

    def test_normalize_title(self):
        self.assertEqual(pc._norm_title("  Hello   WORLD 12  "), "hello world #")


class TestObserve(unittest.TestCase):
    def setUp(self):
        self._app = QCoreApplication.instance() if QCoreApplication else None
        self._orig_state = pc.STATE_FILE
        self._orig_scene = sys.modules.get("pet_scene")
        self.tmp = tempfile.TemporaryDirectory()
        pc.STATE_FILE = os.path.join(self.tmp.name, "companion_state.json")
        self.cfg = {
            "observe_on": True,
            "observe_min_minutes": 10,
            "observe_max_minutes": 20,
            "observe_retry_minutes": 4,
            "observe_idle_skip_seconds": 240,
            "mailbox_on": True,
            "desktop_notes_on": False,
            "persona": "测试人设",
        }
        self.cf = pc.CompanionFeatures(self.cfg, get_ai=lambda: None)
        self.cf._timer.stop()
        self.calls = []
        self.cf._start_ai = lambda msgs, mt, cb: self.calls.append((msgs, cb)) or True

    def tearDown(self):
        try:
            self.cf._timer.stop()
            self.cf.deleteLater()
        except Exception:
            pass
        pc.STATE_FILE = self._orig_state
        if self._orig_scene is None:
            sys.modules.pop("pet_scene", None)
        else:
            sys.modules["pet_scene"] = self._orig_scene
        self.tmp.cleanup()

    def _scene(self, info, idle=0.0):
        sys.modules["pet_scene"] = FakeScene(info, idle)

    def _win(self, proc="Code.exe", title="main.py - Visual Studio Code",
             fullscreen=False, cls="Chrome_WidgetWin_1"):
        return {"proc": proc, "title": title, "fullscreen": fullscreen,
                "cls": cls, "pid": 1}

    def test_observe_normal_window_then_dedup(self):
        self._scene(self._win(title="main.py - Visual Studio Code - 1"))
        now = 1_000_000.0
        self.cf._observe(now)
        self.assertEqual(len(self.calls), 1)
        prompt = self.calls[0][0][1]["content"]
        self.assertIn("Code.exe", prompt)
        self.assertIn("main.py", prompt)
        self.assertGreaterEqual(self.cf.next_observe, now + 10 * 60)

        # 同一个窗口（仅数字/时长变化）→ 不重复吐槽
        self._scene(self._win(title="main.py - Visual Studio Code - 2"))
        self.cf._observe(now + 20 * 60)
        self.assertEqual(len(self.calls), 1)
        # 换个程序 → 正常再看一眼
        self._scene(self._win("chrome.exe", "知乎 - Google Chrome"))
        self.cf._observe(now + 60 * 60)
        self.assertEqual(len(self.calls), 2)

    def test_observe_skips_sensitive(self):
        self._scene(self._win("chrome.exe", "支付宝 - 收银台"))
        self.cf._observe(1_000_000.0)
        self.assertEqual(self.calls, [])
        self.assertLessEqual(self.cf.next_observe, 1_000_000.0 + 4 * 60)

    def test_observe_skips_idle_fullscreen_and_shell(self):
        now = 1_000_000.0
        self._scene(self._win(), idle=999)
        self.cf._observe(now)
        self._scene(self._win(fullscreen=True))
        self.cf._observe(now)
        self._scene(self._win("explorer.exe", "资源管理器"))
        self.cf._observe(now)
        self.assertEqual(self.calls, [])

    def test_observe_skip_ignores_new_window_after_skip(self):
        now = 1_000_000.0
        self._scene(self._win("chrome.exe", "支付宝"))
        self.cf._observe(now)
        self.cf.last_observe_sig = ""
        self._scene(self._win("Code.exe", "main.py"))
        self.cf._observe(now + 30)
        self.assertEqual(len(self.calls), 1)

    def test_on_observe_drops_refusal_and_emits_notice(self):
        got = []
        self.cf.notice.connect(got.append)
        self.cf._on_observe("不想说。")
        self.assertEqual(got, [])
        self.cf._on_observe("又在写 bug 呢。")
        self.assertEqual(got, ["又在写 bug 呢。"])

    def test_note_is_silent(self):
        self.cf._write_note = lambda now, force=False: True  # 不真调模型
        self.assertTrue(hasattr(self.cf, "ask_write_note"))
        self.assertTrue(hasattr(self.cf, "ask_write_letter"))
        got = []
        self.cf.notice.connect(got.append)
        orig_desktop = pc.desktop_path
        pc.desktop_path = lambda: self.tmp.name
        try:
            self.cf._on_note("记得喝水，别老熬着。", force=True)
        finally:
            pc.desktop_path = orig_desktop
        self.assertEqual(got, [])  # 静默：不弹气泡、不发系统通知
        files = [f for f in os.listdir(self.tmp.name) if f.startswith("sollus的便签_")]
        self.assertEqual(len(files), 1)
        with open(os.path.join(self.tmp.name, files[0]), encoding="utf-8") as f:
            self.assertIn("记得喝水", f.read())

    def test_dnd_blocks_ai_calls(self):
        cf2 = pc.CompanionFeatures(self.cfg, get_ai=lambda: ("http://local", "m", ""),
                                   should_pause=lambda: True)
        try:
            cf2._timer.stop()
            # 真正的 _start_ai 会因 should_pause() 为真直接返回 False，不发起请求
            self.assertFalse(cf2.ask_write_note())
            self.assertFalse(cf2.ask_write_letter())
            self.assertFalse(cf2._write_note(time.time(), force=True))
            self.assertFalse(cf2._write_letter(time.time(), force=True))
        finally:
            cf2.deleteLater()


if __name__ == "__main__":
    unittest.main()
