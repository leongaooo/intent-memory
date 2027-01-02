"""`intent export` 四条失败路径以前都把系统原话直接印出来。

真撞法（0.7.37 / main `cc3b1b2` 各跑一遍，都能复现）：

    $ intent export --mode public --output exports
    {"output": "…/exports", "files": 37}          # 退出 0，但库根多了一个叫 exports 的文件（231KB，没后缀）
    $ intent export --mode public --output exports/a.zip
    {"error": "[WinError 183] 当文件已存在时，无法创建该文件。: '…/exports'"}

再正常不过的导出从此全堵死，而人看到的是 Windows 的错误串，既没说「exports 是个文件」，
也没说「你上一枪把目录名当包名了」。另外两条同样：

    $ intent export --output exports/b.zip          # b.zip 已存在
    {"error": "[WinError 183] … '.export-wqt5oabf' -> '…/b.zip'"}   # 临时文件名甩到人脸上
    $ （exports 是别的工具留下的文件）intent export --output exports/x.zip
    {"error": "[WinError 183] … '…/exports'"}

这里钉住四件事：目录名/已存在的目录不许当包名、父路径是文件时说清是哪一格、
重名时只说重名且不覆盖、以上四种都不许出现 `WinError` 或 `.export-` 临时名。
同时钉三条对照：正常文件名照旧能导、名字不写 `.zip` 也不拦、库外路径与空 `--output`
的老说法一个字没变。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile


SKILL_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = SKILL_ROOT / "scripts" / "intent.py"

SYSTEM_WORDS = ("WinError", "Errno", "[Error ", "Traceback")
TEMP_NAME = re.compile(r"\.export-[0-9a-z]{6,}")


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
        encoding="utf-8",
        errors="replace",
    )


def error_of(done: subprocess.CompletedProcess) -> str:
    payload = (done.stderr or done.stdout).strip()
    return json.loads(payload)["error"]


class ExportTargetWordingTest(unittest.TestCase):
    def setUp(self) -> None:
        runs = SKILL_ROOT / "evals/runs"
        runs.mkdir(exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix="export-target-", dir=runs)
        self.root = Path(self.temporary.name) / "store"
        self.root.mkdir()
        self.cwd = Path(self.temporary.name) / "ws"
        self.cwd.mkdir()
        done = run(["init"], self.root, self.cwd)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def export(self, output: str) -> subprocess.CompletedProcess:
        return run(
            ["export", "--mode", "public", "--output", output], self.root, self.cwd
        )

    def assert_human(self, message: str) -> None:
        for word in SYSTEM_WORDS:
            self.assertNotIn(word, message, f"别把系统原话印出来：{message}")
        self.assertIsNone(TEMP_NAME.search(message), f"别把临时文件名印出来：{message}")

    # ---- 四条改过的路径 -------------------------------------------------

    def test_directory_name_is_refused_before_it_makes_a_file(self) -> None:
        """`--output exports`：不能先造出一个叫 exports 的文件、再堵死后面的导出。"""
        done = self.export("exports")
        self.assertEqual(done.returncode, 1, done.stdout)
        message = error_of(done)
        self.assertIn("文件名", message)
        self.assertIn("exports", message)
        self.assert_human(message)
        self.assertFalse(
            (self.root / "exports").is_file(),
            "不能把目录名当成包名，在库根造一个没有后缀的文件",
        )
        # 关键：这一枪没留下垃圾，紧接着的正常导出要能成。
        again = self.export("exports/a.zip")
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertTrue((self.root / "exports/a.zip").is_file())

    def test_existing_exports_directory_is_not_taken_as_the_bundle_name(self) -> None:
        """`exports/` 已经存在（上一次正常导出建的）时，`--output exports` 说清是目录。"""
        (self.root / "exports").mkdir()
        done = self.export("exports")
        self.assertEqual(done.returncode, 1, done.stdout)
        message = error_of(done)
        self.assertIn("目录本身", message)
        self.assert_human(message)
        self.assertFalse(list((self.root / "exports").iterdir()), "不该写进这个目录")
        ok = self.export("exports/b.zip")
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)

    def test_parent_that_is_a_file_says_which_level_is_a_file(self) -> None:
        """`exports` 被占成文件时，要说是「这一格是文件」，不是 `[WinError 183]`。"""
        (self.root / "exports").write_text("别的工具留下的文件\n", encoding="utf-8")
        done = self.export("exports/x.zip")
        self.assertEqual(done.returncode, 1, done.stdout)
        message = error_of(done)
        self.assertIn("是个文件，不是目录", message)
        self.assertIn(str(self.root / "exports"), message)
        self.assert_human(message)
        self.assertEqual(
            (self.root / "exports").read_text(encoding="utf-8"),
            "别的工具留下的文件\n",
            "报错不该动人家那份文件",
        )

    def test_same_name_twice_says_it_already_exists_and_keeps_the_old_one(self) -> None:
        """重名不许覆盖——但要说「重名、没导成」，而不是让临时文件名自己开口。"""
        first = self.export("exports/ok.zip")
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        before = (self.root / "exports/ok.zip").read_bytes()
        second = self.export("exports/ok.zip")
        self.assertEqual(second.returncode, 1, second.stdout)
        message = error_of(second)
        self.assertIn("已经有一个同名的导出包", message)
        self.assertIn("不覆盖", message)
        self.assert_human(message)
        self.assertEqual(
            (self.root / "exports/ok.zip").read_bytes(), before, "旧包一个字节都不许动"
        )

    # ---- 三条对照：老行为一个字没变 -------------------------------------

    def test_a_plain_name_still_exports(self) -> None:
        done = self.export("exports/intent-memory.zip")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        result = json.loads(done.stdout)
        self.assertGreater(result["files"], 0)
        with zipfile.ZipFile(self.root / "exports/intent-memory.zip") as archive:
            self.assertIn("intent-memory/SKILL.md", archive.namelist())

    def test_a_name_without_the_zip_suffix_is_still_allowed(self) -> None:
        """只拦「目录名」，不因为没写 `.zip` 就拦——先别替人加限制。"""
        done = self.export("exports/package")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        with zipfile.ZipFile(self.root / "exports/package") as archive:
            self.assertIn("intent-memory/SKILL.md", archive.namelist())

    def test_outside_the_store_still_points_at_the_exports_folder(self) -> None:
        outside = Path(self.temporary.name) / "x.zip"
        done = self.export(str(outside))
        self.assertEqual(done.returncode, 1, done.stdout)
        message = error_of(done)
        self.assertIn("导出包只能写在库里的 exports/ 下", message)
        self.assert_human(message)


if __name__ == "__main__":
    unittest.main()
