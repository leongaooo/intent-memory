"""u12：库里的文件写坏时，报错不许点名命令行旗标。

`data/state.json` 里某条判断少了 `statement`、`data/inbox/ev-….json` 里少了
`conditions`，这种时候人是打开编辑器改文件，命令行上一个参数也给不上。
以前的句子是「--statement 没给」「--when 至少要一条（可以给多次）」——
照着去敲只会发现 `brief` / `review` 根本没有这些旗标（`record` 也没有），
来回来跑一趟。这一组把两种来路钉开：

- 库里文件来的：点那份文件 + JSON 里那一栏（`data/inbox/ev-….json 里的 "statement"`），
  下一步是「用编辑器补上、改完跑一次 intent check」，不再说「可以给多次」。
- 命令行旗标来的：一个字不改，仍然点 `--statement` / `--reason`（这一条是对照组，
  防止把上一条路改好时把这条路一起带坏）。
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


def run(args: list[str], home: Path) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["INTENT_HOME"] = str(home)
    env["PYTHONUTF8"] = "1"
    home.mkdir(parents=True, exist_ok=True)
    return subprocess.run(
        [sys.executable, "-X", "utf8", str(SCRIPT), *args],
        capture_output=True,
        text=True,
        cwd=str(home),
        env=env,
    )


def error_text(result: subprocess.CompletedProcess) -> str:
    """报错在 stderr，成功结果才走 stdout；这里读 stderr 里的那一句。"""
    raw = (result.stderr or "") + (result.stdout or "")
    try:
        return json.loads(raw.splitlines()[0])["error"]
    except (ValueError, KeyError, IndexError):
        return raw


def make_store(home: Path) -> Path:
    root = home / "store"
    run(["init"], root)
    run(["authorize", "--source", "探针", "--quote", "允许写库"], root)
    run(
        [
            "learn",
            "--statement", "报错里不出现 Python 的名字",
            "--reason", "使用者不看堆栈",
            "--when", "面向使用者的输出",
            "--except", "调试日志内部可以带 traceback",
            "--scope", "global",
            "--quote", "别给我看 traceback",
        ],
        root,
    )
    return root


def read_state(root: Path) -> dict:
    with open(root / "data" / "state.json", encoding="utf-8") as handle:
        return json.load(handle)


def write_state(root: Path, state: dict) -> None:
    with open(root / "data" / "state.json", "w", encoding="utf-8") as handle:
        json.dump(state, handle, ensure_ascii=False, indent=2)


class LibraryFileWordingTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.root = make_store(self.home)
        self.state = read_state(self.root)
        self.event_id = self.state["applied_events"][0]
        self.event_path = self.root / "data" / "inbox" / f"{self.event_id}.json"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def read_event(self) -> dict:
        with open(self.event_path, encoding="utf-8") as handle:
            return json.load(handle)

    def write_event(self, event: dict) -> None:
        with open(self.event_path, "w", encoding="utf-8") as handle:
            json.dump(event, handle, ensure_ascii=False, indent=2)

    def test_state_rule_gap_points_at_state_file_not_the_flag(self) -> None:
        rule = self.state["rules"][0]
        rule.pop("statement", None)
        write_state(self.root, self.state)
        result = run(["brief"], self.root)
        self.assertEqual(result.returncode, 1, result.stderr)
        out = error_text(result)
        self.assertIn("data/state.json", out)
        self.assertIn(rule["id"], out)
        self.assertIn('里的 "statement" 没给', out)
        self.assertNotIn("--statement", out)
        self.assertIn("intent check", out)

    def test_inbox_event_gap_points_at_that_file_not_the_flag(self) -> None:
        event = self.read_event()
        event.pop("statement", None)
        self.write_event(event)
        result = run(["review", "--reference", "2027-01-02 的对话"], self.root)
        self.assertEqual(result.returncode, 1, result.stderr)
        out = error_text(result)
        self.assertIn(f"data/inbox/{self.event_id}.json", out)
        self.assertIn('里的 "statement" 没给', out)
        self.assertNotIn("--statement", out)

    def test_inbox_conditions_as_text_names_the_column(self) -> None:
        event = self.read_event()
        event["conditions"] = "面向使用者的输出"
        self.write_event(event)
        result = run(["review", "--reference", "2027-01-02 的对话"], self.root)
        self.assertEqual(result.returncode, 1, result.stderr)
        out = error_text(result)
        self.assertIn('里的 "conditions" 给的是一个字符串', out)
        self.assertIn('写成 ["第一句", "第二句"]', out)
        self.assertNotIn("--when", out)
        self.assertNotIn("可以给多次", out)

    def test_flag_path_still_names_the_flag(self) -> None:
        # 对照组：命令行这条路上本来就该点旗标，改另一条路不许带坏这条。
        result = run(
            [
                "learn",
                "--statement", "报错里不出现 Python 的名字",
                "--when", "面向使用者的输出",
                "--except", "调试日志内部可以带 traceback",
                "--quote", "别给我看 traceback",
                "--scope", "global",
            ],
            self.root,
        )
        self.assertEqual(result.returncode, 1, result.stderr)
        out = error_text(result)
        self.assertIn("--reason（为什么这么定）", out)
        self.assertNotIn("data/inbox", out)
        self.assertNotIn("data/state.json", out)


if __name__ == "__main__":
    unittest.main()
