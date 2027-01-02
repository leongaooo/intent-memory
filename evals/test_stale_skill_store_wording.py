"""`intent check` 的「另有几份同名技能」：别处那份里若装着库，不能只说「删掉那个目录」。

本机真实情况：`INTENT_HOME=C:\\Users\\xc_sc\\.agents\\skills\\personal-intent`，
也就是 `~/.agents/skills/personal-intent` 那份旧副本的 `data/` 正是 219 条判断、
revision 286 的活库；而技能这一行原来写「别处那份不在 --remove-stale 的范围里，
要手动删掉那个目录」——照做就是把库连目录一起删了。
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


def make_skill(root: Path, directory: str, version: str) -> Path:
    path = root / directory
    (path / "references").mkdir(parents=True)
    (path / "SKILL.md").write_text(f"---\nname: {NAME}\n---\n\n合成技能\n", encoding="utf-8")
    (path / "version.json").write_text(
        json.dumps({"skill_version": version, "version": version}), encoding="utf-8"
    )
    return path


def put_store(skill: Path, count: int, revision: int, raw: str | None = None) -> None:
    data = skill / "data"
    data.mkdir(parents=True, exist_ok=True)
    if raw is not None:
        (data / "state.json").write_text(raw, encoding="utf-8")
        return
    rules = [{"statement": f"合成判断 {index}", "status": "active"} for index in range(count)]
    (data / "state.json").write_text(
        json.dumps({"revision": revision, "rules": rules}, ensure_ascii=False), encoding="utf-8"
    )


class OtherRootCopyWithStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="stale-skill-store-")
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

    def test_copy_holding_a_store_is_named_with_its_size_not_as_a_delete_target(self) -> None:
        """别处那份装着库：报出条数与 revision，并先说「别直接删」。"""
        current = make_skill(self.agents, NAME, self.version)
        other = make_skill(self.claude, NAME, self.version)
        put_store(other, count=3, revision=7)
        row = self.row([current, other])
        self.assertIn("另有 1 份", row["detail"])
        self.assertIn(str(other), row["detail"])
        self.assertIn("3 条判断", row["detail"], "条数要按对象写出来，别只说「有库」")
        self.assertIn("revision 7", row["detail"])
        self.assertIn("删库", row["detail"])
        self.assertNotIn("要手动删掉那个目录", row["detail"], "库在里面时，这句会被人照着执行")
        self.assertNotIn("--remove-stale", row["next"], "别处那份仍不归 --remove-stale 管")

    def test_copy_without_a_store_keeps_the_plain_sentence(self) -> None:
        """别处那份没有 data/：原句逐字保留，别给没库的人加噪音。"""
        current = make_skill(self.agents, NAME, self.version)
        other = make_skill(self.claude, NAME, self.version)
        row = self.row([current, other])
        self.assertNotIn("条判断", row["detail"])
        self.assertTrue(row["detail"].endswith("要手动删掉那个目录）"), row["detail"])

    def test_a_broken_state_file_does_not_claim_there_is_a_store(self) -> None:
        """data/state.json 不是合法 JSON：按「没库」说，别凭文件名编条数。"""
        current = make_skill(self.agents, NAME, self.version)
        other = make_skill(self.claude, NAME, self.version)
        put_store(other, count=0, revision=0, raw="{ 这不是 JSON")
        row = self.row([current, other])
        self.assertNotIn("条判断", row["detail"])
        self.assertTrue(row["detail"].endswith("要手动删掉那个目录）"), row["detail"])


class SameRootCopyHoldingLiveStoreTests(unittest.TestCase):
    """同目录下的旧副本正是活库时（本机真实布局），`--remove-stale` 就是删库命令。"""

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="live-store-stale-")
        self.home = Path(self.temporary.name)
        self.root = self.home / "store"
        self.root.mkdir()
        intent.initialize(self.root)
        self.agents = self.home / ".agents" / "skills"
        self.agents.mkdir(parents=True)
        self.version = intent.own_version()

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def row(self, dirs: list[Path]) -> dict:
        report = intent.integration_report(self.root, str(self.home), dirs=dirs)
        return next(item for item in report["rows"] if item["step"] == "技能")

    def test_live_store_in_the_stale_copy_makes_remove_stale_unofferable(self) -> None:
        current = make_skill(self.agents, NAME, self.version)
        stale = make_skill(self.agents, "personal-intent", "0.7.2")
        put_store(stale, count=219, revision=286)
        with patch.dict(os.environ, {"INTENT_HOME": str(stale)}):
            row = self.row([current, stale])
        self.assertIn("219 条判断", row["detail"])
        self.assertIn("revision 286", row["detail"])
        self.assertIn("别对它用", row["detail"])
        self.assertEqual(row["next"], "intent install-skill", "这时候只该让人更新，不该递清库的命令")
        self.assertNotIn("能一并清掉", row["detail"])

    def test_stale_copy_holding_a_foreign_store_keeps_the_old_command(self) -> None:
        """旧副本里的库不是当前这张：仍按原口径给 --remove-stale（它会先打包 data/）。"""
        current = make_skill(self.agents, NAME, self.version)
        stale = make_skill(self.agents, "personal-intent", "0.7.2")
        put_store(stale, count=2, revision=3)
        with patch.dict(os.environ, {"INTENT_HOME": str(self.root)}):
            row = self.row([current, stale])
        self.assertIn("同一目录下的旧副本能一并清掉", row["detail"])
        self.assertEqual(row["next"], "intent install-skill --remove-stale")


if __name__ == "__main__":
    unittest.main()
