"""u12：查不动的兄弟目录不该把 `install-skill` 变成一段 traceback。

`install-skill` 装完会顺带看一眼「同一层目录里有没有换了名字留下的旧副本」，
这是好事。可它按目录名逐个去看，`/tmp` 这种地方常有别人的、权限不够的目录：
`(candidate / "SKILL.md").exists()` 直接抛 `PermissionError`，整条安装（连
`--check`）就崩在 traceback 上——人看到的是程序坏了，而不是「旧副本没查成」。

CI 上就是这么炸的：`--target /tmp/xxx` 时 `/tmp` 下有个别的用户的目录。
"""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "intent.py"

sys.path.insert(0, str(ROOT / "scripts"))


class UnreadableSiblingTest(unittest.TestCase):
    def setUp(self) -> None:
        self.grand = Path(tempfile.mkdtemp())
        self.target = self.grand / "intent-memory"
        self.target.mkdir()
        (self.target / "SKILL.md").write_text("# 这份是真在用的\n", encoding="utf-8")
        self.locked = self.grand / "someone-else"
        self.locked.mkdir()

    def test_stale_lookup_skips_unreadable_candidate(self) -> None:
        import install_skill  # noqa: PLC0415

        real_exists = Path.exists

        def picky(self, *args, **kwargs):  # noqa: ANN001 - 替身签名跟着改
            if self.parts[-2:] == ("someone-else", "SKILL.md"):
                raise PermissionError(13, "Permission denied", str(self))
            return real_exists(self, *args, **kwargs)

        with mock.patch.object(Path, "exists", picky):
            found = install_skill.stale_copies(self.target)
        self.assertEqual(found, [], "查不动的那份就当没看见，别把它算成旧副本")

    def test_check_survives_unreadable_sibling_on_posix(self) -> None:
        if os.name != "posix":
            self.skipTest("权限位在 Windows 上拦不住读，这一条只在 POSIX 上有意义")
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            self.skipTest("以 root 跑时目录照样可读，测不出 PermissionError")
        os.chmod(self.locked, 0o000)
        self.addCleanup(os.chmod, self.locked, 0o700)
        env = dict(os.environ)
        env["PYTHONUTF8"] = "1"
        done = subprocess.run(
            [
                sys.executable,
                "-X",
                "utf8",
                str(SCRIPT),
                "install-skill",
                "--check",
                "--target",
                str(self.target),
            ],
            capture_output=True,
            text=True,
            env=env,
            cwd=str(self.grand),
        )
        self.assertNotIn("Traceback", done.stderr, done.stderr[-400:])
        self.assertNotIn("PermissionError", done.stderr)
        self.assertIn("源", done.stdout, "顺带一看失败，不该把正经输出也吞了")


class HelpMentionsTheGuardTest(unittest.TestCase):
    def test_reason_is_written_down_in_the_code(self) -> None:
        text = (ROOT / "scripts" / "install_skill.py").read_text(encoding="utf-8")
        self.assertIn("except OSError", text, "兜住的那两处得留着")
        self.assertIn("PermissionError", text, "代码里要写清是哪种错、为什么兜")


if __name__ == "__main__":
    unittest.main()
