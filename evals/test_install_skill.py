"""装成技能目录这件事，只允许动代码，不允许动数据。"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import shutil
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

class FreshInstallTest(unittest.TestCase):
    """全新目录：装完必须能用——`setUp()` 里手建 data/ 的那套测试看不见这个洞。"""

    @classmethod
    def setUpClass(cls):
        cls.mod = load()

    def test_fresh_install_answers_brief(self):
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "intent-memory"
            self.mod.install(target, self.mod.plan(target), dry_run=False, force=False)
            self.assertTrue((target / "data" / "state.json").exists(), "全新装完应当有一个空 store")
            result = __import__("subprocess").run(
                [sys.executable, "-X", "utf8", str(target / "scripts" / "intent.py"), "brief", "--query", "分页"],
                cwd=str(target),
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, (result.stderr or result.stdout)[-800:])
            self.assertIn("rules", result.stdout)

    def test_existing_store_is_not_reseeded(self):
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "intent-memory"
            (target / "data").mkdir(parents=True)
            state = {"rules": [{"statement": "别动我", "status": "active"}], "events": []}
            (target / "data" / "state.json").write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
            self.mod.install(target, self.mod.plan(target), dry_run=False, force=False)
            kept = json.loads((target / "data" / "state.json").read_text(encoding="utf-8"))
            self.assertEqual(len(kept["rules"]), 1, "已有判断必须原样留着")

    def test_dry_run_says_it_would_create_without_creating(self):
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / "intent-memory"
            self.mod.install(target, self.mod.plan(target), dry_run=True, force=False)
            self.assertFalse((target / "data").exists(), "--dry-run 不许写盘")



class WheelCopyTest(unittest.TestCase):
    """从轮子装出来的那份手里没有 templates/，不许把 site-packages 当技能装出去。"""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.site = Path(self.temporary.name) / "site-packages"
        package = self.site / "intent_memory"
        package.mkdir(parents=True)
        shutil.copy2(HERE.parent / "scripts" / "install_skill.py", package / "install_skill.py")
        (package / "__init__.py").write_text("", encoding="utf-8")
        (self.site / "pip").mkdir()
        (self.site / "pip" / "__init__.py").write_text("print('别人的包')\n", encoding="utf-8")
        self.target = Path(self.temporary.name) / "skills" / "intent-memory"

    def tearDown(self):
        self.temporary.cleanup()

    def load_installed(self):
        spec = importlib.util.spec_from_file_location(
            "install_skill_from_wheel", self.site / "intent_memory" / "install_skill.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_refuses_instead_of_copying_site_packages(self):
        module = self.load_installed()
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            code = module.main(["--target", str(self.target), "--no-backup"])
        self.assertEqual(code, 2)
        self.assertFalse(self.target.exists(), "被拒绝时不该在目标里落下任何文件")
        message = stderr.getvalue()
        self.assertIn("git clone", message, "拒绝的时候要给出能照着做的下一步")
        self.assertIn(str(self.site), message, "要点名看到的是哪个目录")
class PackagedCopyTest(unittest.TestCase):
    """pip 装出来的那份只有文档：不删代码、默认目录跟宿主、子命令走得通。"""

    @classmethod
    def setUpClass(cls):
        cls.mod = load()

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.target = Path(self.temporary.name) / "intent-memory"
        self.target.mkdir(parents=True)
        (self.target / "SKILL.md").write_text("旧技能", encoding="utf-8")
        (self.target / "version.json").write_text('{"skill_version": "0.0.1"}', encoding="utf-8")
        (self.target / "old_only.py").write_text("print('旧文件')\n", encoding="utf-8")

    def tearDown(self):
        self.temporary.cleanup()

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
