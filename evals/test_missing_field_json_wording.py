"""`record --input` / `learn --input` 的 JSON 缺一栏时，别点名命令行旗标。

真机实测（Windows，2027-01-02，`bb6fa1e` 前的树）：

    > intent record --input e.json      # e.json 里没有 statement
    {"error": "--statement 没给：这一句判断本身得写出来… 先看一份填满的样子：intent learn --example"}

`record` 只有 `--input` 与 `--example` 两个旗标，根本没有 `--statement`：
照着这句加旗标只会被回一句 `unrecognized arguments: --statement`，来回来跑一趟；
模板还给的是 `learn` 的，而 record 自己有 `--example`。缺 `conditions` 时同理，
报的是 `--when`（也是 learn 的旗标）。

这里钉住四件事：
1. 从 `--input` 进来时，缺栏报的是 JSON 里那一栏的名字，不是旗标；
2. 该给 JSON 的写法例子（`"conditions": ["第一句", "第二句"]`），不是「给两次 --when」；
3. 模板指向正在用的那条命令（`intent record --example` / `intent learn --example`）；
4. 命令行字段那条路一个字都不改：`learn` 少给字段时仍点名 `--statement`。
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


def error_of(done: subprocess.CompletedProcess) -> str:
    """报错走 stderr（一份 JSON），成功结果才走 stdout。"""
    payload = json.loads(done.stderr)
    return payload.get("error") or ""


class MissingFieldJsonWordingTest(unittest.TestCase):
    def setUp(self) -> None:
        runs = ROOT / "evals/runs"
        runs.mkdir(exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix="json-missing-", dir=runs)
        base = Path(self.temporary.name)
        self.home = base / "lib"
        self.home.mkdir()
        self.work = base / "工作"
        self.work.mkdir()

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def write_json(self, name: str, payload: dict) -> Path:
        path = self.work / name
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return path

    def base_event(self) -> dict:
        return {
            "kind": "preference",
            "scope": "global",
            "statement": "导出前先跑一次全量测试",
            "reason": "上一次漏跑，导出把坏掉的分页带出去了",
            "conditions": ["要动导出的那一版"],
            "exclusions": ["只改一行文案"],
            "source": {"type": "explicit_user", "reference": "对话", "quote": "导出前先跑一遍"},
        }

    def test_record_input_missing_statement_names_the_json_key(self) -> None:
        event = self.base_event()
        del event["statement"]
        path = self.write_json("缺判断.json", event)
        done = run(["record", "--input", str(path)], self.home, self.work)
        message = error_of(done)
        self.assertIn('--input 的 JSON 里 "statement" 没给', message)
        self.assertIn("intent record --example", message)
        # record 没有 --statement 这个旗标：点名它等于让人加一个不存在的参数。
        self.assertNotIn("--statement", message)

    def test_record_input_missing_conditions_shows_json_list_shape(self) -> None:
        event = self.base_event()
        del event["conditions"]
        path = self.write_json("缺条件.json", event)
        message = error_of(run(["record", "--input", str(path)], self.home, self.work))
        self.assertIn('--input 的 JSON 里 "conditions" 没给', message)
        self.assertIn('"conditions": ["第一句", "第二句"]', message)
        self.assertNotIn("--when", message)

    def test_learn_input_missing_statement_points_at_learn_template(self) -> None:
        # learn 会先读库（record 不读），不 init 就只剩「这个库还没建」那句。
        done = run(["init"], self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        event = self.base_event()
        del event["statement"]
        path = self.write_json("缺判断-learn.json", event)
        message = error_of(run(["learn", "--input", str(path)], self.home, self.work))
        self.assertIn('--input 的 JSON 里 "statement" 没给', message)
        self.assertIn("intent learn --example", message)
        self.assertNotIn("--statement", message)

    def test_flag_path_still_names_the_flag(self) -> None:
        done = run(
            [
                "learn", "--kind", "preference", "--reason", "记下来的理由",
                "--when", "相干的时机", "--except", "明确说了例外",
                "--quote", "按这个来", "--scope", "global",
                "--expected-revision", "1",
            ],
            self.home,
            self.work,
        )
        message = error_of(done)
        self.assertIn("--statement", message)
        self.assertNotIn("--input 的 JSON 里", message)


if __name__ == "__main__":
    unittest.main()
