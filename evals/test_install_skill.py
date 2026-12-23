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
