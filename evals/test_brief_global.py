"""宿主必须能说清「只看跨项目判断」，不能靠碰巧站的目录。

实测（0.7.36，库里有项目判断也有全局判断）：MCP 的 memory_brief 说明书写着
「不给 project 就只读全局判断，绝不按目录猜项目」，可它转手把不带 project 的
brief 交给 CLI，CLI 又按服务器所在目录认项目——说明书承诺的和实际返回的不是
一件事。同一句说明书在宿主里被当真，agent 就会以为自己拿到的是跨项目判断。

这里的口径：
1. `brief --global` 只看跨项目判断，站在哪个目录里都一样；
2. 不带 `--global` 时，still 按当前目录答（那是给人用的默认视角，不能为了
   宿主把它改掉）；
3. MCP 不给 project 时必须显式说 --global，把说明书里那句承诺兑现。
"""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


SKILL_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = SKILL_ROOT / "scripts" / "intent.py"
sys.path.insert(0, str(SKILL_ROOT / "scripts"))

import intent  # noqa: E402


def load_mcp():
    spec = importlib.util.spec_from_file_location(
        "mcp_server_brief_global", SKILL_ROOT / "scripts" / "mcp_server.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


mcp = load_mcp()

GLOBAL_RULE = {
    "kind": "preference",
    "operation": "upsert",
    "scope": "global",
    "statement": "回复默认中文，先给结论",
    "reason": "本人要一眼看到判断，不要铺陈",
    "conditions": ["所有对外沟通"],
    "exclusions": ["对方只用英文时"],
    "source": {
        "type": "explicit_user",
        "reference": "synthetic-fixture",
        "quote": "说话按中文来，先给结论。",
    },
    "status": "active",
}

PROJECT_RULE = {
    "kind": "project-decision",
    "operation": "upsert",
    "scope": "project",
    "project_id": "shop",
    "statement": "订单列表默认 50 条一页",
    "reason": "客服每单少点三次",
    "conditions": ["列表页与导出共用同一分页"],
    "exclusions": ["导出一次性全量"],
    "source": {
        "type": "explicit_user",
        "reference": "synthetic-fixture",
        "quote": "以后订单列表就按 50 条。",
    },
    "status": "active",
}


class BriefGlobalTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())
        self.other = Path(tempfile.mkdtemp())
        for args in (
            ["init"],
            ["authorize", "--source", "2026-12-29 的对话",
             "--quote", "说话按中文来，先给结论。"],
            ["project", "--id", "shop", "--name", "shop",
             "--intent", "订单后台", "--workspace", str(self.work)],
        ):
            done = self.run_cli(args, self.work)
            self.assertEqual(done.returncode, 0, done.stderr)

    def run_cli(self, args: list[str], cwd: Path) -> subprocess.CompletedProcess:
        env = dict(os.environ)
        env["INTENT_HOME"] = str(self.home)
        env["PYTHONUTF8"] = "1"
        return subprocess.run(
            [sys.executable, "-X", "utf8", str(SCRIPT), *args],
            capture_output=True,
            text=True,
            cwd=str(cwd),
            env=env,
        )

    def learn(self, event: dict, revision: int) -> None:
        path = self.work / "rule.json"
        path.write_text(json.dumps(event, ensure_ascii=False), encoding="utf-8")
        done = self.run_cli(
            ["learn", "--input", str(path), "--expected-revision", str(revision)],
            self.work,
        )
        self.assertEqual(done.returncode, 0, done.stderr)

    def brief(self, extra: list[str], cwd: Path) -> dict:
        done = self.run_cli(["brief", *extra], cwd)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def fill(self) -> None:
        self.learn(GLOBAL_RULE, 1)
        self.learn(PROJECT_RULE, 2)

    def test_brief_inside_a_registered_directory_keeps_answering_by_directory(self) -> None:
        """--global 是加出来的一条路，不能顺手把给人用的默认视角改掉。"""
        self.fill()
        payload = self.brief([], self.work)
        self.assertEqual(payload["project_id"], "shop")
        statements = {rule["statement"] for rule in payload["rules"]}
        self.assertEqual(
            statements, {"回复默认中文，先给结论", "订单列表默认 50 条一页"}
        )

    def test_global_flag_drops_project_rules_inside_a_registered_directory(self) -> None:
        self.fill()
        payload = self.brief(["--global"], self.work)
        self.assertIsNone(payload["project_id"])
        self.assertEqual(
            [rule["statement"] for rule in payload["rules"]],
            ["回复默认中文，先给结论"],
        )

    def test_global_flag_gives_the_same_answer_outside_the_directory(self) -> None:
        self.fill()
        self.assertEqual(
            self.brief(["--global"], self.work),
            self.brief(["--global"], self.other),
        )

    def test_global_flag_refuses_to_be_combined_with_a_project(self) -> None:
        self.fill()
        done = self.run_cli(
            ["brief", "--global", "--project", "shop"], self.work
        )
        self.assertEqual(done.returncode, 1)
        self.assertIn("二选一", done.stdout + done.stderr)

    def test_a_query_only_a_project_rule_covers_returns_no_project_rule(self) -> None:
        """跨项目视角里，那条项目判断就是不出现；也不假装「还有东西藏着」。"""
        self.fill()
        payload = self.brief(["--global", "--query", "订单列表"], self.work)
        self.assertIsNone(payload["project_id"])
        self.assertEqual(
            [rule["statement"] for rule in payload["rules"]],
            ["回复默认中文，先给结论"],
        )
        self.assertFalse(payload["needs_expansion"])
        self.assertEqual(payload["deferred_count"], 0)

    def test_mcp_brief_without_project_says_global_explicitly(self) -> None:
        with patch.object(mcp, "run_cli", return_value={"rules": []}) as spy:
            mcp.handle_call(self.home, "memory_brief", {"query": "订单列表"})
        argv = spy.call_args[0][1]
        self.assertIn("--global", argv)
        self.assertNotIn("--project", argv)

    def test_mcp_brief_with_project_does_not_say_global(self) -> None:
        with patch.object(mcp, "run_cli", return_value={"rules": []}) as spy:
            mcp.handle_call(
                self.home, "memory_brief", {"query": "订单列表", "project": "shop"}
            )
        argv = spy.call_args[0][1]
        self.assertIn("--project", argv)
        self.assertIn("shop", argv)
        self.assertNotIn("--global", argv)

    def test_mcp_brief_end_to_end_returns_only_global_rules_in_a_project_directory(self) -> None:
        """真起一个 MCP 子进程，站在已登记目录里、不给 project 时只回跨项目判断。"""
        self.fill()
        messages = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"protocolVersion": "2024-11-05", "capabilities": {},
                        "clientInfo": {"name": "probe", "version": "0"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
             "params": {"name": "memory_brief", "arguments": {"query": "订单列表"}}},
        ]
        env = dict(os.environ)
        env["INTENT_HOME"] = str(self.home)
        env["PYTHONIOENCODING"] = "utf-8"
        done = subprocess.run(
            [sys.executable, "-X", "utf8", str(SKILL_ROOT / "scripts" / "mcp_server.py")],
            input="\n".join(json.dumps(m, ensure_ascii=False) for m in messages) + "\n",
            capture_output=True,
            text=True,
            cwd=str(self.work),
            env=env,
        )
        replies = [json.loads(line) for line in done.stdout.splitlines() if line.strip()]
        answer = next(reply for reply in replies if reply.get("id") == 2)
        payload = json.loads(answer["result"]["content"][0]["text"])
        self.assertIsNone(payload["project_id"])
        self.assertEqual(
            [rule["statement"] for rule in payload["rules"]],
            ["回复默认中文，先给结论"],
        )


if __name__ == "__main__":
    unittest.main()
