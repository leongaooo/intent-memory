"""`project --workspace` 收到的路径要么当场折成绝对路径，要么说清为什么不能用。

main 16d8f05 上的三句真话：

    > intent project --id demo --name demo --intent x --workspace ""
    {"revision": 3, "project_id": "demo", "workspaces": [""]}            # exit 0

    > intent project --id demo --name demo --intent x --workspace .
    {"revision": 5, "project_id": "demo", "workspaces": ["."]}           # exit 0

    > intent project --id x --name x --intent y --workspace /no/such/dir
    {"revision": 1, "project_id": "x", "workspaces": ["/no/such/dir"]}   # exit 0，一声不吭

`workspaces` 是宿主以后用来把「当前目录」对到项目的唯一依据，而它存的是字符串、
查询时 `os.path.abspath()` 现折：存 `""` 或 `"."` 等于存了「谁问就是谁」，于是这个
项目在人以后敲命令的任何一个目录里都算命中（实测在 /tmp 下跑 `brief` 也回
`"project_id": "demo"`）。存一个写歪的绝对路径则相反：登记成功，之后 check 只会说
「这个目录没对到项目」，看不出是这里写错。

这里钉住：空值 / 只有空白 → 拒绝并说清后果；相对路径 → 折成绝对路径＋一句说明；
不存在的目录 → 照样登记但说一句；重复目录 → 只存一份；不给 --workspace 与已存在
的绝对目录两族原话一字不改。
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


class WorkspaceEntriesHelperTest(unittest.TestCase):
    """helper 自己不碰库，先把它单独钉住。"""

    def test_empty_value_is_refused_with_the_reason(self) -> None:
        with self.assertRaises(ValueError) as caught:
            intent.workspace_entries([""])
        text = str(caught.exception)
        self.assertIn("--workspace 后面是空的", text)
        # 后果要写出来：空字符串不是「没绑」，是「哪儿都算」
        self.assertIn("按「当前目录」解释", text)
        self.assertIn("任何一个目录里都会算命中", text)

    def test_blank_value_is_refused_too(self) -> None:
        with self.assertRaises(ValueError):
            intent.workspace_entries(["   "])

    def test_relative_path_becomes_absolute_with_a_note(self) -> None:
        entries, notes = intent.workspace_entries(["."])
        self.assertEqual(entries, [str(Path(os.path.abspath(".")))])
        self.assertEqual(len(notes), 1)
        self.assertIn("按现在这个目录解析成", notes[0])

    def test_missing_directory_is_kept_but_flagged(self) -> None:
        missing = str(Path(tempfile.gettempdir()) / "p113-no-such-dir")
        entries, notes = intent.workspace_entries([missing])
        self.assertEqual(entries, [missing])
        self.assertEqual(len(notes), 1)
        self.assertIn("现在不是目录", notes[0])
        self.assertIn("check 那一屏只会说「这个目录没对到项目」", notes[0])

    def test_existing_absolute_directory_is_silent(self) -> None:
        entries, notes = intent.workspace_entries([tempfile.gettempdir()])
        self.assertEqual(entries, [tempfile.gettempdir()])
        self.assertEqual(notes, [])

    def test_duplicate_entries_collapse(self) -> None:
        entries, _ = intent.workspace_entries([".", ".", str(Path(os.path.abspath(".")))])
        self.assertEqual(entries, [str(Path(os.path.abspath(".")))])


class ProjectWorkspaceCliTest(unittest.TestCase):
    def setUp(self) -> None:
        runs = ROOT / "evals/runs"
        runs.mkdir(exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix="project-ws-", dir=runs)
        base = Path(self.temporary.name)
        self.home = base / "lib"
        self.home.mkdir()
        self.work = base / "工作"
        self.work.mkdir()
        self.ok(["init"])
        self.ok(["authorize", "--source", "synthetic-fixture", "--quote", "按这个来"])

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def ok(self, args: list[str]) -> subprocess.CompletedProcess:
        done = run(args, self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done

    def test_empty_workspace_is_rejected_and_nothing_is_written(self) -> None:
        done = run(
            ["project", "--id", "demo", "--name", "demo", "--intent", "x", "--workspace", ""],
            self.home, self.work,
        )
        self.assertEqual(done.returncode, 1)
        self.assertEqual(done.stdout, "")
        self.assertIn("--workspace 后面是空的", json.loads(done.stderr)["error"])
        state = json.loads((self.home / "data/state.json").read_text(encoding="utf-8"))
        self.assertNotIn("demo", state["projects"])

    def test_relative_workspace_is_stored_absolute(self) -> None:
        done = self.ok(
            ["project", "--id", "demo", "--name", "demo", "--intent", "x", "--workspace", "."]
        )
        self.assertEqual(json.loads(done.stdout)["workspaces"], [str(self.work)])
        self.assertIn("按现在这个目录解析成", done.stderr)
        # 从另一个目录问，不该再认成这个项目（存 "." 时的老毛病）
        elsewhere = Path(self.temporary.name) / "别处"
        elsewhere.mkdir()
        brief = run(["brief"], self.home, elsewhere)
        self.assertIsNone(json.loads(brief.stdout)["project_id"])

    def test_missing_directory_is_registered_with_a_warning(self) -> None:
        missing = str(Path(self.temporary.name) / "还没建")
        done = self.ok(
            ["project", "--id", "demo", "--name", "demo", "--intent", "x",
             "--workspace", missing]
        )
        self.assertEqual(json.loads(done.stdout)["workspaces"], [missing])
        self.assertIn("现在不是目录", done.stderr)

    def test_workspace_omitted_still_binds_current_directory(self) -> None:
        done = self.ok(["project", "--id", "demo", "--name", "demo", "--intent", "x"])
        self.assertEqual(json.loads(done.stdout)["workspaces"], [str(self.work)])
        self.assertEqual(done.stderr, "")

    def test_existing_directory_prints_no_note(self) -> None:
        done = self.ok(
            ["project", "--id", "demo", "--name", "demo", "--intent", "x",
             "--workspace", str(self.work)]
        )
        self.assertEqual(done.stderr, "")


if __name__ == "__main__":
    unittest.main()
