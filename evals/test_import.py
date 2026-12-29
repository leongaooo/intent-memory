"""隔离验证 import scan/apply：只解析与入库，不改真实个人资料。"""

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

RULES_MD = """---
alwaysApply: true
---

# 项目规矩

## 文档
- 一律用大白话写，不写"赋能""抓手"这类词。
- 结论先给，背景后置。

## 代码
1. 不要给内部函数加 try 包一层。
2. 迁移必须可回滚，先备份再改。

```bash
# 代码块里的 must 不算规矩
npm install --save must-have
```

<!-- 必须隐藏的注释 -->
"""


class ImporterTests(unittest.TestCase):
    def setUp(self) -> None:
        runs = SKILL_ROOT / "evals/runs"
        runs.mkdir(exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix="import-test-", dir=runs)
        self.root = Path(self.temporary.name)
        intent.initialize(self.root)
        (self.root / "data/authorization.json").write_bytes(
            json.dumps(
                {"enabled": True, "source": "test", "quote": "按这个来"},
                ensure_ascii=False,
            ).encode("utf-8")
        )
        self.sources = Path(self.temporary.name) / "repo"
        self.sources.mkdir()
        (self.sources / "AGENTS.md").write_bytes(RULES_MD.encode("utf-8"))

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def scan(self) -> dict:
        return intent.import_scan(self.root, [self.sources], None)

    def test_scan_reports_lines_it_left_alone(self) -> None:
        # 一页 40 行只认出 3 条时，人得知道另外那些是「没有强制语气」被筛掉的，
        # 而不是工具坏了；数字要落在 JSON 里，文案里也要有一句手写入口。
        with tempfile.TemporaryDirectory(dir=self.root) as directory:
            out = Path(directory) / "candidates.json"
            result = intent.import_scan(self.root, [self.sources], None, out)
        self.assertEqual(result["ignored_lines"], sum(
            item["ignored_lines"] for item in result["files"]
        ))
        self.assertGreaterEqual(result["ignored_lines"], 1)
        self.assertIn(f"另有 {result['ignored_lines']} 行不像规矩", result["next"])
        self.assertIn("intent learn --input", result["next"])

    def test_scan_without_ignored_lines_does_not_boast_about_them(self) -> None:
        with tempfile.TemporaryDirectory(dir=self.root) as directory:
            source = Path(directory) / "ONLY.md"
            source.write_bytes("必须整句读完再回\n".encode("utf-8"))
            result = intent.import_scan(self.root, [source], None)
        self.assertEqual(result["ignored_lines"], 0)
        self.assertNotIn("不像规矩", result["next"])

    def test_scan_keeps_rules_and_drops_noise(self) -> None:
        result = self.scan()
        statements = [item["statement"] for item in result["candidates"]]
        self.assertEqual(len(statements), 3)
        self.assertTrue(any("一律用大白话写" in text for text in statements))
        self.assertTrue(any("先备份再改" in text for text in statements))
        # 没有模态词的描述句（结论先给，背景后置）不是规矩，宁少不多。
        self.assertFalse(any("结论先给" in text for text in statements))
        self.assertFalse(any("npm install" in text for text in statements))
        self.assertFalse(any("隐藏的注释" in text for text in statements))
        self.assertEqual(result["candidates_count"], 3)

    def test_scan_with_nothing_found_says_why(self) -> None:
        (self.sources / "AGENTS.md").write_bytes(
            "# 项目说明\n\n这个仓库用来放订单后台的示例。\n".encode("utf-8")
        )
        result = self.scan()
        self.assertEqual(result["candidates_count"], 0)
        self.assertIn("没认出可沉淀的句子", result["next"])
        # 没有候选就不要再教人改一份空文件。
        self.assertNotIn("import apply", result["next"])

    def test_scan_with_nothing_found_writes_no_empty_file(self) -> None:
        (self.sources / "AGENTS.md").write_bytes(
            "# 项目说明\n\n这个仓库用来放订单后台的示例。\n".encode("utf-8")
        )
        out = self.root / "candidates.json"
        result = intent.import_scan(self.root, [self.sources], None, out)
        self.assertEqual(result["candidates_count"], 0)
        self.assertFalse(out.exists())
        self.assertNotIn("written_to", result)

    def test_scan_carries_heading_and_line(self) -> None:
        result = self.scan()
        first = result["candidates"][0]
        self.assertEqual(first["heading"], "项目规矩 > 文档")
        # frontmatter 不算正文，行号要按原文件算（这里 4 行 frontmatter + 4 行标题）。
        self.assertTrue(first["source"].endswith("AGENTS.md:8"), first["source"])
        self.assertIsNone(first["duplicate_of"])
        self.assertFalse(first["accept"])
        self.assertEqual(first["index"], 1)

    def test_scan_marks_existing_rule_as_duplicate(self) -> None:
        rule = {
            "kind": "preference",
            "operation": "upsert",
            "scope": "global",
            "statement": "迁移必须先备份再改，且可回滚",
            "reason": "上个月一次迁移没备份，回滚不了",
            "conditions": ["改动涉及已有数据"],
            "exclusions": ["只读查询的脚本"],
            "source": {
                "type": "explicit_user",
                "reference": "test",
                "quote": "迁移先备份",
            },
            "status": "active",
        }
        intent.learn(self.root, rule, 0)
        result = self.scan()
        flagged = [
            item for item in result["candidates"] if item["duplicate_of"] is not None
        ]
        self.assertEqual(len(flagged), 1)
        self.assertIn("备份", flagged[0]["statement"])
        self.assertGreater(flagged[0]["duplicate_of"]["similarity"], 0)

    def test_scan_without_store_fails_loudly(self) -> None:
        empty = Path(self.temporary.name) / "no-store"
        empty.mkdir()
        with self.assertRaises((OSError, ValueError)):
            intent.import_scan(empty, [self.sources], None)

    def payload(self, **overrides) -> dict:
        candidate = {
            "index": 1,
            "statement": "迁移必须先备份再改",
            "heading": "项目规矩 > 代码",
            "source": "AGENTS.md:16",
            "duplicate_of": None,
            "accept": True,
            "reason": "上次没备份导致回滚不了，重做了三小时",
            "conditions": ["改动涉及已有数据"],
            "exclusions": ["只读脚本不适用"],
        }
        candidate.update(overrides)
        return {"scope": "global", "project_id": None, "candidates": [candidate]}

    def test_apply_requires_reason_and_exceptions(self) -> None:
        for broken in ({"reason": ""}, {"conditions": []}, {"exclusions": []}):
            with self.assertRaises(ValueError):
                intent.import_apply(self.root, self.payload(**broken), None)

    def test_apply_rejects_whole_batch_when_one_is_incomplete(self) -> None:
        payload = self.payload()
        payload["candidates"].append(
            {
                "index": 2,
                "statement": "一律用大白话",
                "accept": True,
                "reason": "读的人不是技术背景",
                "conditions": ["面向非技术读者"],
                "exclusions": [],
            }
        )
        with self.assertRaises(ValueError) as caught:
            intent.import_apply(self.root, payload, None)
        self.assertIn("2", str(caught.exception))
        state = intent.load_state(self.root)
        self.assertEqual(state["revision"], 0)

    def test_apply_then_brief_sees_the_rule(self) -> None:
        outcome = intent.import_apply(self.root, self.payload(), 0)
        self.assertEqual(len(outcome["imported"]), 1)
        self.assertEqual(outcome["revision"], 1)
        state = intent.load_state(self.root)
        rule = state["rules"][0]
        self.assertEqual(rule["status"], "active")
        self.assertEqual(rule["source"]["type"], "explicit_user")
        self.assertTrue(rule["source"]["reference"].startswith("import:AGENTS.md"))
        brief = intent.build_brief(state, [], "", None)
        self.assertEqual(brief["rules"][0]["statement"], "迁移必须先备份再改")

    def test_apply_is_idempotent(self) -> None:
        first = intent.import_apply(self.root, self.payload(), 0)
        second = intent.import_apply(self.root, self.payload(), first["revision"])
        self.assertEqual(second["imported"], [])
        self.assertEqual(len(second["already_applied"]), 1)
        self.assertEqual(second["revision"], first["revision"])

    def test_apply_respects_revision_conflict(self) -> None:
        with self.assertRaises(ValueError):
            intent.import_apply(self.root, self.payload(), 7)

    def test_apply_project_scope_needs_registered_project(self) -> None:
        payload = self.payload()
        payload["scope"] = "project"
        payload["project_id"] = "demo"
        with self.assertRaises(ValueError):
            intent.import_apply(self.root, payload, 0)


if __name__ == "__main__":
    unittest.main()
