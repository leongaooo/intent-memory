"""u15：`learn` 顺带扫到自己库里那份坏文件时，要点文件名，别怪这次敲的命令。

`learn` 落库前会把 `data/inbox/*.json` 扫一遍，想复用同内容的事件。这个循环里
以前是裸 `validate_event(existing)`：只要库里**任何一份**文件少了 `statement`，
一条完全没问题的 `learn` 也会被回「--statement 没给：……先看一份填满的样子：
intent learn --example」——人回头看自己的命令行，那一格明明给了，会去改一条
根本没有错的地方。该点的是那份坏掉的文件（`data/inbox/ev-….json 里的 "statement"`），
下一步是「用编辑器补上、改完跑一次 intent check」。

这一组钉两件事：坏文件时点文件、命令行缺栏仍点旗标（对照组，防改错路）。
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

PENDING = {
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
    raw = (result.stderr or "") + (result.stdout or "")
    try:
        return json.loads(raw.splitlines()[0])["error"]
    except (ValueError, KeyError, IndexError):
        return raw


NEW_LEARN = [
    "learn",
    "--statement", "提交前先跑全量用例",
    "--reason", "本机曾被 CI 红挡住",
    "--when", "改动产品代码时",
    "--except", "只改文档",
    "--scope", "global",
    "--quote", "提交前先跑全量用例",
]


def store_with_broken_inbox(home: Path) -> tuple[Path, str]:
    """建库、授权，录一条还没落库的事件，再把它的 `statement` 拿掉。"""
    root = home / "store"
    run(["init"], root)
    run(["authorize", "--source", "探针", "--quote", "允许写库"], root)
    payload = home / "event.json"
    payload.write_text(json.dumps(PENDING, ensure_ascii=False), encoding="utf-8")
    done = run(["record", "--input", str(payload)], root)
    assert done.returncode == 0, done.stderr + done.stdout
    event_id = json.loads(done.stdout)["event_id"]
    path = root / "data" / "inbox" / f"{event_id}.json"
    event = json.loads(path.read_text(encoding="utf-8"))
    event.pop("statement")
    path.write_text(json.dumps(event, ensure_ascii=False), encoding="utf-8")
    return root, event_id


class LearnScansInboxWordingTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.home = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_broken_file_in_inbox_points_at_that_file(self) -> None:
        root, event_id = store_with_broken_inbox(self.home)
        message = error_text(run(NEW_LEARN, root))
        self.assertIn(f'data/inbox/{event_id}.json 里的 "statement" 没给', message)
        self.assertIn("用编辑器补上", message)
        self.assertIn("intent check", message)
        # 这次敲的命令里 --statement 给了，不许再怪它
        self.assertNotIn("--statement", message)

    def test_flag_path_untouched(self) -> None:
        root = self.home / "store"
        run(["init"], root)
        run(["authorize", "--source", "探针", "--quote", "允许写库"], root)
        args = [arg for arg in NEW_LEARN if arg != "--reason"]
        index = args.index("本机曾被 CI 红挡住")
        del args[index]
        message = error_text(run(args, root))
        # 对照：命令行这条路照旧点旗标
        self.assertIn("--reason", message)


if __name__ == "__main__":
    unittest.main()
