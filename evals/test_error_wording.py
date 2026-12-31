"""第一次用的人看得懂报错：别报内部字段名，别把 Windows 路径转义成四个反斜杠。

两处都是 0.7.10 真跑出来的：

- `intent authorize` 不带参数回 `{"error": "Missing non-empty text: authorization.source"}`，
  字段名是内部实现的，人不知道该补哪个 flag。
- 库还没建就跑 `intent import scan` 回 `[Errno 2] No such file or directory:
  'D:\\\\Temp\\\\home\\\\data\\\\state.json'`——路径被 JSON 再转义一遍，读起来像程序坏了。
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


def error_text(done: subprocess.CompletedProcess) -> str:
    return (done.stderr or done.stdout).strip()


class ErrorWordingTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())

    def test_authorize_without_flags_names_both_flags(self) -> None:
        done = run(["authorize"], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        text = error_text(done)
        self.assertIn("--source", text)
        self.assertIn("--quote", text)
        self.assertNotIn("authorization.source", text)

    def test_import_scan_without_store_says_what_to_run(self) -> None:
        (self.work / "AGENTS.md").write_text("# 一句规则\n", encoding="utf-8")
        done = run(
            ["import", "scan", "--from", "AGENTS.md", "--out", "import.json"],
            self.home,
            self.work,
        )
        self.assertEqual(done.returncode, 1)
        payload = json.loads(error_text(done))
        self.assertIn("intent init", payload["error"])
        self.assertNotIn("Errno", payload["error"])
        self.assertNotIn("\\\\", payload["error"])

    def test_read_commands_before_init_name_the_store_and_the_fix(self) -> None:
        """装完先跑 brief / search / assets / index 是常态，这四个不能只回 Errno 2。"""
        for command in ("brief", "search", "assets", "index"):
            with self.subTest(command=command):
                done = run([command], self.home, self.work)
                self.assertEqual(done.returncode, 1, done.stdout)
                payload = json.loads(error_text(done))
                message = payload["error"]
                self.assertIn("intent init", message)
                self.assertNotIn("Errno", message)
                self.assertNotIn("\\\\", message)

    def test_export_outside_store_points_at_exports(self) -> None:
        """导出写到库外，原来回 `'/x.zip' is not in the subpath of '/home'`。"""
        outside = Path(tempfile.mkdtemp()) / "x.zip"
        done = run(["export", "--mode", "public", "--out", str(outside)], self.home, self.work)
        self.assertEqual(done.returncode, 1, done.stdout)
        message = json.loads(error_text(done))["error"]
        self.assertIn("exports", message)
        self.assertNotIn("subpath", message)

    def test_record_input_missing_file_says_which_file(self) -> None:
        done = run(["record", "--input", str(self.work / "nope.json")], self.home, self.work)
        self.assertEqual(done.returncode, 1, done.stdout)
        message = json.loads(error_text(done))["error"]
        self.assertIn("找不到这个文件", message)
        self.assertNotIn("Errno", message)

    def test_record_input_bad_json_names_the_line(self) -> None:
        """坏 JSON 原来回 `Expecting property name enclosed in double quotes: line 1 column 8`。"""
        broken = self.work / "broken.json"
        broken.write_text('{"kind": "preference",}', encoding="utf-8")
        done = run(["record", "--input", str(broken)], self.home, self.work)
        self.assertEqual(done.returncode, 1, done.stdout)
        message = json.loads(error_text(done))["error"]
        self.assertIn("不是合法 JSON", message)
        self.assertIn("第 1 行", message)
        self.assertNotIn("Expecting", message)

    def test_record_input_not_an_object_points_at_braces(self) -> None:
        listed = self.work / "listed.json"
        listed.write_text("[1, 2]\n", encoding="utf-8")
        done = run(["record", "--input", str(listed)], self.home, self.work)
        self.assertEqual(done.returncode, 1, done.stdout)
        message = json.loads(error_text(done))["error"]
        self.assertIn("顶层不是对象", message)
        self.assertNotIn("Expected JSON object", message)

    def test_report_path_through_a_file_says_which_part_blocks_it(self) -> None:
        """`--report <一个文件>/r.md` 原来回 `[Errno 20] Not a directory`。"""
        blocked = self.work / "blocked.md"
        blocked.write_text("not a directory\n", encoding="utf-8")
        run(["init"], self.home, self.work)
        for args in (
            ["gate", "--text", "把接口超时从 5 秒调到 30 秒", "--report", f"{blocked}/r.md"],
            ["check", "--report", f"{blocked}/r.md"],
        ):
            with self.subTest(command=args[0]):
                done = run(args, self.home, self.work)
                self.assertEqual(done.returncode, 1, done.stdout)
                message = json.loads(error_text(done))["error"]
                self.assertIn("报告写不进这个路径", message)
                self.assertIn("--report", message)
                self.assertNotIn("Errno", message)
                self.assertNotIn("Not a directory", message)
    def _prepare_writable_store(self) -> None:
        run(["init"], self.home, self.work)
        run(
            [
                "authorize",
                "--source",
                "2026-12-30 的对话",
                "--quote",
                "订单列表以后按 50 条一页",
            ],
            self.home,
            self.work,
        )
        run(
            [
                "project",
                "--id",
                "shop",
                "--name",
                "店铺",
                "--intent",
                "订单后台",
                "--workspace",
                str(self.work),
            ],
            self.home,
            self.work,
        )

    def test_learn_unknown_kind_lists_the_real_ones(self) -> None:
        """`intent learn --kind rule` 原来只回 `Unknown event kind`：连能写哪几种都不说。"""
        self._prepare_writable_store()
        done = run(
            [
                "learn",
                "--kind",
                "rule",
                "--project",
                "shop",
                "--statement",
                "订单列表一页最多 50 条",
                "--when",
                "分页列表页",
                "--except",
                "报表导出不分页",
                "--reason",
                "超过 50 条用户找不到自己那行",
                "--quote",
                "订单列表以后按 50 条一页",
                "--reference",
                "2026-12-30 的对话",
            ],
            self.home,
            self.work,
        )
        self.assertEqual(done.returncode, 1, done.stdout)
        message = json.loads(error_text(done))["error"]
        self.assertIn("不认识", message)
        self.assertIn("rule", message)
        self.assertIn("project-decision", message)
        self.assertIn("preference", message)
        self.assertNotIn("Unknown event kind", message)

    def test_record_unknown_kind_points_at_the_real_ones(self) -> None:
        """record 走的是同一条校验，别只在 learn 那一头说人话。"""
        self._prepare_writable_store()
        event = {
            "kind": "rule",
            "scope": "global",
            "statement": "订单列表一页最多 50 条",
            "reason": "超过 50 条找不到自己那行",
            "conditions": ["分页列表页"],
            "exclusions": ["报表导出不分页"],
            "source": {
                "type": "explicit_user",
                "reference": "2026-12-30 的对话",
                "quote": "订单列表以后按 50 条一页",
            },
            "status": "active",
        }
        path = self.work / "event.json"
        path.write_text(json.dumps(event, ensure_ascii=False), encoding="utf-8")
        done = run(["record", "--input", str(path)], self.home, self.work)
        self.assertEqual(done.returncode, 1, done.stdout)
        message = json.loads(error_text(done))["error"]
        self.assertIn("不认识", message)
        self.assertIn("business-fact", message)
        self.assertNotIn("Unknown event kind", message)


class InputFileWordingTest(unittest.TestCase):
    """`--input` 指向的是人手写的文件，读不动时得说清哪个文件、哪一行、怎么办。

    0.7.36 真跑出来的：`intent learn --input first-rule.json` 里少个引号，回的是
    `{"error": "Expecting property name enclosed in double quotes: line 1 column 2 (char 1)"}`
    ——不说哪个文件，也不说怎么办。空文件回 `Expecting value: line 1 column 1 (char 0)`，
    路径不存在回 `[Errno 2] No such file or directory`。`intent learn` 自己就会让人去写
    这份 `first-rule.json`，所以这三句都踩在第一次用的路上。
    """

    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())

    def error(self, args: list[str]) -> str:
        done = run(args, self.home, self.work)
        self.assertEqual(done.returncode, 1, done.stdout)
        return json.loads(error_text(done))["error"]

    def write(self, name: str, text: str) -> Path:
        path = self.work / name
        path.write_text(text, encoding="utf-8")
        return path

    def assert_speaks(self, message: str, path: Path, *phrases: str) -> None:
        self.assertIn(path.name, message, message)
        for phrase in phrases:
            self.assertIn(phrase, message, message)
        for english in ("Expecting", "char ", "Errno", "Expected JSON object"):
            self.assertNotIn(english, message, message)

    def test_malformed_json_names_the_file_and_the_line(self) -> None:
        path = self.write("first-rule.json", '{bad json')
        message = self.error(
            ["learn", "--input", str(path), "--expected-revision", "1"]
        )
        self.assert_speaks(message, path, "不是合法 JSON", "第 1 行")

    def test_empty_file_says_empty_instead_of_char_zero(self) -> None:
        path = self.write("first-rule.json", "")
        message = self.error(
            ["learn", "--input", str(path), "--expected-revision", "1"]
        )
        self.assert_speaks(message, path, "是空的")

    def test_array_pointing_json_says_it_wants_an_object(self) -> None:
        path = self.write("first-rule.json", '[1, 2]')
        message = self.error(
            ["learn", "--input", str(path), "--expected-revision", "1"]
        )
        self.assert_speaks(message, path, "JSON 对象", "数组")

    def test_missing_file_says_the_path_is_wrong(self) -> None:
        path = self.work / "no-such-rule.json"
        message = self.error(
            ["learn", "--input", str(path), "--expected-revision", "1"]
        )
        self.assert_speaks(message, path, "找不到这个文件")

    def test_non_utf8_file_says_it_is_an_encoding_problem(self) -> None:
        path = self.work / "gbk.json"
        path.write_bytes(b'\xff\xfe{"a": 1}')
        message = self.error(
            ["learn", "--input", str(path), "--expected-revision", "1"]
        )
        self.assert_speaks(message, path, "UTF-8")

    def test_asset_save_gets_the_same_wording(self) -> None:
        """资产这条路读的是同一份文件，不该退回去说英文。"""
        path = self.write("asset.json", '{"id": "x", }')
        message = self.error(
            ["asset-save", "--input", str(path), "--expected-revision", "0"]
        )
        self.assert_speaks(message, path, "不是合法 JSON")

    def test_corrupt_asset_catalog_names_the_file_it_cannot_read(self) -> None:
        """`data/capabilities.json` 坏了：说清是哪个文件，并且别建议删掉它。"""
        done = run(["init"], self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        catalog = self.home / "data" / "capabilities.json"
        catalog.parent.mkdir(parents=True, exist_ok=True)
        catalog.write_text("xx", encoding="utf-8")
        message = self.error(["assets"])
        self.assertIn("capabilities.json", message, message)
        self.assertIn("备份", message, message)
        for english in ("Expecting", "char ", "Errno"):
            self.assertNotIn(english, message, message)


if __name__ == "__main__":
    unittest.main()


ASSET_SHAPE = {
    "id": "example-module",
    "kind": "module",
    "scope": "project",
    "project_id": "example-product",
    "status": "candidate",
    "statement": "合成示例：复用日期显示模块",
    "conditions": ["当前日期接口与调用约定已核对"],
    "exclusions": ["接口变化时停止采用"],
    "keywords": ["日期", "date_api"],
    "source": {"reference": "synthetic-example", "quote": "合成示例"},
    "evidence": [],
    "authoritative_ref": "synthetic-project/tools/date_api.py",
    "details": {"reuse_points": ["统一分钟精度"], "interface": "minute(value) -> str"},
}


class AssetRevisionWordingTest(unittest.TestCase):
    """照模板存资产是第一次用的人最常走的一步：别先要一个数，撞了也别回英文。"""

    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())
        run(["init"], self.home, self.work)
        run(["authorize", "--source", "土办法", "--quote", "先记下来"], self.home, self.work)
        done = run(
            [
                "project",
                "--name", "ex",
                "--id", "example-product",
                "--intent", "示例",
                "--workspace", str(self.work),
            ],
            self.home,
            self.work,
        )
        self.assertEqual(done.returncode, 0, error_text(done))

    def write_asset(self, name: str, **changes) -> Path:
        payload = dict(ASSET_SHAPE, **changes)
        path = self.work / name
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return path

    def test_asset_save_without_revision_takes_the_current_one(self) -> None:
        first = run(["asset-save", "--input", str(self.write_asset("a.json"))], self.home, self.work)
        self.assertEqual(first.returncode, 0, error_text(first))
        self.assertEqual(json.loads(first.stdout)["asset_revision"], 1)
        # 第二次仍然不用查数：会覆盖同一 id 的历史，rev 继续往前走。
        second = run(
            ["asset-save", "--input", str(self.write_asset("b.json", statement="合成示例：改一句") )],
            self.home,
            self.work,
        )
        self.assertEqual(second.returncode, 0, error_text(second))
        self.assertEqual(json.loads(second.stdout)["asset_revision"], 2)

    def test_stale_revision_names_both_numbers_and_the_next_step(self) -> None:
        run(["asset-save", "--input", str(self.write_asset("a.json"))], self.home, self.work)
        done = run(
            ["asset-save", "--input", str(self.write_asset("b.json")), "--expected-revision", "0"],
            self.home,
            self.work,
        )
        self.assertEqual(done.returncode, 1)
        text = error_text(done)
        self.assertIn("资产库", text)
        self.assertIn("rev 1", text)
        self.assertNotIn("Capability revision conflict", text)
        self.assertIn("intent assets", text)
        self.assertIn("--expected-revision", text)
