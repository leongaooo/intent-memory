"""第一次用的人看得懂报错：别报内部字段名，别把 Windows 路径转义成四个反斜杠。

两处都是 0.7.10 真跑出来的：

- `intent authorize` 不带参数回 `{"error": "Missing non-empty text: authorization.source"}`，
  字段名是内部实现的，人不知道该补哪个 flag。
- 库还没建就跑 `intent import scan` 回 `[Errno 2] No such file or directory:
  'D:\\\\Temp\\\\home\\\\data\\\\state.json'`——路径被 JSON 再转义一遍，读起来像程序坏了。
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "intent.py"
sys.path.insert(0, str(SCRIPT.parent))
intent = importlib.import_module("intent")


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

    def test_check_and_project_before_init_speak_the_same_chinese(self) -> None:
        """check / project 原来一个说英文、一个直接抛 authorization.json 的 Errno。"""
        for args in (["check"], ["project", "--name", "alpha", "--intent", "用途"]):
            with self.subTest(args=args):
                done = run(args, self.home, self.work)
                self.assertEqual(done.returncode, 1, done.stdout)
                text = error_text(done)
                self.assertIn("intent init", text)
                self.assertNotIn("Store is not initialized", text)
                self.assertNotIn("Errno", text)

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


class UnbuiltStoreWordingTest(unittest.TestCase):
    """库还没建就跑写入类命令，要说「先 init」，别摊 Errno 2 和整个路径。"""

    def test_write_commands_in_an_unbuilt_store_say_init_first(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            event = home / "event.json"
            event.write_text(
                json.dumps(
                    {
                        "kind": "preference",
                        "scope": "global",
                        "statement": "订单列表默认每页 50 条",
                        "reason": "运营按 50 条核对过导出模板",
                        "conditions": ["列表页与导出共用同一分页"],
                        "exclusions": ["导出一次性全量"],
                        "source": {
                            "type": "observed",
                            "reference": "2026-12-28 的对话",
                            "quote": "以后订单列表就按 50 条",
                        },
                    }
                ),
                encoding="utf-8",
            )
            asset = home / "asset.json"
            asset.write_text(
                json.dumps(
                    {
                        "kind": "module",
                        "id": "a-order-columns",
                        "scope": "global",
                        "status": "candidate",
                        "statement": "订单列表每页 50 条的分页器",
                        "authoritative_ref": "docs/references/capabilities.md",
                        "conditions": ["列表页与导出共用同一分页"],
                        "exclusions": ["导出一次性全量"],
                        "keywords": ["订单", "分页"],
                        "source": {
                            "type": "observed",
                            "reference": "2026-12-28 的对话",
                            "quote": "以后订单列表就按 50 条",
                        },
                        "evidence": [],
                        "details": {
                            "reuse_points": ["分页器工厂"],
                            "interface": "createPager(pageSize)",
                        },
                    }
                ),
                encoding="utf-8",
            )
            for args in (
                ["record", "--input", str(event)],
                ["asset-save", "--input", str(asset), "--expected-revision", "0"],
            ):
                with self.subTest(command=args[0]):
                    done = run(args, home, home)
                    self.assertNotEqual(done.returncode, 0)
                    self.assertIn("这个库还没建", done.stderr)
                    self.assertIn("intent init", done.stderr)
                    self.assertNotIn("Errno 2", done.stderr)


if __name__ == "__main__":
    unittest.main()

@unittest.skipIf(
    os.name == "nt",
    "Windows 不让删掉进程的当前目录（rmdir 报 WinError 32），这一组只能在 POSIX 上造",
)
class DeletedWorkingDirectoryTest(unittest.TestCase):
    """shell 停在已删目录里：0.7.32 连 `intent --version` 都死在 traceback。

    原来 `hook --cwd` 的默认值在建 parser 时就求值（`default=os.getcwd()`），
    `os.getcwd()` 抛 FileNotFoundError，argparse 还没轮到，整条 CLI 先炸；
    `check` 也拿不到目录，只能一路抛下去。
    """

    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())

    @contextlib.contextmanager
    def deleted_directory(self):
        """进一个「建好又删掉」的目录，出来时回到原来的目录。"""
        saved = os.getcwd()
        scratch = Path(tempfile.mkdtemp())
        os.chdir(scratch)
        os.rmdir(scratch)
        try:
            yield
        finally:
            os.chdir(saved)

    def test_version_survives_a_deleted_directory(self) -> None:
        with self.deleted_directory():
            out = io.StringIO()
            saved = sys.argv
            sys.argv = ["intent", "--version"]
            try:
                with self.assertRaises(SystemExit) as caught:
                    with contextlib.redirect_stdout(out):
                        intent.main()
            finally:
                sys.argv = saved
        code = caught.exception.code
        self.assertEqual(code, 0)
        self.assertIn("intent-memory", out.getvalue())
        self.assertNotIn("Traceback", out.getvalue())

    def test_commands_that_need_a_directory_name_the_fix(self) -> None:
        with self.deleted_directory():
            with self.assertRaises(ValueError) as caught:
                intent.directory_or_explain()
        text = str(caught.exception)
        self.assertIn("当前目录已经不存在了", text)
        self.assertIn("先 cd 到一个存在的目录", text)
        self.assertNotIn("Traceback", text)

    def test_check_says_the_directory_is_gone_instead_of_faking_ok(self) -> None:
        run(["init"], self.home, self.work)
        run(["authorize", "--source", "chat", "--quote", "记一下"], self.home, self.work)
        with self.deleted_directory():
            report = intent.integration_report(self.home)
        steps = [row["step"] for row in report["rows"]]
        self.assertEqual(steps, ["库", "项目", "钩子", "技能"])
        project = next(row for row in report["rows"] if row["step"] == "项目")
        self.assertFalse(project["ok"])
        self.assertIn("当前目录已经不存在了", project["detail"])
        self.assertIn("--cwd", project["next"])
        self.assertIn("当前目录不存在", report["verdict"])



class InputFileWordingTest(unittest.TestCase):
    """`--input` 读不到时别把 OS 原话摊给人：说清是哪一类问题、下一步在哪。"""

    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())
        done = run(["init"], self.home, self.work)

    def test_missing_file_says_which_command_makes_one(self) -> None:
        done = run(["record", "--input", "/nope.json"], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        text = error_text(done)
        self.assertIn("这个输入文件不存在：", text)
        self.assertIn("nope.json", text)  # Windows 会把 `/nope.json` 印成 `\\nope.json`
        self.assertIn("intent learn --example", text)
        self.assertNotIn("[Errno 2]", text)
        self.assertNotIn("Traceback", text)

    def test_learn_missing_file_points_at_flags_too(self) -> None:
        done = run(
            ["learn", "--input", "/nope.json", "--expected-revision", "0"],
            self.home,
            self.work,
        )
        self.assertEqual(done.returncode, 1)
        text = error_text(done)
        self.assertIn("这个输入文件不存在", text)
        self.assertIn("--statement", text)

    def test_empty_object_says_kind_is_missing(self) -> None:
        target = self.work / "empty.json"
        target.write_text("{}", encoding="utf-8")
        done = run(["record", "--input", str(target)], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        text = error_text(done)
        self.assertIn("没写 kind", text)
        self.assertIn("preference", text)
        self.assertNotIn("Unknown event kind", text)

    def test_unknown_kind_names_what_is_allowed(self) -> None:
        target = self.work / "badkind.json"
        target.write_text('{"kind": "x"}', encoding="utf-8")
        done = run(["record", "--input", str(target)], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        text = error_text(done)
        self.assertIn("kind 不认识：x", text)
        self.assertIn("project-decision", text)

    def test_broken_json_names_the_line(self) -> None:
        target = self.work / "broken.json"
        target.write_text('{\n "kind": "preference",\n}\n', encoding="utf-8")
        done = run(["record", "--input", str(target)], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        text = error_text(done)
        self.assertIn("不是合法 JSON", text)
        self.assertIn("行", text)
        self.assertIn("逗号", text)

    def test_top_level_must_be_object(self) -> None:
        target = self.work / "array.json"
        target.write_text("[1, 2]", encoding="utf-8")
        done = run(["assess", "--input", str(target)], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        text = error_text(done)
        self.assertIn("顶层不是 JSON 对象", text)
        self.assertIn("list", text)


class FirstRunWordingTest(unittest.TestCase):
    """init 之后下一步就撞的两句：写入关着、authorize 缺参。原来都是英文。"""

    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())
        run(["init"], self.home, self.work)

    def test_write_command_before_authorize_speaks_chinese(self) -> None:
        """`intent project` 在授权前回的是 `Learning disabled. Use the same CLI…`。"""
        done = run(
            ["project", "--id", "p1", "--name", "P1", "--intent", "演示"],
            self.home,
            self.work,
        )
        self.assertEqual(done.returncode, 1)
        text = error_text(done)
        self.assertIn("写入还是关着的", text)
        self.assertIn("intent authorize", text)
        self.assertIn("--quote", text)
        self.assertNotIn("Learning disabled", text)

    def test_authorize_given_only_source_names_quote(self) -> None:
        done = run(
            ["authorize", "--source", "2026-12-28 的对话"], self.home, self.work
        )
        self.assertEqual(done.returncode, 1)
        text = error_text(done)
        self.assertIn("--quote", text)
        self.assertIn("原话", text)
        self.assertIn("还没给", text)
        self.assertNotIn("authorize needs both", text)

    def test_authorize_without_any_flag_names_both(self) -> None:
        done = run(["authorize"], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        text = error_text(done)
        self.assertIn("--source", text)
        self.assertIn("--quote", text)
        self.assertIn("两样缺一不可", text)


class WorkspaceMustExistTest(unittest.TestCase):
    """`--workspace /nope/dir` 原来静默登记成功：错一个字母，这个项目就永远接不上 cwd。"""

    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())
        run(["init"], self.home, self.work)
        run(
            [
                "authorize",
                "--source",
                "2026-12-28 的对话",
                "--quote",
                "先把这条跑通",
            ],
            self.home,
            self.work,
        )

    def test_register_refuses_a_missing_directory(self) -> None:
        done = run(
            [
                "project",
                "--id",
                "p1",
                "--name",
                "P1",
                "--intent",
                "演示",
                "--workspace",
                str(self.work / "typo-dir"),
            ],
            self.home,
            self.work,
        )
        self.assertEqual(done.returncode, 1)
        text = error_text(done)
        self.assertIn("这个目录不存在", text)
        self.assertIn("typo-dir", text)
        self.assertIn("--workspace", text)
        state = json.loads((self.home / "data" / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["projects"], {})
        self.assertEqual(state["revision"], 0, "没登记成功就不该动 revision")

    def test_register_accepts_an_existing_directory(self) -> None:
        done = run(
            [
                "project",
                "--id",
                "p1",
                "--name",
                "P1",
                "--intent",
                "演示",
                "--workspace",
                str(self.work),
            ],
            self.home,
            self.work,
        )
        self.assertEqual(done.returncode, 0, error_text(done))
        self.assertEqual(json.loads(done.stdout)["revision"], 1)



class UsageWordingTest(unittest.TestCase):
    """少给参数、给了 flag 没给值、值填错——argparse 的英文原句一律换成人话。

    0.7.32 空库里，`intent record` / `project` / `show` / `review` / `apply` / `outcome`
    少给参数时统一摊 `usage: intent.py record … intent.py record: error: the following
    arguments are required: --input`——只有 `learn` 是中文。同一个库，同一个下一步，
    说法不该分两套。
    """

    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())

    def test_missing_required_names_flags_in_chinese(self) -> None:
        done = run(["record"], self.home, self.work)
        text = error_text(done)
        self.assertEqual(done.returncode, 2, text)
        self.assertIn("还缺一样：--input", text)
        self.assertNotIn("the following arguments are required", text)
        self.assertIn("intent learn --example", text)

    def test_two_missing_flags_counted_as_liang(self) -> None:
        done = run(["project"], self.home, self.work)
        text = error_text(done)
        self.assertIn("还缺两样：--name、--intent", text)
        self.assertNotIn("required:", text)

    def test_flag_without_value_says_it_wants_one(self) -> None:
        done = run(["gate", "--text"], self.home, self.work)
        text = error_text(done)
        self.assertIn("--text 后面要跟一个值", text)
        self.assertNotIn("expected one argument", text)

    def test_bad_choice_lists_what_is_allowed(self) -> None:
        done = run(["gate", "--text", "一句话", "--limit", "99"], self.home, self.work)
        text = error_text(done)
        self.assertIn("只有这些可选", text)
        self.assertIn("「99」", text)
        self.assertNotIn("invalid choice", text)

    def test_no_subcommand_says_what_to_type(self) -> None:
        done = run([], self.home, self.work)
        text = error_text(done)
        self.assertIn("还没说要做什么", text)
        self.assertIn("intent learn", text)
        self.assertNotIn("the following arguments are required", text)

    def test_usage_line_does_not_leak_script_name(self) -> None:
        done = run(["show"], self.home, self.work)
        text = error_text(done)
        self.assertNotIn("intent.py", text, "源码树里的 intent.py 不该出现在给人看的用法行里")
        self.assertIn("intent show", text)


class ReportPathWordingTest(unittest.TestCase):
    """`--report` 写不进去时，说清是哪一类问题，别报建目录时撞的那一级。

    0.7.33 空库里撞到：`intent gate --text … --report /nope/dir/r.json`
    → `{"error": "[Errno 13] Permission denied: '/nope'"}`——报的是 mkdir 撞的
    上一级目录，跟人给的文件名不是同一个，读起来像工具坏了。
    """

    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())
        done = run(["init"], self.home, self.work)
        self.assertEqual(done.returncode, 0, error_text(done))

    def test_report_into_a_file_is_refused_in_chinese(self) -> None:
        blocked = self.work / "blocked"
        blocked.write_text("不是目录\n", encoding="utf-8")
        done = run(
            ["gate", "--text", "订单后台要不要先拆一层", "--report", str(blocked / "sub" / "r.md")],
            self.home,
            self.work,
        )
        text = error_text(done)
        self.assertEqual(done.returncode, 1, text)
        self.assertIn("报告没写进去", text)
        self.assertIn("上级目录不在", text)
        self.assertNotIn("[Errno", text)

    def test_report_to_a_writable_dir_still_works(self) -> None:
        done = run(
            ["gate", "--text", "订单后台要不要先拆一层", "--report", str(self.work / "good" / "r.md")],
            self.home,
            self.work,
        )
        self.assertEqual(done.returncode, 0, error_text(done))
        payload = json.loads(done.stdout)
        self.assertTrue(Path(payload["report"]).is_file(), payload["report"])

    def test_check_report_into_a_file_is_refused_in_chinese(self) -> None:
        blocked = self.work / "blocked2"
        blocked.write_text("不是目录\n", encoding="utf-8")
        done = run(["check", "--report", str(blocked / "sub" / "r.md")], self.home, self.work)
        text = error_text(done)
        self.assertEqual(done.returncode, 1, text)
        self.assertIn("报告没写进去", text)
        self.assertNotIn("[Errno", text)

    def test_import_apply_tip_does_not_leak_to_import_apply(self) -> None:
        done = run(["import", "apply"], self.home, self.work)
        text = error_text(done)
        self.assertIn("import scan --out", text)
        self.assertNotIn("intent record", text, "import apply 与顶层 apply 不是同一件事")

class EventJsonWordingTest(unittest.TestCase):
    """手写一份事件 JSON 交给 `intent record` 时，报错别报他从没写过的内部字段名。

    0.7.33 空库逐条撞到：scope 没写和写错回同一句英文；`"when"` 写成字符串回
    `conditions must be a non-empty list`（`conditions` 是 `intent learn --example`
    里才出现的词，而 CLI 上这一步叫 `--when`）；出处写在顶层回 `Unknown source type`。
    """

    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())
        done = run(["init"], self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stderr)
        done = run(
            ["authorize", "--source", "2026-12-25 的对话", "--quote", "以后订单列表就按 50 条"],
            self.home,
            self.work,
        )
        self.assertEqual(done.returncode, 0, done.stderr)

    def record(self, event: dict) -> subprocess.CompletedProcess:
        path = self.work / "ev.json"
        path.write_text(json.dumps(event, ensure_ascii=False), encoding="utf-8")
        return run(["record", "--input", str(path)], self.home, self.work)

    def failed(self, event: dict) -> str:
        done = self.record(event)
        self.assertEqual(done.returncode, 1, done.stdout)
        return error_text(done)

    def test_missing_scope_names_the_key_and_both_values(self) -> None:
        text = self.failed(
            {
                "kind": "preference",
                "statement": "订单后台先拆一层",
                "reason": "耦合太重",
            }
        )
        self.assertIn("没写 scope", text)
        self.assertIn("global", text)
        self.assertIn("project", text)
        self.assertNotIn("scope must be", text)

    def test_wrong_scope_names_the_value_that_was_given(self) -> None:
        text = self.failed(
            {
                "kind": "preference",
                "scope": "team",
                "statement": "订单后台先拆一层",
                "reason": "耦合太重",
            }
        )
        self.assertIn("team", text)
        self.assertIn("不认识", text)

    def test_when_as_text_says_it_is_conditions_and_an_array(self) -> None:
        text = self.failed(
            {
                "kind": "preference",
                "scope": "global",
                "statement": "订单后台先拆一层",
                "reason": "耦合太重",
                "when": "改接口前",
            }
        )
        self.assertIn("conditions", text)
        self.assertIn("数组", text)
        self.assertIn("--when", text)
        self.assertNotIn("must be a non-empty list", text)

    def test_except_as_text_says_it_is_exclusions(self) -> None:
        text = self.failed(
            {
                "kind": "preference",
                "scope": "global",
                "statement": "订单后台先拆一层",
                "reason": "耦合太重",
                "conditions": ["改接口前"],
                "except": "导出一次性全量",
            }
        )
        self.assertIn("exclusions", text)
        self.assertIn("--except", text)

    def test_top_level_reference_and_quote_say_to_wrap_in_source(self) -> None:
        text = self.failed(
            {
                "kind": "preference",
                "scope": "global",
                "statement": "订单后台先拆一层",
                "reason": "耦合太重",
                "conditions": ["改接口前"],
                "exclusions": ["导出一次性全量"],
                "reference": "2026-12-25 的对话",
                "quote": "以后订单列表就按 50 条",
            }
        )
        self.assertIn("source", text)
        self.assertIn("explicit_user", text)
        self.assertNotIn("Unknown source type", text)

    def test_wrong_source_type_lists_the_three_choices(self) -> None:
        text = self.failed(
            {
                "kind": "preference",
                "scope": "global",
                "statement": "订单后台先拆一层",
                "reason": "耦合太重",
                "conditions": ["改接口前"],
                "exclusions": ["导出一次性全量"],
                "source": {
                    "type": "phone",
                    "reference": "2026-12-25 的对话",
                    "quote": "以后订单列表就按 50 条",
                },
            }
        )
        self.assertIn("phone", text)
        for choice in ("explicit_user", "observed", "inferred"):
            self.assertIn(choice, text)

    def test_missing_reason_says_what_reason_is(self) -> None:
        text = self.failed(
            {
                "kind": "preference",
                "scope": "global",
                "statement": "订单后台先拆一层",
                "conditions": ["改接口前"],
                "exclusions": ["导出一次性全量"],
                "source": {
                    "type": "explicit_user",
                    "reference": "2026-12-25 的对话",
                    "quote": "以后订单列表就按 50 条",
                },
            }
        )
        self.assertIn("缺 reason", text)
        self.assertNotIn("Missing non-empty text", text)

    def test_blank_item_in_a_list_names_which_one(self) -> None:
        text = self.failed(
            {
                "kind": "preference",
                "scope": "global",
                "statement": "订单后台先拆一层",
                "reason": "耦合太重",
                "conditions": ["改接口前", "  "],
                "exclusions": ["导出一次性全量"],
                "source": {
                    "type": "explicit_user",
                    "reference": "2026-12-25 的对话",
                    "quote": "以后订单列表就按 50 条",
                },
            }
        )
        self.assertIn("第 2 项", text)

    def test_a_well_formed_event_still_records(self) -> None:
        done = self.record(
            {
                "kind": "preference",
                "scope": "global",
                "statement": "订单列表默认每页 50 条",
                "reason": "运营按 50 条核对过导出模板",
                "conditions": ["列表页与导出共用同一分页"],
                "exclusions": ["导出一次性全量"],
                "source": {
                    "type": "explicit_user",
                    "reference": "2026-12-25 的对话",
                    "quote": "以后订单列表就按 50 条",
                },
            }
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        payload = json.loads(done.stdout)
        self.assertTrue(payload.get("event_id") or payload.get("event"))



class OutcomeWordingTest(unittest.TestCase):
    """记一次「这条判断用上以后结果怎样」时，报错别只说半个契约。

    0.7.32 空库逐条撞到：`intent outcome` 不带 assessment、kind 写成别的，回同一句
    `outcome requires application with assessment`；必填的 `retrieved_rule_ids` 没写回
    `assessment.retrieved_rule_ids must be a unique list`（读起来像「格式不对」，其实这个
    键必须有、可以空）；`failure_stage` 写错回 `Unknown failure_stage`（八个取值一个没给）；
    `feedback_event_ids` 指向还没存过的反馈事件，直接摊 `[Errno 2] … inbox/e-notmade.json`。
    """

    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())
        self.assertEqual(run(["init"], self.home, self.work).returncode, 0)
        done = run(
            ["authorize", "--source", "本人原话", "--quote", "都按这个来"],
            self.home,
            self.work,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        rule = self.record(
            {
                "kind": "preference",
                "scope": "global",
                "statement": "订单列表默认每页 50 条",
                "reason": "运营按 50 条核对过导出模板",
                "conditions": ["列表页与导出共用同一分页"],
                "exclusions": ["导出一次性全量"],
                "source": {
                    "type": "explicit_user",
                    "reference": "2026-12-25 的对话",
                    "quote": "以后订单列表就按 50 条",
                },
            }
        )
        self.assertEqual(rule.returncode, 0, rule.stderr)
        self.rule_id = json.loads(rule.stdout)["event_id"]
        done = run(
            ["apply", "--event", self.rule_id, "--expected-revision", "0"],
            self.home,
            self.work,
        )
        self.assertEqual(done.returncode, 0, done.stderr)

    def record(self, event: dict) -> subprocess.CompletedProcess:
        path = self.work / "ev.json"
        path.write_text(json.dumps(event, ensure_ascii=False), encoding="utf-8")
        return run(["record", "--input", str(path)], self.home, self.work)

    def assessment(self, **changes) -> dict:
        value = {
            "result": "verified",
            "failure_stage": "none",
            "retrieved_rule_ids": [self.rule_id],
            "used_rule_ids": [self.rule_id],
            "feedback_event_ids": [],
            "evidence": ["synthetic-recheck"],
        }
        value.update(changes)
        return value

    def outcome(self, *args, **kwargs) -> subprocess.CompletedProcess:
        event = {
            "kind": "application",
            "scope": "global",
            "statement": "照「订单列表默认每页 50 条」做了一次，结果一致",
            "reason": "按判断做了，结果对",
            "conditions": ["列表分页接口"],
            "exclusions": ["导出一次性全量"],
            "source": {
                "type": "explicit_user",
                "reference": "2026-12-25 的对话",
                "quote": "对上了",
            },
            "assessment": self.assessment(*args, **kwargs),
        }
        path = self.work / "outcome.json"
        path.write_text(json.dumps(event, ensure_ascii=False), encoding="utf-8")
        return run(
            ["outcome", "--input", str(path), "--expected-revision", "1"],
            self.home,
            self.work,
        )

    def failed(self, *args, **kwargs) -> str:
        done = self.outcome(*args, **kwargs)
        self.assertEqual(done.returncode, 1, done.stdout)
        return error_text(done)

    def test_outcome_on_another_kind_points_to_learn(self) -> None:
        event = {
            "kind": "preference",
            "scope": "global",
            "statement": "订单后台先拆一层",
            "reason": "耦合太重",
            "conditions": ["改接口前"],
            "exclusions": ["导出一次性全量"],
            "source": {
                "type": "explicit_user",
                "reference": "2026-12-25 的对话",
                "quote": "先拆一层",
            },
            "assessment": self.assessment(),
        }
        path = self.work / "wrong-kind.json"
        path.write_text(json.dumps(event, ensure_ascii=False), encoding="utf-8")
        done = run(
            ["outcome", "--input", str(path), "--expected-revision", "1"],
            self.home,
            self.work,
        )
        text = error_text(done)
        self.assertIn("kind 要写 application", text)
        self.assertIn("intent learn", text)
        self.assertNotIn("outcome requires", text)

    def test_event_without_assessment_names_the_key_and_template(self) -> None:
        event = {
            "kind": "application",
            "scope": "global",
            "statement": "照「订单列表默认每页 50 条」做了一次",
            "reason": "按判断做了",
            "conditions": ["列表分页接口"],
            "exclusions": ["导出一次性全量"],
            "source": {
                "type": "explicit_user",
                "reference": "2026-12-25 的对话",
                "quote": "对上了",
            },
        }
        path = self.work / "no-assessment.json"
        path.write_text(json.dumps(event, ensure_ascii=False), encoding="utf-8")
        done = run(
            ["outcome", "--input", str(path), "--expected-revision", "1"],
            self.home,
            self.work,
        )
        text = error_text(done)
        self.assertIn("要带 assessment", text)
        self.assertIn("templates/outcome.json", text)
        self.assertIn("retrieved_rule_ids", text)
        self.assertNotIn("outcome requires", text)

    def test_missing_required_list_says_it_must_be_there_and_empty_is_fine(self) -> None:
        text = self.failed(retrieved_rule_ids=None)
        self.assertIn("缺 retrieved_rule_ids", text)
        self.assertIn("空数组", text)
        self.assertNotIn("must be a unique list", text)

    def test_unknown_rule_id_names_the_id_and_what_the_store_has(self) -> None:
        text = self.failed(used_rule_ids=["e-missing"])
        self.assertIn("e-missing", text)
        self.assertIn("库里现在有", text)
        self.assertIn(self.rule_id, text)
        self.assertNotIn("belongs to another project", text)

    def test_duplicate_item_names_the_value(self) -> None:
        text = self.failed(evidence=["同一句", "同一句"])
        self.assertIn("重复", text)
        self.assertIn("同一句", text)
        self.assertNotIn("unique list", text)

    def test_unknown_feedback_event_is_not_a_bare_errno(self) -> None:
        text = self.failed(
            result="corrected",
            failure_stage="execution",
            feedback_event_ids=["e-notmade"],
        )
        self.assertIn("没有这个反馈事件", text)
        self.assertIn("intent record", text)
        self.assertNotIn("[Errno", text)

    def test_missing_result_lists_the_three_values_in_chinese(self) -> None:
        text = self.failed(result=None)
        self.assertIn("没写 result", text)
        self.assertIn("verified", text)
        self.assertIn("corrected", text)
        self.assertIn("unknown", text)
        self.assertNotIn("must be verified", text)

    def test_bad_failure_stage_lists_all_stages(self) -> None:
        text = self.failed(failure_stage="bogus")
        self.assertIn("failure_stage 不认识", text)
        self.assertIn("execution", text)
        self.assertIn("verification", text)
        self.assertNotIn("Unknown failure_stage", text)

    def test_stage_on_a_verified_result_says_use_none(self) -> None:
        text = self.failed(failure_stage="execution")
        self.assertIn("只在 result 是 corrected", text)
        self.assertIn("none", text)
        self.assertNotIn("Only corrected results", text)

    def test_corrected_with_none_says_to_name_the_stage(self) -> None:
        text = self.failed(result="corrected", failure_stage="none")
        self.assertIn("定位不到就写 unknown", text)
        self.assertNotIn("Correction requires a stage", text)

    def test_verified_without_evidence_offers_unknown(self) -> None:
        text = self.failed(evidence=[])
        self.assertIn("至少写一条", text)
        self.assertIn("unknown", text)
        self.assertNotIn("evidence references", text)

    def test_decimal_context_chars_says_integer(self) -> None:
        text = self.failed(context_chars=12.5)
        self.assertIn("整数", text)
        self.assertNotIn("must be an integer", text)

    def test_negative_rework_names_the_field_meaning(self) -> None:
        text = self.failed(rework_minutes=-1)
        self.assertIn("rework_minutes", text)
        self.assertIn("多花", text)
        self.assertNotIn("finite non-negative", text)

    def test_a_well_formed_outcome_still_records(self) -> None:
        done = self.outcome()
        self.assertEqual(done.returncode, 0, done.stderr)
        payload = json.loads(done.stdout)
        self.assertTrue(payload.get("event_id") or payload.get("event"))


class IdentifierWordingTest(unittest.TestCase):
    """id 与文本这两类通用字段：原来只说 `Invalid event ID` / `Missing non-empty text`。

    手写 JSON 或命令行少给一格时，人只看到内部字段名，既不知道是哪一格，也不知道要
    写成什么样。这个类钉住四件事：中文、点名是哪一格、说出格式、给一个能照抄的样子。
    """

    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())

    def init_store(self) -> None:
        for args in (
            ["init"],
            ["authorize", "--source", "2026-12-28 本机", "--quote", "先按这个来"],
        ):
            done = run(args, self.home, self.work)
            self.assertEqual(done.returncode, 0, done.stderr)

    def failed(self, args: list[str]) -> str:
        done = run(args, self.home, self.work)
        self.assertEqual(done.returncode, 1, done.stdout)
        text = error_text(done)
        self.assertNotIn("Invalid ", text)
        self.assertNotIn("Missing non-empty text", text)
        self.assertNotIn("use lowercase letters", text)
        return text

    def test_apply_with_a_bad_event_id_names_the_flag_and_the_format(self) -> None:
        self.init_store()
        text = self.failed(
            ["apply", "--event", "BAD_ID", "--expected-revision", "0"]
        )
        self.assertIn("--event", text)
        self.assertIn("BAD_ID", text)
        self.assertIn("连字符", text)

    def test_project_with_a_bad_id_names_the_id_rule(self) -> None:
        self.init_store()
        text = self.failed(
            ["project", "--id", "Orders_API", "--name", "订单", "--intent", "对账"]
        )
        self.assertIn("--id", text)
        self.assertIn("Orders_API", text)

    def test_project_with_a_blank_name_says_that_field_is_empty(self) -> None:
        self.init_store()
        text = self.failed(
            ["project", "--id", "orders", "--name", "   ", "--intent", "对账"]
        )
        self.assertIn("--name", text)
        self.assertIn("空的", text)

    def test_review_with_a_bad_event_id_says_which_feedback_it_wants(self) -> None:
        self.init_store()
        text = self.failed(
            ["review", "--reference", "2026-12-28 本机", "--event", "NOPE"]
        )
        self.assertIn("--event", text)
        self.assertIn("反馈", text)

    def test_show_with_a_bad_id_does_not_report_it_as_missing(self) -> None:
        self.init_store()
        text = self.failed(["show", "--id", "A-B"])
        self.assertIn("写错了", text)
        self.assertIn("A-B", text)

    def test_event_json_with_a_bad_project_id_names_the_key(self) -> None:
        self.init_store()
        event = self.work / "event.json"
        event.write_text(
            json.dumps(
                {
                    "kind": "preference",
                    "scope": "project",
                    "project_id": "Bad_ID",
                    "statement": "订单列表默认每页 50 条",
                    "reason": "运营按 50 条核对过导出模板",
                    "conditions": ["列表页与导出共用同一分页"],
                    "exclusions": ["导出一次性全量"],
                    "source": {
                        "type": "explicit_user",
                        "reference": "2026-12-28 的对话",
                        "quote": "以后订单列表就按 50 条",
                    },
                }
            ),
            encoding="utf-8",
        )
        text = self.failed(["record", "--input", "event.json"])
        self.assertIn("project_id", text)
        self.assertIn("Bad_ID", text)

    def test_authorization_with_a_blank_quote_says_which_word_is_missing(self) -> None:
        self.init_store()
        path = self.home / "data" / "authorization.json"
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["quote"] = "  "
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        event = self.work / "event.json"
        event.write_text(
            json.dumps(
                {
                    "kind": "preference",
                    "scope": "global",
                    "statement": "订单列表默认每页 50 条",
                    "reason": "运营按 50 条核对过导出模板",
                    "conditions": ["列表页与导出共用同一分页"],
                    "exclusions": ["导出一次性全量"],
                    "source": {
                        "type": "explicit_user",
                        "reference": "2026-12-28 的对话",
                        "quote": "以后订单列表就按 50 条",
                    },
                }
            ),
            encoding="utf-8",
        )
        text = self.failed(["record", "--input", "event.json"])
        self.assertIn("--quote", text)
        self.assertIn("空的", text)

    def test_a_well_formed_id_still_works(self) -> None:
        self.init_store()
        done = run(
            ["project", "--id", "orders-api", "--name", "订单", "--intent", "对账"],
            self.home,
            self.work,
        )
        self.assertEqual(done.returncode, 0, done.stderr)


class EventRuleWordingTest(unittest.TestCase):
    """事件里那些只有规矩、没有名词的报错：原来只有一句英文。

    0.7.32 真跑出来的是 `Unknown operation`、`Event status must be active or
    candidate`、`Only decision events can retire a rule` 这类——规矩本身没错，
    但没说是哪一格、允许哪几种、下一步怎么改。这个类钉住：中文、点名取值、给出改法。
    """

    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())

    def init_store(self) -> None:
        for args in (
            ["init"],
            ["authorize", "--source", "2026-12-28 本机", "--quote", "先按这个来"],
        ):
            done = run(args, self.home, self.work)
            self.assertEqual(done.returncode, 0, done.stderr)

    def event(self, **override) -> Path:
        base = {
            "kind": "preference",
            "scope": "global",
            "statement": "能一句话说清就别写两段",
            "reason": "读得慢",
            "conditions": ["口头交代"],
            "exclusions": ["对外文档"],
            "source": {
                "type": "explicit_user",
                "reference": "2026-12-28 的对话",
                "quote": "先按这个来",
            },
        }
        base.update(override)
        path = self.work / "event.json"
        path.write_text(json.dumps(base, ensure_ascii=False), encoding="utf-8")
        return path

    def failed(self, **override) -> str:
        self.init_store()
        self.event(**override)
        done = run(["record", "--input", "event.json"], self.home, self.work)
        self.assertEqual(done.returncode, 1, done.stdout)
        text = error_text(done)
        for english in (
            "Unknown operation",
            "must stay project-scoped",
            "must be active or candidate",
            "cannot become active",
            "requires explicit user evidence",
            "only for withdrawal",
            "cannot supersede an existing rule",
            "Only decision events",
            "separate explicit decision",
            "must be positive",
        ):
            self.assertNotIn(english, text)
        return text

    def test_unknown_operation_names_both_values(self) -> None:
        text = self.failed(operation="supersede")
        self.assertIn("operation 不认识", text)
        self.assertIn("upsert", text)
        self.assertIn("withdraw", text)

    def test_project_decision_outside_a_project_says_what_to_write(self) -> None:
        text = self.failed(kind="project-decision")
        self.assertIn("project-decision", text)
        self.assertIn("project_id", text)
        self.assertIn("business-fact", text)

    def test_unknown_status_names_the_two_statuses(self) -> None:
        text = self.failed(status="live")
        self.assertIn("status 不认识", text)
        self.assertIn("candidate", text)
        self.assertIn("active", text)

    def test_active_with_observed_source_says_start_as_candidate(self) -> None:
        text = self.failed(
            status="active",
            source={
                "type": "observed",
                "reference": "仓库提交",
                "quote": "看到先写 docs",
            },
        )
        self.assertIn("status=active", text)
        self.assertIn("observed", text)
        self.assertIn("explicit_user", text)

    def test_withdraw_without_user_words_says_who_must_say_it(self) -> None:
        text = self.failed(
            operation="withdraw",
            target="e-00000000-0000-4000-8000-000000000000",
            source={
                "type": "inferred",
                "reference": "我猜的",
                "quote": "看着像不要了",
            },
        )
        self.assertIn("撤回", text)
        self.assertIn("explicit_user", text)

    def test_withdraw_and_supersede_in_one_event_are_split(self) -> None:
        text = self.failed(
            operation="withdraw",
            target="e-00000000-0000-4000-8000-000000000000",
            supersedes="e-00000000-0000-4000-8000-000000000000",
        )
        self.assertIn("撤回", text)
        self.assertIn("supersedes", text)

    def test_target_without_withdraw_says_which_key_to_use(self) -> None:
        text = self.failed(target="e-00000000-0000-4000-8000-000000000000")
        self.assertIn("target", text)
        self.assertIn("supersedes", text)

    def test_candidate_cannot_supersede_explains_status(self) -> None:
        text = self.failed(supersedes="e-00000000-0000-4000-8000-000000000000")
        self.assertIn("status=active", text)
        self.assertIn("candidate", text)

    def test_non_rule_event_cannot_retire_lists_the_kinds(self) -> None:
        text = self.failed(
            kind="business-fact",
            operation="withdraw",
            target="e-00000000-0000-4000-8000-000000000000",
        )
        self.assertIn("business-fact", text)
        self.assertIn("goal-change", text)

    def test_negative_budget_names_the_flag_and_a_usable_number(self) -> None:
        self.init_store()
        done = run(["brief", "--budget", "0"], self.home, self.work)
        self.assertEqual(done.returncode, 1, done.stdout)
        text = error_text(done)
        self.assertIn("--budget", text)
        self.assertIn("6000", text)
        self.assertNotIn("must be positive", text)

    def test_non_integer_revision_says_it_wants_a_number(self) -> None:
        self.init_store()
        done = run(
            ["apply", "--event", "e-x", "--expected-revision", "abc"],
            self.home,
            self.work,
        )
        self.assertEqual(done.returncode, 2)
        text = error_text(done)
        self.assertIn("要一个整数", text)
        self.assertIn("abc", text)
        self.assertNotIn("invalid int value", text)

    def test_state_revision_that_is_not_a_number_says_how_to_fix_it(self) -> None:
        self.init_store()
        path = self.home / "data" / "state.json"
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["revision"] = "x"
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        done = run(["index"], self.home, self.work)
        self.assertEqual(done.returncode, 1, done.stdout)
        text = error_text(done)
        self.assertIn("revision", text)
        self.assertIn("整数", text)
        self.assertNotIn("Invalid state revision", text)
