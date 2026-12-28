"""`intent init` 在 .cursor/rules 旁边打的 `--from .cursor/rules` 得真能扫。

实测（0.7.36，真 pip 装出来的那份）：目录里有 `.cursor/rules/base.mdc`，
`intent init` 在终端里打出
`intent import scan --from .cursor/rules --project repo2 --out import-candidates.json`；
照抄这行，回的是 `files: []`、`candidates: []`，并附一句“这次没认出可沉淀的句子”。
`collect_files` 把显式给的目录当仓库根看，只往下找 `.cursor/rules/…` 这类约定，
而这个目录本来就是 `.cursor/rules` —— 于是什么都没读，还怪到文件上。
"""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SKILL_ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("intent", SKILL_ROOT / "scripts/intent.py")
intent = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(intent)
IMPORTER_SPEC = importlib.util.spec_from_file_location(
    "importer", SKILL_ROOT / "scripts/importer.py"
)
importer = importlib.util.module_from_spec(IMPORTER_SPEC)
IMPORTER_SPEC.loader.exec_module(importer)

SCRIPT = SKILL_ROOT / "scripts/intent.py"

RULES = "# 规矩\n- 提交前必须跑一遍 evals\n- 迁移禁止在白天做\n"


def run(args: list[str], home: Path, cwd: Path) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["INTENT_HOME"] = str(home)
    env["PYTHONUTF8"] = "1"
    return subprocess.run(
        [sys.executable, "-X", "utf8", str(SCRIPT), *args],
        capture_output=True,
        text=True,
        cwd=str(cwd),
        env=env,
    )


class ImportRulesDirTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())
        self.store = self.home / "store"
        for args in (
            ["init"],
            ["authorize", "--source", "2026-12-29 的对话", "--quote", "可以按这些存"],
            ["project", "--name", "示例仓库", "--id", "sample",
             "--intent", "用来测扫描", "--workspace", str(self.work)],
        ):
            done = run(args, self.store, self.work)
            self.assertEqual(done.returncode, 0, done.stderr + done.stdout)

    def test_the_directory_init_names_is_actually_scanned(self) -> None:
        rules = self.work / ".cursor" / "rules"
        rules.mkdir(parents=True)
        (rules / "base.mdc").write_bytes(RULES.encode("utf-8"))
        out = self.work / "import-candidates.json"
        done = run(
            ["import", "scan", "--from", ".cursor/rules", "--project", "sample",
             "--out", str(out)],
            self.store,
            self.work,
        )
        self.assertEqual(done.returncode, 0, done.stderr + done.stdout)
        result = json.loads(done.stdout)
        self.assertEqual(result["candidates_count"], 2, result)
        self.assertEqual(len(result["files"]), 1, result["files"])
        self.assertTrue(result["files"][0]["path"].endswith(".cursor/rules/base.mdc"))
        self.assertTrue(out.exists())

    def test_a_directory_with_no_rule_files_blames_the_path(self) -> None:
        empty = self.work / "empty"
        empty.mkdir()
        done = run(["import", "scan", "--from", str(empty)], self.store, self.work)
        self.assertEqual(done.returncode, 0, done.stderr + done.stdout)
        result = json.loads(done.stdout)
        self.assertEqual(result["candidates_count"], 0)
        # 文件里没有规矩，和路径没指对，是两句不同的话。
        self.assertNotIn("没认出可沉淀", result["next"])
        self.assertIn("没找到能扫的规则文件", result["next"])

    def test_an_ordinary_directory_is_still_not_scanned_whole(self) -> None:
        plain = self.work / "src"
        plain.mkdir()
        (plain / "notes.md").write_bytes(RULES.encode("utf-8"))
        files, missing = importer.collect_files([plain])
        self.assertEqual(files, [])
        self.assertEqual(missing, [])


if __name__ == "__main__":
    unittest.main()
