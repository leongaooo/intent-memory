"""u13：`import apply` 的批量候选填不全时，报错不许点名命令行旗标。

`import apply` 只有两个旗标：`--input` 与 `--expected-revision`。批里某条候选
少了 `statement`、或把 `conditions` 写成一句话时，旧句子是「--statement 没给」
「至少要一条」「比如 --when "所有用户可见文案"」——照着去敲只会被回一句
unrecognized arguments，或者干脆敲了另一条命令（`learn --when`），改的还不是
同一份东西。

这一组钉三件事：

- 缺栏点那份候选文件里的 JSON 栏名（`import apply 的候选文件里的 "statement"`），
  下一步是「改那份候选文件、重新跑一次 import apply」；
- `conditions` / `exclusions` 写成一个字符串时，点栏名并给数组写法，不再说
  「可以给多次」（批量文件里给不了多次）；
- 空列表这类缺口给的例子也是 JSON 写法（`"conditions": [...]`），不是旗标。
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


def make_store(home: Path) -> Path:
    root = home / "store"
    run(["init"], root)
    run(["authorize", "--source", "探针", "--quote", "允许写库"], root)
    return root


def candidate(**overrides: object) -> dict:
    item = {
        "index": 1,
        "accept": True,
        "statement": "订单列表默认每页 50 条",
        "reason": "运营按 50 条核对过导出模板",
        "conditions": ["订单后台的列表页"],
        "exclusions": ["推荐位那种无限滚动的列表"],
        "status": "active",
        "source": "CLAUDE.md",
        "quote": "列表别超过 50 条",
    }
    item.update(overrides)
    return {key: value for key, value in item.items() if value is not None}


class ImportApplyBatchWordingTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.root = make_store(self.home)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def apply(self, *items: dict) -> subprocess.CompletedProcess:
        payload = {"scope": "global", "candidates": list(items)}
        path = self.home / "候选.json"
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
        return run(
            ["import", "apply", "--input", str(path), "--expected-revision", "0"],
            self.root,
        )

    def test_missing_statement_names_the_column_not_the_flag(self) -> None:
        result = self.apply(candidate(statement=None))
        self.assertEqual(result.returncode, 1, result.stderr)
        out = error_text(result)
        self.assertIn('import apply 的候选文件里的 "statement" 没给', out)
        self.assertIn("import apply", out)
        self.assertNotIn("--statement", out)
        self.assertIn("第 1 条", out)

    def test_conditions_as_text_names_the_column(self) -> None:
        result = self.apply(candidate(conditions="订单后台的列表页"))
        self.assertEqual(result.returncode, 1, result.stderr)
        out = error_text(result)
        self.assertIn('"conditions" 给的是一个字符串', out)
        self.assertIn('写成 ["第一句", "第二句"]', out)
        self.assertNotIn("--when", out)
        self.assertNotIn("可以给多次", out)

    def test_empty_exclusion_list_example_is_json_not_a_flag(self) -> None:
        result = self.apply(candidate(exclusions=[]))
        self.assertEqual(result.returncode, 1, result.stderr)
        out = error_text(result)
        self.assertIn("exclusions 是空列表", out)
        self.assertIn('"exclusions": ["代码标识符、日志键名"]', out)
        self.assertNotIn("--except", out)
        self.assertNotIn("--when", out)

    def test_flag_paths_still_name_flags(self) -> None:
        # 对照组：命令行这条路上本来就该点旗标，改批量那条路不许带坏这条。
        result = run(
            [
                "learn",
                "--statement", "报错里不出现 Python 的名字",
                "--when", "面向使用者的输出",
                "--except", "调试日志内部可以带 traceback",
                "--quote", "别给我看 traceback",
                "--scope", "global",
            ],
            self.root,
        )
        self.assertEqual(result.returncode, 1, result.stderr)
        out = error_text(result)
        self.assertIn("--reason（为什么这么定）", out)


if __name__ == "__main__":
    unittest.main()
