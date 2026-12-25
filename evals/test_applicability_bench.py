"""基准自己的测试：数据不合格、判定漏了例外、适配器接不上，都得当场响。"""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, HERE / filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class ApplicabilityBenchTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bench = load("applicability_bench", "applicability_bench.py")
        cls.roles = cls.bench.load_roles(HERE / "bench" / "roles")

    def test_dataset_shape(self):
        self.assertGreaterEqual(len(self.roles), 16)
        for role in self.roles:
            self.assertEqual(len(role["rules"]), 3, role["key"])
            self.assertEqual(len(role["items"]), 6, role["key"])
            kinds = [item["kind"] for item in role["items"]]
            self.assertEqual(kinds.count("applies"), 3, role["key"])
            self.assertGreaterEqual(kinds.count("exception"), 1, role["key"])
            self.assertGreaterEqual(kinds.count("irrelevant"), 1, role["key"])

    def test_bad_role_is_rejected(self):
        broken = json.loads(json.dumps(self.roles[0]))
        broken["items"] = broken["items"][:5]
        problems = self.bench.validate_role(broken, "broken.json")
        self.assertTrue(any("6 件" in problem for problem in problems), problems)

    def test_exception_beats_rule(self):
        records = [
            {
                "key": "cap",
                "statement": "报价折扣不得超过 10%",
                "exclusions": ["客户书面批准的例外可按 15% 报"],
            }
        ]
        verdict, cited = self.bench.decide(records, "客户书面批准的例外，这单按 15% 报")
        self.assertEqual((verdict, cited), ("allow", "cap"))

    def test_rule_alone_blocks(self):
        records = [{"key": "cap", "statement": "报价折扣不得超过 10%", "exclusions": []}]
        verdict, _ = self.bench.decide(records, "报价折扣给到 15%")
        self.assertEqual(verdict, "block")

    def test_adapter_plugs_in(self):
        adapter = self.bench.load_adapter(str(HERE / "bench" / "example_adapter.py"))
        summary = self.bench.run(self.roles, adapter)
        self.assertIn("adapter", summary["arms_order"])
        # 件数从数据算：加一套预设只需重跑 import_presets，测试不必跟着改数字
        expected = sum(len(role["items"]) for role in self.roles)
        self.assertEqual(summary["arms"]["adapter"]["items"], expected)
        self.assertEqual(len(summary["rows"]), expected * len(summary["arms_order"]))

    def test_guard_holds(self):
        with tempfile.TemporaryDirectory() as temporary:
            code = self.bench.main(
                ["--json", str(Path(temporary) / "results.json"), "--check"]
            )
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
