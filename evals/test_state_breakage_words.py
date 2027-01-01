"""u11：库文件写坏了，报错不许把 Python 的话直接印出来。

`data/state.json` 被手改成空、改成列表、改成字符串之后，以前的句子是
「schema_version 是 None，这份代码只认 1」「projects 现在是 NoneType」——
`None` 和 `NoneType` 是 Python 的类型名，人读到只能猜「谁把它写成 None 的」。
这一组把每一栏写坏时那句话钉住：说清这一栏现在是什么（没有这一项 / 文本 "3" /
列表），并给下一步。同一支里还钉住两件事：`--event` 收到文件路径时不许再说
「不是合法 id」（那一步根本不读文件），以及判断的 status/kind 认不出来时
说中文、并且只列真能用的那几种 kind。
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

sys.path.insert(0, str(ROOT / "scripts"))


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
    """报错信封里的那一句（引号在 JSON 里是转义的，断言要看原样的话）。"""
    raw = (result.stdout or "") + (result.stderr or "")
    try:
        return json.loads(raw)["error"]
    except (ValueError, KeyError):
        return raw


def make_store(home: Path) -> Path:
    """一份装好两条判断的库：后面靠改 state.json 制造各种写坏的样子。"""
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


class BrokenStateWordsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.root = make_store(self.home)
        self.state = read_state(self.root)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def brief_without(self, *keys: str) -> str:
        for key in keys:
            self.state.pop(key, None)
        write_state(self.root, self.state)
        result = run(["brief"], self.root)
        self.assertEqual(result.returncode, 1, result.stderr)
        return result.stdout + result.stderr

    def test_missing_schema_version_is_not_a_python_word(self) -> None:
        out = self.brief_without("schema_version")
        self.assertIn("空值（null）", out)
        self.assertNotIn("None", out)
        self.assertNotIn("schema_version 是", out)

    def test_revision_written_as_string_names_the_type(self) -> None:
        self.state["revision"] = "3"
        write_state(self.root, self.state)
        result = run(["brief"], self.root)
        out = error_text(result)
        self.assertEqual(result.returncode, 1)
        self.assertIn('文本 "3"', out)
        self.assertIn("不是非负整数", out)
        self.assertNotIn("NoneType", out)

    def test_projects_null_says_empty_value(self) -> None:
        self.state["projects"] = None
        write_state(self.root, self.state)
        result = run(["brief"], self.root)
        out = error_text(result)
        self.assertEqual(result.returncode, 1)
        self.assertIn("现在是 空值", out)
        self.assertNotIn("NoneType", out)
        self.assertIn("一个项目都没有时写 {}", out)

    def test_rules_written_as_text_names_the_type(self) -> None:
        self.state["rules"] = "两条"
        write_state(self.root, self.state)
        result = run(["brief"], self.root)
        out = error_text(result)
        self.assertEqual(result.returncode, 1)
        self.assertIn("rules 不是列表（现在是 文本）", out)
        self.assertNotIn("NoneType", out)

    def test_unknown_status_names_the_rule_and_its_value(self) -> None:
        self.state["rules"][0]["status"] = "生效中"
        write_state(self.root, self.state)
        result = run(["brief"], self.root)
        out = error_text(result)
        self.assertEqual(result.returncode, 1)
        self.assertIn(self.state["rules"][0]["id"], out)
        self.assertIn("status 认不出来", out)
        self.assertIn('文本 "生效中"', out)
        self.assertNotIn("Invalid rule status", out)
        self.assertNotIn("NoneType", out)

    def test_wrong_kind_advice_lists_the_real_kinds(self) -> None:
        self.state["rules"][0]["kind"] = "application"
        write_state(self.root, self.state)
        result = run(["brief"], self.root)
        out = error_text(result)
        self.assertEqual(result.returncode, 1)
        self.assertIn("不是判断类事件", out)
        for kind in ("project-decision", "preference", "goal-change"):
            self.assertIn(kind, out)
        # 这三种之外的老文案（decision / boundary）不该再出现。
        self.assertNotIn("decision / preference / boundary", out)
        self.assertNotIn("NoneType", out)

    def test_check_detail_puts_the_repair_note_on_its_own_line(self) -> None:
        self.state.pop("revision", None)
        write_state(self.root, self.state)
        result = run(["check"], self.root)
        self.assertEqual(result.returncode, 1)
        payload = json.loads(result.stdout)
        detail = payload["integration"]["rows"][0]["detail"]
        self.assertIn("\n/ 这份 data/state.json 读不过校验", detail)
        self.assertNotIn("。；data/state.json 读不过校验", detail)
        # 结论只留第一句，别把整段说明再抄一遍。
        verdict = payload["integration"]["verdict"]
        self.assertNotIn("读不过校验", verdict)
        self.assertIn("不可用：库（", verdict)


class FilePathInsteadOfIdTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.root = make_store(self.home)
        self.event = self.home / "event.json"
        self.event.write_text("{}\n", encoding="utf-8")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_apply_event_takes_id_not_a_file(self) -> None:
        result = run(["apply", "--event", str(self.event), "--expected-revision", "1"], self.root)
        out = error_text(result)
        self.assertEqual(result.returncode, 1)
        self.assertIn("该填 id，不是文件路径", out)
        self.assertIn("intent record --input", out)
        self.assertNotIn("不是合法 id", out)

    def test_show_id_takes_id_not_a_file(self) -> None:
        result = run(["show", "--id", str(self.event)], self.root)
        out = error_text(result)
        self.assertEqual(result.returncode, 1)
        self.assertIn("该填 id，不是文件路径", out)
        self.assertNotIn("不是合法 id", out)

    def test_a_plain_wrong_id_keeps_the_short_sentence(self) -> None:
        result = run(["show", "--id", "BadID"], self.root)
        out = error_text(result)
        self.assertEqual(result.returncode, 1)
        self.assertIn("不是合法 id", out)
        self.assertIn("只收小写字母、数字和连字符", out)
        self.assertNotIn("不是文件路径", out)

    def test_event_json_top_level_null_is_worded(self) -> None:
        null_json = self.home / "null.json"
        null_json.write_text("null\n", encoding="utf-8")
        result = run(["record", "--input", str(null_json)], self.root)
        out = error_text(result)
        self.assertEqual(result.returncode, 1)
        self.assertIn("空值（null）", out)
        self.assertNotIn("读到的是null", out)


if __name__ == "__main__":
    unittest.main()
