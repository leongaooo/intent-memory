"""The rules survey numbers are pinned to data, not to prose.

If someone re-runs the survey against newer commits, these totals move on purpose:
update README.md and this file in the same commit. What must never happen is
README.md quoting a share that rows.json no longer supports.
"""

import json
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SURVEY = os.path.join(HERE, "rules_survey")


def load(name):
    with open(os.path.join(SURVEY, name), encoding="utf-8") as handle:
        return json.load(handle)


class RulesSurveyTest(unittest.TestCase):
    def setUp(self):
        self.corpus = load("corpus.json")
        self.rows = load("rows.json")
        with open(os.path.join(SURVEY, "README.md"), encoding="utf-8") as handle:
            self.readme = handle.read()

    def test_every_file_is_pinned_to_a_commit(self):
        self.assertGreaterEqual(len(self.corpus), 200)
        keys = [(entry["repo"], entry["path"]) for entry in self.corpus]
        self.assertEqual(len(keys), len(set(keys)), "duplicate repo/path in corpus")
        for entry in self.corpus:
            self.assertRegex(entry["commit"], r"^[0-9a-f]{40}$", entry["repo"])
            self.assertIn(entry["path"], ("AGENTS.md", "CLAUDE.md"))

    def test_rows_cover_the_corpus_exactly(self):
        self.assertEqual(len(self.rows), len(self.corpus))
        self.assertEqual(
            {(row["repo"], row["path"], row["commit"]) for row in self.rows},
            {(entry["repo"], entry["path"], entry["commit"]) for entry in self.corpus},
        )

    def test_published_totals_match_the_rows(self):
        bullets = [row["bullets"] for row in self.rows]
        sentences = [row["sentences"] for row in self.rows]
        self.assertEqual(len({row["repo"] for row in self.rows}), 167)
        self.assertEqual(sum(item["rules"] for item in bullets), 7079)
        self.assertEqual(sum(item["with_condition"] for item in bullets), 1854)
        self.assertEqual(sum(item["with_exception"] for item in bullets), 251)
        self.assertEqual(sum(item["with_reason"] for item in bullets), 134)
        self.assertEqual(sum(item["with_limit"] for item in bullets), 173)
        self.assertEqual(sum(item["limit_with_exception"] for item in bullets), 15)
        self.assertEqual(sum(item["with_exception_broad"] for item in bullets), 115)
        self.assertEqual(sum(item["rules"] for item in sentences), 19806)
        self.assertEqual(sum(item["with_exception"] for item in sentences), 424)
        self.assertEqual(sum(item["with_condition"] for item in sentences), 3813)
        empty = sum(1 for item in bullets if item["rules"] == 0)
        self.assertEqual(empty, 52)

    def test_readme_quotes_the_same_totals(self):
        for phrase in ("228 root rule files", "167\nrepositories", "7 079",
                       "251 (3.5%)", "424 (2.1%)", "366 / 7 079", "5.2%"):
            self.assertIn(phrase.replace("\n", " "), self.readme.replace("\n", " "), phrase)

    def test_readme_does_not_claim_a_wider_result_than_the_data(self):
        total = sum(item["rules"] for item in (row["bullets"] for row in self.rows))
        narrow = sum(row["bullets"]["with_exception"] for row in self.rows)
        broad = sum(row["bullets"]["with_exception_broad"] for row in self.rows)
        claimed = re.findall(r"(\d+) / 7 079 = \*\*([\d.]+)%\*\*", self.readme)
        self.assertEqual(len(claimed), 1)
        self.assertEqual(int(claimed[0][0]), narrow + broad)
        self.assertAlmostEqual(float(claimed[0][1]), 100.0 * (narrow + broad) / total, delta=0.1)
        self.assertLess(narrow, total)


    def test_the_rule_writing_guide_points_at_this_data(self):
        guide = os.path.join(HERE, os.pardir, "docs", "action.md")
        with open(guide, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("note-rules-that-say-unless.html", text)
        section = text.split("## 边界怎么写", 1)[-1].split("## CI 里踩过的坑", 1)[0]
        for field in ("条件：", "例外：", "因为："):
            self.assertIn(field, section)


if __name__ == "__main__":
    unittest.main()
