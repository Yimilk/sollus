# -*- coding: utf-8 -*-
"""待办/提醒自然语言解析测试：相对时间关键词、固定短语、任务清洗。"""
from __future__ import annotations

import unittest

import pet_todo


class TodoParseTest(unittest.TestCase):
    NOW = 1797862800.0

    def _parse(self, text):
        return pet_todo.parse_reminder(text, now=self.NOW)

    def test_relative_words(self):
        cases = {
            "等会 睡觉": ("睡觉", 10),
            "等会提醒我睡觉": ("睡觉", 10),
            "待会儿提醒我关火": ("关火", 10),
            "一会儿提醒我喝水": ("喝水", 10),
            "马上提醒我开会": ("开会", 1),
        }
        for text, (task, minutes) in cases.items():
            with self.subTest(text=text):
                d = self._parse(text)
                self.assertIsNotNone(d, text)
                self.assertEqual(d["task"], task)
                self.assertAlmostEqual(d["due"] - self.NOW, minutes * 60, delta=1)

    def test_fixed_half_hour(self):
        d = self._parse("半小时后提醒我收衣服")
        self.assertEqual(d["task"], "收衣服")
        self.assertAlmostEqual(d["due"] - self.NOW, 30 * 60, delta=1)
        d = self._parse("一个半小时后提醒我出门")
        self.assertEqual(d["task"], "出门")
        self.assertAlmostEqual(d["due"] - self.NOW, 90 * 60, delta=1)

    def test_digit_relative_units(self):
        d = self._parse("30分钟后提醒我关火")
        self.assertEqual(d["task"], "关火")
        self.assertAlmostEqual(d["due"] - self.NOW, 30 * 60, delta=1)
        d = self._parse("3天后提醒我交房租")
        self.assertAlmostEqual(d["due"] - self.NOW, 3 * 86400, delta=1)

    def test_plain_todo_not_reminder(self):
        self.assertIsNone(self._parse("喝水"))
        self.assertIsNone(self._parse("十分重要的事情"))

    def test_absolute_and_daily_still_work(self):
        d = self._parse("每天9点提醒我喝水")
        self.assertEqual(d["task"], "喝水")
        self.assertEqual(d["repeat"], "daily")
        d = self._parse("明天下午3点提醒我交作业")
        self.assertEqual(d["task"], "交作业")
        self.assertIn("明天 15:00", d["label"])


if __name__ == "__main__":
    unittest.main()
