"""必填栏位不能空、id 不合规时报错得说人话：哪一栏、怎么写、照着填什么。

0.7.37 真跑出来是这样的：
- `intent record --input r.json`（少了 reason）回 `{"error": "Missing non-empty text: reason"}`；
- `intent apply ../../state 0` 回 `{"error": "Invalid event ID; use lowercase letters, numbers and hyphens"}`；
- `intent project --name "" --intent x` 回同款英文。

三句都只说代码里的键名，没有中文栏名、没有可照抄的例子——人得回源码里找
statement / authorization.source 是什么，或者干脆猜「是不是 id 里有大写」。
这一支把栏名翻成中文并给一句能照抄的示例；未知栏名仍原样带出来，并指向 --example。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import intent  # noqa: E402

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "intent.py"


class RequireWordingTest(unittest.TestCase):
    def text_message(self, value: object, name: str) -> str:
        with self.assertRaises(ValueError) as caught:
            intent.require_text(value, name)
        return str(caught.exception)

    def id_message(self, value: object, name: str) -> str:
        with self.assertRaises(ValueError) as caught:
            intent.require_id(value, name)
        return str(caught.exception)

    def test_missing_statement_names_the_field_in_chinese_with_an_example(self) -> None:
        message = self.text_message(None, "statement")
        self.assertIn("判断本身", message, "得说中文栏名，不让人去找 statement 是什么")
        self.assertIn("导出按 500 条分页", message, "得给一句能照抄的例子")
        self.assertNotIn("Missing non-empty text", message, "英文原句不该原样漏给人")

    def test_whitespace_only_counts_as_empty(self) -> None:
        message = self.text_message("   ", "reason")
        self.assertIn("理由", message)
        self.assertIn("别把结论再抄一遍", message, "理由这栏最常被写成结论的同义句")

    def test_non_string_value_still_names_the_field(self) -> None:
        message = self.text_message(42, "authorization.source")
        self.assertIn("授权来源", message)
        self.assertIn("用户原话", message, "授权来源要给出能填的那几种")

    def test_bad_id_shows_the_value_and_the_rule(self) -> None:
        message = self.id_message("Bad_ID", "project_id")
        self.assertIn("Bad_ID", message, "把写错的那个值原样说出来")
        self.assertIn("项目 id", message)
        self.assertIn("dual-rail", message, "得给一个合法样子")
        self.assertIn("小写字母、数字和连字符", message, "得把规则说白，别只说 illegal")
        self.assertNotIn("Invalid ", message)

    def test_non_string_id_shows_the_type_instead_of_crashing(self) -> None:
        message = self.id_message(None, "rule.id")
        self.assertIn("NoneType", message, "类型不对时说清是什么类型")
        self.assertIn("判断 id", message)

    def test_empty_string_id_says_it_was_empty(self) -> None:
        message = self.id_message("", "event_id")
        self.assertIn("（空）", message, "空串与「写错了」要分开说")

    def test_overlong_and_leading_hyphen_ids_are_rejected(self) -> None:
        self.assertIn("96", self.id_message("a" * 97, "event_id"))
        self.assertIn("不是合法 id", self.id_message("-abc", "event_id"))
        intent.require_id("ok-id-1", "event_id")

    def test_unknown_field_name_falls_back_to_the_flag_that_shows_a_filled_one(self) -> None:
        message = self.text_message("", "some_new_field")
        self.assertIn("some_new_field", message, "未知栏名不许被吞掉")
        self.assertIn("intent learn --example", message, "兜底得给一条能跑的下一步")


class RequireWordingCliTest(unittest.TestCase):
    """真 CLI 三条入口：apply / record / project —— 人实际看到的那一句。"""

    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())

    def tearDown(self) -> None:
        for path in (self.home, self.work):
            for child in sorted(path.rglob("*"), reverse=True):
                child.unlink() if child.is_file() else child.rmdir()
            path.rmdir()

    def run_cli(self, args: list[str]) -> subprocess.CompletedProcess:
        env = dict(os.environ)
        env["INTENT_HOME"] = str(self.home)
        env["PYTHONUTF8"] = "1"
        return subprocess.run(
            [sys.executable, "-X", "utf8", str(SCRIPT), *args],
            capture_output=True,
            text=True,
            cwd=str(self.work),
            env=env,
        )

    def ready(self) -> None:
        self.run_cli(["init"])
        self.run_cli(["authorize", "--source", "2026-12-31 的对话", "--quote", "照这条来"])

    def error_of(self, result: subprocess.CompletedProcess) -> str:
        payload = json.loads(result.stdout or result.stderr or "{}")
        return str(payload.get("error", ""))

    def test_apply_with_a_traversal_id_speaks_chinese(self) -> None:
        self.ready()
        result = self.run_cli(
            ["apply", "--event", "../../state", "--expected-revision", "0"]
        )
        message = self.error_of(result)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("事件 id", message)
        self.assertIn("../../state", message)
        self.assertNotIn("Invalid event ID", message)

    def test_authorize_with_a_blank_quote_names_the_field(self) -> None:
        self.run_cli(["init"])
        message = self.error_of(
            self.run_cli(["authorize", "--source", "2026-12-31 的对话", "--quote", "   "])
        )
        self.assertIn("--quote", message, "缺的是哪个 flag 要直说，别只报内部字段名")
        self.assertIn("原话", message, "授权最容易被写成转述，得点明要原话")
        self.assertIn("intent authorize --source", message, "得给一条能直接抄的命令")
        self.assertNotIn("authorize needs both", message)

    def test_project_with_blank_name_names_the_field(self) -> None:
        self.ready()
        message = self.error_of(
            self.run_cli(["project", "--name", "  ", "--intent", "试一条判断"])
        )
        self.assertIn("--name（项目叫什么）", message)
        self.assertIn("双轨廓形测量", message, "得给一个能填的样子")
        self.assertNotIn("Missing non-empty text", message)


if __name__ == "__main__":
    unittest.main()
