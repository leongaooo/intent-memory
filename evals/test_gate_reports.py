"""门禁报告的结构检查：贴着 run 链接和 summary 原文，缺哪项 CI 直接说。

和 testing/reports 的区别：那边检查“装上没装上”，这边检查“你的仓库里跑了一次，
结果是什么”。所以必须有 run 链接，必须有 next-action，必须原样贴 summary。
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

TESTING = Path(__file__).resolve().parents[1] / "testing"
REPORTS = TESTING / "gate-reports"
BREAKS = TESTING / "break-cases"
REQUIRED_FIELDS = ("用的哪一版", "run 链接", "库", "检查的那句话")
BREAK_FIELDS = ("用的哪一版", "复现方式", "检查的那句话", "预期撞上的判断", "实际 next-action")
NAME_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}-[a-z0-9-]+-[a-z0-9._-]+\.md$")
RUN_LINK = re.compile(r"https://github\.com/\S+/actions/runs/\d+")
LOCAL_REPRO = re.compile(r"\.launch/action-test\.py|intent check|intent assess|intent gate")


def report_files() -> list[Path]:
    return sorted(p for p in REPORTS.glob("*.md") if p.name not in ("TEMPLATE.md", "README.md"))


def break_files() -> list[Path]:
    return sorted(p for p in BREAKS.glob("*.md") if p.name not in ("TEMPLATE.md", "README.md"))


class GateReportShapeTest(unittest.TestCase):
    def test_reports_exist(self) -> None:
        self.assertTrue(report_files(), "testing/gate-reports 至少得有一份真报告")

    def test_file_name_carries_date_and_owner(self) -> None:
        for path in report_files():
            with self.subTest(path.name):
                self.assertRegex(path.name, NAME_PATTERN)

    def test_each_report_has_h1_and_fields(self) -> None:
        for path in report_files():
            text = path.read_text(encoding="utf-8")
            with self.subTest(path.name):
                self.assertRegex(text.splitlines()[0], r"^# \S")
                for field in REQUIRED_FIELDS:
                    self.assertIn(f"- {field}：", text, f"缺字段：{field}")

    def test_each_report_points_at_a_run_and_quotes_the_summary(self) -> None:
        for path in report_files():
            text = path.read_text(encoding="utf-8")
            with self.subTest(path.name):
                self.assertRegex(text, RUN_LINK, "得有一个 actions/runs/<id> 链接")
                self.assertIn("next-action", text, "得写实际 next-action")
                block = text.split("## summary 原样贴", 1)[-1]
                self.assertIn("```", block, "得有一块原样贴的 summary")

    def test_template_covers_same_fields(self) -> None:
        text = (REPORTS / "TEMPLATE.md").read_text(encoding="utf-8")
        for field in REQUIRED_FIELDS:
            self.assertIn(f"- {field}：", text, f"模板缺字段：{field}")
        self.assertIn("https://github.com/<you>/<repo>/actions/runs/123456", text)


class BreakCaseShapeTest(unittest.TestCase):
    """漏判报告：本该红却绿的那一类。格式和门禁报告同源，但复现方式可以是本地命令。"""

    def test_files_exist(self) -> None:
        self.assertTrue(break_files(), "testing/break-cases 至少得有一份真报告")

    def test_file_name_carries_date_and_owner(self) -> None:
        for path in break_files():
            with self.subTest(path.name):
                self.assertRegex(path.name, NAME_PATTERN)

    def test_each_case_has_h1_and_fields(self) -> None:
        for path in break_files():
            text = path.read_text(encoding="utf-8")
            with self.subTest(path.name):
                self.assertRegex(text.splitlines()[0], r"^# \S")
                for field in BREAK_FIELDS:
                    self.assertIn(f"- {field}：", text, f"缺字段：{field}")

    def test_each_case_is_reproducible_and_quotes_the_output(self) -> None:
        for path in break_files():
            text = path.read_text(encoding="utf-8")
            with self.subTest(path.name):
                self.assertTrue(
                    RUN_LINK.search(text) or LOCAL_REPRO.search(text),
                    "得给 run 链接或本地复现命令",
                )
                self.assertIn("next-action", text, "得写实际 next-action")
                block = text.split("## summary 原样贴", 1)[-1]
                self.assertIn("```", block, "得有一块原样贴的 summary")

    def test_template_covers_same_fields(self) -> None:
        text = (BREAKS / "TEMPLATE.md").read_text(encoding="utf-8")
        for field in BREAK_FIELDS:
            self.assertIn(f"- {field}：", text, f"模板缺字段：{field}")
        self.assertIn("actions/runs/123456", text)


if __name__ == "__main__":
    unittest.main()
