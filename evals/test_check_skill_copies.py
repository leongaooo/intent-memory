"""`intent check` 的技能行：装了两份同名技能时，不能只说排在前面的那一份。

真实场景就是这个：`~/.agents/skills/intent-memory`（新版）与
`~/.agents/skills/personal-intent`（换目录名之前留下的旧副本，判断库就在它 data/ 里）
同时装着。宿主按目录扫技能，读到哪份看扫描顺序；这里只报一份，那一行就写着「通过」，
人看不出还有第二份，也看不出宿主可能正按旧说明办事。
"""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


SKILL_ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("intent", SKILL_ROOT / "scripts/intent.py")
intent = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(intent)

NAME = "intent-memory"


def make_skill(root: Path, directory: str, version: str, name: str = NAME) -> Path:
    """照 install-skill 的样子造一份技能目录：SKILL.md 头里写 name，旁边放 version.json。"""
    path = root / directory
    (path / "references").mkdir(parents=True)
    (path / "SKILL.md").write_text(f"---\nname: {name}\n---\n\n合成技能\n", encoding="utf-8")
    (path / "version.json").write_text(
        json.dumps({"skill_version": version, "version": version}), encoding="utf-8"
    )
    return path


class SkillRowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="check-skill-copies-")
        self.home = Path(self.temporary.name)
        self.root = self.home / "store"
        self.root.mkdir()
        intent.initialize(self.root)
        self.agents = self.home / ".agents" / "skills"
        self.agents.mkdir(parents=True)
        self.claude = self.home / ".claude" / "skills"
        self.claude.mkdir(parents=True)
        self.version = intent.own_version()

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def row(self, dirs: list[Path]) -> dict:
        report = intent.integration_report(self.root, str(self.home), dirs=dirs)
        return next(item for item in report["rows"] if item["step"] == "技能")

    def test_single_current_copy_says_nothing_extra(self) -> None:
        """只装一份、版本对得上：这一行就得跟以前一模一样，别加料。"""
        path = make_skill(self.agents, "intent-memory", self.version)
        row = self.row([path])
        self.assertTrue(row["ok"])
        self.assertEqual(row["detail"], f"{path}，{self.version}（本机 {self.version}）")
        self.assertEqual(row["next"], "")
        self.assertNotIn("另有", row["detail"])

    def test_single_stale_copy_still_asks_for_install_skill(self) -> None:
        """只装一份但落后：旧行为逐字保留（版本落后 + intent install-skill）。"""
        path = make_skill(self.agents, "intent-memory", "0.1.0")
        row = self.row([path])
        self.assertEqual(row["detail"], f"{path}，0.1.0（本机 {self.version}），版本落后")
        self.assertEqual(row["next"], "intent install-skill")

    def test_second_copy_in_same_root_is_named_with_its_version(self) -> None:
        """同目录下的旧副本：点名它的路径与版本，下一步给能一次清掉的命令。"""
        current = make_skill(self.agents, "intent-memory", self.version)
        stale = make_skill(self.agents, "personal-intent", "0.7.2")
        row = self.row([current, stale])
        self.assertIn("另有 1 份", row["detail"])
        self.assertIn(str(stale), row["detail"])
        self.assertIn("0.7.2", row["detail"], "旧那份的版本也得写出来，不然看不出落后")
        self.assertIn("同一目录下的旧副本能一并清掉", row["detail"])
        self.assertEqual(row["next"], "intent install-skill --remove-stale")
        self.assertTrue(row["ok"], "装了多份不等于这一行失败：宿主读哪份才是问题")

    def test_stale_first_copy_and_current_second_still_gets_one_command(self) -> None:
        """排在前面的那份是旧的：一条命令既升级又清副本，别再让人跑两遍。"""
        stale = make_skill(self.agents, "personal-intent", "0.7.2")
        current = make_skill(self.agents, "intent-memory", self.version)
        row = self.row([stale, current])
        self.assertIn("版本落后", row["detail"])
        self.assertIn("另有 1 份", row["detail"])
        self.assertEqual(row["next"], "intent install-skill --remove-stale")

    def test_copy_in_another_root_is_named_but_not_called_removable(self) -> None:
        """别的根目录下那份（~/.claude/skills）不归 --remove-stale 管，话不能说过头。"""
        current = make_skill(self.agents, "intent-memory", self.version)
        other = make_skill(self.claude, "intent-memory", self.version)
        row = self.row([current, other])
        self.assertIn("另有 1 份", row["detail"])
        self.assertIn(str(other), row["detail"])
        self.assertIn("不在 --remove-stale 的范围里", row["detail"])
        self.assertNotIn("--remove-stale", row["next"])

    def test_other_root_copy_stale_keeps_the_plain_install_step(self) -> None:
        """版本落后且副本在别处：下一步仍是普通 install-skill，别递一条清不掉的命令。"""
        current = make_skill(self.agents, "intent-memory", "0.7.2")
        other = make_skill(self.claude, "intent-memory", self.version)
        row = self.row([current, other])
        self.assertEqual(row["next"], "intent install-skill")
        self.assertNotIn("--remove-stale", row["next"])

    def test_three_copies_are_all_listed(self) -> None:
        """三份时别只说「还有一份」：数要对、路径要全，不然人清掉一份还剩一份。"""
        first = make_skill(self.agents, "intent-memory", self.version)
        second = make_skill(self.agents, "personal-intent", "0.7.2")
        third = make_skill(self.claude, "intent-memory-old", "0.6.26")
        row = self.row([first, second, third])
        self.assertIn("另有 2 份", row["detail"])
        for path in (second, third):
            self.assertIn(str(path), row["detail"])

    def test_no_skill_installed_keeps_the_old_sentence(self) -> None:
        """一份都没装：那一句（含「只用 MCP 的宿主不需要」）不能被改写。"""
        row = self.row([])
        self.assertIsNone(row["ok"])
        self.assertEqual(row["detail"], "没装（只用 MCP 的宿主不需要）")
        self.assertEqual(row["next"], "intent install-skill")

    def test_skill_dirs_sees_both_copies_under_home(self) -> None:
        """真扫一遍家目录：两份都得被找到，否则这一行根本没机会说第二份。"""
        current = make_skill(self.agents, "intent-memory", self.version)
        stale = make_skill(self.agents, "personal-intent", "0.7.2", name="personal-intent")
        with patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)}):
            found = intent.skill_dirs()
        self.assertEqual(sorted(found), sorted([current, stale]))
        with patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)}):
            row = next(
                item
                for item in intent.integration_report(self.root, str(self.home))["rows"]
                if item["step"] == "技能"
            )
        self.assertIn("另有 1 份", row["detail"])
        self.assertIn(str(stale), row["detail"])

    def test_rendered_row_stays_one_line(self) -> None:
        """四行表是靠列对齐读的：detail 里混进换行，整张表就散了。"""
        current = make_skill(self.agents, "intent-memory", self.version)
        stale = make_skill(self.agents, "personal-intent", "0.7.2")
        report = intent.integration_report(self.root, str(self.home), dirs=[current, stale])
        text = intent.format_integration(report)
        self.assertFalse(report["verdict"].startswith("可用"), "这一版故意让项目行失败")
        self.assertEqual(len(text.splitlines()), len(report["rows"]) + 1, text)
        row = self.row([current, stale])
        self.assertNotIn("\n", row["detail"])


if __name__ == "__main__":
    unittest.main()
