"""u13：`intent apply` 读的那份 inbox 文件写坏时，不许点名这条命令没有的旗标。

`apply` 只收 `--event` 与 `--expected-revision`。它读的是
`data/inbox/ev-….json`，某一栏缺了、或把 `conditions` 写成一句话时，
以前的句子是「--statement 没给：……先看一份填满的样子：intent learn --example」——
照着去敲只会发现 `apply` 既没有 `--statement`，`learn --example` 也补不上
这份文件，来回来跑一趟。

这一组钉两件事：

- 文件缺栏：点那句文件 + JSON 栏名（`data/inbox/ev-….json 里的 "statement"`），
  下一步是「用编辑器补上、改完跑一次 intent check」，不再把人推给 `learn --example`。
- 文件里 `conditions` 写成一句话：点 `"conditions"`，不再说 `--when`。
- 对照组：命令行旗标那条路一个字不改，`learn` 少给 `--reason` 仍点 `--reason`。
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


def pending_event(home: Path) -> tuple[Path, str]:
    """建库、授权，再录一条还没落库的事件（`record` 只进 inbox，`apply` 才落库）。"""
    root = home / "store"
    run(["init"], root)
    run(["authorize", "--source", "探针", "--quote", "允许写库"], root)
    payload = home / "event.json"
    payload.write_text(json.dumps(EVENT, ensure_ascii=False), encoding="utf-8")
    done = run(["record", "--input", str(payload)], root)
    assert done.returncode == 0, done.stderr + done.stdout
    event_id = json.loads(done.stdout)["event_id"]
    return root, event_id


def rewrite_inbox(root: Path, event_id: str, edit) -> None:
    path = root / "data" / "inbox" / f"{event_id}.json"
    event = json.loads(path.read_text(encoding="utf-8"))
    edit(event)
    path.write_text(json.dumps(event, ensure_ascii=False), encoding="utf-8")


class ApplyLibraryWordingTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.home = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_missing_statement_points_at_inbox_file(self) -> None:
        root, event_id = pending_event(self.home)
        rewrite_inbox(root, event_id, lambda event: event.pop("statement"))
        message = error_text(
            run(["apply", "--event", event_id, "--expected-revision", "0"], root)
        )
        # 该点的：这份文件 + JSON 栏名，下一步是编辑器
        self.assertIn(f'data/inbox/{event_id}.json 里的 "statement" 没给', message)
        self.assertIn("用编辑器补上", message)
        self.assertIn("intent check", message)
        # 不该点的：apply 没有这个旗标，也不该把人推给 learn --example
        self.assertNotIn("--statement", message)
        self.assertNotIn("learn --example", message)

    def test_conditions_as_string_points_at_json_field(self) -> None:
        root, event_id = pending_event(self.home)
        rewrite_inbox(
            root, event_id, lambda event: event.update({"conditions": "订单导出模板按 50 条设计"})
        )
        message = error_text(
            run(["apply", "--event", event_id, "--expected-revision", "0"], root)
        )
        self.assertIn(f'data/inbox/{event_id}.json 里的 "conditions"', message)
        self.assertIn("给的是一个字符串", message)
        self.assertIn('["第一句", "第二句"]', message)
        # 命令行才有的说法，改文件的人给不上
        self.assertNotIn("--when", message)
        self.assertNotIn("可以给多次", message)

    def test_flag_path_untouched(self) -> None:
        root = self.home / "store"
        run(["init"], root)
        run(["authorize", "--source", "探针", "--quote", "允许写库"], root)
        message = error_text(
            run(
                [
                    "learn",
                    "--statement", "报错里不出现 Python 的名字",
                    "--when", "面向使用者的输出",
                    "--except", "调试日志内部可以带 traceback",
                    "--quote", "别给我看 traceback",
                    "--scope", "global",
                ],
                root,
            )
        )
        # 对照：命令行这条路照旧点名旗标
        self.assertIn("--reason", message)


if __name__ == "__main__":
    unittest.main()
