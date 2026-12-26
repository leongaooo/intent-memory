"""已知漏判台：记录里的状态必须和现在跑出来的一致。

红的时候不是「测试坏了」，是三种真事之一：
- 漏判被修好了 → 把这条升进 roles/ 的岗位套，从台上删掉；
- 该拦的拦不住了 → 回归，查最近改过的检索阈值；
- 用例写得不对（库路径、项目名） → 先修用例。
"""

from __future__ import annotations

import importlib.util
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, HERE / filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


g = load("gate_misses", "gate_misses.py")


class GateMissCaseShapeTest(unittest.TestCase):
    def test_cases_file_has_entries(self) -> None:
        self.assertTrue(g.CASES.exists(), "缺 evals/bench/gate-misses.json")
        self.assertTrue(g.load_cases(), "漏判台是空的，至少留一条真漏判")

    def test_each_case_is_complete(self) -> None:
        for case in g.load_cases():
            with self.subTest(case.get("id")):
                self.assertEqual(g.validate_case(case), [])

    def test_ids_are_unique(self) -> None:
        ids = [case.get("id") for case in g.load_cases()]
        self.assertEqual(len(ids), len(set(ids)), "用例 id 有重复")


class GateMissRuntimeTest(unittest.TestCase):
    def test_recorded_status_still_holds(self) -> None:
        rows = g.run()
        drift = [row for row in rows if not row["matched"]]
        if drift:
            self.fail(g.format_rows(rows))

    def test_json_mode_is_machine_readable(self) -> None:
        rows = g.run(g.load_cases()[:1])
        self.assertIn("rows", json.loads(json.dumps({"rows": rows})))


if __name__ == "__main__":
    unittest.main()
