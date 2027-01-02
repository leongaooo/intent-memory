"""u14：`intent assess` 只收 `--input`，缺栏时不许点名这命令没有的旗标与示例命令。

`assess` 的用法只有 `--input`（可选 `--limit`），没有 `--statement`、
`--when`、`--except`，也没有 `--example`。以前的句子是
「--statement 没给：……先看一份填满的样子：intent learn --example」，
`conditions` 写成一句话时还会说「--input 的 JSON 里写成 [...]；命令行里就给两次 --when」——
照着敲只会被回一句 `unrecognized arguments`，来回来跑一趟。

这一组钉两件事：

- 缺 `statement`：点 `--input 的 JSON 里 "statement"`，示例指到真能打出 JSON 的
  `intent record --example`，不再说 `--statement`、不再说 `intent assess --example`。
- `conditions` 写成一句话：点 `"conditions"`，只说 JSON 写法，不说「命令行里给两次 --when」。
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

EVENT = {
    "kind": "preference",
    "scope": "global",
    "statement": "订单列表默认每页 50 条",
    "reason": "运营按 50 条核对过导出模板",
    "conditions": ["订单导出模板按 50 条设计"],
    "exclusions": ["移动端列表不受此条约束"],
    "source": {
        "type": "explicit_user",
        "reference": "2027-01-02 巡检探针",
        "quote": "订单列表默认每页 50 条",
    },
    "status": "active",
}


def run(args: list[str], home: Path) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["INTENT_HOME"] = str(home)
    env["PYTHONUTF8"] = "1"
    home.mkdir(parents=True, exist_ok=True)
    return subprocess.run(
        [sys.executable, "-X", "utf8", str(SCRIPT), *args],
        capture_output=True,
        text=True,
        cwd=str(home),
        env=env,
    )


def error_text(result: subprocess.CompletedProcess) -> str:
    """报错在 stderr，成功结果才走 stdout；这里读 stderr 里的那一句。"""
    raw = (result.stderr or "") + (result.stdout or "")
    try:
        return json.loads(raw.splitlines()[0])["error"]
    except (ValueError, KeyError, IndexError):
        return raw


def assess_with(home: Path, edit) -> str:
    """把事件写成一份 --input 文件、改坏一处，再让 assess 去读它。"""
    root = home / "store"
    run(["init"], root)
    run(["authorize", "--source", "探针", "--quote", "允许写库"], root)
    event = dict(EVENT)
    edit(event)
    payload = home / "feedback.json"
    payload.write_text(json.dumps(event, ensure_ascii=False), encoding="utf-8")
    return error_text(run(["assess", "--input", str(payload)], root))


class AssessInputWordingTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.home = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_missing_statement_points_at_json_field(self) -> None:
        message = assess_with(self.home, lambda event: event.pop("statement"))
        self.assertIn('--input 的 JSON 里 "statement" 没给', message)
        # assess 没有 --example：示例要指到真能打出 JSON 的那条
        self.assertIn("intent record --example", message)
        self.assertNotIn("intent assess --example", message)
        self.assertNotIn("--statement", message)

    def test_conditions_as_string_keeps_to_json_wording(self) -> None:
        message = assess_with(
            self.home, lambda event: event.update({"conditions": "订单导出模板按 50 条设计"})
        )
        self.assertIn('--input 的 JSON 里 "conditions"', message)
        self.assertIn("给的是一个字符串", message)
        self.assertIn('["第一句", "第二句"]', message)
        # 命令行才有的说法，assess 给不上
        self.assertNotIn("--when", message)
        self.assertNotIn("可以给多次", message)


if __name__ == "__main__":
    unittest.main()
