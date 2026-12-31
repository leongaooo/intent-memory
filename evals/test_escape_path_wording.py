"""隔离验证「路径跑到库外」这件事，错话是不是人话。

原来的问题：`intent export --output ../x.md` 会漏出 Python 自己的说法

    'D:\\\\tmp\\\\lib\\\\..\\\\escape.md' is not in the subpath of 'D:\\\\tmp\\\\lib'

两重转义加一句英文，看不出「导出包得写在 exports/ 下」。原因是 safe_path
收尾那次 `path.resolve().relative_to(root.resolve())` 没接住 ValueError：
`..` 在第一道 `absolute().relative_to()` 眼里还在库内，解析完才越界。
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
import tempfile
import unittest


SKILL_ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("intent", SKILL_ROOT / "scripts/intent.py")
intent = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(intent)


class EscapePathWordingTests(unittest.TestCase):
    def setUp(self) -> None:
        runs = SKILL_ROOT / "evals/runs"
        runs.mkdir(exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix="escape-path-", dir=runs)
        self.base = Path(self.temporary.name)
        self.root = self.base / "lib"
        self.root.mkdir()
        intent.initialize(self.root)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_dotdot_escape_is_told_in_chinese(self) -> None:
        with self.assertRaises(ValueError) as caught:
            intent.safe_path(self.root, self.root / ".." / "escape.md")
        message = str(caught.exception)
        self.assertIn("库目录之外", message)
        self.assertNotIn("subpath", message)

    def test_absolute_path_outside_is_told_in_chinese(self) -> None:
        with self.assertRaises(ValueError) as caught:
            intent.safe_path(self.root, self.base / "elsewhere.md")
        message = str(caught.exception)
        self.assertIn("库目录之外", message)
        self.assertNotIn("subpath", message)

    def test_export_dotdot_escape_gets_the_exports_hint(self) -> None:
        with self.assertRaises(ValueError) as caught:
            intent.export_bundle(self.root, "public", self.root / ".." / "escape.md")
        message = str(caught.exception)
        self.assertIn("只能写在库里的 exports/ 下", message)
        self.assertNotIn("subpath", message)
        self.assertFalse((self.base / "escape.md").exists(), "报错了就不该留下文件")

    def test_export_absolute_path_outside_gets_the_exports_hint(self) -> None:
        with self.assertRaises(ValueError) as caught:
            intent.export_bundle(self.root, "public", self.base / "elsewhere.zip")
        message = str(caught.exception)
        self.assertIn("只能写在库里的 exports/ 下", message)
        self.assertNotIn("subpath", message)

    def test_export_dotdot_that_lands_back_in_exports_still_runs(self) -> None:
        output = self.root / "exports" / ".." / "exports" / "public.zip"
        result = intent.export_bundle(self.root, "public", output)
        self.assertEqual(result["mode"], "public")
        self.assertTrue((self.root / "exports" / "public.zip").is_file())

    def test_export_inside_but_not_exports_is_still_rejected(self) -> None:
        with self.assertRaises(ValueError) as caught:
            intent.export_bundle(self.root, "public", self.root / "data" / "public.zip")
        message = str(caught.exception)
        self.assertIn("只能写在 exports/ 下", message)
        self.assertNotIn("subpath", message)


if __name__ == "__main__":
    unittest.main()
