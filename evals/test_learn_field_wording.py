"""第 104 轮：`learn` 的 JSON 里一栏写坏了，报的话得说清是哪一件事。

`quickstart-5min.md` 第 2 条坑写的是「`learn` 的 JSON 少一个字段就报一个错，按顺序是
`statement` → `reason` → `conditions` → `exclusions` → `source.reference`」。照那一页
逐字段删一遍，四句话对不上：

- `statement` 写成 `123`（明明给了值）→「`--statement` 不能是空的」；
- `reason` 整栏没给 → 同一句「不能是空的」，与「给了但是空着」分不开；
- `conditions` 写成一句话而不是数组 →「`--when` 至少要一条」，等于没听见他给了什么；
- `source.reference` 没给 →「`--source` 不能是空的」——人明明给了 `source`（还带了
  `quote`），被指去改同一栏的另一格；
- `scope=project` 但 `project_id` 没给 →「项目 id （没给） 不能当 id：只能填小写字母」，
  空着却被告知字符集，他会去改大小写，而要做的是先登记一个项目、把 id 抄过来。

改法只动说法：异常仍是 `ValueError`、CLI 仍退出 1、仍回 `{"error": …}`。下面四组
对照组守着没变的那些话——空白串仍说「不能是空的」、写错格式仍说「不能当 id」、
空数组仍说「至少要一条」、字段齐全仍能写进库。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "intent.py"

FULL = {
    "kind": "project-decision",
    "scope": "project",
    "project_id": "my-repo",
    "status": "active",
    "statement": "订单列表默认每页 50 条",
    "reason": "运营按 50 条核对过导出模板",
    "conditions": ["列表页与导出一次性全量共用同一分页"],
    "exclusions": ["导出一次性全量"],
    "source": {
        "type": "explicit_user",
        "reference": "2026-12-25 的对话",
        "quote": "以后订单列表就按 50 条",
    },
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


class LearnFieldWordingTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())
        for args in (
            ["init"],
            ["authorize", "--source", "2026-12-25 的对话", "--quote", "以后订单列表就按 50 条"],
            ["project", "--id", "my-repo", "--name", "my-repo", "--intent", "这个目录要解决什么"],
        ):
            done = run(args, self.home, self.work)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def learn(self, payload: dict, expected_revision: str = "1") -> str:
        path = self.work / "case.json"
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        done = run(
            ["learn", "--input", str(path), "--expected-revision", expected_revision],
            self.home,
            self.work,
        )
        self.assertEqual(done.returncode, 1, "这几种写坏都得让人停下，不许写进库")
        message = (json.loads(done.stderr))["error"]
        for word in ("NoneType", "Traceback", "KeyError", "TypeError"):
            self.assertNotIn(word, message, "Python 的话不该原样漏给人")
        return message

    def variant(self, **drops) -> dict:
        payload = json.loads(json.dumps(FULL))
        for key, value in drops.items():
            if "." in key:
                head, tail = key.split(".", 1)
                if value is None:
                    payload[head].pop(tail, None)
                else:
                    payload[head][tail] = value
            elif value is None:
                payload.pop(key, None)
            else:
                payload[key] = value
        return payload

    # —— 该变的四句 ——

    def test_number_statement_is_not_called_empty(self) -> None:
        message = self.learn(self.variant(statement=123))
        self.assertNotIn("不能是空的", message, "人给了 123，说「是空的」只会让他再补一遍同一个值")
        self.assertIn("整数", message, "把「现在给的是什么」说出来")
        self.assertIn("要一句话", message, "把「这一格要什么」说出来")

    def test_missing_reason_says_no_one_gave_it(self) -> None:
        message = self.learn(self.variant(reason=None))
        self.assertIn('--input 的 JSON 里 "reason" 没给', message)
        self.assertNotIn("不能是空的", message, "没给与给了空值是两件事")
        self.assertIn("intent learn --example", message, "得给一条能接着做的路")

    def test_string_conditions_says_it_is_not_a_list(self) -> None:
        message = self.learn(self.variant(conditions="列表页与导出一致"))
        self.assertNotIn("至少要一条", message, "他给了一条，回「至少要一条」等于没读")
        self.assertIn("不是列表", message)
        self.assertIn('"conditions"', message, "得点名 JSON 里对应的那一栏")
        self.assertIn("列表页与导出一致", message, "把他给的原话照出来")

    def test_missing_reference_points_at_reference_not_source(self) -> None:
        message = self.learn(self.variant(**{"source.reference": None}))
        self.assertIn("--reference", message)
        self.assertIn("来源标号", message, "得说中文栏名")
        self.assertIn("source.reference", message, "JSON 里是哪一格也要说")
        self.assertNotIn("--source 不能是空的", message, "他给了 source，指回那一格会让他在原地改")

    def test_missing_project_id_does_not_talk_about_character_set(self) -> None:
        message = self.learn(self.variant(project_id=None))
        self.assertIn('--input 的 JSON 里 "project_id" 没给', message)
        self.assertNotIn("--project 没给", message, "第 124 轮：他要是给了 --project，不能再说没给")
        self.assertIn("命令行上的 --project 不读", message, "得说清该改 JSON 那一栏")
        self.assertNotIn("不能当 id", message, "空着不是「格式不对」")
        self.assertIn("intent project", message, "得给登记项目的那一条命令")

    # —— 不许动的四句（对照） ——

    def test_whitespace_only_statement_still_says_empty(self) -> None:
        message = self.learn(self.variant(statement="   "))
        self.assertIn('--input 的 JSON 里 "statement" 不能是空的', message, "给了空白仍是「空」")

    def test_bad_project_id_still_talks_about_character_set(self) -> None:
        message = self.learn(self.variant(project_id="Bad_ID"))
        self.assertIn("不能当 id", message, "写错格式仍要说字符集")
        self.assertIn("Bad_ID", message, "把写错的值原样说出来")
        self.assertNotIn("没给", message)

    def test_empty_conditions_list_still_says_at_least_one(self) -> None:
        message = self.learn(self.variant(conditions=[]))
        self.assertIn("至少要一条", message, "空数组是「一条都没有」，与「写成一句话」分开")

    def test_full_payload_still_writes_the_rule(self) -> None:
        path = self.work / "ok.json"
        path.write_text(json.dumps(FULL, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        done = run(["learn", "--input", str(path), "--expected-revision", "1"], self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(json.loads(done.stdout)["revision"], 2)

    def test_project_id_absent_from_a_record_event_too(self) -> None:
        """同一条校验也管 `record --input`：两处都得说这句，不许剩一处老话。"""
        path = self.work / "event.json"
        path.write_text(
            json.dumps(self.variant(project_id=None), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        done = run(["record", "--input", str(path)], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        message = json.loads(done.stderr)["error"]
        self.assertIn('--input 的 JSON 里 "project_id" 没给', message)
        self.assertIn("record 的 --input 只读这份 JSON", message, "record 没有 --project 这条旗标")
        self.assertNotIn("不能当 id", message)


if __name__ == "__main__":
    unittest.main()
