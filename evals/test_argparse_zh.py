"""命令行报错与帮助也得说人话。

实测（真 pip 0.7.37，Windows）：

    > intent show
    usage: intent.py show [-h] --id ID [--project PROJECT]
    intent.py show: error: the following arguments are required: --id

这是最常见的一次失败——参数漏了一个，回的全是 argparse 的英文壳子。中文用户
在这种输出里读不到"缺什么、怎么补"。这里换掉 usage 前缀、"选项"分节标题、
`error:` 行的句式，解析行为一点都不动（缺参仍退出 2，类型仍按 argparse 校验）。
"""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "intent.py"

sys.path.insert(0, str(ROOT / "scripts"))

from argparse_zh import translate  # noqa: E402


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


class ArgparseChineseWordingTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())
        done = run(["init"], self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_missing_required_names_the_flag(self) -> None:
        done = run(["show"], self.home, self.work)
        self.assertEqual(done.returncode, 2)
        self.assertIn("缺必填参数：--id", done.stderr)
        self.assertIn("报错：", done.stderr)
        self.assertNotIn("the following arguments are required", done.stderr)
        self.assertNotIn("error:", done.stderr)

    def test_two_missing_flags_all_listed(self) -> None:
        done = run(["apply"], self.home, self.work)
        self.assertEqual(done.returncode, 2)
        self.assertIn("缺必填参数：--event, --expected-revision", done.stderr)

    def test_bad_int_says_which_flag(self) -> None:
        done = run(["assets", "--limit", "abc"], self.home, self.work)
        self.assertEqual(done.returncode, 2)
        self.assertIn("参数 --limit 要整数", done.stderr)
        self.assertIn("'abc'", done.stderr)
        self.assertNotIn("invalid int value", done.stderr)

    def test_unknown_option_is_named(self) -> None:
        done = run(["assets", "--idy", "1"], self.home, self.work)
        self.assertEqual(done.returncode, 2)
        self.assertIn("不认识的参数：--idy", done.stderr)

    def test_bad_choice_lists_the_options(self) -> None:
        done = run(
            ["export", "--mode", "随便", "--output", str(self.work / "out.json")],
            self.home,
            self.work,
        )
        self.assertEqual(done.returncode, 2)
        self.assertIn("只能从这些里挑", done.stderr)
        self.assertIn("public", done.stderr)
        self.assertNotIn("invalid choice", done.stderr)

    def test_help_uses_chinese_labels(self) -> None:
        done = run(["show", "-h"], self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(done.stdout.startswith("用法："), done.stdout[:40])
        self.assertIn("选项：", done.stdout)
        self.assertNotIn("usage:", done.stdout)
        self.assertNotIn("show this help message", done.stdout)

    def test_usage_line_is_localized_but_layout_kept(self) -> None:
        done = run(["export"], self.home, self.work)
        self.assertEqual(done.returncode, 2)
        self.assertTrue(done.stderr.startswith("用法："), done.stderr[:40])
        self.assertIn("--output", done.stderr)


class EmptyArgumentWordingTest(unittest.TestCase):
    """变量没取到值传进来的是空字符串，argparse 拼句子时会把它吃掉。

    实测（真 pip 0.7.37，Windows）：

        > intent search ""
        usage: intent.py ...
        intent.py: error: unrecognized arguments:

    尾巴是空的：既没换中文，也看不出是哪个参数空着。这里要的是「第几个空着、
    多半是变量没取到值、两条出路」。
    """

    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())
        done = run(["init"], self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_empty_positional_is_explained_in_chinese(self) -> None:
        done = run(["search", ""], self.home, self.work)
        self.assertEqual(done.returncode, 2)
        self.assertIn("空字符串参数", done.stderr)
        self.assertIn("变量或引号", done.stderr)
        self.assertNotIn("unrecognized arguments", done.stderr)
        self.assertNotIn("error:", done.stderr)

    def test_empty_tail_never_prints_a_dangling_colon(self) -> None:
        done = run(["search", ""], self.home, self.work)
        self.assertEqual(done.returncode, 2)
        for line in done.stderr.splitlines():
            self.assertNotRegex(line, r"[：:]\s*$")

    def test_unknown_flag_still_named_with_empty_note(self) -> None:
        done = run(["search", "", "锁"], self.home, self.work)
        self.assertEqual(done.returncode, 2)
        self.assertIn("不认识的参数：锁", done.stderr)
        self.assertIn("空字符串", done.stderr)

    def test_empty_value_for_real_flag_keeps_working(self) -> None:
        # 成功的路径一字不改：--query "" 是「搜空词」，一直返回空结果且退出 0。
        done = run(["search", "--query", ""], self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("matches", done.stdout)

    def test_sentence_names_every_empty_position(self) -> None:
        from argparse_zh import empty_token_sentence

        text = empty_token_sentence([2, 5])
        self.assertIn("2 个空字符串参数", text)
        self.assertIn("第 3", text)
        self.assertIn("第 6", text)

    def test_sentence_without_positions_still_says_what_to_do(self) -> None:
        from argparse_zh import empty_token_sentence

        text = empty_token_sentence([])
        self.assertIn("空参数", text)
        self.assertIn("去掉它", text)


class TranslateTableTest(unittest.TestCase):
    def test_known_sentences(self) -> None:
        cases = {
            "the following arguments are required: --id": (
                "缺必填参数：--id（上面「用法」里带方括号的是可选的，其余都要给）"
            ),
            "unrecognized arguments: --idy 1": (
                "不认识的参数：--idy 1（-h 可看该子命令全部参数）"
            ),
            "argument --limit: invalid int value: 'abc'": "参数 --limit 要整数，给的是 'abc'",
            "argument --id: expected one argument": "参数 --id 后面要跟一个值",
            "one of the arguments --event --input is required": "下面这些参数要给其中一个：--event --input",
            "argument --mode: invalid choice: 'x' (choose from 'public', 'private')": (
                "参数 --mode 给的是 'x'，只能从这些里挑：'public', 'private'"
            ),
        }
        for english, chinese in cases.items():
            self.assertEqual(translate(english), chinese, english)

    def test_unknown_sentence_kept_and_whitespace_flattened(self) -> None:
        self.assertEqual(translate("something   else"), "something else")


class InstallSkillVersionWordingTest(unittest.TestCase):
    def test_missing_version_file_is_not_english_unknown(self) -> None:
        from install_skill import version_of

        text = version_of(Path(tempfile.mkdtemp()))
        self.assertEqual(text, "未知")


if __name__ == "__main__":
    unittest.main()
