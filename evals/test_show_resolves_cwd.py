"""`intent show --id` 站在已登记的仓库里查，就该按这个仓库找。

实测（真 pip 0.7.36，在项目自己的 workspace 目录里）：`intent brief` 认得出
`project_id: checkout` 并把那条项目判断给出来，`intent learn` 也照常回
`next: intent gate --text "…" --project checkout`；可紧接着 `intent show --id
<刚学那条的 id>` 回的是

    {"error": "Item missing or outside the selected project"}

同一个目录里 brief 给得出、show 说"不在所选项目里"，而人根本没选过项目。
原因是 show 只认显式的 `--project`，从不拿当前目录去映射（brief 拿）。对一个
刚学会第一条规矩的人来说，id 是 learn 亲手给的，show 是文档里"按 id 看判断
全文"的那条命令，这里断掉就等于这条规矩只存在于 brief 的一行摘要里——理由和
原话都读不出来。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "intent.py"
# "库里没有这个 id / 它不在当前项目里"要能认出来；具体措辞随中文改造动，别把
# 这一句当契约钉死（MCP 侧也是两种都认）。
MISSING_WORDS = (
    "Item missing or outside the selected project",
    "没有这个 ID",
    "属于项目",
)
AMBIGUOUS_WORDS = ("Ambiguous", "歧义", "同时登记在")


def says(text: str, words: tuple[str, ...]) -> bool:
    return any(word in text for word in words)

GLOBAL_RULE = {
    "kind": "preference",
    "operation": "upsert",
    "scope": "global",
    "statement": "订单列表默认按 50 条一页",
    "reason": "手机上翻页太多会累",
    "conditions": ["列表页分页"],
    "exclusions": ["导出全量数据"],
    "source": {
        "type": "explicit_user",
        "reference": "synthetic-fixture",
        "quote": "以后订单列表就按 50 条。",
    },
    "status": "active",
}

PROJECT_RULE = {
    "kind": "project-decision",
    "operation": "upsert",
    "scope": "project",
    "project_id": "shop",
    "statement": "接口超时不能超过 8 秒",
    "reason": "同步接口超时会拖死重试队列，用户要重复付款",
    "conditions": ["下单链路的同步 HTTP 接口"],
    "exclusions": ["离线批处理不受限"],
    "source": {
        "type": "explicit_user",
        "reference": "2026-12-25 的对话",
        "quote": "8 秒是我们对同步接口的硬线",
    },
    "status": "active",
}


def run(args: list[str], home: Path, cwd: Path) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["INTENT_HOME"] = str(home)
    env["PYTHONUTF8"] = "1"
    return subprocess.run(
        [sys.executable, "-X", "utf8", str(SCRIPT), *args],
        capture_output=True,
        text=True,
        cwd=str(cwd),
        env=env,
    )


class ShowResolvesCwdTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())
        self.other = Path(tempfile.mkdtemp())
        for args in (
            ["init"],
            ["authorize", "--source", "2026-12-25 的对话",
             "--quote", "以后订单列表就按 50 条。"],
            ["project", "--id", "shop", "--name", "shop",
             "--intent", "订单后台", "--workspace", str(self.work)],
            ["project", "--id", "other", "--name", "other",
             "--intent", "另一个仓库", "--workspace", str(self.other)],
        ):
            done = run(args, self.home, self.work)
            self.assertEqual(done.returncode, 0, done.stderr)
        self.revision = 2

    def learn(self, event: dict) -> str:
        path = self.work / "rule.json"
        path.write_text(json.dumps(event, ensure_ascii=False), encoding="utf-8")
        done = run(
            ["learn", "--input", str(path), "--expected-revision",
             str(self.revision)],
            self.home,
            self.work,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.revision += 1
        return json.loads(done.stdout)["event_id"]

    def show(self, item_id: str, cwd: Path) -> subprocess.CompletedProcess:
        return run(["show", "--id", item_id], self.home, cwd)

    def test_show_finds_project_rule_from_registered_directory(self) -> None:
        rule_id = self.learn(PROJECT_RULE)
        done = self.show(rule_id, self.work)
        self.assertEqual(done.returncode, 0, done.stderr)
        payload = json.loads(done.stdout)
        item = payload["items"][0]
        self.assertEqual(item["statement"], "接口超时不能超过 8 秒")
        # 理由与原话正是 show 存在的意义：brief 只给一行摘要。
        self.assertEqual(item["reason"], "同步接口超时会拖死重试队列，用户要重复付款")
        self.assertEqual(item["source"]["quote"], "8 秒是我们对同步接口的硬线")

    def test_global_rule_stays_visible_from_project_directory(self) -> None:
        rule_id = self.learn(GLOBAL_RULE)
        done = self.show(rule_id, self.work)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            json.loads(done.stdout)["items"][0]["statement"],
            "订单列表默认按 50 条一页",
        )

    def test_outside_any_project_keeps_the_old_answer(self) -> None:
        rule_id = self.learn(PROJECT_RULE)
        done = self.show(rule_id, Path(tempfile.mkdtemp()))
        self.assertEqual(done.returncode, 1)
        self.assertTrue(says(done.stderr, MISSING_WORDS), done.stderr)

    def test_show_does_not_reach_into_another_project(self) -> None:
        event = dict(PROJECT_RULE, project_id="other")
        rule_id = self.learn(event)
        done = self.show(rule_id, self.work)
        self.assertEqual(done.returncode, 1)
        self.assertTrue(says(done.stderr, MISSING_WORDS), done.stderr)

    def test_explicit_project_wins_over_directory(self) -> None:
        event = dict(PROJECT_RULE, project_id="other")
        rule_id = self.learn(event)
        done = run(
            ["show", "--id", rule_id, "--project", "other"], self.home, self.work
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            json.loads(done.stdout)["items"][0]["project_id"], "other"
        )

    def test_unknown_id_message_is_unchanged(self) -> None:
        # MCP 侧靠这句话判断"这个 id 不在库里"，换词等于换契约。
        done = self.show("e-00000000-0000-4000-8000-000000000000", self.work)
        self.assertEqual(done.returncode, 1)
        self.assertTrue(says(done.stderr, MISSING_WORDS), done.stderr)

    def test_ambiguous_directory_refuses_to_guess(self) -> None:
        rule_id = self.learn(PROJECT_RULE)
        done = run(
            ["project", "--id", "copy", "--name", "copy", "--intent", "同一目录",
             "--workspace", str(self.work)],
            self.home,
            self.work,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        done = self.show(rule_id, self.work)
        self.assertEqual(done.returncode, 1)
        self.assertTrue(says(done.stderr, AMBIGUOUS_WORDS), done.stderr)

    def test_output_matches_explicit_project(self) -> None:
        rule_id = self.learn(PROJECT_RULE)
        guessed = self.show(rule_id, self.work)
        named = run(
            ["show", "--id", rule_id, "--project", "shop"], self.home, self.work
        )
        self.assertEqual(guessed.returncode, 0, guessed.stderr)
        self.assertEqual(json.loads(guessed.stdout), json.loads(named.stdout))


if __name__ == "__main__":
    unittest.main()
