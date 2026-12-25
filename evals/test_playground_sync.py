"""体验页的数据有没有跟着预设走。

`docs/playground.data.json` 是生成出来的：加了预设不重生成，页面就还是旧的那几套，
而生成器不会因此报错。这个测试把「数据必须等于现生成」变成一条命令。

只比数据层（跳过随机 id），不比 CSS——页面上的手调样式不影响数据一致性。
重生成页面前先 diff：`playground_lab.py --output docs/playground.html` 会整页覆盖，
手调过的 CSS 会被顶掉。
"""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "docs" / "playground.data.json"


def load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, HERE / filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def without_ids(value):
    """生成器给每条事件配了随机 id，逐字比会永远不等。"""
    if isinstance(value, dict):
        return {k: without_ids(v) for k, v in value.items() if k != "id"}
    if isinstance(value, list):
        return [without_ids(item) for item in value]
    return value


class PlaygroundDataTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lab = load("playground_lab", "playground_lab.py")

    def test_data_matches_a_fresh_generation(self):
        with tempfile.TemporaryDirectory() as temporary:
            out = Path(temporary) / "fresh.json"
            argv, sys.argv = sys.argv, [
                "playground_lab.py",
                "--output",
                str(Path(temporary) / "fresh.html"),
                "--json",
                str(out),
            ]
            try:
                self.lab.main()
            finally:
                sys.argv = argv
            fresh = json.loads(out.read_text(encoding="utf-8"))
        committed = json.loads(DATA.read_text(encoding="utf-8"))
        self.assertEqual(
            sorted(fresh["scenarios"]),
            sorted(scenario["key"] for scenario in self.lab.SCENARIOS),
            "生成出来的套数和 SCENARIOS 不一致",
        )
        self.assertEqual(
            sorted(committed["scenarios"]),
            sorted(fresh["scenarios"]),
            "页面数据缺套：加了预设就要重生成 docs/playground.data.json",
        )
        self.assertEqual(
            without_ids(committed),
            without_ids(fresh),
            "docs/playground.data.json 和现生成的不一致：加了预设就要重生成（先 diff，别直接覆盖手调过的页面）",
        )


if __name__ == "__main__":
    unittest.main()
