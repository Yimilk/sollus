# -*- coding: utf-8 -*-
"""security_messages 安全消息日志模块测试（无外网）。"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

SCENE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCENE))

import security_messages as sm  # noqa: E402


class TestSecurityMessages(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._orig_log = sm.LOG_FILE
        sm.LOG_FILE = os.path.join(self.tmp.name, "security_messages.log")
        sm._RECENT.clear()

    def tearDown(self):
        sm.LOG_FILE = self._orig_log
        sm._RECENT.clear()
        self.tmp.cleanup()

    def test_is_risk_text(self):
        self.assertTrue(sm.is_risk_text("检测到高危端口暴露到全网：445"))
        self.assertTrue(sm.is_risk_text("你的网络存在风险，端口 135 正在被监听"))
        self.assertTrue(sm.is_risk_text("⚠ 高危端口暴露到全网：高危服务 445(SMB)"))
        self.assertFalse(sm.is_risk_text("你好呀，今天天气不错"))
        self.assertFalse(sm.is_risk_text("风险投资是什么意思"))
        self.assertFalse(sm.is_risk_text("……正在接入本地节点…"))

    def test_record_speech_writes_and_dedups(self):
        self.assertTrue(sm.record_speech("⚠ 检测到异常外联：7800 → 1.2.3.4"))
        self.assertFalse(sm.record_speech("⚠ 检测到异常外联：7800 → 1.2.3.4"))
        self.assertFalse(sm.record_speech("普通聊天不应该被记录"))
        lines = sm.recent(5)
        self.assertEqual(len(lines), 1)
        self.assertIn("[sollus]", lines[0])
        self.assertIn("异常外联", lines[0])
        self.assertIn("警告", lines[0])  # 分级：异常外联按警告记

    def test_record_alert_dedup_with_speech(self):
        alert = {
            "title": "高危端口暴露到全网",
            "severity": "high",
            "message": "高危服务 445(SMB) 监听 0.0.0.0:445",
            "ts": "2026-12-21T13:30:00+08:00",
        }
        self.assertTrue(sm.record_alert(alert))
        line = sm.recent(1)[0]
        self.assertIn("[高危]", line)
        self.assertIn("[安全中心]", line)
        self.assertIn("高危端口暴露到全网", line)
        self.assertIn("2026-12-21 13:30:00", line)
        # 她紧接着说出来的同一件事不重复记
        self.assertFalse(sm.record_speech("⚠ 高危端口暴露到全网：高危服务 445(SMB) 监听 0.0.0.0:445"))
        self.assertEqual(len(sm.recent(10)), 1)

    def test_recent_when_missing(self):
        self.assertEqual(sm.recent(5), [])

    def test_bad_input_never_raises(self):
        self.assertFalse(sm.record_speech(None))
        self.assertFalse(sm.record_speech(""))
        self.assertFalse(sm.record_alert(None))
        self.assertFalse(sm.record_alert({}))


if __name__ == "__main__":
    unittest.main()
