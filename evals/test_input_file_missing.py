"""`--input` 指了一个不存在的文件时，别再说「库还没建的话，先跑一次 intent init」。

真 CLI 实测（Windows，库早建好、项目也登记了、站在项目目录里）：

    > intent record --input nope.json
    {"error": "找不到这个文件：nope.json\n  确认路径写对了；库还没建的话，先跑一次 intent init。"}

两句都指错地方。文件不在的原因几乎只有一个：相对路径按当前目录算，人站在别的
目录里敲、或者名字打错了一个字母。库里 `data/state.json` 好好的，`rotation` 之类
的内部文件那句话对 `--input` 根本不成立——人照着最后一句去 `init`，只会再撞一次
「库已经建过了」，然后回来照旧。

同一族里已经封过两个口子：`apply --event` 给的是 id 不是路径（missing_event_message）、
`--input ""` / `--input '{"…"}'` 给的是空值或内容（path_flag_problem）。这次补的是
「给了路径、文件不在」这一条——七条子命令都从这里进。

钉住四件事：
1. 说清是哪条命令的 `--input`、这一格收的是文件路径（不是 id、不是一句话）；
2. 不再出现「先跑一次 intent init」（库早就建好了）；
3. 模板提示只在真有 `--example` 的命令上出现，别教人敲一条没有的旗标；
4. 别的分支一个字不动：目录仍是「这是个目录」、坏 JSON 仍说哪一行哪一列、空值与
   贴内容仍走原来那两句、文件在就照常读。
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
import intent  # noqa: E402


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


MISSING_INPUT_CASES = {
    "record": ["record", "--input", "nope.json"],
    "learn": ["learn", "--input", "nope.json"],
    "assess": ["assess", "--input", "nope.json"],
    "outcome": ["outcome", "--input", "nope.json"],
    "asset-save": ["asset-save", "--input", "nope.json"],
    "asset-use": ["asset-use", "--input", "nope.json"],
    "import apply": ["import", "apply", "--input", "nope.json", "--expected-revision", "1"],
    "import boundary": ["import", "boundary", "--input", "nope.json"],
}

HAS_EXAMPLE = {"record", "learn", "outcome", "asset-save", "asset-use"}
NO_EXAMPLE = {"assess", "import apply", "import boundary"}


class InputFileMissingTest(unittest.TestCase):
    def setUp(self) -> None:
        runs = ROOT / "evals/runs"
        runs.mkdir(exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix="input-missing-", dir=runs)
        base = Path(self.temporary.name)
        self.home = base / "lib"
        self.home.mkdir()
        self.work = base / "工作"
        self.work.mkdir()
        self.directory = base / "一个目录"
        self.directory.mkdir()
        self.broken = base / "坏.json"
        self.broken.write_text("{oops", encoding="utf-8")
        self.ok(["init"], base)
        self.ok(["authorize", "--source", "synthetic-fixture", "--quote", "按这个来"], base)
        self.ok(
            ["project", "--name", "演示项目", "--id", "demo", "--intent", "演示",
             "--workspace", str(self.work)],
            base,
        )

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def ok(self, args: list[str], cwd: Path) -> dict:
        done = run(args, self.home, cwd)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return json.loads(done.stdout) if done.stdout.strip().startswith("{") else {}

    def raw(self, args: list[str], cwd: Path | None = None):
        return run(args, self.home, cwd or self.work)

    def message(self, done: subprocess.CompletedProcess) -> str:
        payload = json.loads(done.stderr)
        return payload["error"]

    # --- 该变的：文件不在 ------------------------------------------

    def test_every_command_says_which_one_and_which_flag(self) -> None:
        for command, args in MISSING_INPUT_CASES.items():
            with self.subTest(command=command):
                done = self.raw(args)
                self.assertNotEqual(done.returncode, 0, done.stdout + done.stderr)
                text = self.message(done)
                self.assertIn("找不到这个文件", text)
                self.assertIn(f"{command} 的 --input", text)
                self.assertIn("nope.json", text, "路径要原样回显")

    def test_no_longer_sends_people_to_init(self) -> None:
        for command, args in MISSING_INPUT_CASES.items():
            with self.subTest(command=command):
                text = self.message(self.raw(args))
                self.assertNotIn("先跑一次 intent init", text)
                self.assertNotIn("库还没建", text)

    def test_says_the_slot_takes_a_file_not_an_id(self) -> None:
        text = self.message(self.raw(["record", "--input", "nope.json"]))
        self.assertIn("文件", text)
        self.assertIn("不是 id", text)
        self.assertIn("相对路径按当前目录算", text)

    def test_template_only_where_example_exists(self) -> None:
        for command in HAS_EXAMPLE:
            with self.subTest(command=command):
                text = self.message(self.raw(MISSING_INPUT_CASES[command]))
                self.assertIn(f"intent {command} --example", text)
        for command in NO_EXAMPLE:
            with self.subTest(command=command):
                text = self.message(self.raw(MISSING_INPUT_CASES[command]))
                self.assertIn(f"intent {command} -h", text)
                self.assertNotIn("--example", text, "这条命令没有 --example，别点它")

    def test_absolute_path_echoed_verbatim(self) -> None:
        wanted = str(self.directory / "没有这个.json")
        text = self.message(self.raw(["learn", "--input", wanted]))
        self.assertIn(wanted, text)

    def test_stdout_stays_empty_on_error(self) -> None:
        for command, args in MISSING_INPUT_CASES.items():
            with self.subTest(command=command):
                done = self.raw(args)
                self.assertEqual(done.stdout, "", "报错时 stdout 不该有东西")

    # --- 不该变的：别的分支 ----------------------------------------

    def test_directory_still_says_it_is_a_directory(self) -> None:
        text = self.message(self.raw(["record", "--input", str(self.directory)]))
        self.assertIn("这是个目录", text)
        self.assertNotIn("找不到这个文件", text)

    def test_broken_json_still_says_which_line(self) -> None:
        text = self.message(self.raw(["record", "--input", str(self.broken)]))
        self.assertIn("不是合法 JSON", text)
        self.assertIn("第 1 行第 2 列", text)

    def test_empty_value_still_uses_the_empty_wording(self) -> None:
        text = self.message(self.raw(["record", "--input", ""]))
        self.assertIn("--input 后面是空的", text)

    def test_inline_json_still_uses_the_content_wording(self) -> None:
        text = self.message(self.raw(["record", "--input", '{"a":1}']))
        self.assertIn("不是一段 JSON 内容", text)

    def test_existing_file_still_reads(self) -> None:
        example = self.ok(["record", "--example"], self.work)
        self.assertTrue(example, "record --example 要打一份模板")
        path = Path(self.temporary.name) / "事件.json"
        path.write_text(json.dumps(example, ensure_ascii=False), encoding="utf-8")
        done = self.raw(["record", "--input", str(path)])
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertTrue(json.loads(done.stdout)["event_id"].startswith("e-"))

    # --- 纯函数 ---------------------------------------------------

    def test_helper_reads_existing_file(self) -> None:
        path = Path(self.temporary.name) / "ok.json"
        path.write_text('{"a": 1}', encoding="utf-8")
        self.assertEqual(intent.read_input_json(path, "record"), {"a": 1})

    def test_helper_message_is_a_plain_value_error(self) -> None:
        with self.assertRaises(ValueError) as caught:
            intent.read_input_json(Path(self.temporary.name) / "缺.json", "outcome")
        text = str(caught.exception)
        self.assertIn("找不到这个文件", text)
        self.assertIn("intent outcome --example", text)
        self.assertNotIn("先跑一次 intent init", text)


if __name__ == "__main__":
    unittest.main()
