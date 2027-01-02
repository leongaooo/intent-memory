# -*- coding: utf-8 -*-
"""钩子一句话都不贴时，--debug 得说得出为什么。

hook 静默是设计：会话开头不能因为库、目录、权限任何一件就挂掉。但「静默」和
「说不清」是两件事——以前库没找到、目录没登记、库里没有在用判断，三条最常撞
的路都安静 exit 0，连 --debug 也一个字不打（docstring 却写着「失败原因打到
stderr」）。人就只能猜，猜错就往「钩子没装好」那条路去重装一遍。

这里守住两端：带 --debug 时三条路各给一句能照着改的话；不带 --debug 时
stdout/stderr 一个字都不许多，正常贴判断的输出也要逐字不变。
"""

from __future__ import annotations

import argparse
import contextlib
import importlib.util
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SKILL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_ROOT / "scripts"))

import intent  # noqa: E402

spec = importlib.util.spec_from_file_location(
    "hook_context", SKILL_ROOT / "scripts" / "hook_context.py"
)
hook = importlib.util.module_from_spec(spec)
sys.modules["hook_context"] = hook
spec.loader.exec_module(hook)


def rule_event(statement: str = "同类模块的接口字段一律走 snake_case") -> dict:
    return {
        "kind": "project-decision",
        "operation": "upsert",
        "scope": "project",
        "project_id": "demo",
        "statement": statement,
        "reason": "测试里造的判断，理由从简。",
        "conditions": ["同类任务"],
        "exclusions": ["条件变化时重判"],
        "source": {"type": "explicit_user", "reference": "hook-debug", "quote": "就按这个来"},
        "status": "active",
    }


class HookDebugSilentTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.base = Path(self.temporary.name)
        self.home = self.base / "home"
        self.home.mkdir()
        self.store = self.base / "store"
        self.work = self.base / "work"
        self.store.mkdir()
        self.work.mkdir()
        intent.initialize(self.store)
        intent.set_authorization(self.store, "hook-debug", "调试说明用")
        revision = intent.load_state(self.store)["revision"]
        intent.register_project(
            self.store,
            argparse.Namespace(
                id="demo",
                name="示例项目",
                intent="验证注入",
                workspace=[str(self.work)],
                expected_revision=revision,
            ),
        )
        revision = intent.load_state(self.store)["revision"]
        intent.learn(self.store, rule_event(), revision)
        # 家目录换成空的：不让这台机器上真有的一份库顶上来，测试才算得准。
        # Windows 上 `Path.home()` 读的是 USERPROFILE，光换 HOME 换不掉。
        patcher = mock.patch.dict(
            os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)}
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("INTENT_HOME", None)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def run_hook(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = hook.main([*argv])
        return code, out.getvalue(), err.getvalue()

    def test_store_missing_debug_lists_every_place_it_looked(self) -> None:
        empty = self.base / "nothing"
        empty.mkdir()
        code, out, err = self.run_hook("--root", str(empty), "--cwd", str(self.work), "--debug")
        self.assertEqual(code, 0)
        self.assertEqual(out, "")
        self.assertIn("没找到判断库", err)
        self.assertIn(str(empty), err)
        self.assertIn(str(self.home / ".intent-memory"), err)
        self.assertIn("intent init", err)

    def test_store_missing_without_debug_stays_silent(self) -> None:
        empty = self.base / "nothing"
        empty.mkdir()
        code, out, err = self.run_hook("--root", str(empty), "--cwd", str(self.work))
        self.assertEqual(code, 0)
        self.assertEqual(out, "")
        self.assertEqual(err, "")

    def test_wrong_root_falls_back_but_says_so(self) -> None:
        elsewhere = self.base / "elsewhere"
        elsewhere.mkdir()
        os.environ["INTENT_HOME"] = str(self.store)
        self.addCleanup(os.environ.pop, "INTENT_HOME", None)
        code, out, err = self.run_hook("--root", str(elsewhere), "--cwd", str(self.work), "--debug")
        self.assertEqual(code, 0)
        # 判断照贴：回退这件事本身不改行为，只是不许 quietly 换一份库。
        self.assertIn("snake_case", out)
        self.assertIn("--root 那格没有 data/state.json", err)
        self.assertIn(str(self.store), err)

    def test_unregistered_directory_names_what_is_registered(self) -> None:
        outside = self.base / "outside"
        outside.mkdir()
        code, out, err = self.run_hook("--root", str(self.store), "--cwd", str(outside), "--debug")
        self.assertEqual(code, 0)
        self.assertEqual(out, "")
        self.assertIn(str(outside), err)
        self.assertIn("「demo」（示例项目）", err)
        self.assertIn(str(self.work), err)
        self.assertIn("--workspace", err)

    def test_unregistered_directory_without_debug_stays_silent(self) -> None:
        outside = self.base / "outside"
        outside.mkdir()
        code, out, err = self.run_hook("--root", str(self.store), "--cwd", str(outside))
        self.assertEqual(code, 0)
        self.assertEqual(out, "")
        self.assertEqual(err, "")

    def test_empty_project_list_points_at_project_command(self) -> None:
        bare = self.base / "bare"
        bare.mkdir()
        intent.initialize(bare)
        code, out, err = self.run_hook("--root", str(bare), "--cwd", str(self.work), "--debug")
        self.assertEqual(code, 0)
        self.assertEqual(out, "")
        self.assertIn("还没登记过项目", err)
        self.assertIn("intent project --name", err)

    def test_no_active_rules_says_candidates_do_not_get_pasted(self) -> None:
        idle = self.base / "idle"
        idle.mkdir()
        intent.initialize(idle)
        intent.set_authorization(idle, "hook-debug", "调试说明用")
        idle_work = self.base / "idle-work"
        idle_work.mkdir()
        intent.register_project(
            idle,
            argparse.Namespace(
                id="demo", name="示例项目", intent="验证注入",
                workspace=[str(idle_work)],
                expected_revision=intent.load_state(idle)["revision"],
            ),
        )
        code, out, err = self.run_hook("--root", str(idle), "--cwd", str(idle_work), "--debug")
        self.assertEqual(code, 0)
        self.assertEqual(out, "")
        self.assertIn("一条在用（active）的判断都没有", err)
        self.assertIn("候选和历史不进上下文", err)
        self.assertIn("--status active", err)

    def test_limit_zero_is_named_as_the_cause(self) -> None:
        code, out, err = self.run_hook(
            "--root", str(self.store), "--cwd", str(self.work), "--limit", "0", "--debug"
        )
        self.assertEqual(code, 0)
        self.assertEqual(out, "")
        self.assertIn("--limit 给了 0", err)

    def test_normal_output_unchanged_and_stderr_empty(self) -> None:
        code, out_debug, err = self.run_hook("--root", str(self.store), "--cwd", str(self.work), "--debug")
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertIn("snake_case", out_debug)
        _, out_plain, err_plain = self.run_hook("--root", str(self.store), "--cwd", str(self.work))
        self.assertEqual(out_plain, out_debug)
        self.assertEqual(err_plain, "")

    def test_json_stays_machine_readable(self) -> None:
        code, out, err = self.run_hook(
            "--root", str(self.store), "--cwd", str(self.work), "--json", "--debug"
        )
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertIn('"project_id": "demo"', out)


if __name__ == "__main__":
    unittest.main()
