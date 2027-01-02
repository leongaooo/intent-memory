"""`--input` 的 JSON 把一栏写成近义词时，要把他写的那个键名念出来。

真 CLI 实测（本机，空库 `init` 之后）——这份 JSON 里 `conditions` 写成了 `when`：

    {"kind":"preference","scope":"project","project_id":"probe","statement":"…",
     "reason":"…","when":"x","status":"active"}

    > intent learn --input that.json
    {"error": "--input 的 JSON 里 \"conditions\" 没给：什么情况下成立，至少要一条。
      例：\"conditions\": [\"第一句\", \"第二句\"]"}

他明明写了「什么情况下成立」，只是键名叫 `when`；照这句去补，补的还是同一个意思，
回头还是同一条错。`exclusions` 写成 `except`、`statement` 写成 `text` 一样。

这里钉住：
1. 这类近义词键被念出来，并指明该改叫哪一栏，且明说「值不用动」；
2. 没写近义词时一个字都不加（对照）；
3. 只对 `--input` 这条路加——命令行旗标那条路本来就会点名旗标。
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


def run(args: list[str], home: Path, cwd: Path):
    env = dict(os.environ)
    env["INTENT_HOME"] = str(home)
    env["PYTHONUTF8"] = "1"
    env.pop("INTENT_NO_TIPS", None)
    return subprocess.run(
        [sys.executable, "-X", "utf8", str(SCRIPT), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        cwd=str(cwd),
        timeout=180,
    )


class NearMissKeyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="near-miss-key-")
        self.home = Path(self.temporary.name) / "store"
        self.cwd = Path(self.temporary.name)
        self.assertEqual(run(["init"], self.home, self.cwd).returncode, 0)
        self.assertEqual(
            run(
                ["authorize", "--source", "合成本地", "--quote", "允许写库"],
                self.home,
                self.cwd,
            ).returncode,
            0,
        )
        self.assertEqual(
            run(
                ["project", "--name", "probe", "--id", "probe",
                 "--intent", "探针项目", "--workspace", str(self.cwd)],
                self.home,
                self.cwd,
            ).returncode,
            0,
        )

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def learn(self, payload: dict):
        path = Path(self.temporary.name) / "event.json"
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return run(["learn", "--input", str(path)], self.home, self.cwd)

    def error_text(self, done) -> str:
        """stderr 是一份 JSON，报错正文在 error 字段里（别拿转义过的原串做断言）。"""
        payload = json.loads(done.stderr.strip())
        return payload["error"]

    def base(self) -> dict:
        return {
            "kind": "preference",
            "scope": "project",
            "project_id": "probe",
            "statement": "提交信息用中文",
            "reason": "团队都要读",
            "conditions": ["单人仓库也照写"],
            "exclusions": ["外部仓库先问"],
            "source": {
                "type": "explicit_user",
                "reference": "合成本地",
                "quote": "提交就用中文",
            },
            "status": "active",
        }

    def test_conditions_written_as_when_is_named_back(self) -> None:
        payload = self.base()
        payload["when"] = ["单人仓库也照写"]
        payload.pop("conditions")
        done = self.learn(payload)
        self.assertEqual(done.returncode, 1)
        text = self.error_text(done)
        self.assertIn('"when"', text)
        self.assertIn('"conditions"', text)
        self.assertIn("值不用动", text)

    def test_exclusions_written_as_except_is_named_back(self) -> None:
        payload = self.base()
        payload["except"] = ["外部仓库先问"]
        payload.pop("exclusions")
        done = self.learn(payload)
        self.assertEqual(done.returncode, 1)
        text = self.error_text(done)
        self.assertIn('"except"', text)
        self.assertIn('"exclusions"', text)

    def test_statement_written_as_text_is_named_back(self) -> None:
        payload = self.base()
        payload["text"] = "提交信息用中文"
        payload.pop("statement")
        done = self.learn(payload)
        self.assertEqual(done.returncode, 1)
        text = self.error_text(done)
        self.assertIn('"text"', text)
        self.assertIn('"statement"', text)

    def test_reason_written_as_why_is_named_back(self) -> None:
        payload = self.base()
        payload["why"] = "团队都要读"
        payload.pop("reason")
        done = self.learn(payload)
        self.assertEqual(done.returncode, 1)
        text = self.error_text(done)
        self.assertIn('"why"', text)
        self.assertIn('"reason"', text)

    def test_no_lookalike_keeps_the_plain_sentence(self) -> None:
        """没写近义词：不许凭空捏一个键名出来。"""
        payload = self.base()
        payload.pop("conditions")
        done = self.learn(payload)
        self.assertEqual(done.returncode, 1)
        text = self.error_text(done)
        self.assertIn('"conditions" 没给', text)
        self.assertNotIn("这一栏的名字是", text)
        self.assertNotIn("值不用动", text)


if __name__ == "__main__":
    unittest.main()
