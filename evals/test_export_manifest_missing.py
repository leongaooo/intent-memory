"""导出包悄悄变瘦时，得说清少了哪几样。

`intent export` 只挑公开白名单里的文件，库里和随包文档里都找不到的会被跳过。
pip 装出来的环境本来就不全（`README.md` 只在仓库里、`evals/*` 不随包发），
于是拿到 zip 的人只看到一个文件数，发现不了自己要的那一页根本不在包里。
这里钉住：manifest 里有 `missing`，少的固定文件与整个缺席的目录都点名，
并且真少东西时给一句能照着做的说明。
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from unittest import mock
import tempfile
import unittest
import zipfile


SKILL_ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("intent", SKILL_ROOT / "scripts/intent.py")
intent = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(intent)


class MissingWhitelistTests(unittest.TestCase):
    def setUp(self) -> None:
        runs = SKILL_ROOT / "evals/runs"
        runs.mkdir(exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix="export-missing-", dir=runs)
        self.base = Path(self.temporary.name)
        self.root = self.base / "lib"
        self.root.mkdir()
        # 只建库、不放技能文件：和 pip 装出来的形状一样。
        intent.initialize(self.root)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def read_manifest(self, archive_path: Path) -> dict:
        with zipfile.ZipFile(archive_path) as archive:
            return json.loads(archive.read("intent-memory/manifest.json"))

    def test_nothing_is_missing_when_the_fallback_has_everything(self) -> None:
        output = self.root / "exports/public.zip"
        result = intent.export_bundle(self.root, "public", output)
        self.assertEqual(result["missing"], [])
        self.assertNotIn("note", result)
        self.assertEqual(self.read_manifest(output)["missing"], [])

    def test_thin_fallback_names_files_and_whole_directories(self) -> None:
        """随包文档只有 SKILL.md 与一份 references：别的都要点名。"""
        thin = self.base / "share/skill"
        (thin / "references").mkdir(parents=True)
        (thin / "SKILL.md").write_text("# 技能\n", encoding="utf-8")
        (thin / "references/a.md").write_text("参考\n", encoding="utf-8")
        output = self.root / "exports/thin.zip"
        with mock.patch.object(intent, "skill_root", return_value=thin):
            result = intent.export_bundle(self.root, "public", output)
        manifest = self.read_manifest(output)
        for name in ("README.md", "version.json", "evals/evals.json"):
            self.assertIn(name, manifest["missing"])
        for directory in ("scripts/", "templates/"):
            self.assertIn(directory, manifest["missing"])
        self.assertNotIn("references/", manifest["missing"], "有一个就该算在包里")
        self.assertNotIn("SKILL.md", manifest["missing"])
        self.assertEqual(sorted(result["missing"]), sorted(manifest["missing"]))
        self.assertIn("包里少了这几样", result["note"])
        self.assertIn("README.md", result["note"])

    def test_whitelist_entries_that_are_present_are_never_reported(self) -> None:
        files = {f"intent-memory/{name}": b"" for name in intent.PUBLIC_FILES}
        files["intent-memory/references/a.md"] = b""
        files["intent-memory/templates/a.json"] = b""
        files["intent-memory/scripts/intent.py"] = b""
        self.assertEqual(intent.missing_whitelist(files), [])
        files.pop("intent-memory/README.md")
        self.assertEqual(intent.missing_whitelist(files), ["README.md"])


if __name__ == "__main__":
    unittest.main()
