"""库和技能文件分开放的时候，`intent export` 不能只回一句 Errno 2。

pip 装上以后，技能文件在 site-packages 里，数据在 `INTENT_HOME`——一个平平常常
`intent init` 建出来的库，目录里只有 `data/`。老代码把库当成技能根，于是：

    $ intent export --mode public --output exports/a.zip
    {"error": "[Errno 2] No such file or directory: '…/lib/README.md'"}

`--mode private`（备份自己的判断库）也一样崩，备份和迁移这条路等于走不通。
这里钉住三件事：两种模式都能导出、导出的包解开就能用、报错里给的是真能跑的命令。
"""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile


SKILL_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = SKILL_ROOT / "scripts" / "intent.py"
SPEC = importlib.util.spec_from_file_location("intent", SCRIPT)
intent = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(intent)


def preference_event() -> dict:
    return {
        "kind": "preference",
        "operation": "upsert",
        "scope": "global",
        "statement": "接口报错按后端返回的 msg 显示",
        "reason": "前端不自己编文案",
        "conditions": ["前后端联调"],
        "exclusions": ["后端没给可读消息"],
        "source": {
            "type": "explicit_user",
            "reference": "synthetic-fixture",
            "quote": "报错就用后端那句，别自己写。",
        },
        "status": "active",
    }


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


class ExportOnSplitStoreTest(unittest.TestCase):
    def setUp(self) -> None:
        runs = SKILL_ROOT / "evals/runs"
        runs.mkdir(exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix="export-split-", dir=runs)
        self.root = Path(self.temporary.name) / "lib"
        self.root.mkdir()
        # 只建库、不放技能文件：和 pip 装出来的形状一样。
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
        event_id = intent.record(self.root, preference_event())["event_id"]
        intent.apply(self.root, event_id, 0)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_public_export_runs_when_the_store_only_has_data(self) -> None:
        output = self.root / "exports/public.zip"
        result = intent.export_bundle(self.root, "public", output)
        self.assertEqual(result["mode"], "public")
        with zipfile.ZipFile(output) as archive:
            names = archive.namelist()
            self.assertIn("intent-memory/SKILL.md", names)
            self.assertIn("intent-memory/README.md", names)
            self.assertIn("intent-memory/scripts/intent.py", names)
            self.assertIn("intent-memory/version.json", names)
            self.assertFalse(
                [name for name in names if "/data/" in name],
                "public 包不该带个人数据",
            )
            manifest = json.loads(archive.read("intent-memory/manifest.json"))
        version = json.loads((SKILL_ROOT / "version.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["version"]["version"], version["version"])

    def test_private_export_relocates_a_store_that_only_has_data(self) -> None:
        output = self.root / "exports/private.zip"
        intent.export_bundle(self.root, "private", output)
        with zipfile.ZipFile(output) as archive:
            names = archive.namelist()
            self.assertIn("intent-memory/data/state.json", names)
            self.assertIn("intent-memory/SKILL.md", names)
            archive.extractall(Path(self.temporary.name) / "relocated")
        destination = Path(self.temporary.name) / "relocated/intent-memory"
        self.assertTrue(intent.check(destination)["ok"], "解开的包要能直接当库用")
        self.assertEqual(
            intent.load_state(destination)["revision"], intent.load_state(self.root)["revision"]
        )

    def test_cli_export_on_a_freshly_initialized_store_succeeds(self) -> None:
        """真跑一遍：init 完立刻导出，不能回 Errno 2。"""
        home = Path(self.temporary.name) / "fresh"
        home.mkdir()
        cwd = Path(self.temporary.name) / "ws"
        cwd.mkdir()
        self.assertEqual(run(["init"], home, cwd).returncode, 0)
        done = run(["export", "--mode", "public", "--output", "exports/a.zip"], home, cwd)
        text = done.stdout + done.stderr
        self.assertEqual(done.returncode, 0, text)
        self.assertNotIn("Errno", text)
        self.assertTrue((home / "exports/a.zip").exists())

    def test_export_path_error_shows_the_flag_that_really_exists(self) -> None:
        outside = Path(self.temporary.name) / "x.zip"
        done = run(["export", "--mode", "public", "--output", str(outside)], self.root, self.root)
        self.assertEqual(done.returncode, 1, done.stdout)
        message = json.loads((done.stderr or done.stdout).strip())["error"]
        self.assertIn("--output", message)
        self.assertIsNone(
            re.search(r"--out(?!put)", message), "别给一条自己都认不得的 --out"
        )
        self.assertNotIn("Errno", message)


if __name__ == "__main__":
    unittest.main()
