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

    def test_scan_carries_heading_and_line(self) -> None:
        result = self.scan()
        first = result["candidates"][0]
        self.assertEqual(first["heading"], "项目规矩 > 文档")
        # frontmatter 不算正文，行号要按原文件算（这里 4 行 frontmatter + 4 行标题）。
        self.assertTrue(first["source"].endswith("AGENTS.md:8"), first["source"])
        self.assertIsNone(first["duplicate_of"])
        self.assertFalse(first["accept"])
        self.assertEqual(first["index"], 1)

    def test_empty_scan_names_the_missing_modal_word(self) -> None:
        """整份文件扫出 0 条时，不说清口径就看着像「功能坏了」。

        实测里一份写满「提交前跑测试」「用 pnpm」的 AGENTS.md 全是 0 条，因为
        MARKERS 只收带 必须/不要/先…再 的句子。这里钉住：0 条要有解释和条数。
        """
        plain = self.sources / "AGENTS.md"
        plain.write_bytes(
            "# AGENTS\n\n- 对外发的数字先跑基准。这条是硬规矩。\n"
            "- 提交前先 git status，别把别人的改动带上去。\n".encode("utf-8")
        )
        result = self.scan()
        self.assertEqual(result["candidates"], [])
        self.assertEqual(result["files"][0]["unmarked_lines"], 2)
        self.assertIn("modal word", result["note"])
        self.assertIn("2 rule-shaped line", result["note"])

        # 真有候选时不该冒出这句解释。
        plain.write_bytes(
            "# AGENTS\n\n- 提交前必须跑一遍测试。\n".encode("utf-8")
        )
        hit = self.scan()
        self.assertEqual(hit["candidates_count"], 1)
        self.assertNotIn("note", hit)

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

    def test_rejection_names_the_empty_field(self) -> None:
        """只说「缺 reason / conditions / exclusions」等于什么都没说。

        实测里最常见的是 reason 与 conditions 都填了、只有 exclusions 空着
        （scan 的默认值就是空），报错却仍把三项一起列出来。
        """
        cases = (("reason", "reason"), ("conditions", "conditions"), ("exclusions", "exclusions"))
        for field, expected in cases:
            with self.assertRaises(ValueError) as caught:
                intent.import_apply(self.root, self.payload(**{field: [] if field != "reason" else ""}), 0)
            message = str(caught.exception)
            listed = message.split("。")[0]  # 只查点名那半句，结尾的解释不算
            self.assertIn(expected, listed)
            for other, _ in cases:
                if other != field:
                    self.assertNotIn(other, listed, f"只有 {field} 是空的，不该提 {other}")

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
