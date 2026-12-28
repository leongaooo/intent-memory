"""装成技能目录这件事，只允许动代码，不允许动数据。"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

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
        import os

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

    def link_directory(self, link, directory):
        try:
            link.symlink_to(directory, target_is_directory=True)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"当前环境不能创建目录软链接：{exc}")

    def test_symlinked_skills_root_does_not_look_like_a_stale_copy(self):
        """#68：技能根是软链接时，同一个目录有两个名字。

        按字面路径比，会把自己认成「另有一份同名技能」，`--remove-stale`
        就把唯一在用的那份删了。要比真实路径。
        """
        linked_root = Path(self.temporary.name) / "linked-skills"
        real_root = Path(self.temporary.name) / "shared-skills"
        real_root.mkdir()
        self.link_directory(linked_root, real_root)
        target = linked_root / "intent-memory"
        self.mod.main(["--target", str(target), "--no-backup"])
        self.assertTrue((target / "SKILL.md").exists())
        self.assertEqual(
            self.mod.stale_copies(target), [],
            "刚装的那份就在真实目录里，不能被当成旧副本",
        )
        self.mod.main(["--target", str(target), "--remove-stale", "--no-backup"])
        self.assertTrue((target / "SKILL.md").exists(), "--remove-stale 不能删掉唯一在用的那份")

    def test_linked_skills_root_keeps_the_only_install(self):
        home = Path(self.temporary.name) / "home"
        (home / ".agents").mkdir(parents=True)
        shared = home / "shared"
        shared.mkdir()
        self.link_directory(home / ".agents" / "skills", shared)
        with patch.object(Path, "home", return_value=home):
            self.assertEqual(self.mod.main([]), 0)
            active = shared / "intent-memory"
            (active / "data").mkdir(exist_ok=True)
            marker = active / "data" / "current.txt"
            marker.write_bytes(b"current")
            self.assertEqual(self.mod.main(["--check"]), 0)
            self.assertEqual(self.mod.main(["--remove-stale"]), 0)
            self.assertTrue((active / "SKILL.md").is_file())
            self.assertEqual(marker.read_bytes(), b"current")
            self.assertEqual(self.mod.main(["--check"]), 0)

    def test_only_an_unambiguous_top_level_name_identifies_a_copy(self):
        other = self.target.parent / "other"
        other.mkdir()
        for fields in (
            "metadata:\n  name: intent-memory\nname: another-skill",
            "description: |\n  name: intent-memory",
            "name: intent-memory\nname: another-skill",
            "name: intent-memory---other",
            "name: intent-memory\nname : another-skill",
        ):
            with self.subTest(fields=fields):
                (other / "SKILL.md").write_text(f"---\n{fields}\n---\n", encoding="utf-8")
                self.assertEqual(self.mod.stale_copies(self.target), [])

    def test_source_beside_target_is_not_a_stale_copy(self):
        source = self.target.parent / "checkout"
        source.mkdir()
        (source / "SKILL.md").write_text("---\nname: intent-memory\n---\n", encoding="utf-8")
        with patch.object(self.mod, "SOURCE", source):
            self.assertEqual(self.mod.stale_copies(self.target), [])

    def assert_cleanup_failed(self, old):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = self.mod.main(["--target", str(self.target), "--no-backup", "--remove-stale"])
        self.assertEqual(code, 2)
        self.assertIn(str(old), err.getvalue())
        self.assertNotIn("已清掉旧副本", out.getvalue())
        self.assertNotIn("旧副本已删掉", out.getvalue())
        self.assertTrue((old / "SKILL.md").exists())

    def test_linked_copy_is_not_backed_up_or_removed(self):
        external = self.target.parent / "outside" / "skill"
        external.mkdir(parents=True)
        (external / "SKILL.md").write_text("---\nname: intent-memory\n---\n", encoding="utf-8")
        old = self.target.parent / "old"
        self.link_directory(old, external)
        with patch.object(self.mod, "backup") as backup:
            self.assert_cleanup_failed(old)
            backup.assert_not_called()
        self.assertTrue(old.is_symlink())

    def test_failed_removal_is_not_reported_as_success(self):
        old = self.target.parent / "old"
        old.mkdir()
        (old / "SKILL.md").write_text("---\nname: 'intent-memory'\n---\n", encoding="utf-8")
        with patch.object(self.mod.shutil, "rmtree", side_effect=PermissionError("denied")):
            self.assert_cleanup_failed(old)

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
