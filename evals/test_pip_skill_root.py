"""隔离验证 pip 装出来的库也能导出：技能文档不在包里，而在 share 下。

原来的问题：wheel 里只有 `intent_memory/*.py`，SKILL.md / references / templates
按 data_files 落到 `<data>/share/intent-memory/skill/`。`export` 只认
`Path(__file__).parents[1]`（site-packages），于是 pip 用户一条
`intent export --mode public` 永远回「这里既没有技能文件也没有数据」——
备份、搬家这条路对 pip 用户整条断掉，而 `install-skill` 却一直是找得着的。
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


class PackagedSkillDirTests(unittest.TestCase):
    def setUp(self) -> None:
        runs = SKILL_ROOT / "evals/runs"
        runs.mkdir(exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix="packaged-skill-", dir=runs)
        self.base = Path(self.temporary.name)
        self.share = self.base / "data-prefix"
        self.skill = self.share / "share" / "intent-memory" / "skill"

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def build_packaged_skill(self) -> Path:
        self.skill.mkdir(parents=True)
        (self.skill / "SKILL.md").write_text(
            "---\nname: intent-memory\n---\n装出来的那份文档。\n", encoding="utf-8"
        )
        (self.skill / "version.json").write_text(
            '{"version": "0.7.37", "skill_version": "0.7.37"}', encoding="utf-8"
        )
        references = self.skill / "references"
        references.mkdir()
        (references / "capabilities.md").write_text("# 能力\n", encoding="utf-8")
        return self.skill

    def test_finds_the_share_location_the_wheel_uses(self) -> None:
        expected = self.build_packaged_skill()
        self.assertEqual(intent.packaged_skill_dir([self.share]), expected)

    def test_says_none_when_no_prefix_has_it(self) -> None:
        self.assertIsNone(intent.packaged_skill_dir([self.base / "nothing"]))

    def test_public_export_uses_the_packaged_docs(self) -> None:
        packaged = self.build_packaged_skill()
        library = self.base / "lib"
        library.mkdir()
        files = intent.export_files(library, "public", source=packaged)
        self.assertIn("intent-memory/SKILL.md", files)
        self.assertIn("intent-memory/references/capabilities.md", files)
        self.assertIn("装出来的那份文档", files["intent-memory/SKILL.md"].decode("utf-8"))

    def test_skill_root_points_at_the_clone_when_there_is_one(self) -> None:
        # 仓库里的这份有 SKILL.md，就不该被 share 下的那份抢过去。
        self.assertEqual(intent.skill_root(), SKILL_ROOT)


if __name__ == "__main__":
    unittest.main()
