"""u13：`install-skill --target` 后面是空白时的两种写法。

`--target` 是这条命令唯一的"位置"参数，空白有两种写法，掉进的是两个不同的坑：

1. `--target ""`：`if args.target` 把空串当成「没填」，于是静默装到默认位置
   （`~/.agents/skills/intent-memory`）——人以为指了别处，其实写进了自己的技能目录，
   而那一屏报告看着完全正常。
2. `--target "   "`：`Path("   ")` 折成当前目录下一个名字是空格的文件夾，命令"成功"了，
   可 AI 宿主是按目录扫技能的，谁也不会去那个名字是空格的地方找。

这一组把两处钉住：都返回 2、都说清这一格要的是什么、都不建任何目录；再钉一条
「不写这一格照旧装默认位置」，别为了拦空白把正常的路一起堵了。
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


def run(args: list[str], home: Path, cwd: Path) -> subprocess.CompletedProcess:
    # `Path.home()` 在 POSIX 上读 HOME，在 Windows 上读 USERPROFILE；只换一个，
    # 另一个平台就会去读测试机上真的家目录（`--target` 的默认值正是从那儿推的）。
    env = dict(os.environ)
    env["HOME"] = str(home)
    env["USERPROFILE"] = str(home)
    env["PYTHONUTF8"] = "1"
    return subprocess.run(
        [sys.executable, "-X", "utf8", str(SCRIPT), *args],
        capture_output=True,
        text=True,
        cwd=str(cwd),
        env=env,
    )


class TargetBlankTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="target-blank-")
        base = Path(self.tmp.name)
        self.home = base / "home"
        self.home.mkdir()
        self.work = base / "work"
        self.work.mkdir()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_empty_target_is_worded_not_taken_as_no_target(self) -> None:
        result = run(["install-skill", "--target", ""], self.home, self.work)
        out = (result.stdout or "") + (result.stderr or "")
        self.assertEqual(result.returncode, 2, out)
        self.assertIn("--target 后面是空的", out)
        self.assertIn("默认位置", out)
        # 拦下来就不能顺手装一份到默认位置去。
        self.assertFalse((self.home / ".agents" / "skills" / "intent-memory").exists(), out)
        self.assertNotIn("Traceback", out)

    def test_whitespace_target_does_not_create_a_space_named_folder(self) -> None:
        result = run(["install-skill", "--target", "   "], self.home, self.work)
        out = (result.stdout or "") + (result.stderr or "")
        self.assertEqual(result.returncode, 2, out)
        self.assertIn("名字是空格", out)
        self.assertEqual([path.name for path in self.work.iterdir()], [], out)
        self.assertNotIn("Traceback", out)

    def test_blank_target_is_blocked_before_check_too(self) -> None:
        # `--check` 只比差异，可它同样得先知道比的是哪个目录；
        # 空串若不拦，它会把默认位置那份当目标，回 0/1 都不说明问题。
        result = run(["install-skill", "--check", "--target", ""], self.home, self.work)
        out = (result.stdout or "") + (result.stderr or "")
        self.assertEqual(result.returncode, 2, out)
        self.assertIn("--target 后面是空的", out)

    def test_no_target_still_installs_to_the_default_place(self) -> None:
        result = run(["install-skill"], self.home, self.work)
        out = (result.stdout or "") + (result.stderr or "")
        self.assertEqual(result.returncode, 0, out)
        self.assertTrue((self.home / ".agents" / "skills" / "intent-memory" / "SKILL.md").exists(), out)


if __name__ == "__main__":
    unittest.main()
