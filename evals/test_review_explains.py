"""`review` 说 ok:false 时要说清是哪一种不 ok。

0.7.37 只有 `ok` / `receipts` / `missing_or_unapplied` 三个字段：参考写错、
事件还躺在 inbox 没 apply、--event 的 id 打错，三种都是 `ok:false` 加一对空数组，
退出码又都是 1。人看到的是「失败了」，却不知道该补记一条、该 apply，还是 id 拼错。
这里钉住新增的 `explain`：每种情况都指向下一步该跑哪条命令，而原有字段不动。
"""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


REFERENCE = "2026-12-31 本机对话"


class ReviewExplainsTests(unittest.TestCase):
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
                }
            ),
            encoding="utf-8",
        )
        self.run_cli(
            "project",
            "--id", "example-product",
            "--name", "合成项目",
            "--intent", "review 说明契约验证",
            "--expected-revision", "0",
        )

    def tearDown(self) -> None:
        self.directory.cleanup()

    def run_cli(self, *arguments: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [
                sys.executable,
                "-B",
                "-X",
                "utf8",
                str(self.script),
                "--root",
                str(self.root),
                *arguments,
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

    def review(self, *arguments: str) -> tuple[int, dict]:
        run = self.run_cli("review", *arguments)
        return run.returncode, json.loads(run.stdout)

    def write(self, name: str, payload: dict) -> Path:
        path = self.root / name
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return path

    def record_one(self) -> str:
        """走真路径记一条：record 只进 inbox，不 apply。"""
        run = self.run_cli("record", "--example")
        self.assertEqual(run.returncode, 0, run.stderr)
        event = json.loads(run.stdout)
        event["source"]["reference"] = REFERENCE
        saved = self.run_cli("record", "--input", str(self.write("inbox.json", event)))
        self.assertEqual(saved.returncode, 0, saved.stderr)
        return json.loads(saved.stdout)["event_id"]

    def revision(self) -> int:
        return json.loads((self.root / "data/state.json").read_text())["revision"]

    def apply_one(self, event_id: str) -> subprocess.CompletedProcess:
        return self.run_cli(
            "apply", "--event", event_id, "--expected-revision", str(self.revision())
        )

    def test_empty_library_says_record_first(self) -> None:
        code, result = self.review("--reference", REFERENCE)
        self.assertEqual(code, 1)
        self.assertFalse(result["ok"])
        self.assertEqual(result["receipts"], [])
        self.assertEqual(result["missing_or_unapplied"], [])
        self.assertIn("还没有任何事件", result["explain"])
        self.assertIn("intent record", result["explain"])

    def test_required_event_on_empty_library_names_the_id(self) -> None:
        code, result = self.review("--reference", REFERENCE, "--event", "e-missing")
        self.assertEqual(code, 1)
        self.assertIn("e-missing", result["explain"])
        self.assertIn("没有任何事件", result["explain"])
        self.assertIn("不带 --event", result["explain"])

    def test_inbox_only_event_says_apply(self) -> None:
        event_id = self.record_one()
        code, result = self.review("--reference", REFERENCE)
        self.assertEqual(code, 1)
        self.assertFalse(result["ok"])
        self.assertFalse(result["receipts"][0]["applied"])
        self.assertIn(event_id, result["explain"])
        self.assertIn("intent apply --event", result["explain"])

    def test_after_apply_it_is_ok_and_still_explains(self) -> None:
        event_id = self.record_one()
        applied = self.apply_one(event_id)
        self.assertEqual(applied.returncode, 0, applied.stderr)
        code, result = self.review("--reference", REFERENCE)
        self.assertEqual(code, 0)
        self.assertTrue(result["ok"])
        self.assertIn("都已进判断库", result["explain"])

    def test_typo_event_id_is_called_out_as_not_in_library(self) -> None:
        event_id = self.record_one()
        self.assertEqual(self.apply_one(event_id).returncode, 0)
        code, result = self.review("--reference", REFERENCE, "--event", "e-typo")
        self.assertEqual(code, 1)
        self.assertIn("e-typo", result["explain"])
        self.assertIn("库里没有这些事件", result["explain"])

    def test_wrong_reference_with_events_elsewhere_says_nothing_recorded(self) -> None:
        self.record_one()
        code, result = self.review("--reference", "2026-12-30 另一段对话")
        self.assertEqual(code, 1)
        self.assertEqual(result["receipts"], [])
        self.assertIn("2026-12-30 另一段对话", result["explain"])
        self.assertIn("还没有任何事件", result["explain"])

    def test_explain_is_always_a_string_and_receipts_shape_is_kept(self) -> None:
        event_id = self.record_one()
        _code, result = self.review("--reference", REFERENCE)
        self.assertIsInstance(result["explain"], str)
        self.assertTrue(result["explain"])
        self.assertEqual(
            set(result["receipts"][0]),
            {"event_id", "kind", "scope", "project_id", "status", "applied"},
        )
        self.assertEqual({item["event_id"] for item in result["receipts"]}, {event_id})


if __name__ == "__main__":
    unittest.main()
