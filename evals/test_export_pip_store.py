"""验证 pip 装出来的库（只有 data/）也能导出。

`pip install intent-memory` 之后 `intent init` 建出的库只有 data/：
SKILL.md 与 version.json 随包发在共享目录，README.md 与 evals/ 根本不落地。
导出不该因为白名单里这几个文件不存在就抛 Errno 2——缺的写进 manifest 的 missing。
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
import zipfile


SKILL_ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "intent", SKILL_ROOT / "scripts/intent.py"
)
intent = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(intent)


class ExportInPipStoreTest(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="export-pip-")
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.root = self.base / "store"
        self.root.mkdir(parents=True)
        intent.initialize(self.root)

    def bundled_docs(self) -> Path:
        """造一份 pip 会发到 share/intent-memory/skill 的文档目录。"""
        folder = self.base / "share" / "skill"
        (folder / "references").mkdir(parents=True)
        (folder / "SKILL.md").write_text("# SKILL\n", encoding="utf-8")
        (folder / "version.json").write_text(
            '{"version": "0.0.0-test", "skill_version": "0.0.0-test"}\n',
            encoding="utf-8",
        )
        (folder / "references" / "portability.md").write_text(
            "doc\n", encoding="utf-8"
        )
        return folder

    def export(self, mode: str = "public", suffix: str = "") -> Path:
        output = self.root / "exports" / f"{mode}{suffix}.zip"
        intent.export_bundle(self.root, mode, output)
        return output

    def test_pip_store_exports_the_docs_it_does_have(self) -> None:
        bundled = self.bundled_docs()
        with patch.object(intent, "bundled_docs_root", lambda: bundled):
            output = self.export()
        with zipfile.ZipFile(output) as archive:
            names = archive.namelist()
            self.assertIn("intent-memory/SKILL.md", names)
            self.assertIn("intent-memory/version.json", names)
            self.assertIn("intent-memory/references/portability.md", names)
            manifest = json.loads(archive.read("intent-memory/manifest.json"))
        self.assertEqual(manifest["version"]["version"], "0.0.0-test")
        self.assertNotIn("SKILL.md", manifest["missing"])
        self.assertNotIn("version.json", manifest["missing"])
        self.assertIn("README.md", manifest["missing"])
        self.assertIn("evals/evals.json", manifest["missing"])

    def test_pip_store_without_bundled_docs_still_exports(self) -> None:
        output = self.export()
        self.assertTrue(output.exists())
        with zipfile.ZipFile(output) as archive:
            names = archive.namelist()
            manifest = json.loads(archive.read("intent-memory/manifest.json"))
        self.assertEqual(names, ["intent-memory/manifest.json"])
        self.assertEqual(manifest["files"], {})
        self.assertEqual(manifest["missing"], sorted(intent.PUBLIC_FILES))
        # 包里既没 version.json 也没有随包文档时，版本块退回「跑这份代码的版本」，
        # 不编造 data_schema_version 之类没有依据的字段。
        self.assertNotIn("version", manifest["version"])

    def test_repo_store_keeps_every_whitelisted_file(self) -> None:
        for name in intent.PUBLIC_FILES:
            target = self.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(SKILL_ROOT / name, target)
        for directory in intent.PUBLIC_DIRS:
            shutil.copytree(SKILL_ROOT / directory, self.root / directory)
        output = self.export()
        with zipfile.ZipFile(output) as archive:
            names = archive.namelist()
            manifest = json.loads(archive.read("intent-memory/manifest.json"))
        self.assertEqual(manifest["missing"], [])
        for name in intent.PUBLIC_FILES:
            self.assertIn(f"intent-memory/{name}", names)

    def test_private_export_on_pip_store_carries_the_store_data(self) -> None:
        output = self.export("private")
        with zipfile.ZipFile(output) as archive:
            names = archive.namelist()
            manifest = json.loads(archive.read("intent-memory/manifest.json"))
        self.assertIn("intent-memory/data/state.json", names)
        self.assertIn("intent-memory/data/authorization.json", names)
        self.assertEqual(manifest["data_revision"], 0)


if __name__ == "__main__":
    unittest.main()
