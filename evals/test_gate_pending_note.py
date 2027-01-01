"""gate 说「不会红」时，得说清库里是不是已经有一条像同一件事、只是还没在拦。

`intent gate --text` 的结论句只有两种。库里只有**候选 / 已被取代 / 已撤下**的判断、
而且这句话和它几乎一字不差时，旧输出是：

    结论   不会红：record_new_evidence，库里没有相近判断

这句话在两种情况下都成立却意思完全不同：库是真没有相近判断（下一步＝写一条新证据），
还是有一条但还没生效（下一步＝先去确认那条的口径）。照第一种改，人会白写一遍已经记过的判断。

改法只加一层说明：`pending_rules()` 在一条红也没有时，把同范围里「像同一件事但不在拦」
的判断列出来（门槛比查重高，见 `PENDING_SIM`），gate 的 JSON 多一个 `pending`，
人看的那屏多一行「另有 …」；判词、退出码、`candidates` 一个字都不动。

下面五组对照守着没变的那些行为：远一点的候选不报（同一主题不等于同一件事）、
真红时不加这行（红只在人眼前一条）、JSON 原有字段一个不少、退出码仍 0、跨项目不串。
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

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "intent.py"

SPEC = importlib.util.spec_from_file_location("intent", SCRIPT)
intent = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(intent)

SAME = "所有对外文案必须先给一份可直接粘贴的成品"
NEAR = "对外文案必须先给一份可直接粘贴的成品"
FAR = "帮我写一段对外文案，介绍一下这个工具"
UNRELATED = "把日志级别调成 debug"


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


class GatePendingNoteTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())
        for args in (
            ["init"],
            ["authorize", "--source", "2027-01-02 的对话", "--quote", "写入开一下"],
            [
                "learn",
                "--scope", "global",
                "--statement", SAME,
                "--reason", "用户反复要成品，不要方案",
                "--when", "写对外文案",
                "--except", "内部备忘",
                "--quote", "别给方案，直接给能粘的",
                "--status", "candidate",
            ],
        ):
            done = run(args, self.home, self.work)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def gate(self, text: str) -> dict:
        """管道里（没有 tty）拿到的就是脚本与 CI 用的那份 JSON。"""
        done = run(["gate", "--text", text], self.home, self.work)
        self.assertIn(done.stdout.strip()[:1], ("{",), done.stdout + done.stderr)
        return json.loads(done.stdout), done.returncode

    # —— 该说的那一句 ——

    def test_a_candidate_that_reads_the_same_is_named(self) -> None:
        result, code = self.gate(NEAR)
        self.assertEqual(result["next_action"], "record_new_evidence", "候选不拦，判词不许变")
        self.assertEqual(result["candidates"], 0)
        self.assertEqual(result["pending"]["count"], 1, result)
        row = result["pending"]["rows"][0]
        self.assertEqual(row["status"], "candidate")
        self.assertEqual(row["statement"], SAME)
        self.assertGreaterEqual(row["similarity"], intent.PENDING_SIM, row)
        self.assertEqual(code, 0, "多了这一行也不能改退出码：候选本来就不拦")

    def test_human_screen_says_why_it_did_not_block(self) -> None:
        result, _ = self.gate(NEAR)
        screen = intent.format_gate(result)
        self.assertIn("另有", screen)
        self.assertIn("候选", screen, "英文 status 得翻成人话")
        self.assertIn(SAME, screen, "把那条判断本身给人看，他才知道要不要转正")
        self.assertIn("不进默认建议", screen, "说清为什么不拦")
        self.assertIn("--status active", screen, "并给出让它开始拦的那一步")
        self.assertNotIn("库里没有相近判断", screen, "已经有相近判断了，这句是假话")

    def test_withdrawn_and_superseded_are_worded_as_such(self) -> None:
        """撤下 / 被取代的判断也在这份名单里，但说法不能都叫「候选」。"""
        state = {
            "rules": [
                {
                    "id": "e-active",
                    "status": "active",
                    "scope": "global",
                    "project_id": None,
                    "statement": "发布前必须先在本地跑一遍全量测试",
                },
                {
                    "id": "e-old",
                    "status": "superseded",
                    "scope": "global",
                    "project_id": None,
                    "statement": SAME,
                },
                {
                    "id": "e-gone",
                    "status": "withdrawn",
                    "scope": "global",
                    "project_id": None,
                    "statement": SAME,
                },
            ]
        }
        rows = intent.pending_rules(state, NEAR, "global", None)
        self.assertEqual(
            sorted(row["status"] for row in rows), ["superseded", "withdrawn"], rows
        )

    def test_another_projects_candidate_is_not_reported_here(self) -> None:
        state = {
            "rules": [
                {
                    "id": "e-other",
                    "status": "candidate",
                    "scope": "project",
                    "project_id": "my-repo",
                    "statement": SAME,
                }
            ]
        }
        self.assertEqual(intent.pending_rules(state, NEAR, "global", None), [])
        self.assertEqual(len(intent.pending_rules(state, NEAR, "project", "my-repo")), 1)

    # —— 不该多嘴的几种 ——

    def test_same_topic_is_not_the_same_thing(self) -> None:
        """同主题不同结论（实测相似度 0.1 上下）不该被举成「像同一件事」。"""
        result, code = self.gate(FAR)
        self.assertEqual(result["pending"]["count"], 0, result["pending"])
        screen = intent.format_gate(result)
        self.assertIn("结论   不会红：record_new_evidence，库里没有相近判断", screen)
        self.assertNotIn("另有", screen)
        self.assertEqual(code, 0)

    def test_a_real_red_does_not_gain_the_line(self) -> None:
        done = run(
            [
                "learn",
                "--scope", "global",
                "--statement", "报错必须点名用户自己那一格",
                "--reason", "指错地方等于没报错",
                "--when", "命令行报错",
                "--except", "编译期报错",
                "--quote", "报错要指到我填的那格",
                "--status", "active",
            ],
            self.home,
            self.work,
        )
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        result, code = self.gate("报错文案帮我改一下，命令行报错要对")
        self.assertEqual(result["next_action"], "review_existing")
        self.assertEqual(result["pending"]["count"], 0, "有红的时候不该再举候选")
        self.assertNotIn("另有", intent.format_gate(result))
        self.assertEqual(code, 1, "回归：会红仍是 1")

    def test_json_keeps_every_old_field(self) -> None:
        result, _ = self.gate(NEAR)
        for key in (
            "ok",
            "store",
            "demo",
            "project_id",
            "text",
            "next_action",
            "candidates",
            "rows",
            "top",
        ):
            self.assertIn(key, result, f"gate 的 JSON 少了一个老字段：{key}")
        self.assertEqual(result["candidates"], len(result["rows"]))
        self.assertEqual(result["top"], None)

    def test_unrelated_sentence_stays_fully_quiet(self) -> None:
        result, code = self.gate(UNRELATED)
        self.assertEqual(result["pending"]["count"], 0)
        self.assertEqual(result["candidates"], 0)
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
