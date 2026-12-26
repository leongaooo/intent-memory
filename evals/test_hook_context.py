"""会话注入：认得出项目、只在登记过的目录里说话、出错不能把会话弄挂。"""

from __future__ import annotations

import argparse
import contextlib
import importlib.util
import io
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))

import intent  # noqa: E402


def load():
    spec = importlib.util.spec_from_file_location("hook_context", HERE.parent / "scripts" / "hook_context.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["hook_context"] = module
    spec.loader.exec_module(module)
    return module


def feedback(statement: str, scope: str = "project", project_id: str | None = "demo") -> dict:
    event = {
        "kind": "preference",
        "operation": "upsert",
        "scope": scope,
        "statement": statement,
        "reason": "测试里造的判断，理由从简。",
        "conditions": ["同类任务"],
        "exclusions": ["条件变化时重判"],
        "source": {"type": "explicit_user", "reference": "hook-test", "quote": statement},
        "status": "active",
    }
    if project_id:
        event["project_id"] = project_id
    return event


class HookContextTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load()

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        base = Path(self.temporary.name)
        self.home = base / "store"
        self.workspace = base / "repo"
        self.workspace.mkdir(parents=True)
        self.home.mkdir(parents=True)
        intent.initialize(self.home)
        intent.set_authorization(self.home, "hook-test", "测试环境写入")
        revision = intent.load_state(self.home)["revision"]
        intent.register_project(
            self.home,
            argparse.Namespace(
                id="demo",
                name="示例项目",
                intent="验证注入",
                workspace=[str(self.workspace)],
                expected_revision=revision,
            ),
        )
        revision = intent.load_state(self.home)["revision"]
        intent.learn(self.home, feedback("同类模块的接口字段一律走 snake_case"), revision)
        revision = intent.load_state(self.home)["revision"]
        intent.learn(self.home, feedback("全局要求：回复先给结论", scope="global", project_id=None), revision)

    def tearDown(self):
        self.temporary.cleanup()

    def run_hook(self, *argv: str) -> str:
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = self.mod.main(["--root", str(self.home), *argv])
        self.assertEqual(code, 0)
        return buffer.getvalue()

    def test_speaks_inside_registered_workspace(self):
        out = self.run_hook("--cwd", str(self.workspace))
        self.assertIn("项目 demo", out)
        self.assertIn("snake_case", out)
        self.assertIn("回复先给结论", out)

    def test_silent_outside_workspace(self):
        self.assertEqual(self.run_hook("--cwd", self.temporary.name), "")

    def test_silent_when_store_missing(self):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = self.mod.main(["--root", str(Path(self.temporary.name) / "nothing"), "--cwd", str(self.workspace)])
        self.assertEqual(code, 0)
        self.assertEqual(buffer.getvalue(), "")

    def test_json_shape(self):
        out = self.run_hook("--cwd", str(self.workspace), "--json")
        self.assertIn('"project_id": "demo"', out)
        self.assertIn("project_rules", out)

    def test_cli_runs_the_hook_when_a_global_flag_comes_first(self):
        """`intent --root <库> hook` 要真跑钩子：原来会掉到 check，钩子一句都不出。"""
        import os
        import subprocess

        env = dict(os.environ, INTENT_HOME=str(self.home))
        script = str(HERE.parent / "scripts" / "intent.py")
        for extra, expect in (([], "snake_case"), (["--json"], '"project_id": "demo"')):
            result = subprocess.run(
                [sys.executable, "-X", "utf8", script, "--root", str(self.home), "hook",
                 "--cwd", str(self.workspace), *extra],
                capture_output=True,
                env=env,
            )
            self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace"))
            self.assertIn(expect, result.stdout.decode("utf-8"), (extra, result.stderr))

    def test_budget_hides_extra_project_rules(self):
        revision = intent.load_state(self.home)["revision"]
        intent.learn(self.home, feedback("第二条项目判断，用来验证预算裁剪" * 3), revision)
        out = self.run_hook("--cwd", str(self.workspace), "--max-chars", "120")
        self.assertIn("另有", out)

    def test_global_limit_zero_drops_global_section(self):
        out = self.run_hook("--cwd", str(self.workspace), "--global", "0")
        self.assertNotIn("通用：", out)
        self.assertIn("snake_case", out)

    def test_cli_exposes_hook(self):
        """pip 装出来只有 intent 一个入口，钩子必须能从这里进。"""
        import os
        import subprocess

        env = dict(os.environ, INTENT_HOME=str(self.home))
        result = subprocess.run(
            [sys.executable, "-X", "utf8", str(HERE.parent / "scripts" / "intent.py"), "hook", "--cwd", str(self.workspace)],
            capture_output=True,
            env=env,
        )
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace"))
        self.assertIn("snake_case", result.stdout.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
