"""装成技能目录这件事，只允许动代码，不允许动数据。"""

from __future__ import annotations

import importlib.util
import json
import os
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

    def test_fresh_target_gets_a_usable_store(self):
        """全新目录（连 data/ 都没有）装完必须能直接 brief，不是 Errno 2。"""
        fresh = Path(self.temporary.name) / "first-time" / "intent-memory"
        self.assertEqual(self.mod.main(["--target", str(fresh), "--no-backup"]), 0)
        state = json.loads((fresh / "data" / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["rules"], [])
        self.assertTrue((fresh / "data" / "index.md").exists())
        self.assertTrue((fresh / "data" / "inbox").is_dir())
        run = subprocess.run(
            [sys.executable, "-X", "utf8", str(fresh / "scripts" / "intent.py"), "brief", "--query", "空库能不能跑"],
            capture_output=True,
            text=True,
            env={**os.environ, "INTENT_HOME": str(fresh)},
            check=False,
        )
        self.assertEqual(run.returncode, 0, run.stderr or run.stdout)
        self.assertIn('"rules":[]', run.stdout.replace(" ", ""))

    def test_seeding_never_touches_an_existing_store(self):
        before = (self.target / "data" / "state.json").read_text(encoding="utf-8")
        self.mod.main(["--target", str(self.target), "--no-backup"])
        self.assertEqual((self.target / "data" / "state.json").read_text(encoding="utf-8"), before)
        self.assertEqual(
            sorted(path.name for path in (self.target / "data").iterdir()),
            ["state.json"],
            "已有 data/ 时不该往里补骨架文件",
        )

    def test_backup_covers_data(self):
        archive = self.mod.backup(self.target, "test-skill")
        self.assertIsNotNone(archive)
        self.assertTrue(archive.exists())
        with __import__("zipfile").ZipFile(archive) as bundle:
            self.assertIn("data/state.json", bundle.namelist())
        archive.unlink()


if __name__ == "__main__":
    unittest.main()
