"""基准数据有没有跟着预设走。

`evals/bench/roles/<key>.json` 是从 `playground_lab.py` 的预设机械导出的。
改了预设不重导出，基准就还在量旧句子——而导入脚本不会因此报错。

这个测试把「已提交的岗位卡 == 现在的预设」变成一条命令。
手写的岗位卡（不在预设里）不参与比对，允许留在 roles/ 里。
"""

from __future__ import annotations

import importlib.util
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
BENCH = HERE / "bench"
ROLES = BENCH / "roles"


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class RolesSyncTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.import_presets = load("import_presets", BENCH / "import_presets.py")
        cls.lab = cls.import_presets.load_lab()

    def test_committed_roles_match_the_presets(self):
        missing, stale = [], []
        for scenario in self.lab.SCENARIOS:
            key = scenario["key"]
            third = self.lab.THIRD.get(key)
            if third is None:
                continue
            expected = {
                "key": key,
                "role": scenario["role"],
                "title": scenario["project_name"],
                "provenance": {
                    "type": "preset",
                    "note": "由 evals/playground_lab.py 的预设导出，匿名改写，非逐字引语",
                },
                "rules": self.import_presets.rules_of(scenario),
                "items": self.import_presets.items_of(scenario, third),
            }
            path = ROLES / f"{key}.json"
            if not path.exists():
                missing.append(f"{key}.json")
                continue
            committed = json.loads(path.read_text(encoding="utf-8"))
            if committed != expected:
                stale.append(key)
        self.assertEqual(
            (missing, stale),
            ([], []),
            "基准数据和预设不一致：缺 "
            f"{missing or '无'}，过期 {stale or '无'}。跑 python -X utf8 "
            "evals/bench/import_presets.py 重导出，再看 APPLICABILITY.md 的数字要不要跟着更新",
        )


if __name__ == "__main__":
    unittest.main()
