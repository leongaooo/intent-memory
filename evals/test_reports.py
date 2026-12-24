"""内测报告的结构检查：谁开 PR 都得凑齐这几项，CI 直接指缺哪行。"""

from __future__ import annotations

from pathlib import Path
import re
import unittest

REPORTS = Path(__file__).resolve().parents[1] / "testing" / "reports"
REQUIRED_FIELDS = ("版本", "系统", "Python", "安装", "宿主")
NAME_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}-[a-z0-9]+-[a-z0-9._-]+\.md$")


def report_files() -> list[Path]:
    return sorted(p for p in REPORTS.glob("*.md") if p.name != "TEMPLATE.md")


class ReportShapeTest(unittest.TestCase):
    def test_reports_exist(self) -> None:
        self.assertTrue(report_files(), "testing/reports 至少得有一份真报告")

    def test_file_name_carries_date_and_platform(self) -> None:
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

    def test_each_report_quotes_a_verbatim_block(self) -> None:
        for path in report_files():
            text = path.read_text(encoding="utf-8")
            with self.subTest(path.name):
                self.assertIn("## intent check", text)
                block = text.split("## intent check", 1)[1]
                self.assertIn("```", block, "得有一块原样输出")
                self.assertIn("结论", text)

    def test_readme_table_names_the_same_fields(self) -> None:
        """README 的字段表要跟模板用同一批字段名，否则照着表写就会被 CI 判缺项。"""
        text = (REPORTS.parent / "README.md").read_text(encoding="utf-8")
        for field in REQUIRED_FIELDS:
            self.assertIn(f"| {field} |", text, f"README 字段表缺：{field}")

    def test_template_covers_same_fields(self) -> None:
        text = (REPORTS / "TEMPLATE.md").read_text(encoding="utf-8")
        for field in REQUIRED_FIELDS:
            self.assertIn(f"- {field}：", text, f"模板缺字段：{field}")


if __name__ == "__main__":
    unittest.main()
