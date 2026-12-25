"""已提交的基准表格和现跑出来的对不对得上。

`evals/bench/APPLICABILITY.md` 里那几个百分比是对外说的数字。改了岗位卡不重跑，
文件不会自己变，也不会有任何测试因此变红——这个测试就补这一个洞。

这个文件是「生成的块 + 手写的说明」混在一起：表格、敏感性、漏在哪三段由
`applicability_bench.py` 生成，段与段之间可以有人写的注。所以这里只要求
**生成的每一块原样出现**，不要求整份文件逐字等于生成结果。

重跑：python -X utf8 evals/applicability_bench.py --markdown evals/bench/APPLICABILITY.md
"""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPORT = HERE / "bench" / "APPLICABILITY.md"


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class BenchReportTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        bench = load("applicability_bench", HERE / "applicability_bench.py")
        roles = bench.load_roles(bench.DATASET)
        summary = bench.run(roles)
        cls.blocks = [
            ("头条", bench.report_headline(roles, summary)),
            ("三臂那张表", bench.render(summary)),
            ("敏感性两行", bench.render_sensitivity(summary)),
            ("参考实现漏在哪", bench.render_failures(summary)),
        ]
        cls.committed = REPORT.read_text(encoding="utf-8")

    def test_generated_blocks_are_in_the_committed_table(self):
        for name, block in self.blocks:
            if block.strip() in self.committed:
                continue
            first = block.strip().splitlines()[0]
            hint = (
                "跑 python -X utf8 evals/applicability_bench.py "
                "--markdown evals/bench/APPLICABILITY.md 重新生成"
            )
            self.fail(
                f"evals/bench/APPLICABILITY.md 里的「{name}」和现跑的结果不一致。"
                f"现跑这一块的第一行是「{first}」，文件里没有这一行。{hint}"
            )


if __name__ == "__main__":
    unittest.main()
