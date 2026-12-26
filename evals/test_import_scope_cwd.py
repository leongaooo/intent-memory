"""站在已登记仓库里扫规矩，候选要落在这个项目上，不是 global。"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import tempfile
import unittest

import test_intent


intent = test_intent.intent


class ImportScopeCwdTests(unittest.TestCase):
    def setUp(self) -> None:
        runs = test_intent.SKILL_ROOT / "evals/runs"
        runs.mkdir(exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix="imp-test-", dir=runs)
        base = Path(self.temporary.name)
        self.root = base / "store"
        self.root.mkdir()
        intent.initialize(self.root)
        (self.root / "data/authorization.json").write_bytes(
            intent.json_bytes(
                {
                    "enabled": True,
                    "source": "synthetic-test",
                    "quote": "允许在这个测试资料库持续记录和整理。",
                }
            )
        )
        self.repo = base / "repo"
        self.repo.mkdir()
        (self.repo / "CLAUDE.md").write_text(
            "# 订单后台\n\n## 约定\n- 列表接口默认按创建时间倒序，页大小 50\n",
            encoding="utf-8",
        )
        self.old_cwd = os.getcwd()

    def tearDown(self) -> None:
        os.chdir(self.old_cwd)
        self.temporary.cleanup()

    def register(self, project_id: str, workspace: Path, revision: int = 0) -> None:
        intent.register_project(
            self.root,
            argparse.Namespace(
                id=project_id,
                name=project_id,
                intent="合成项目目标",
                workspace=[str(workspace)],
                expected_revision=revision,
            ),
        )

    def test_scan_in_registered_repo_goes_to_that_project(self) -> None:
        self.register("order-backend", self.repo)
        os.chdir(self.repo)
        result = intent.import_scan(self.root, [Path("CLAUDE.md")], None)
        self.assertEqual(result["scope"], "project")
        self.assertEqual(result["project_id"], "order-backend")

    def test_explicit_project_still_wins(self) -> None:
        self.register("order-backend", self.repo)
        os.chdir(self.repo)
        result = intent.import_scan(self.root, [Path("CLAUDE.md")], "order-backend")
        self.assertEqual(result["project_id"], "order-backend")

    def test_unregistered_dir_stays_global(self) -> None:
        self.register("order-backend", self.repo)
        elsewhere = Path(self.temporary.name) / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "CLAUDE.md").write_text(
            "- 一律先写测试再改实现\n", encoding="utf-8"
        )
        os.chdir(elsewhere)
        result = intent.import_scan(self.root, [Path("CLAUDE.md")], None)
        self.assertEqual(result["scope"], "global")
        self.assertIsNone(result["project_id"])


if __name__ == "__main__":
    unittest.main()
