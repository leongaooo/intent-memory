"""`--root` / INTENT_HOME 指错位置时，说人话，别喷一整段 Python 回溯。

0.7.36 里 `--root /某个文件 check` 直接抛 `FileExistsError` 的整段回溯：
看不出「它指的是个文件」，也没说下一步该干嘛。库是一整个目录，这类失败都能说清。
"""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_ROOT / "scripts"))

import intent  # noqa: E402


def run_cli(*argv: str, home: str | None = None) -> subprocess.CompletedProcess:
    """按真装出来的调用方式跑一遍 CLI，把输出留给断言。"""
    env = dict(os.environ)
    env.pop("INTENT_HOME", None)
    if home is not None:
        env["INTENT_HOME"] = home
    return subprocess.run(
        [sys.executable, "-X", "utf8", str(SKILL_ROOT / "scripts" / "intent.py"), *argv],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )


class RootWordingTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)

    def test_a_root_that_is_a_file_says_so_instead_of_a_traceback(self) -> None:
        """`--root` 指到一个文件：要说清它指的是文件、库是目录、下一步换路径。"""
        store = self.base / "intent-store"
        store.write_text("{}", encoding="utf-8")
        done = run_cli("--root", str(store), "check")
        self.assertEqual(done.returncode, 1, done.stderr)
        text = done.stderr
        self.assertNotIn("Traceback", text, "这是崩了，不是报错")
        self.assertNotIn("FileExistsError", text)
        self.assertIn("建不了库目录", text)
        self.assertIn(store.name, text, "得说清是哪一个路径")
        self.assertIn("已经是个文件，不是目录", text)
        self.assertIn("INTENT_HOME", text, "客户端里配的就是这个环境变量")

    def test_a_parent_segment_that_is_a_file_names_which_one(self) -> None:
        """`--root <文件>/store`：要说清是路径里的哪一截不是目录。"""
        store = self.base / "not-a-dir"
        store.write_text("x", encoding="utf-8")
        root = store / "store"
        done = run_cli("--root", str(root), "init")
        self.assertEqual(done.returncode, 1, done.stderr)
        text = done.stderr
        self.assertNotIn("Traceback", text)
        self.assertIn("建不了库目录", text)
        self.assertIn(store.name, text, "得点出那一截的名字")
        self.assertIn("那一截本该是目录", text)

    def test_a_read_only_parent_says_the_system_would_not_have_it(self) -> None:
        """父目录只读：说「系统没让写」，别只丢一句 Permission denied。"""
        if os.name == "nt":
            self.skipTest("Windows 上 chmod 不改写权限")
        parent = self.base / "locked"
        parent.mkdir()
        parent.chmod(0o500)
        self.addCleanup(parent.chmod, 0o700)
        done = run_cli("--root", str(parent / "store"), "init")
        self.assertEqual(done.returncode, 1, done.stderr)
        text = done.stderr
        self.assertNotIn("Traceback", text)
        self.assertIn("建不了库目录", text)
        self.assertIn("系统没让写", text)

    def test_intent_home_pointing_at_a_file_says_the_same_thing(self) -> None:
        """没给 --root 时走 INTENT_HOME，这条路也得说人话。"""
        store = self.base / "home-is-a-file"
        store.write_text("not a store", encoding="utf-8")
        done = run_cli("check", home=str(store))
        self.assertEqual(done.returncode, 1, done.stderr)
        text = done.stderr
        self.assertNotIn("Traceback", text)
        self.assertIn("建不了库目录", text)
        self.assertIn("已经是个文件，不是目录", text)

    def test_a_usable_path_still_becomes_the_store(self) -> None:
        """正常的路径要照旧建出来，别为了报错把能用的路也挡了。"""
        root = intent.ensure_root(self.base / "fresh" / "store")
        self.assertTrue(root.is_dir())
        self.assertEqual(root.name, "store")
        # 已经存在的目录再跑一次也不该报错。
        self.assertTrue(intent.ensure_root(root).is_dir())


if __name__ == "__main__":
    unittest.main()
