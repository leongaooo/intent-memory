"""record / outcome 的模板：打印出来就能原样交回去，不用读源码猜字段。

这两个命令的 --input 只吃 JSON，以前没有样例：第一次用的人拿到的是
「这个文件不是合法 JSON」或「库里找不到这条判断」，然后只能去翻源码。
模板必须真的过校验、真的能写进去，只是长得像没有意义。
"""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class RecordOutcomeExampleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.script = Path(__file__).resolve().parents[1] / "scripts/intent.py"
        self.run_cli("init")
        (self.root / "data/authorization.json").write_text(
            json.dumps(
                {
                    "enabled": True,
                    "source": "synthetic test",
                    "quote": "仅授权隔离测试资料写入",
                    "scope": "isolated fixture",
                }
            ),
            encoding="utf-8",
        )
        self.run_cli(
            "project",
            "--id", "example-product",
            "--name", "合成项目",
            "--intent", "模板契约验证",
            "--expected-revision", "0",
        )

    def tearDown(self) -> None:
        self.directory.cleanup()

    def run_cli(self, *arguments: str) -> subprocess.CompletedProcess:
        return self.run_cli_at(self.root, *arguments)

    def run_cli_at(
        self, root: Path, *arguments: str
    ) -> subprocess.CompletedProcess:
        return subprocess.run(
            [
                sys.executable,
                "-B",
                "-X",
                "utf8",
                str(self.script),
                "--root",
                str(root),
                *arguments,
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

    def revision(self) -> int:
        return json.loads((self.root / "data/state.json").read_text())["revision"]

    def write(self, name: str, payload: dict) -> Path:
        path = self.root / name
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return path

    def learn_one_rule(self) -> dict:
        template = json.loads(self.run_cli("learn", "--example").stdout)
        learned = self.run_cli(
            "learn", "--input", str(self.write("rule.json", template))
        )
        self.assertEqual(learned.returncode, 0, learned.stderr)
        return template

    def test_record_example_goes_into_inbox_as_is(self) -> None:
        before = self.revision()
        run = self.run_cli("record", "--example")
        self.assertEqual(run.returncode, 0, run.stderr)
        event = json.loads(run.stdout)
        self.assertEqual(event["project_id"], "example-product")
        self.assertEqual(self.revision(), before, "打印模板不该碰库")

        saved = self.run_cli(
            "record", "--input", str(self.write("inbox.json", event))
        )
        self.assertEqual(saved.returncode, 0, saved.stderr)
        receipt = json.loads(saved.stdout)
        self.assertIn("event_id", receipt)
        inbox = list((self.root / "data/inbox").glob("*.json"))
        self.assertEqual(len(inbox), 1)
        self.assertEqual(self.revision(), before, "record 只进 inbox，不改版本")

    def test_record_example_says_it_is_not_in_effect_yet(self) -> None:
        run = self.run_cli("record", "--example")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("intent apply", run.stderr)

    def test_record_without_input_points_at_the_example(self) -> None:
        run = self.run_cli("record")
        self.assertNotEqual(run.returncode, 0)
        self.assertNotIn("usage: intent", run.stderr)
        self.assertIn("intent record --example", run.stderr)

    def test_record_example_without_any_project_says_how_to_register(self) -> None:
        """库里没有项目时，模板只能留占位 id：得说清先登记，否则照抄会被挡在下一次。"""
        bare = Path(self.directory.name) / "bare"
        bare.mkdir()
        run = self.run_cli_at(bare, "init")
        self.assertEqual(run.returncode, 0, run.stderr)
        (bare / "data/authorization.json").write_text(
            json.dumps(
                {
                    "enabled": True,
                    "source": "synthetic test",
                    "quote": "仅授权隔离测试写入",
                }
            ),
            encoding="utf-8",
        )
        sample = self.run_cli_at(bare, "record", "--example")
        self.assertEqual(sample.returncode, 0, sample.stderr)
        self.assertEqual(json.loads(sample.stdout)["project_id"], "your-project-id")
        self.assertIn("intent project", sample.stderr)

    def test_outcome_example_without_any_rule_says_what_is_missing(self) -> None:
        run = self.run_cli("outcome", "--example")
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("intent learn --example", run.stderr)
        self.assertNotIn("e-example-rule", run.stderr, "别给一个库里不存在的 id")

    def test_outcome_example_cites_a_real_rule_and_is_accepted(self) -> None:
        self.learn_one_rule()
        run = self.run_cli("outcome", "--example")
        self.assertEqual(run.returncode, 0, run.stderr)
        event = json.loads(run.stdout)
        self.assertEqual(event["kind"], "application")
        self.assertEqual(event["project_id"], "example-product")
        rule_ids = event["rule_id"]
        self.assertEqual(len(rule_ids), 1)
        state = json.loads((self.root / "data/state.json").read_text())
        self.assertIn(rule_ids[0], [rule["id"] for rule in state["rules"]])

        before = self.revision()
        applied = self.run_cli(
            "outcome", "--input", str(self.write("outcome.json", event))
        )
        self.assertEqual(applied.returncode, 0, applied.stderr)
        self.assertEqual(json.loads(applied.stdout)["revision"], before + 1)

    def test_outcome_without_input_points_at_the_example(self) -> None:
        run = self.run_cli("outcome")
        self.assertNotEqual(run.returncode, 0)
        self.assertNotIn("usage: intent", run.stderr)
        self.assertIn("intent outcome --example", run.stderr)

    def test_outcome_takes_current_revision_when_not_given(self) -> None:
        self.learn_one_rule()
        event = json.loads(self.run_cli("outcome", "--example").stdout)
        before = self.revision()
        applied = self.run_cli(
            "outcome", "--input", str(self.write("outcome.json", event))
        )
        self.assertEqual(applied.returncode, 0, applied.stderr)
        self.assertIn("revision", json.loads(applied.stdout))
        self.assertEqual(self.revision(), before + 1)


if __name__ == "__main__":
    unittest.main()
