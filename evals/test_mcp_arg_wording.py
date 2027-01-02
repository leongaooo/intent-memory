# -*- coding: utf-8 -*-
"""MCP 侧整数 / id 参数的人话：不把 Python 原话、也不把「去提 issue」递给宿主。"""

import importlib.util
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("mcp_server_probe", REPO / "scripts" / "mcp_server.py")
mcp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mcp)

MEANING = ("这一格是条数，默认 5。", "0 条等于什么都没回。")


class NumberArgTest(unittest.TestCase):
    def test_default_when_absent(self):
        self.assertIsNone(mcp.number_arg("t", {}, "limit", 1, 20, *MEANING))

    def test_plain_int_passes(self):
        self.assertEqual(mcp.number_arg("t", {"limit": 7}, "limit", 1, 20, *MEANING), 7)

    def test_numeric_string_passes(self):
        """宿主把数字写成字符串很常见，能读就照读，别报错。"""
        self.assertEqual(mcp.number_arg("t", {"limit": "7"}, "limit", 1, 20, *MEANING), 7)

    def test_zero_is_not_absent(self):
        """0 以前被 `if args.get()` 当成"没给"，悄悄按默认跑。"""
        with self.assertRaises(ValueError) as caught:
            mcp.number_arg("t", {"limit": 0}, "limit", 1, 20, *MEANING)
        message = str(caught.exception)
        self.assertIn("给了 0", message)
        self.assertIn("1–20", message)
        self.assertIn("省掉 limit", message)

    def test_out_of_range_names_span(self):
        with self.assertRaises(ValueError) as caught:
            mcp.number_arg("t", {"budget": 10 ** 9}, "budget", 1, 5000, *MEANING)
        self.assertIn("超过上限（1–5000）", str(caught.exception))

    def test_chinese_number_is_human_sentence(self):
        with self.assertRaises(ValueError) as caught:
            mcp.number_arg("t", {"budget": "三千"}, "budget", 1, None, *MEANING)
        message = str(caught.exception)
        self.assertIn("「三千」", message)
        self.assertIn("不小于 1", message)
        self.assertNotIn("invalid literal", message)
        self.assertNotIn("base 10", message)

    def test_bool_is_not_a_number(self):
        with self.assertRaises(ValueError):
            mcp.number_arg("t", {"limit": True}, "limit", 1, 20, *MEANING)


class IdListArgTest(unittest.TestCase):
    MISSING = "缺 id 了。"

    def test_string_and_list(self):
        self.assertEqual(mcp.id_list_arg("t", {"id": " e-1 "}, "id", self.MISSING), ["e-1"])
        self.assertEqual(
            mcp.id_list_arg("t", {"id": ["e-1", " e-2 "]}, "id", self.MISSING), ["e-1", "e-2"]
        )

    def test_bare_number_is_human_sentence(self):
        with self.assertRaises(ValueError) as caught:
            mcp.id_list_arg("t", {"id": 123}, "id", self.MISSING)
        message = str(caught.exception)
        self.assertIn("给的是 123", message)
        self.assertIn("memory_brief", message)
        self.assertNotIn("not iterable", message)

    def test_list_with_number_names_the_item(self):
        with self.assertRaises(ValueError) as caught:
            mcp.id_list_arg("t", {"id": ["e-1", 2]}, "id", self.MISSING)
        self.assertIn('"e-1"', str(caught.exception))

    def test_absent_or_blank_uses_missing_text(self):
        for args in ({}, {"id": ""}, {"id": []}, {"id": ["  "]}):
            with self.assertRaises(ValueError) as caught:
                mcp.id_list_arg("t", args, "id", self.MISSING)
            self.assertEqual(str(caught.exception), self.MISSING)


class HandleCallTest(unittest.TestCase):
    """真库（临时库）跑一遍：错参数在 CLI 之前就被拦成人话。"""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="mcp-arg-"))
        self.addCleanup(shutil.rmtree, self.home, True)
        self.root = self.home / "store"
        self.root.mkdir()
        patches = mock.patch.dict(os.environ, {"HOME": str(self.home), "INTENT_HOME": str(self.root)})
        patches.start()
        self.addCleanup(patches.stop)
        from scripts import intent as cli

        cli.initialize(self.root)
        with mock.patch.object(sys, "argv", ["intent", "authorize", "--root", str(self.root), "--source", "对话", "--quote", "就这么定"]), mock.patch("sys.stdout"):
            cli.main()

    def test_brief_limit_zero_is_refused_not_silently_defaulted(self):
        with self.assertRaises(ValueError) as caught:
            mcp.handle_call(self.root, "memory_brief", {"query": "分页", "limit": 0})
        self.assertIn("memory_brief 的 limit 给了 0", str(caught.exception))

    def test_brief_budget_letters_never_reach_python(self):
        with self.assertRaises(ValueError) as caught:
            mcp.handle_call(self.root, "memory_brief", {"query": "分页", "budget": "三千"})
        self.assertNotIn("int()", str(caught.exception))

    def test_show_number_reports_what_it_got(self):
        with self.assertRaises(ValueError) as caught:
            mcp.handle_call(self.root, "memory_show", {"id": 123})
        self.assertIn("不是 id", str(caught.exception))

    def test_good_call_still_returns_json(self):
        text = mcp.handle_call(self.root, "memory_brief", {"query": "分页", "limit": "3", "budget": 4000})
        payload = json.loads(text)
        self.assertEqual(payload["budget_chars"], 4000)


if __name__ == "__main__":
    unittest.main()
