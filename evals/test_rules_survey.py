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

    # --- 数字在哪里被引用，就在哪里钉住 -------------------------------------
    #
    # 上面那条只盯 README.md。可这两页笔记在结尾都写着「任何一处引用的总数和
    # 数据对不上，构建就红」，而 docs/action.md 与两页笔记里的表格并不受它保护：
    # 改完语料重跑，README 会红，这两处会安静地留着旧数字。这里把公开页面上的
    # 每个数字都拆出来跟 rows.json 现算对一遍，让那句话成立。

    def _totals(self):
        """从 rows.json 现算，页面上该出现的每个数都从这里出，不从文案里抠。"""
        bullet_rows = [row["bullets"] for row in self.rows]
        sentence_rows = [row["sentences"] for row in self.rows]

        def one(rows_, key, share_of=None):
            total = sum(item["rules"] for item in rows_)
            count = sum(item[key] for item in rows_)
            base = total if share_of is None else sum(item[share_of] for item in rows_)
            return count, round(100.0 * count / base, 1)

        return {
            "repositories": len({row["repo"] for row in self.rows}),
            "files": len(self.rows),
            "empty_files": sum(1 for item in bullet_rows if item["rules"] == 0),
            "bullets": {
                "rules": sum(item["rules"] for item in bullet_rows),
                "with_condition": one(bullet_rows, "with_condition"),
                "with_exception": one(bullet_rows, "with_exception"),
                "with_reason": one(bullet_rows, "with_reason"),
                "with_limit": one(bullet_rows, "with_limit"),
                "limit_with_exception": one(bullet_rows, "limit_with_exception", "with_limit"),
            },
            "sentences": {
                "rules": sum(item["rules"] for item in sentence_rows),
                "with_condition": one(sentence_rows, "with_condition"),
                "with_exception": one(sentence_rows, "with_exception"),
                "with_reason": one(sentence_rows, "with_reason"),
                "with_limit": one(sentence_rows, "with_limit"),
                "limit_with_exception": one(sentence_rows, "limit_with_exception", "with_limit"),
            },
        }

    def test_the_note_pages_quote_the_same_totals(self):
        """两页笔记的表格与开头那句话，逐格对 rows.json。"""
        totals = self._totals()
        pages = (
            ("note-rules-that-say-unless.html", "zh", {"列表项": "bullets", "句子": "sentences"}),
            ("note-rules-that-say-unless.en.html", "en", {"bullets": "bullets", "sentences": "sentences"}),
        )
        for name, lang, units in pages:
            with open(os.path.join(HERE, os.pardir, "docs", name), encoding="utf-8") as handle:
                page = handle.read()
            if lang == "zh":
                self.assertIn(
                    "我量了 %d 个仓库的 %d 个规则文件"
                    % (totals["repositories"], totals["files"]),
                    page,
                    "笔记开头那句话的仓库数/文件数跟 rows.json 不一致",
                )
            else:
                self.assertIn(
                    "I measured %d rule files from %d repositories"
                    % (totals["files"], totals["repositories"]),
                    page,
                    "英文笔记开头那句话的仓库数/文件数跟 rows.json 不一致",
                )
            for label, unit in units.items():
                match = re.search(r"<tr><td>%s</td>(.*?)</tr>" % re.escape(label), page, re.S)
                self.assertIsNotNone(match, "%s 里没有「%s」那一行" % (name, label))
                cells = re.findall(r"<td>([^<]*)</td>", match.group(1))
                expected = totals[unit]
                self.assertTrue(cells, "%s 的「%s」行没有单元格" % (name, label))
                self.assertEqual(
                    self._number(cells[0]), expected["rules"], "%s 的「%s」总数" % (name, label)
                )
                for cell, key in zip(
                    cells[1:],
                    ("with_condition", "with_exception", "with_reason",
                     "with_limit", "limit_with_exception"),
                ):
                    self.assertEqual(
                        self._number(cell), expected[key][0],
                        "%s 的「%s」/%s 条数" % (name, label, key),
                    )
                    self.assertAlmostEqual(
                        self._share(cell), expected[key][1], delta=0.05,
                        msg="%s 的「%s」/%s 百分比" % (name, label, key),
                    )
            self.assertIn(
                "%d 个文件里有 %d 个一条可数的规则都没有" % (totals["files"], totals["empty_files"])
                if lang == "zh"
                else "%d of the %d files contain no countable rule" % (totals["empty_files"], totals["files"]),
                page,
                "两页笔记都要说清有多少文件一条可数的规则都没有",
            )

    def test_the_rule_writing_guide_quotes_the_same_totals(self):
        """`docs/action.md` 那句「量过 N 个仓库的 M 个规则文件」也不能自己漂。"""
        totals = self._totals()
        with open(os.path.join(HERE, os.pardir, "docs", "action.md"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn(
            "量过 %d 个仓库的 %d 个规则文件" % (totals["repositories"], totals["files"]),
            text,
            "docs/action.md 的仓库数/文件数跟 rows.json 不一致（167 个仓库、228 个文件）",
        )
        self.assertIn(
            "%s%% 的规则写了适用条件" % totals["bullets"]["with_condition"][1], text
        )
        self.assertIn(
            "%s%% 写了失效边界" % totals["bullets"]["with_exception"][1], text
        )

    @staticmethod
    def _number(cell):
        """`7,079`、`1,854 (26.2%)` 里的第一个整数。"""
        digits = re.search(r"([\d,]+)", cell)
        assert digits, cell
        return int(digits.group(1).replace(",", ""))

    @staticmethod
    def _share(cell):
        """括号里的百分比；没有括号就说明这格不该有百分比。"""
        found = re.search(r"[(（]([\d.]+)%[)）]", cell)
        assert found, cell
        return float(found.group(1))


if __name__ == "__main__":
    unittest.main()
