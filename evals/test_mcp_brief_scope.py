"""MCP memory_brief 的 project 默认值：文档说「只读全局」，实际读当前目录已登记的项目。"""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SKILL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_ROOT / "scripts"))

_spec = importlib.util.spec_from_file_location(
    "mcp_server", SKILL_ROOT / "scripts" / "mcp_server.py"
)
mcp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mcp)


class BriefWithoutProjectTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.root = base / "store"
        self.registered = base / "registered"
        self.elsewhere = base / "elsewhere"
        for path in (self.root, self.registered, self.elsewhere):
            path.mkdir()
        mcp.run_cli(self.root, ["init"])
        mcp.run_cli(
            self.root,
            ["authorize", "--source", "探针对话", "--quote", "金额一律用整数分"],
        )
        mcp.run_cli(
            self.root,
            [
                "project",
                "--name",
                "reg",
                "--id",
                "checkout",
                "--intent",
                "线上订单",
                "--workspace",
                str(self.registered),
            ],
        )
        self.project_rule = mcp.run_cli(
            self.root,
            [
                "learn",
                "--project",
                "checkout",
                "--statement",
                "下单接口超时不超过 8 秒",
                "--reason",
                "他明确要求过",
                "--quote",
                "下单接口不许超过八秒",
                "--when",
                "对外接口",
                "--except",
                "批量导出",
            ],
        )["event_id"]
        self.global_rule = mcp.run_cli(
            self.root,
            [
                "learn",
                "--kind",
                "preference",
                "--scope",
                "global",
                "--statement",
                "先给结论再给背景",
                "--reason",
                "他反复要求",
                "--quote",
                "先给结论",
                "--when",
                "日常对话",
                "--except",
                "正式文档正文",
            ],
        )["event_id"]

    def tearDown(self):
        self._tmp.cleanup()

    def stdio(self, cwd: Path, requests: list[dict]) -> list[dict]:
        process = subprocess.run(
            [sys.executable, str(SKILL_ROOT / "scripts" / "mcp_server.py")],
            input="".join(json.dumps(item, ensure_ascii=False) + "\n" for item in requests),
            env=dict(os.environ, INTENT_HOME=str(self.root), PYTHONIOENCODING="utf-8"),
            cwd=str(cwd),
            encoding="utf-8",
            capture_output=True,
            check=True,
            timeout=20,
        )
        return [json.loads(line) for line in process.stdout.splitlines() if line.strip()]

    def brief(self, cwd: Path, **arguments) -> dict:
        request = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "memory_brief", "arguments": arguments},
        }
        (reply,) = self.stdio(cwd, [request])
        result = reply["result"]
        self.assertFalse(result["isError"], result)
        return json.loads(result["content"][0]["text"])

    def test_brief_without_project_uses_the_directory_registration(self):
        """站在已登记的仓库里不传 project，拿到的是这个仓库的判断——不是「只读全局」。"""
        payload = self.brief(self.registered, query="超时")
        self.assertEqual(payload["project_id"], "checkout")
        ids = [rule["id"] for rule in payload["rules"]]
        self.assertIn(self.project_rule, ids)
        self.assertIn(self.global_rule, ids)

    def test_brief_outside_any_registration_reads_global_only(self):
        """没登记的目录才「只读全局」；这条守住 global-only 这个真实存在的那一半。"""
        payload = self.brief(self.elsewhere, query="结论")
        self.assertIsNone(payload["project_id"])
        self.assertEqual([rule["id"] for rule in payload["rules"]], [self.global_rule])

    def test_the_description_says_what_actually_happens(self):
        """工具的 project 说明要和上面两条行为一致：给的是「当前目录已登记的项目」。"""
        (reply,) = self.stdio(
            self.registered, [{"jsonrpc": "2.0", "id": 2, "method": "tools/list"}]
        )
        tools = {tool["name"]: tool for tool in reply["result"]["tools"]}
        brief = tools["memory_brief"]
        text = brief["description"] + brief["inputSchema"]["properties"]["project"][
            "description"
        ]
        self.assertIn("current directory", text)
        # 旧说法是「Omit for global rules only」：不给 project 也读全局，只读全局。
        self.assertNotIn("Omit for global rules only", text)


if __name__ == "__main__":
    unittest.main()
