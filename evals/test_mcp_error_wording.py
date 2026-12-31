"""MCP 面：缺参数、没建库、找不到 id 时，得说人话。

宿主（Claude Code / Cursor）就是照着这几句话改参数重试的。只丢一句英文
`memory_learn needs statement, reason and quote`，客户端学不到「缺哪个、该填什么、
下一步去哪抄样例」——和 CLI 那边「说人话」的规矩不是一套。
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SKILL_ROOT = Path(__file__).resolve().parents[1]


def load_mcp():
    spec = importlib.util.spec_from_file_location(
        "mcp_server", SKILL_ROOT / "scripts/mcp_server.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


mcp = load_mcp()


class StoreTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        subprocess.run(
            [sys.executable, "-X", "utf8", str(SKILL_ROOT / "scripts/intent.py"),
             "--root", str(self.root), "init"],
            check=True, capture_output=True, text=True, encoding="utf-8",
        )

    def tearDown(self):
        self.tmp.cleanup()

    def authorize(self):
        (self.root / "data/authorization.json").write_text(
            json.dumps({"enabled": True, "source": "test", "quote": "自己写"}, ensure_ascii=False),
            encoding="utf-8",
        )

    def learn(self, **overrides):
        args = {
            "statement": "接口超时不能超过 8 秒",
            "reason": "超过 8 秒的请求会被网关先掐断，用户只看到报错。",
            "quote": "这个接口不许超过八秒。",
            "conditions": ["对外接口"],
            "exclusions": ["导出和批量任务"],
            "reference": "synthetic-fixture",
        }
        args.update(overrides)
        return mcp.learn_call(self.root, args)


class McpMissingArgumentsTest(StoreTestCase):
    def test_show_without_id_names_the_field_and_the_next_command(self):
        with self.assertRaises(ValueError) as caught:
            mcp.handle_call(self.root, "memory_show", {})
        text = str(caught.exception)
        self.assertIn("memory_show 缺 id", text)
        self.assertIn("memory_brief", text, "得告诉客户端去哪拿 id")
        self.assertNotIn("needs at least one id", text)

    def test_learn_lists_only_the_fields_that_are_missing(self):
        with self.assertRaises(ValueError) as caught:
            mcp.learn_call(self.root, {"statement": "只给了一句判断"})
        text = str(caught.exception)
        self.assertIn("memory_learn 缺这几样：reason、quote", text)
        self.assertNotIn("statement：", text, "给了的字段不该再报一遍")
        self.assertIn("intent learn --example", text, "得给出能抄样例的那条命令")

    def test_learn_with_nothing_given_names_all_three(self):
        with self.assertRaises(ValueError) as caught:
            mcp.learn_call(self.root, {})
        text = str(caught.exception)
        for name in ("statement", "reason", "quote"):
            with self.subTest(field=name):
                self.assertIn(name, text)
        self.assertNotIn("needs statement", text)

    def test_learn_without_conditions_says_why_and_gives_an_example(self):
        self.authorize()
        with self.assertRaises(ValueError) as caught:
            self.learn(conditions=[])
        text = str(caught.exception)
        self.assertIn("缺 conditions", text)
        self.assertIn("由人说", text, "要说清为什么不代填")
        self.assertIn("同步请求", text, "得有一个能照着写的例子")

    def test_learn_without_exclusions_says_why_and_what_to_write_instead(self):
        self.authorize()
        with self.assertRaises(ValueError) as caught:
            self.learn(exclusions=[])
        text = str(caught.exception)
        self.assertIn("缺 exclusions", text)
        self.assertIn("假例外", text)
        self.assertIn("只在本项目内", text)

    def test_withdraw_without_arguments_lists_target_reason_quote(self):
        self.authorize()
        with self.assertRaises(ValueError) as caught:
            mcp.withdraw_call(self.root, {})
        text = str(caught.exception)
        self.assertIn("memory_withdraw 缺这几样：target、reason、quote", text)
        self.assertIn("memory_brief", text)
        self.assertNotIn("needs target", text)


class McpStoreNotReadyTest(unittest.TestCase):
    def test_current_revision_points_at_init_and_intent_home(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError) as caught:
                mcp.current_revision(Path(tmp))
        text = str(caught.exception)
        self.assertIn("库还没建", text)
        self.assertIn("intent init", text)
        self.assertIn("INTENT_HOME", text, "指错目录是这条报错最常见的原因")
        self.assertNotIn("Store is not initialized", text)

    def test_find_rule_on_empty_store_says_the_same_thing(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError) as caught:
                mcp.find_rule(Path(tmp), "e-nope")
        self.assertIn("库还没建", str(caught.exception))

    def test_unknown_id_points_at_brief_and_show(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(
                [sys.executable, "-X", "utf8", str(SKILL_ROOT / "scripts/intent.py"),
                 "--root", str(root), "init"],
                check=True, capture_output=True, text=True, encoding="utf-8",
            )
            with self.assertRaises(ValueError) as caught:
                mcp.find_rule(root, "e-nope")
            text = str(caught.exception)
            self.assertIn("没有 id 是「e-nope」的判断", text)
            self.assertIn("memory_brief", text)
            self.assertIn("intent show --id", text)
            self.assertNotIn("No judgment with id", text)


if __name__ == "__main__":
    unittest.main()
