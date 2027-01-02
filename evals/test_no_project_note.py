"""空库那一步，两条出路口都得给：登记项目，或者直接记成跨项目判断。

真 CLI 实测（Windows，刚 `intent init` 完、`authorize` 过）：

    > intent learn --statement "提交信息用中文" --reason "团队都要读" \\
        --when "单人仓库也照写" --except "外部仓库先问" --quote "提交就用中文"
    {"error": "库里还没有项目，先登记一句：intent project --name <名字> ..."}

可同一条判断加上 `--scope global` 当场就能写进去（退出码 0，`search` 立刻能查到）。
原来那句只给最费事的一条路：想记一条「提交信息用中文」，得先编一个项目名、
再写一句「这个项目要做什么」。`record --example` 的 stderr 提示也一样，只说了
换 `project_id`，没说跨项目事件把 `scope` 写成 `global` 就不用项目。

这里钉住：
1. 空库时 `learn` 那句同时给两条路，且仍是点名命令的可粘句子；
2. 它给的第二条路是真的——照着跑就能成，不是画饼；
3. `record --example` 的模板一个字节不改（占位符还在，人才知道要换哪里），
   只在 stderr 补上 global 这条路；
4. 已经有项目 / 给了 `--project` 时，一个字都不提空库；
5. `INTENT_NO_TIPS=1` 仍然一个提示都不打。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "intent.py"
sys.path.insert(0, str(ROOT / "scripts"))
import intent  # noqa: E402


def run(args: list[str], home: Path, cwd: Path, extra_env: dict | None = None):
    env = dict(os.environ)
    env["INTENT_HOME"] = str(home)
    env["PYTHONUTF8"] = "1"
    env.pop("INTENT_NO_TIPS", None)
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, "-X", "utf8", str(SCRIPT), *args],
        capture_output=True,
        text=True,
        cwd=str(cwd),
        env=env,
    )


LEARN_BASE = [
    "learn", "--statement", "提交信息用中文", "--reason", "团队都要读",
    "--when", "单人仓库也照写", "--except", "外部仓库先问",
    "--quote", "提交就用中文",
]


class NoProjectNoteTest(unittest.TestCase):
    def setUp(self) -> None:
        runs = ROOT / "evals/runs"
        runs.mkdir(exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix="no-project-", dir=runs)
        base = Path(self.temporary.name)
        self.home = base / "lib"
        self.home.mkdir()
        self.work = base / "工作"
        self.work.mkdir()
        self.ok(["init"])
        self.ok(["authorize", "--source", "synthetic-fixture", "--quote", "按这个来"])

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def ok(self, args: list[str], cwd: Path | None = None) -> dict:
        done = run(args, self.home, cwd or self.work)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return json.loads(done.stdout)

    def raw(self, args: list[str], cwd: Path | None = None, extra_env: dict | None = None):
        return run(args, self.home, cwd or self.work, extra_env)

    # --- learn：空库时两条路都写出来 ---------------------------------

    def test_learn_still_says_register_a_project(self) -> None:
        done = self.raw(LEARN_BASE)
        self.assertEqual(done.returncode, 1)
        self.assertIn("库里还没有项目", done.stderr)
        self.assertIn("intent project --name <名字>", done.stderr)

    def test_learn_also_offers_global_scope(self) -> None:
        done = self.raw(LEARN_BASE)
        self.assertIn("--scope global", done.stderr)
        self.assertIn("不用建项目", done.stderr)

    def test_learn_note_names_the_command(self) -> None:
        done = self.raw(LEARN_BASE)
        self.assertIn("learn", done.stderr)

    def test_learn_error_keeps_stdout_empty(self) -> None:
        done = self.raw(LEARN_BASE)
        self.assertEqual(done.stdout.strip(), "")

    def test_learn_message_is_the_shared_constant(self) -> None:
        done = self.raw(LEARN_BASE)
        self.assertIn(intent.NO_PROJECT_LEARN_NOTE, done.stderr)

    def test_offered_global_path_actually_works(self) -> None:
        """照着那句话加 --scope global，当场写成，且立刻查得到。"""
        stored = self.ok(LEARN_BASE + ["--scope", "global"])
        self.assertTrue(stored["event_id"].startswith("e-"))
        found = self.ok(["search", "--query", "提交信息"])
        statements = [item["rule"]["statement"] for item in found["matches"]]
        self.assertIn("提交信息用中文", statements)
        self.assertIsNone(found["project"])

    def test_no_project_note_does_not_leak_when_project_given(self) -> None:
        (self.work / "demo").mkdir(exist_ok=True)
        self.ok([
            "project", "--id", "demo", "--name", "演示项目",
            "--intent", "验证空库提示不误报", "--workspace", str(self.work / "demo"),
        ])
        done = self.raw(LEARN_BASE + ["--project", "demo"])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("库里还没有项目", done.stderr)

    def test_no_project_note_absent_when_project_resolved_from_cwd(self) -> None:
        project_dir = self.work / "demo"
        project_dir.mkdir(exist_ok=True)
        self.ok([
            "project", "--id", "demo", "--name", "演示项目",
            "--intent", "按目录认项目", "--workspace", str(project_dir),
        ])
        done = self.raw(LEARN_BASE, cwd=project_dir)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("库里还没有项目", done.stderr)

    # --- record --example：模板不动，只补 stderr ----------------------

    def test_record_example_template_untouched(self) -> None:
        done = self.raw(["record", "--example"])
        self.assertEqual(done.returncode, 0)
        template = json.loads(done.stdout)
        self.assertEqual(template["project_id"], "your-project-id")
        self.assertEqual(template["scope"], "project")

    def test_record_example_mentions_global_scope_in_stderr(self) -> None:
        done = self.raw(["record", "--example"])
        self.assertIn(intent.NO_PROJECT_RECORD_EXAMPLE_NOTE, done.stderr)
        self.assertIn("kind 写成 preference", done.stderr)
        self.assertIn("scope 写成 global", done.stderr)
        self.assertIn("project_id", done.stderr)

    def test_record_example_keeps_apply_tip(self) -> None:
        done = self.raw(["record", "--example"])
        self.assertIn("intent apply --event", done.stderr)

    def test_record_example_tips_silent_with_no_tips(self) -> None:
        done = self.raw(["record", "--example"], extra_env={"INTENT_NO_TIPS": "1"})
        self.assertEqual(done.returncode, 0)
        self.assertEqual(done.stderr.strip(), "")

    def test_record_global_event_accepted_without_project(self) -> None:
        """照着提示把 scope 写成 global、去掉 project_id，空库也能直接收。"""
        template = self.ok(["record", "--example"])
        event = dict(template)
        event["kind"] = "preference"
        event["scope"] = "global"
        event.pop("project_id", None)
        path = self.work / "事件.json"
        path.write_text(json.dumps(event, ensure_ascii=False), encoding="utf-8")
        stored = self.ok(["record", "--input", str(path)])
        self.assertTrue(stored["event_id"].startswith("e-"))
        self.assertEqual(stored["scope"], "global")

    def test_record_global_with_project_id_still_explained(self) -> None:
        """提示让人去掉 project_id，是因为留着会被拦——把那句拦下的话也钉住。"""
        template = self.ok(["record", "--example"])
        event = dict(template)
        event["scope"] = "global"
        path = self.work / "带项目的事件.json"
        path.write_text(json.dumps(event, ensure_ascii=False), encoding="utf-8")
        done = self.raw(["record", "--input", str(path)])
        self.assertEqual(done.returncode, 1)
        self.assertIn("scope=global 的事件不能带项目 id", done.stderr)
        self.assertIn("把项目 id 去掉", done.stderr)


if __name__ == "__main__":
    unittest.main()
