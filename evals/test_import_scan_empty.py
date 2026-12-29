"""import scan 一条候选都没有时，要说清卡在哪一步，而不是一律说「没认出句子」。

真实撞到的场景：人在错的目录里跑 `intent import scan --from CLAUDE.md`，文件
根本不存在，输出 `missing: ["CLAUDE.md"]`，`next` 却写「这次没认出可沉淀的
句子：扫描只认明确的规则表述…」。照着那句话去改写的写法，改一百遍也不会变
绿，因为那个文件从头到尾没被读过。
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import tempfile
import unittest


SKILL_ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("intent", SKILL_ROOT / "scripts/intent.py")
intent = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(intent)

RULES_MD = """# 项目规矩

- 一律用大白话写，不写"赋能""抓手"这类词。
- 迁移必须可回滚，先备份再改。
"""

PROSE_MD = """# 项目说明

这个仓库用来放订单后台的示例，结论先给背景后置。
"""

MISSING_SENTENCE = "没认出可沉淀的句子"


class ScanEmptyReasonTests(unittest.TestCase):
    def setUp(self) -> None:
        runs = SKILL_ROOT / "evals/runs"
        runs.mkdir(exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix="scan-empty-", dir=runs)
        self.root = Path(self.temporary.name)
        intent.initialize(self.root)
        (self.root / "data/authorization.json").write_bytes(
            json.dumps(
                {"enabled": True, "source": "test", "quote": "按这个来"},
                ensure_ascii=False,
            ).encode("utf-8")
        )
        self.work = Path(self.temporary.name) / "work"
        self.work.mkdir()

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def scan(self, *sources: Path, out: Path | None = None) -> dict:
        return intent.import_scan(self.root, list(sources), None, out)

    def test_missing_file_says_not_found_instead_of_no_sentences(self) -> None:
        result = self.scan(self.work / "CLAUDE.md")
        self.assertEqual(result["candidates_count"], 0)
        self.assertEqual(result["missing"], [str(self.work / "CLAUDE.md")])
        self.assertIn("没找到", result["next"])
        self.assertIn("CLAUDE.md", result["next"])
        # 文件名都没读到，再说「没认出句子」就是把责任推给用户的写法。
        self.assertNotIn(MISSING_SENTENCE, result["next"])

    def test_directory_without_rule_files_names_the_ones_it_reads(self) -> None:
        (self.work / "readme.txt").write_bytes(b"# hello\n")
        result = self.scan(self.work)
        self.assertEqual(result["files"], [])
        self.assertEqual(result["missing"], [])
        self.assertIn("没有可扫的规则文件", result["next"])
        self.assertIn("CLAUDE.md", result["next"])
        # 只认固定文件名这件事必须说清，否则人以为整个目录都被扫过。
        self.assertIn(".cursor/rules", result["next"])
        self.assertNotIn(MISSING_SENTENCE, result["next"])

    def test_prose_file_keeps_the_no_sentence_advice(self) -> None:
        (self.work / "AGENTS.md").write_bytes(PROSE_MD.encode("utf-8"))
        result = self.scan(self.work)
        self.assertEqual(result["candidates_count"], 0)
        self.assertIn(MISSING_SENTENCE, result["next"])
        # 这一种才是「读到了但没有规矩」，不该提路径问题。
        self.assertNotIn("没找到", result["next"])

    def test_oversized_file_says_it_was_skipped(self) -> None:
        tools = intent.importer_tools()
        (self.work / "AGENTS.md").write_bytes(
            "- 一律".encode("utf-8") + b"x" * (tools.MAX_BYTES + 1)
        )
        result = self.scan(self.work)
        self.assertEqual(result["candidates_count"], 0)
        self.assertEqual(result["files"][0]["skipped"], "too_large")
        self.assertIn("没扫成", result["next"])
        self.assertIn("超过单文件上限", result["next"])
        self.assertNotIn(MISSING_SENTENCE, result["next"])

    def test_partial_missing_is_named_even_when_candidates_found(self) -> None:
        (self.work / "AGENTS.md").write_bytes(RULES_MD.encode("utf-8"))
        result = self.scan(self.work / "AGENTS.md", self.work / "CLAUDE.md")
        self.assertEqual(result["candidates_count"], 2)
        # 有候选也要点名漏掉的那份：不然人以为两份都扫过了。
        self.assertIn("没找到", result["next"])
        self.assertIn("CLAUDE.md", result["next"])

    def test_prose_file_with_a_missing_twin_mentions_both(self) -> None:
        (self.work / "AGENTS.md").write_bytes(PROSE_MD.encode("utf-8"))
        result = self.scan(self.work / "AGENTS.md", self.work / "CLAUDE.md")
        self.assertEqual(result["candidates_count"], 0)
        self.assertIn(MISSING_SENTENCE, result["next"])
        self.assertIn("没找到", result["next"])

    def test_missing_only_still_writes_no_candidate_file(self) -> None:
        out = self.root / "candidates.json"
        result = self.scan(self.work / "CLAUDE.md", out=out)
        self.assertFalse(out.exists())
        self.assertNotIn("written_to", result)


if __name__ == "__main__":
    unittest.main()
