"""装成技能目录这件事，只允许动代码，不允许动数据。"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load():
    spec = importlib.util.spec_from_file_location("install_skill", HERE.parent / "scripts" / "install_skill.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["install_skill"] = module
    spec.loader.exec_module(module)
    return module


class InstallSkillTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load()

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.target = Path(self.temporary.name) / "intent-memory"
        (self.target / "data").mkdir(parents=True)
        (self.target / "SKILL.md").write_text("旧技能", encoding="utf-8")
        (self.target / "version.json").write_text('{"skill_version": "0.0.1"}', encoding="utf-8")
        (self.target / "old_only.py").write_text("print('旧文件')\n", encoding="utf-8")
        state = {
            "rules": [
                {"statement": "别动我", "status": "active"},
                {"statement": "也别动我", "status": "active"},
            ],
            "events": [],
        }
        (self.target / "data" / "state.json").write_text(
            json.dumps(state, ensure_ascii=False), encoding="utf-8"
        )

    def tearDown(self):
        self.temporary.cleanup()

    def test_install_updates_code_and_keeps_data(self):
        before = (self.target / "data" / "state.json").read_text(encoding="utf-8")
        code = self.mod.main(["--target", str(self.target), "--no-backup"])
        self.assertEqual(code, 0)
        self.assertEqual(
            json.loads((self.target / "version.json").read_text(encoding="utf-8"))["skill_version"],
            self.mod.version_of(self.mod.SOURCE),
        )
        self.assertEqual((self.target / "data" / "state.json").read_text(encoding="utf-8"), before)
        self.assertFalse((self.target / "old_only.py").exists(), "上游没有的文件应该被清掉")
        self.assertTrue((self.target / "scripts" / "intent.py").exists())

    def test_check_reports_drift_then_agrees(self):
        self.assertEqual(self.mod.main(["--target", str(self.target), "--check"]), 1)
        self.mod.main(["--target", str(self.target), "--no-backup"])
        self.assertEqual(self.mod.main(["--target", str(self.target), "--check"]), 0)

    def test_install_ends_with_the_next_step_when_no_store_exists(self):
        """只有文档没有库时，第一条 brief 一定回「这个库还没建」——装完就该说这句。"""
        import contextlib
        import io
        import os
        from unittest.mock import patch

        empty = Path(self.temporary.name) / "no-store"
        empty.mkdir()
        out = io.StringIO()
        with patch.dict(os.environ, {"INTENT_HOME": str(empty)}), contextlib.redirect_stdout(out):
            self.assertEqual(self.mod.main(["--target", str(self.target), "--no-backup"]), 0)
        self.assertIn("intent init", out.getvalue())
        self.assertIn("intent brief", out.getvalue())

        store = Path(self.temporary.name) / "store"
        (store / "data").mkdir(parents=True)
        (store / "data" / "state.json").write_text("{}", encoding="utf-8")
        out = io.StringIO()
        with patch.dict(os.environ, {"INTENT_HOME": str(store)}), contextlib.redirect_stdout(out):
            self.assertEqual(self.mod.main(["--target", str(self.target), "--no-backup"]), 0)
        self.assertNotIn("intent init", out.getvalue(), "库已经有了就不该再劝 init")

    def test_refuses_a_directory_that_is_not_a_skill(self):
        other = Path(self.temporary.name) / "not-a-skill"
        other.mkdir()
        (other / "keep.txt").write_text("别人的东西", encoding="utf-8")
        self.assertEqual(self.mod.main(["--target", str(other), "--no-backup"]), 2)
        self.assertTrue((other / "keep.txt").exists())

    def test_backup_covers_data(self):
        archive = self.mod.backup(self.target, "test-skill")
        self.assertIsNotNone(archive)
        self.assertTrue(archive.exists())
        with __import__("zipfile").ZipFile(archive) as bundle:
            self.assertIn("data/state.json", bundle.namelist())
        archive.unlink()

    def test_packaged_copy_only_syncs_docs(self):
        """pip 装出来的那份只有文档，不能把目标里已有的代码文件当残留删掉。"""
        payload = Path(self.temporary.name) / "share" / "skill"
        (payload / "references").mkdir(parents=True)
        (payload / "SKILL.md").write_text("新技能", encoding="utf-8")
        (payload / "version.json").write_text('{"skill_version": "0.6.27"}', encoding="utf-8")
        (payload / "references" / "learning-policy.md").write_text("策略", encoding="utf-8")
        original = (self.mod.SOURCE, self.mod.PACKAGED)
        try:
            self.mod.SOURCE, self.mod.PACKAGED = payload, True
            changes = self.mod.plan(self.target)
            self.assertEqual(changes["remove"], [])
            self.assertIn(Path("SKILL.md"), changes["update"])
            self.assertIn(Path("references/learning-policy.md"), changes["add"])
        finally:
            self.mod.SOURCE, self.mod.PACKAGED = original

    def test_default_target_follows_existing_host_dir(self):
        home = Path(self.temporary.name) / "home"
        (home / ".claude" / "skills").mkdir(parents=True)
        original = Path.home
        Path.home = classmethod(lambda cls: home)
        try:
            self.assertEqual(self.mod.default_target(), home / ".claude" / "skills" / "intent-memory")
        finally:
            Path.home = original

    def test_says_so_when_an_old_copy_under_another_name_is_left_behind(self):
        """前后两版目录名不一样，装新的那份会并排多出一份同名技能：必须报出来。

        宿主按目录扫技能，读到旧的那份就按旧说明办事——新装的那份白装。
        """
        old = Path(self.temporary.name) / "personal-intent"
        old.mkdir()
        (old / "SKILL.md").write_text(
            "---\nname: intent-memory\ndescription: 旧说明\n---\n\n旧的正文\n", encoding="utf-8"
        )
        (old / "version.json").write_text('{"skill_version": "0.7.2"}', encoding="utf-8")
        (old / "data").mkdir()
        (old / "data" / "state.json").write_text(
            json.dumps({"rules": [{"statement": "旧库里的一条", "status": "active"}], "events": []}),
            encoding="utf-8",
        )
        self.assertEqual(self.mod.skill_name(old), "intent-memory")
        self.assertEqual(self.mod.stale_copies(self.target), [old])

        self.mod.main(["--target", str(self.target), "--no-backup"])  # 先把目标同步到最新
        before = self.mod.main(["--target", str(self.target), "--check"])
        self.assertEqual(before, 1, "旧副本还在，--check 不该说都齐了")

    def test_remove_stale_clears_the_old_copy_and_keeps_its_data(self):
        old = Path(self.temporary.name) / "personal-intent"
        old.mkdir()
        (old / "SKILL.md").write_text("---\nname: intent-memory\n---\n", encoding="utf-8")
        (old / "version.json").write_text('{"skill_version": "0.7.2"}', encoding="utf-8")
        (old / "data").mkdir()
        (old / "data" / "state.json").write_text(
            json.dumps({"rules": [{"statement": "旧库里的一条", "status": "active"}], "events": []}),
            encoding="utf-8",
        )
        code = self.mod.main(["--target", str(self.target), "--remove-stale"])
        self.assertEqual(code, 0)
        self.assertFalse(old.exists(), "--remove-stale 之后旧副本该没了")
        self.assertTrue((self.target / "data" / "state.json").exists(), "目标自己的 data/ 不能受影响")
        self.assertEqual(self.mod.main(["--target", str(self.target), "--check"]), 0)

    def test_a_neighbour_with_another_name_is_left_alone(self):
        """别的技能跟它并排放着，哪怕版本不一样也不是我们的旧副本。"""
        other = Path(self.temporary.name) / "code-reviewer"
        other.mkdir()
        (other / "SKILL.md").write_text("---\nname: code-reviewer\n---\n", encoding="utf-8")
        self.assertEqual(self.mod.stale_copies(self.target), [])

    def test_cli_subcommand_reaches_the_installer(self):
        """`intent install-skill` 得能从命令行走通，不然新用户只有 pip 没有技能目录。"""
        code = subprocess.run(
            [
                sys.executable,
                "-X",
                "utf8",
                str(HERE.parent / "scripts" / "intent.py"),
                "install-skill",
                "--target",
                str(self.target),
                "--check",
            ],
            capture_output=True,
            check=False,
        )
        self.assertEqual(code.returncode, 1, code.stderr.decode("utf-8", "replace"))
        self.assertIn("会新增", code.stdout.decode("utf-8", "replace"))


if __name__ == "__main__":
    unittest.main()
