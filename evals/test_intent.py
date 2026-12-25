"""隔离验证资料边界、冲突恢复与发布/迁移契约，不修改真实个人资料。"""

from __future__ import annotations

import argparse
import contextlib
from copy import deepcopy
import io
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile


SKILL_ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "intent", SKILL_ROOT / "scripts/intent.py"
)
intent = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(intent)


def feedback(**overrides) -> dict:
    event = {
        "kind": "preference",
        "operation": "upsert",
        "scope": "global",
        "statement": "同类问题优先复用已确认判断",
        "reason": "减少重复解释和纠正",
        "conditions": ["目标和约束相同"],
        "exclusions": ["当前要求改变"],
        "source": {
            "type": "explicit_user",
            "reference": "synthetic-fixture",
            "quote": "这种情况以后沿用，不用再问。",
        },
        "status": "active",
    }
    return {**event, **overrides}


class IntentTests(unittest.TestCase):
    def setUp(self) -> None:
        runs = SKILL_ROOT / "evals/runs"
        runs.mkdir(exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix="tool-test-", dir=runs)
        self.root = Path(self.temporary.name)
        intent.initialize(self.root)
        self.authorize()

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def authorize(self, enabled: bool = True) -> None:
        (self.root / "data/authorization.json").write_bytes(
            intent.json_bytes(
                {
                    "enabled": enabled,
                    "source": "synthetic-test",
                    "quote": "允许在这个测试资料库持续记录和整理。",
                }
            )
        )

    def capability(self) -> dict:
        return {
            "id": "module-example",
            "kind": "module",
            "scope": "global",
            "status": "active",
            "statement": "复用有边界的纯规划器",
            "conditions": ["协议一致"],
            "exclusions": ["协议改变"],
            "keywords": ["规划器"],
            "source": {"reference": "synthetic-task", "quote": "合成工程检查"},
            "evidence": ["synthetic-test"],
            "authoritative_ref": "synthetic/module.py",
            "details": {"reuse_points": ["规划计算"], "interface": "input -> plan"},
        }

    def test_capability_write_authorization_revision_and_lock(self) -> None:
        asset = self.capability()
        self.authorize(False)
        with self.assertRaises(ValueError):
            intent.save_capability_input(self.root, asset, 0)
        self.assertFalse((self.root / "data/capabilities.json").exists())
        self.authorize()
        with intent.write_lock(self.root):
            with self.assertRaises((ValueError, FileExistsError)):
                intent.save_capability_input(self.root, asset, 0)
        intent.save_capability_input(self.root, asset, 0)
        with self.assertRaises(ValueError):
            intent.save_capability_input(self.root, asset, 0)
        self.assertEqual(intent.load_state(self.root)["revision"], 0)
        self.assertEqual(intent.check(self.root)["assets"], 1)

    def test_brief_attaches_assets_and_preserves_budget_notice(self) -> None:
        state = intent.load_state(self.root)
        original = intent.build_brief(state, [], "规划器", None)
        self.assertEqual(
            intent.attach_capabilities(self.root, state, deepcopy(original), "规划器"),
            original,
        )
        intent.save_capability_input(self.root, self.capability(), 0)
        result = intent.attach_capabilities(self.root, state, original, "规划器")
        self.assertEqual(len(result["capabilities"]["assets"]), 1)
        tiny = intent.build_brief(state, [], "规划器", None, budget=1)
        result = intent.attach_capabilities(self.root, state, tiny, "规划器")
        self.assertTrue(result["budget_exceeded"])
        self.assertEqual(result["capabilities"]["deferred_count"], 1)

    def test_capability_usage_and_private_export_boundary(self) -> None:
        intent.save_capability_input(self.root, self.capability(), 0)
        usage = {
            "id": "synthetic-use",
            "scope": "global",
            "source": {"reference": "synthetic-task", "quote": "工程结果未知"},
            "retrieved_asset_ids": ["module-example"],
            "used_asset_ids": ["module-example"],
            "result": "unknown",
            "evidence": [],
        }
        intent.save_capability_input(self.root, usage, 1, usage=True)
        self.assertEqual(intent.check(self.root)["asset_uses"], 1)
        self.prepare_public_files()
        key = "intent-memory/data/capabilities.json"
        self.assertNotIn(key, intent.export_files(self.root, "public"))
        self.assertIn(key, intent.export_files(self.root, "private"))

    def save(self, event: dict) -> str:
        return intent.record(self.root, event)["event_id"]

    def project(self, project_id: str, revision: int) -> None:
        intent.register_project(
            self.root,
            argparse.Namespace(
                id=project_id,
                name=project_id,
                intent="合成项目目标",
                workspace=[],
                expected_revision=revision,
            ),
        )

    def prepare_public_files(self) -> None:
        for name in intent.PUBLIC_FILES:
            target = self.root / name
            target.parent.mkdir(exist_ok=True)
            shutil.copy2(SKILL_ROOT / name, target)
        for directory in intent.PUBLIC_DIRS:
            shutil.copytree(SKILL_ROOT / directory, self.root / directory)

    def outcome(self, rule_id: str, **changes) -> dict:
        assessment = {
            "result": "unknown",
            "failure_stage": "none",
            "retrieved_rule_ids": [rule_id],
            "used_rule_ids": [rule_id],
            "affected_rule_ids": [rule_id],
            "feedback_event_ids": [],
            "evidence": [],
            **changes,
        }
        return feedback(
            kind="application",
            status="candidate",
            source={
                "type": "observed",
                "reference": "synthetic-outcome",
                "quote": "合成验证观察",
            },
            assessment=assessment,
        )

    def test_brief_includes_global_without_keyword_and_preserves_exceptions(
        self,
    ) -> None:
        self.project("alpha", 0)
        global_id = intent.learn(self.root, feedback(), 1)["event_id"]
        event = feedback(
            scope="project",
            project_id="alpha",
            kind="project-decision",
            statement="角度值左对齐",
            exclusions=["不推广到金额列", "不修改协议"],
        )
        local_id = intent.learn(self.root, event, 2)["event_id"]
        state = intent.load_state(self.root)
        brief = intent.build_brief(state, [], "角度", "alpha")
        self.assertEqual([r["id"] for r in brief["rules"]], [global_id, local_id])
        self.assertEqual(
            [r["kind"] for r in brief["rules"]], ["preference", "project-decision"]
        )
        self.assertEqual(brief["rules"][1]["exclusions"], event["exclusions"])
        self.assertNotIn("quote", json.dumps(brief))
        other = intent.build_brief(state, [], "角度", None)
        self.assertEqual([r["id"] for r in other["rules"]], [global_id])

    def test_brief_budget_defers_whole_rule_and_reports_global_overflow(self) -> None:
        self.project("alpha", 0)
        intent.learn(self.root, feedback(), 1)
        event = feedback(scope="project", project_id="alpha", statement="角度" * 2000)
        intent.learn(self.root, event, 2)
        state = intent.load_state(self.root)
        brief = intent.build_brief(state, [], "角度", "alpha", budget=1000)
        self.assertEqual(len(brief["rules"]), 1)
        self.assertEqual(brief["deferred_count"], 1)
        self.assertTrue(brief["needs_expansion"])
        self.assertFalse(brief["budget_exceeded"])
        self.assertLessEqual(
            len(json.dumps(brief, ensure_ascii=False, separators=(",", ":"))), 1000
        )
        tiny = intent.build_brief(state, [], "角度", "alpha", budget=1)
        self.assertTrue(tiny["budget_exceeded"])
        self.assertEqual(len(tiny["rules"]), 1)

    def test_brief_reports_why_rules_were_omitted(self) -> None:
        """只读 budget_exceeded 会把「被预算截断」误判成「没有」；两者必须一起读。"""
        self.project("alpha", 0)
        intent.learn(self.root, feedback(), 1)
        intent.learn(
            self.root,
            feedback(scope="project", project_id="alpha", statement="角度值左对齐"),
            2,
        )
        intent.learn(
            self.root,
            feedback(scope="project", project_id="alpha", statement="边距统一八像素"),
            3,
        )
        state = intent.load_state(self.root)
        tight = intent.build_brief(state, [], "", "alpha", budget=1)
        self.assertTrue(tight["budget_exceeded"])
        self.assertEqual(tight["truncated_by"], "budget")
        capped = intent.build_brief(state, [], "", "alpha", limit=1)
        self.assertEqual(capped["truncated_by"], "limit")
        self.assertEqual(capped["deferred_count"], 1)
        full = intent.build_brief(state, [], "", "alpha")
        self.assertIsNone(full["truncated_by"])
        self.assertEqual(full["deferred_count"], 0)

    def test_full_cycle_makes_no_network_calls(self) -> None:
        """README 声称不联网；这条检查守着它，而不是靠自觉。"""
        import socket

        def refuse(*_args, **_kwargs):
            raise AssertionError("network access attempted")

        with (
            patch.object(socket, "socket", refuse),
            patch.object(socket, "create_connection", refuse),
            patch.object(socket, "getaddrinfo", refuse),
        ):
            self.project("alpha", 0)
            intent.learn(self.root, feedback(), 1)
            intent.learn(
                self.root,
                feedback(scope="project", project_id="alpha", statement="角度值左对齐"),
                2,
            )
            state = intent.load_state(self.root)
            events = intent.read_events(self.root, state)
            intent.build_brief(state, events, "角度", "alpha")
            intent.show_items(state, events, [state["rules"][0]["id"]], "alpha")
            intent.check(self.root)

    def test_blank_fields_are_rejected(self) -> None:
        cases = (
            {"statement": "   "},
            {"reason": ""},
            {"conditions": [" "]},
            {"exclusions": [""]},
            {"source": {"type": "explicit_user", "reference": "x", "quote": "  "}},
        )
        for override in cases:
            with self.assertRaises(ValueError):
                intent.learn(self.root, feedback(**override), 0)
        self.assertEqual(intent.load_state(self.root)["revision"], 0)

    def test_retired_rule_cannot_be_superseded_again(self) -> None:
        rule_id = intent.learn(self.root, feedback(), 0)["event_id"]
        withdraw = feedback(
            operation="withdraw",
            target=rule_id,
            supersedes=None,
        )
        intent.learn(self.root, withdraw, 1)
        state = intent.load_state(self.root)
        self.assertEqual(state["rules"][0]["status"], "withdrawn")
        with self.assertRaises(ValueError):
            intent.learn(self.root, feedback(supersedes=rule_id), state["revision"])
        self.assertEqual(intent.load_state(self.root)["revision"], state["revision"])

    def test_exact_id_lookup_returns_only_that_rule(self) -> None:
        first = intent.learn(self.root, feedback(statement="角度值左对齐"), 0)["event_id"]
        second = intent.learn(
            self.root, feedback(statement="角度值右对齐"), 1
        )["event_id"]
        state = intent.load_state(self.root)
        events = intent.read_events(self.root, state)
        shown = json.dumps(
            intent.show_items(state, events, [first], None), ensure_ascii=False
        )
        self.assertIn(first, shown)
        self.assertNotIn(second, shown)

    def test_initialize_is_idempotent(self) -> None:
        state_path = self.root / "data/state.json"
        before = state_path.read_bytes()
        intent.initialize(self.root)
        intent.initialize(self.root)
        self.assertEqual(before, state_path.read_bytes())
        self.assertEqual(intent.load_state(self.root)["revision"], 0)

    def test_superseded_rule_is_filtered_before_budget(self) -> None:
        """过期记录不许吃掉预算，否则有效判断会被静默挤掉。"""
        self.project("alpha", 0)
        state = intent.load_state(self.root)
        old = intent.learn(
            self.root,
            feedback(
                scope="project",
                project_id="alpha",
                statement="旧规则" * 60,
            ),
            state["revision"],
        )["event_id"]
        state = intent.load_state(self.root)
        new = intent.learn(
            self.root,
            feedback(scope="project", project_id="alpha", statement="新规则", supersedes=old),
            state["revision"],
        )["event_id"]
        state = intent.load_state(self.root)
        brief = intent.build_brief(state, [], "规则", "alpha", budget=1200)
        ids = [rule["id"] for rule in brief["rules"]]
        self.assertIn(new, ids)
        self.assertNotIn(old, ids)
        self.assertEqual(brief["deferred_count"], 0)
        self.assertIsNone(brief["truncated_by"])

    def test_workspace_identity_uses_mapping_and_rejects_ambiguity(self) -> None:
        self.project("alpha", 0)
        self.project("beta", 1)
        state = intent.load_state(self.root)
        workspace = str(self.root / "product")
        state["projects"]["alpha"]["workspaces"] = [workspace]
        self.assertEqual(
            intent.resolve_project(state, None, workspace + "/src"), "alpha"
        )
        self.assertIsNone(intent.resolve_project(state, None, workspace + "-other"))
        with self.assertRaises(ValueError):
            intent.resolve_project(state, "beta", workspace)
        state["projects"]["beta"]["workspaces"] = [workspace]
        with self.assertRaises(ValueError):
            intent.resolve_project(state, None, workspace)

    def test_assess_duplicate_is_advisory_and_defect_keeps_receipt(self) -> None:
        rule_id = intent.learn(self.root, feedback(), 0)["event_id"]
        event = feedback(kind="technical-defect")
        before = intent.load_state(self.root)
        result = intent.assess_feedback(before, [], event)
        self.assertEqual(result["next_action"], "review_existing")
        self.assertEqual(result["candidates"][0]["id"], rule_id)
        self.assertTrue(result["must_preserve_feedback"])
        self.assertEqual(before, intent.load_state(self.root))
        intent.learn(self.root, event, 1)
        self.assertEqual(len(intent.load_state(self.root)["rules"]), 1)

    def test_show_exposes_current_historical_status_and_scope(self) -> None:
        rule_id = intent.learn(self.root, feedback(), 0)["event_id"]
        intent.learn(self.root, feedback(statement="新的判断", supersedes=rule_id), 1)
        state = intent.load_state(self.root)
        result = intent.show_items(
            state, intent.read_events(self.root, state), [rule_id], None
        )
        self.assertEqual(result["items"][0]["status"], "superseded")
        self.project("alpha", 2)
        local_id = intent.learn(
            self.root, feedback(scope="project", project_id="alpha"), 3
        )["event_id"]
        state = intent.load_state(self.root)
        with self.assertRaises(ValueError):
            intent.show_items(
                state, intent.read_events(self.root, state), [local_id], None
            )

    def test_outcome_requires_evidence_and_existing_rule(self) -> None:
        rule_id = intent.learn(self.root, feedback(), 0)["event_id"]
        with self.assertRaises(ValueError):
            intent.learn(self.root, self.outcome(rule_id, result="verified"), 1)
        with self.assertRaises(ValueError):
            intent.learn(self.root, self.outcome("e-missing"), 1)
        event = self.outcome(
            rule_id, result="verified", evidence=["synthetic-test-result"]
        )
        result = intent.learn(self.root, event, 1)
        self.assertEqual(len(intent.load_state(self.root)["rules"]), 1)
        self.assertTrue(
            intent.review(self.root, "synthetic-outcome", [result["event_id"]])["ok"]
        )
        self.assertTrue(intent.check(self.root)["ok"])

    def test_outcome_rejects_cross_project_rule_and_feedback(self) -> None:
        self.project("alpha", 0)
        self.project("beta", 1)
        local_id = intent.learn(
            self.root, feedback(scope="project", project_id="alpha"), 2
        )["event_id"]
        with self.assertRaises(ValueError):
            intent.learn(self.root, self.outcome(local_id), 3)
        global_id = intent.learn(self.root, feedback(), 3)["event_id"]
        defect_id = intent.learn(
            self.root,
            feedback(kind="technical-defect", scope="project", project_id="alpha"),
            4,
        )["event_id"]
        with self.assertRaises(ValueError):
            intent.learn(
                self.root,
                self.outcome(
                    global_id,
                    result="corrected",
                    failure_stage="unknown",
                    feedback_event_ids=[defect_id],
                ),
                5,
            )

    def test_collection_focus_uses_latest_task_outcome_without_promoting_rules(
        self,
    ) -> None:
        rule_id = intent.learn(self.root, feedback(), 0)["event_id"]
        defect_id = intent.learn(self.root, feedback(kind="technical-defect"), 1)[
            "event_id"
        ]
        correction = self.outcome(
            rule_id,
            result="corrected",
            failure_stage="verification",
            feedback_event_ids=[defect_id],
        )
        intent.learn(self.root, correction, 2)
        state = intent.load_state(self.root)
        focus = intent.collection_focus(intent.read_events(self.root, state), None)
        self.assertEqual(focus["failure_stages"], {"verification": 1})
        # 同一任务补充修复结果只计最新状态，避免一次任务被统计为多个独立样本。
        intent.learn(
            self.root,
            self.outcome(rule_id, result="verified", evidence=["synthetic-recheck"]),
            3,
        )
        state = intent.load_state(self.root)
        focus = intent.collection_focus(intent.read_events(self.root, state), None)
        self.assertEqual(focus["measured_applications"], 1)
        self.assertEqual(focus["failure_stages"], {"verification": 1})
        self.assertEqual(len(state["rules"]), 1)
        self.assertTrue(intent.check(self.root)["ok"])

    def test_brief_adjusts_only_equal_match_priority_from_scoped_corrections(
        self,
    ) -> None:
        self.project("alpha", 0)
        for statement in ["金额列表甲", "金额列表乙", "角度操作"]:
            revision = intent.load_state(self.root)["revision"]
            intent.learn(
                self.root,
                feedback(scope="project", project_id="alpha", statement=statement),
                revision,
            )
        state = intent.load_state(self.root)
        plain = intent.build_brief(state, [], "金额", "alpha")
        target = plain["rules"][1]["id"]
        defect = intent.learn(
            self.root,
            feedback(kind="technical-defect", scope="project", project_id="alpha"),
            state["revision"],
        )["event_id"]
        event = self.outcome(
            target,
            result="corrected",
            failure_stage="execution",
            feedback_event_ids=[defect],
        )
        event.update(scope="project", project_id="alpha")
        intent.learn(self.root, event, intent.load_state(self.root)["revision"])
        state = intent.load_state(self.root)
        before = deepcopy(state)
        brief = intent.build_brief(
            state, intent.read_events(self.root, state), "金额", "alpha"
        )
        self.assertEqual(brief["rules"][0]["id"], target)
        self.assertFalse(any("角度" in r["statement"] for r in brief["rules"]))
        self.assertEqual(before, state)
        self.assertEqual(brief["collection_focus"]["failure_stages"], {"execution": 1})

    def test_assessment_rejects_unmeasured_costs_and_unconfirmed_failures(self) -> None:
        rule_id = intent.learn(self.root, feedback(), 0)["event_id"]
        for changes in [
            {"context_chars": -1},
            {"rework_minutes": float("nan")},
            {"context_chars": True},
            {"failure_stage": "retrieval"},
            {"result": "corrected", "failure_stage": "unknown"},
        ]:
            with self.assertRaises(ValueError):
                intent.learn(self.root, self.outcome(rule_id, **changes), 1)
        self.assertEqual(intent.load_state(self.root)["revision"], 1)

    def test_assess_does_not_leak_candidates_from_another_project(self) -> None:
        self.project("alpha", 0)
        self.project("beta", 1)
        intent.learn(self.root, feedback(scope="project", project_id="alpha"), 2)
        state = intent.load_state(self.root)
        event = feedback(scope="project", project_id="beta")
        self.assertEqual(intent.assess_feedback(state, [], event)["candidates"], [])

    def test_short_correction_finds_long_existing_rule_without_auto_merging(
        self,
    ) -> None:
        self.project("alpha", 0)
        event = feedback(
            scope="project",
            project_id="alpha",
            statement="费用列表排序与操作文字一致且顶部对齐",
        )
        rule_id = intent.learn(self.root, event, 1)["event_id"]
        correction = feedback(
            scope="project",
            project_id="alpha",
            kind="technical-defect",
            statement="排序和操作仍然没对齐",
        )
        result = intent.assess_feedback(intent.load_state(self.root), [], correction)
        self.assertEqual(result["candidates"][0]["id"], rule_id)
        self.assertTrue(result["must_preserve_feedback"])
        self.assertEqual(intent.load_state(self.root)["revision"], 2)

    def test_plain_wording_reaches_the_rule_through_its_exception(self) -> None:
        self.project("checkout", 0)
        event = feedback(
            scope="project",
            project_id="checkout",
            statement="Checkout requests time out at 8 seconds",
            reason="A slow gateway held payment pages open",
            conditions=["synchronous checkout HTTP calls"],
            exclusions=[
                "Nightly reconciliation batches are exempt; they legitimately take minutes",
            ],
        )
        rule_id = intent.learn(self.root, event, 1)["event_id"]
        plain = feedback(
            scope="project",
            project_id="checkout",
            statement="run the nightly payment reconciliation now, it takes about two minutes",
        )
        result = intent.assess_feedback(intent.load_state(self.root), [], plain)
        self.assertEqual(result["candidates"][0]["id"], rule_id)
        self.assertEqual(result["candidates"][0]["matched_in"], "exception")

    def test_spelling_variant_does_not_add_unrelated_candidates(self) -> None:
        self.project("checkout", 0)
        intent.learn(
            self.root,
            feedback(
                scope="project",
                project_id="checkout",
                statement="Checkout requests time out at 8 seconds",
                exclusions=["Nightly reconciliation batches are exempt"],
            ),
            1,
        )
        state = intent.load_state(self.root)
        for statement in (
            "rename the settings page title to Preferences",
            "the invoice PDF export lost its column headers",
        ):
            event = feedback(
                scope="project", project_id="checkout", statement=statement
            )
            self.assertEqual(intent.assess_feedback(state, [], event)["candidates"], [])

    def test_assess_accepts_a_bare_sentence(self) -> None:
        rule_id = intent.learn(self.root, feedback(), 0)["event_id"]
        bare = {
            "kind": "preference",
            "scope": "global",
            "statement": "同类问题先复用旧判断，别重复解释",
            "source": {"type": "explicit_user", "quote": "先看看库里有没有"},
        }
        result = intent.assess_feedback(intent.load_state(self.root), [], bare)
        self.assertEqual(result["candidates"][0]["id"], rule_id)

    def test_authorize_command_opens_and_closes_writes(self) -> None:
        self.authorize(False)
        on = [
            "intent",
            "--root",
            str(self.root),
            "authorize",
            "--source",
            "chat 2026-12-20",
            "--quote",
            "这类判断以后记下来。",
        ]
        with patch("sys.argv", on), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(intent.main(), 0)
        record = intent.read_json(self.root / "data/authorization.json")
        self.assertTrue(record["enabled"])
        self.assertEqual(record["source"], "chat 2026-12-20")
        self.assertTrue(self.save(feedback()))

        missing = ["intent", "--root", str(self.root), "authorize", "--source", "x"]
        with patch("sys.argv", missing), contextlib.redirect_stdout(
            io.StringIO()
        ), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(intent.main(), 1)

        off = ["intent", "--root", str(self.root), "authorize", "--off"]
        with patch("sys.argv", off), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(intent.main(), 0)
        record = intent.read_json(self.root / "data/authorization.json")
        self.assertFalse(record["enabled"])
        self.assertEqual(record["source"], "chat 2026-12-20")
        with self.assertRaisesRegex(ValueError, "authorize"):
            self.save(feedback())

    def test_init_preserves_data_and_new_install_is_disabled(self) -> None:
        self.authorize(False)
        with self.assertRaisesRegex(ValueError, "disabled"):
            self.save(feedback())
        intent.initialize(self.root)
        self.assertFalse(
            intent.read_json(self.root / "data/authorization.json")["enabled"]
        )
        self.assertEqual(intent.load_state(self.root)["revision"], 0)

    def test_candidate_never_enters_default_retrieval(self) -> None:
        event = feedback(status="candidate")
        event["source"]["type"] = "inferred"
        event_id = self.save(event)
        intent.apply(self.root, event_id, 0)
        self.assertEqual(
            intent.search_state(intent.load_state(self.root), "", None, 6), []
        )
        event["status"] = "active"
        with self.assertRaisesRegex(ValueError, "cannot become active"):
            self.save(event)

    def test_project_rules_do_not_leak_into_other_projects(self) -> None:
        self.project("alpha", 0)
        self.project("beta", 1)
        event_id = self.save(feedback(scope="project", project_id="alpha"))
        intent.apply(self.root, event_id, 2)
        state = intent.load_state(self.root)
        self.assertEqual(len(intent.search_state(state, "", "alpha", 6)), 1)
        self.assertEqual(intent.search_state(state, "", "beta", 6), [])
        self.assertEqual(intent.search_state(state, "", None, 6), [])

    def test_revision_conflict_preserves_pending_event(self) -> None:
        event_id = self.save(feedback())
        self.project("alpha", 0)
        with self.assertRaisesRegex(ValueError, "Revision conflict"):
            intent.apply(self.root, event_id, 0)
        self.assertEqual(intent.check(self.root)["pending_events"], 1)
        self.assertEqual(intent.load_state(self.root)["rules"], [])

    def test_duplicate_apply_is_idempotent(self) -> None:
        event_id = self.save(feedback())
        intent.apply(self.root, event_id, 0)
        result = intent.apply(self.root, event_id, 0)
        self.assertTrue(result["already_applied"])
        self.assertEqual(intent.load_state(self.root)["revision"], 1)
        self.assertEqual(len(intent.load_state(self.root)["rules"]), 1)

    def test_learn_commits_and_retries_without_duplicate(self) -> None:
        event = feedback()
        first = intent.learn(self.root, event, 0)
        second = intent.learn(self.root, event, 0)
        self.assertEqual(first["event_id"], second["event_id"])
        self.assertTrue(second["already_applied"])
        self.assertEqual(intent.check(self.root)["revision"], 1)
        self.assertEqual(len(list((self.root / "data/inbox").glob("*.json"))), 1)

    def test_learn_recovers_event_after_failed_state_commit(self) -> None:
        with patch.object(intent, "commit_state", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                intent.learn(self.root, feedback(), 0)
        pending = list((self.root / "data/inbox").glob("*.json"))
        self.assertEqual(len(pending), 1)
        event_id = pending[0].stem
        self.assertFalse(
            intent.review(self.root, "synthetic-fixture", [event_id])["ok"]
        )
        result = intent.learn(self.root, feedback(), 0)
        self.assertEqual(result["event_id"], event_id)
        self.assertTrue(intent.review(self.root, "synthetic-fixture", [event_id])["ok"])
        self.assertEqual(intent.check(self.root)["pending_events"], 0)

    def test_learn_conflict_and_invalid_project_do_not_publish(self) -> None:
        with self.assertRaisesRegex(ValueError, "Revision conflict"):
            intent.learn(self.root, feedback(), 3)
        with self.assertRaisesRegex(ValueError, "Register the project"):
            intent.learn(self.root, feedback(scope="project", project_id="unknown"), 0)
        self.assertEqual(list((self.root / "data/inbox").glob("*.json")), [])

    def test_learn_preserves_authorization_and_lock_boundaries(self) -> None:
        self.authorize(False)
        with self.assertRaisesRegex(ValueError, "disabled"):
            intent.learn(self.root, feedback(), 0)
        self.authorize(True)
        with intent.write_lock(self.root):
            with self.assertRaisesRegex(ValueError, "locked"):
                intent.learn(self.root, feedback(), 0)
        self.assertEqual(intent.load_state(self.root)["revision"], 0)

    def test_review_requires_exact_event_and_matching_source(self) -> None:
        first = intent.learn(self.root, feedback(), 0)
        another = intent.learn(
            self.root,
            feedback(
                source={
                    "type": "explicit_user",
                    "reference": "other-task",
                    "quote": "别的任务要求",
                }
            ),
            1,
        )
        self.assertFalse(
            intent.review(self.root, "not-recorded", [first["event_id"]])["ok"]
        )
        self.assertFalse(
            intent.review(self.root, "synthetic-fixture", [another["event_id"]])["ok"]
        )
        self.assertFalse(
            intent.review(self.root, "synthetic-fixture", ["e-missing"])["ok"]
        )
        self.assertTrue(
            intent.review(self.root, "synthetic-fixture", [first["event_id"]])["ok"]
        )

    def test_learn_defect_is_receipt_not_preference(self) -> None:
        result = intent.learn(self.root, feedback(kind="technical-defect"), 0)
        self.assertEqual(intent.load_state(self.root)["rules"], [])
        self.assertTrue(
            intent.review(self.root, "synthetic-fixture", [result["event_id"]])["ok"]
        )

    def test_confirmation_closes_the_candidate_instead_of_adding_a_second_rule(
        self,
    ) -> None:
        candidate = feedback(status="candidate")
        candidate["source"]["type"] = "inferred"
        first = intent.learn(self.root, candidate, 0)
        active = intent.learn(self.root, feedback(), 1)
        state = intent.load_state(self.root)
        self.assertEqual(len(state["rules"]), 2)
        by_id = {rule["id"]: rule for rule in state["rules"]}
        self.assertEqual(by_id[first["event_id"]]["status"], "superseded")
        self.assertEqual(by_id[first["event_id"]]["superseded_by"], active["event_id"])
        self.assertEqual(by_id[active["event_id"]]["status"], "active")
        self.assertEqual(
            [item["rule"]["id"] for item in intent.search_state(state, "", None, 6)],
            [active["event_id"]],
        )

    def test_learn_candidate_remains_outside_active_search(self) -> None:
        event = feedback(status="candidate")
        event["source"]["type"] = "inferred"
        result = intent.learn(self.root, event, 0)
        self.assertEqual(
            intent.search_state(intent.load_state(self.root), "", None, 6), []
        )
        receipt = intent.review(self.root, "synthetic-fixture", [result["event_id"]])
        self.assertEqual(receipt["receipts"][0]["status"], "candidate")

    def test_superseding_is_atomic_and_old_rule_excluded(self) -> None:
        old_id = self.save(feedback())
        intent.apply(self.root, old_id, 0)
        new_id = self.save(
            feedback(statement="新目标下先重新比较方案", supersedes=old_id)
        )
        intent.apply(self.root, new_id, 1)
        state = intent.load_state(self.root)
        self.assertEqual(state["rules"][0]["status"], "superseded")
        self.assertEqual(
            [item["rule"]["id"] for item in intent.search_state(state, "", None, 6)],
            [new_id],
        )
        self.assertEqual(len(list((self.root / "data/inbox").glob("*.json"))), 2)

    def test_project_exception_cannot_close_global_default(self) -> None:
        old_id = self.save(feedback())
        intent.apply(self.root, old_id, 0)
        self.project("alpha", 1)
        new_id = self.save(
            feedback(scope="project", project_id="alpha", supersedes=old_id)
        )
        with self.assertRaisesRegex(ValueError, "Scope change"):
            intent.apply(self.root, new_id, 2)
        self.assertEqual(intent.load_state(self.root)["rules"][0]["status"], "active")

    def test_withdrawal_retires_rule_and_keeps_history(self) -> None:
        old_id = self.save(feedback())
        intent.apply(self.root, old_id, 0)
        withdraw_id = self.save(feedback(operation="withdraw", target=old_id))
        intent.apply(self.root, withdraw_id, 1)
        self.assertEqual(
            intent.search_state(intent.load_state(self.root), "", None, 6), []
        )
        self.assertEqual(intent.check(self.root)["rules"], 1)

    def test_business_fact_does_not_become_personal_rule(self) -> None:
        event_id = self.save(feedback(kind="business-fact"))
        intent.apply(self.root, event_id, 0)
        self.assertEqual(intent.load_state(self.root)["rules"], [])

    def test_lock_conflict_never_overwrites_writer(self) -> None:
        with intent.write_lock(self.root):
            with self.assertRaisesRegex(ValueError, "locked"):
                self.save(feedback())
        self.assertFalse((self.root / "data/.write.lock").exists())

    def test_unknown_schema_is_not_reset_by_init(self) -> None:
        state = intent.empty_state()
        state["schema_version"] = 99
        path = self.root / "data/state.json"
        path.write_bytes(intent.json_bytes(state))
        before = path.read_bytes()
        with self.assertRaisesRegex(ValueError, "Unsupported"):
            intent.initialize(self.root)
        self.assertEqual(path.read_bytes(), before)

    def test_malicious_event_id_cannot_escape_inbox(self) -> None:
        with self.assertRaisesRegex(ValueError, "Invalid event ID"):
            intent.apply(self.root, "../../state", 0)
        with self.assertRaises(ValueError):
            intent.safe_path(self.root, self.root / "../outside.json")

    def test_safe_path_accepts_a_store_inside_a_symlinked_temp_root(self) -> None:
        """macOS 把 /var 链到 /private/var：根没解析、目标解析过，会误判越界。"""
        with tempfile.TemporaryDirectory(prefix="intent-safe-path-") as directory:
            root = Path(directory)
            root.mkdir(parents=True, exist_ok=True)
            (root / "data").mkdir()
            self.assertEqual(intent.safe_path(root, root / "data"), root / "data")

    def test_plan_is_pure(self) -> None:
        state = intent.empty_state()
        before = deepcopy(state)
        intent.plan_event(state, {**feedback(), "event_id": "e-test"})
        self.assertEqual(state, before)

    def test_public_export_excludes_personal_data_and_runs(self) -> None:
        self.prepare_public_files()
        marker = f"private-sentinel-{self.root.name}"
        event_id = self.save(feedback(statement=marker))
        intent.apply(self.root, event_id, 0)
        (self.root / "evals/runs").mkdir()
        (self.root / "evals/runs/private.txt").write_text(marker, encoding="utf-8")
        output = self.root / "exports/public.zip"
        intent.export_bundle(self.root, "public", output)
        with zipfile.ZipFile(output) as archive:
            self.assertFalse(
                any("/data/" in name or "/runs/" in name for name in archive.namelist())
            )
            for name in archive.namelist():
                self.assertFalse(marker.encode("utf-8") in archive.read(name), name)
            manifest = json.loads(archive.read("intent-memory/manifest.json"))
            for name, digest in manifest["files"].items():
                self.assertEqual(hashlib.sha256(archive.read(name)).hexdigest(), digest)
        before = output.read_bytes()
        with self.assertRaises(FileExistsError):
            intent.export_bundle(self.root, "public", output)
        self.assertEqual(output.read_bytes(), before)

    def test_export_from_a_judgment_store_says_what_is_missing(self) -> None:
        """`intent init` 建的库只有 data/；`export` 打的是技能本体，必须说清这一点。"""
        with tempfile.TemporaryDirectory() as folder:
            store = Path(folder)
            with self.assertRaisesRegex(ValueError, "no SKILL.md or version.json"):
                intent.export_bundle(store, "public", store / "exports/a.zip")
            self.assertFalse((store / "exports").exists())

    def test_export_outside_exports_dir_names_the_allowed_dir(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            store = Path(folder)
            elsewhere = store / "bundle.zip"
            with self.assertRaisesRegex(ValueError, "exports"):
                intent.export_bundle(store, "public", elsewhere)
            self.assertFalse(elsewhere.exists())

    def test_export_onto_an_existing_bundle_names_that_file(self) -> None:
        self.prepare_public_files()
        output = self.root / "exports/same.zip"
        intent.export_bundle(self.root, "public", output)
        with self.assertRaises(FileExistsError) as caught:
            intent.export_bundle(self.root, "public", output)
        self.assertIn("already exists", str(caught.exception))
        self.assertIn(str(output), str(caught.exception))
        self.assertEqual(list((self.root / "exports").glob(".export-*")), [])

    def test_missing_item_names_the_id_and_the_way_to_list(self) -> None:
        state = intent.empty_state()
        with self.assertRaisesRegex(ValueError, "No item 'nope'"):
            intent.show_items(state, [], ["nope"], None)
        with self.assertRaisesRegex(ValueError, "intent brief"):
            intent.show_items(state, [], ["nope"], None)

    def test_os_errors_become_sentences(self) -> None:
        self.assertIn(
            "No such file: /tmp/gone.json",
            intent.explained_error(FileNotFoundError(2, "No such file", "/tmp/gone.json")),
        )
        own = FileExistsError("/tmp/a.zip already exists; remove it or choose another name")
        self.assertIn("already exists", intent.explained_error(own))

    def test_private_export_relocates_and_remains_writable(self) -> None:
        self.prepare_public_files()
        event_id = self.save(feedback())
        intent.apply(self.root, event_id, 0)
        output = self.root / "exports/private.zip"
        intent.export_bundle(self.root, "private", output)
        relocated = self.root / "relocated"
        with zipfile.ZipFile(output) as archive:
            archive.extractall(relocated)
        destination = relocated / "intent-memory"
        self.assertTrue(intent.check(destination)["ok"])
        next_id = intent.record(destination, feedback())["event_id"]
        intent.apply(destination, next_id, 1)
        self.assertEqual(intent.load_state(destination)["revision"], 2)
        self.assertEqual(intent.load_state(self.root)["revision"], 1)

    def test_missing_history_and_stale_index_are_reported(self) -> None:
        event_id = self.save(feedback())
        intent.apply(self.root, event_id, 0)
        index = self.root / "data/index.md"
        index.write_text("stale", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Index stale"):
            intent.check(self.root)
        intent.save_index(self.root, intent.load_state(self.root))
        (self.root / "data/inbox" / f"{event_id}.json").unlink()
        with self.assertRaisesRegex(ValueError, "history is missing"):
            intent.check(self.root)

    def test_history_replay_detects_candidate_promoted_outside_cli(self) -> None:
        event_id = self.save(feedback(status="candidate"))
        intent.apply(self.root, event_id, 0)
        state = intent.load_state(self.root)
        state["rules"][0]["status"] = "active"
        intent.commit_state(self.root, state)
        with self.assertRaisesRegex(ValueError, "disagree with applied source history"):
            intent.check(self.root)

    def test_disagreement_names_the_rule_and_the_field(self) -> None:
        """#24：只报「对不上」等于让人自己重放一遍历史。"""
        event_id = self.save(feedback())
        intent.apply(self.root, event_id, 0)
        state = intent.load_state(self.root)
        rule_id = state["rules"][0]["id"]
        state["rules"][0]["exclusions"] = list(state["rules"][0]["exclusions"]) + [
            "另一个项目的例外被并了进来"
        ]
        intent.commit_state(self.root, state)
        with self.assertRaises(ValueError) as caught:
            intent.check(self.root)
        message = str(caught.exception)
        self.assertIn(rule_id, message)
        self.assertIn("exclusions", message)
        self.assertIn("stored exclusions:", message)
        self.assertIn("replay exclusions:", message)
        self.assertIn("--repair", message)

    def test_repair_restores_history_and_keeps_a_backup(self) -> None:
        event_id = self.save(feedback())
        intent.apply(self.root, event_id, 0)
        state = intent.load_state(self.root)
        drifted = list(state["rules"][0]["exclusions"]) + ["另一个项目的例外被并了进来"]
        state["rules"][0]["exclusions"] = drifted
        intent.commit_state(self.root, state)
        result = intent.check(self.root, repair=True)
        self.assertTrue(result["ok"])
        report = result["repair"]
        self.assertEqual(report["rules_after"], 1)
        self.assertEqual(
            [entry["id"] for entry in report["fields_changed"]], [state["rules"][0]["id"]]
        )
        backup = self.root / report["backup"]
        self.assertTrue(backup.exists())
        kept = json.loads(backup.read_text(encoding="utf-8"))
        self.assertEqual(kept["rules"][0]["exclusions"], drifted)
        self.assertEqual(intent.load_state(self.root)["rules"][0]["exclusions"], ["当前要求改变"])
        self.assertTrue(intent.check(self.root)["ok"])

    def test_non_decision_cannot_withdraw_rule(self) -> None:
        with self.assertRaisesRegex(ValueError, "Only decision events"):
            self.save(
                feedback(kind="business-fact", operation="withdraw", target="g-test")
            )

    def test_interrupted_publication_leaves_no_visible_event(self) -> None:
        with patch.object(
            intent.os, "link", side_effect=OSError("simulated interruption")
        ):
            with self.assertRaises(OSError):
                self.save(feedback())
        self.assertEqual(list((self.root / "data/inbox").glob("*.json")), [])
        self.assertTrue(intent.check(self.root)["ok"])

    def test_linked_public_source_is_rejected(self) -> None:
        self.prepare_public_files()
        target = self.root / "scripts/linked.py"
        source = self.root / "data/secret.py"
        source.write_text("private marker", encoding="utf-8")
        try:
            target.symlink_to(source)
        except OSError as error:
            self.skipTest(f"Host does not permit symlink creation: {error}")
        with self.assertRaisesRegex(ValueError, "Linked path"):
            intent.export_files(self.root, "public")

    def test_failed_commit_does_not_partially_supersede(self) -> None:
        old_id = self.save(feedback())
        intent.apply(self.root, old_id, 0)
        new_id = self.save(feedback(supersedes=old_id))
        with patch.object(intent.os, "replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                intent.apply(self.root, new_id, 1)
        state = intent.load_state(self.root)
        self.assertEqual(state["revision"], 1)
        self.assertEqual(state["rules"][0]["status"], "active")
        self.assertEqual(intent.check(self.root)["pending_events"], 1)


    def test_derived_rule_inherits_parent_exclusions(self) -> None:
        """来源判断的例外要跟过来，重放才能和落盘结果对上。

        祖先版在写盘时做过这次并集；重放不复现，任何带 derived_from 的库
        都会在 check 里被判成漂移。
        """
        parent_id = self.save(feedback(exclusions=["父规则的外溢边界", "另一条边界"]))
        intent.apply(self.root, parent_id, 0)
        child_id = self.save(
            feedback(
                statement="子规则：只改提示文案，不改判定逻辑",
                derived_from=[parent_id],
                exclusions=["子规则自己的边界"],
            )
        )
        intent.apply(self.root, child_id, 1)
        state = intent.load_state(self.root)
        child = next(rule for rule in state["rules"] if rule["id"] == child_id)
        self.assertEqual(
            child["exclusions"], ["父规则的外溢边界", "另一条边界", "子规则自己的边界"]
        )
        self.assertTrue(intent.check(self.root)["ok"])

    def test_check_reports_integration_rows_for_this_host(self) -> None:
        """四行表是"装好了没"的唯一答案，缺哪一行就停在哪一行。"""
        workspace = Path(self.temporary.name) / "repo"
        workspace.mkdir()
        report = intent.integration_report(self.root, str(workspace), dirs=[])
        self.assertEqual(
            [row["step"] for row in report["rows"]], ["库", "项目", "钩子", "技能"]
        )
        self.assertTrue(report["rows"][0]["ok"])
        self.assertFalse(report["rows"][1]["ok"])
        self.assertTrue(report["verdict"].startswith("不可用：项目"), report["verdict"])
        text = intent.format_integration(report)
        self.assertIn("结论", text)
        self.assertIn("下一步", text)

    def test_check_turns_green_after_project_rule_and_hook(self) -> None:
        workspace = Path(self.temporary.name) / "repo"
        workspace.mkdir()
        intent.register_project(
            self.root,
            argparse.Namespace(
                id="demo",
                name="demo",
                intent="合成项目目标",
                workspace=[str(workspace)],
                expected_revision=0,
            ),
        )
        event_id = self.save(feedback(scope="project", project_id="demo"))
        intent.apply(self.root, event_id, 1)
        report = intent.integration_report(self.root, str(workspace), dirs=[])
        self.assertTrue(report["rows"][1]["ok"], report["rows"][1])
        self.assertTrue(report["rows"][2]["ok"], report["rows"][2])
        self.assertTrue(report["verdict"].startswith("可用"), report["verdict"])

    def test_project_row_hint_is_a_command_that_runs(self) -> None:
        """「下一步」要能直接粘进终端：新库先开写入，开了再给完整 project 命令。"""
        workspace = Path(self.temporary.name) / "My Repo"
        workspace.mkdir()

        self.authorize(enabled=False)
        report = intent.integration_report(self.root, str(workspace), dirs=[])
        project_row = report["rows"][1]
        self.assertIn("写入授权还没开", project_row["detail"])
        self.assertTrue(project_row["next"].startswith("intent authorize"), project_row["next"])

        self.authorize()
        report = intent.integration_report(self.root, str(workspace), dirs=[])
        project_row = report["rows"][1]
        # `project` 必填 --id / --intent / --expected-revision，缺一个就是首跑即回
        # 「required: --id, --intent, --expected-revision」。
        for flag in ("--id my-repo", '--name "My Repo"', "--expected-revision 0"):
            self.assertIn(flag, project_row["next"])

        hook_row = report["rows"][2]
        self.assertIn("先登记项目", hook_row["next"])

        intent.register_project(
            self.root,
            argparse.Namespace(
                id="my-repo",
                name="My Repo",
                intent="合成项目目标",
                workspace=[str(workspace)],
                expected_revision=0,
            ),
        )
        report = intent.integration_report(self.root, str(workspace), dirs=[])
        hook_row = report["rows"][2]
        # 项目已在库里，却让人再「登记项目」是原地打转；更隐蔽的一种原地打转是
        # 让人跑 `record --example`——它只打印模板、不写库，照做永远是「钩子没输出」。
        self.assertIn("intent learn --example", hook_row["next"])
        self.assertNotIn("record --example", hook_row["next"])
        # 钩子只贴 active 的判断，提示必须点明这两处，否则喂回去还是 candidate。
        self.assertIn("explicit_user", hook_row["next"])
        self.assertIn("status 写 active", hook_row["next"])

        payload = {
            "kind": "preference",
            "scope": "project",
            "project_id": "my-repo",
            "status": "active",
            "statement": "对外文档里的命令先用装得到的那一版跑一遍",
            "reason": "装得到的版本才算对外的真相",
            "conditions": ["写对外文档里的命令时"],
            "exclusions": ["只在本地临时跑的命令"],
            "source": {
                "type": "explicit_user",
                "reference": "synthetic-chat",
                "quote": "先用装得到的那一版跑一遍",
            },
        }
        intent.learn(self.root, payload, intent.check(self.root)["revision"])
        report = intent.integration_report(self.root, str(workspace), dirs=[])
        # 照着提示走一步就该看见钩子转通过，而不是继续给同一条提示。
        self.assertTrue(report["rows"][2]["ok"], report["rows"][2])
        self.assertTrue(report["verdict"].startswith("可用"), report["verdict"])

    def test_candidate_rules_say_why_the_hook_stays_quiet(self) -> None:
        """库里已有 candidate 时，提示要说清「没生效」而不是「没有输出」。"""
        workspace = Path(self.temporary.name) / "demo"
        workspace.mkdir()
        intent.register_project(
            self.root,
            argparse.Namespace(
                id="demo",
                name="demo",
                intent="合成项目目标",
                workspace=[str(workspace)],
                expected_revision=0,
            ),
        )
        payload = {
            "kind": "preference",
            "scope": "project",
            "project_id": "demo",
            "statement": "候选判断",
            "reason": "合成",
            "conditions": ["合成条件"],
            "exclusions": ["合成例外"],
            "source": {
                "type": "observed",
                "reference": "synthetic",
                "quote": "合成观察",
            },
        }
        intent.learn(self.root, payload, intent.check(self.root)["revision"])
        hook_row = intent.integration_report(self.root, str(workspace), dirs=[])["rows"][2]
        self.assertFalse(hook_row["ok"])
        self.assertIn("candidate", hook_row["detail"])
        self.assertIn("intent learn --example", hook_row["next"])


class CliLocaleTests(unittest.TestCase):
    """The CLI must speak UTF-8 even when the host locale says ASCII.

    A bare container or a systemd unit reaches Python with LC_ALL=C or no LANG
    at all; stdout is then encoded as ASCII and the first Chinese string either
    crashes with a traceback (--help) or is reported as a codec error instead of
    the real result. The MCP entry point always reconfigured its streams, the
    CLI did not, so these run the real entry point in a subprocess with an
    ASCII locale forced.
    """

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="cli-locale-")
        self.env = {
            key: value
            for key, value in os.environ.items()
            if key not in {"PYTHONUTF8", "PYTHONIOENCODING", "PYTHONLEGACYWINDOWSSTDIO"}
        }
        # LC_ALL=C only makes Python 3.7+ coerce itself back to UTF-8 (PEP 538/540);
        # PYTHONIOENCODING is the switch that actually forces an ASCII pipe, and it
        # is also what a legacy Windows code page degrades to.
        self.env.update({
            "LC_ALL": "C",
            "LANG": "C",
            "PYTHONIOENCODING": "ascii",
            # INTENT_HOME pins the store: on Windows Path.home() follows
            # USERPROFILE, not HOME, so without this the CLI reads the real
            # ~/.intent-memory and init has nothing new to say.
            "INTENT_HOME": self.temporary.name,
            "HOME": self.temporary.name,
        })
        self.script = str(SKILL_ROOT / "scripts/intent.py")

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def run_cli(self, *arguments: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, self.script, *arguments],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=self.env,
        )

    def test_help_survives_an_ascii_locale(self) -> None:
        result = self.run_cli("--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("usage:", result.stdout)
        self.assertNotIn("UnicodeEncodeError", result.stderr)

    def test_demo_output_is_utf8_json_under_an_ascii_locale(self) -> None:
        result = self.run_cli("demo")
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertGreater(payload["candidates"][0]["similarity"], 0.2)
        self.assertNotIn("codec", result.stderr)

class MissingStoreTests(unittest.TestCase):
    """A store that was never created must say which command creates it.

    `check` already explained itself, but every reading command went straight to
    the state file and surfaced `[Errno 2] No such file or directory:
    '/home/.../data/state.json'` — the first thing a `pip install` user sees, and
    the least useful. The message now names `intent init` and the store it looked
    at, and it is the same message from every command.
    """

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="missing-store-")
        self.env = {
            key: value
            for key, value in os.environ.items()
            if key not in {"PYTHONUTF8", "PYTHONIOENCODING"}
        }
        self.env["INTENT_HOME"] = self.temporary.name
        self.env["HOME"] = self.temporary.name
        self.script = str(SKILL_ROOT / "scripts/intent.py")

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def run_cli(self, *arguments: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, self.script, *arguments],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=self.env,
        )

    def test_reading_commands_point_at_init(self) -> None:
        # check 不再列在这里：它现在给四行验收（未建库也算「不可用：库」），
        # 退出码与 JSON 由 evals/test_check_exit_codes.py 管。
        for command in ("brief", "search", "assets"):
            with self.subTest(command=command):
                result = self.run_cli(command)
                self.assertEqual(result.returncode, 1, result.stdout)
                # Compare the decoded message, not the raw stderr: JSON escapes
                # the backslashes in a Windows path, so a substring test on the
                # raw text only ever passes on POSIX.
                message = json.loads(result.stderr)["error"]
                self.assertIn("intent init", message)
                self.assertIn(os.path.basename(self.temporary.name), message)
                self.assertNotIn("Errno", message)

    def test_init_is_still_the_way_out(self) -> None:
        self.assertEqual(self.run_cli("init").returncode, 0)
        result = self.run_cli("brief")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["revision"], 0)

    def test_init_guidance_is_readable_under_an_ascii_locale(self) -> None:
        result = self.run_cli("init")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("UnicodeEncodeError", result.stderr)
        # The Chinese consent line goes to stderr; it is the first thing an
        # ASCII locale used to kill.
        self.assertIn("authorize", result.stderr)
        self.assertIn("consent", result.stderr)


class ScopeHintTests(unittest.TestCase):
    """库里明明有判断、全局摘要却是空的：必须指出少的是 `--project`。"""

    def setUp(self) -> None:
        runs = SKILL_ROOT / "evals/runs"
        runs.mkdir(exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix="scope-hint-", dir=runs)
        self.root = Path(self.temporary.name)
        intent.initialize(self.root)
        (self.root / "data/authorization.json").write_bytes(
            intent.json_bytes(
                {
                    "enabled": True,
                    "source": "synthetic-test",
                    "quote": "允许在这个测试资料库持续记录和整理。",
                }
            )
        )

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def add_project(self, project_id: str, revision: int) -> None:
        intent.register_project(
            self.root,
            argparse.Namespace(
                id=project_id,
                name=project_id,
                intent="合成项目目标",
                workspace=[],
                expected_revision=revision,
            ),
        )

    def test_hint_only_when_projects_hold_the_rules(self) -> None:
        empty = intent.build_brief(intent.load_state(self.root), [], "", None)
        self.assertNotIn("hint", empty, "空库不该冒出提示")

        self.add_project("alpha", 0)
        intent.learn(
            self.root,
            feedback(scope="project", project_id="alpha", kind="project-decision"),
            1,
        )
        state = intent.load_state(self.root)
        brief = intent.build_brief(state, [], "", None)
        self.assertEqual(brief["rules"], [])
        self.assertIn("alpha", brief["hint"])
        self.assertIn("--project", brief["hint"])

        scoped = intent.build_brief(state, [], "", "alpha")
        self.assertTrue(scoped["rules"])
        self.assertNotIn("hint", scoped, "按项目看得到的时候不该再提示")

    def test_hint_absent_once_global_rule_exists(self) -> None:
        self.add_project("alpha", 0)
        intent.learn(
            self.root,
            feedback(scope="project", project_id="alpha", kind="project-decision"),
            1,
        )
        intent.learn(self.root, feedback(), 2)
        brief = intent.build_brief(intent.load_state(self.root), [], "", None)
        self.assertEqual(len(brief["rules"]), 1)
        self.assertNotIn("hint", brief)

    def test_candidate_rule_says_why_the_brief_is_empty(self) -> None:
        """learn 默认写 candidate：此时 brief 空着，必须点明「还差一次 active」。

        没有这句时，`check` 说 rules:1 而 `brief` 是 rules:[]，看起来就是丢了。
        """
        intent.learn(self.root, feedback(status="candidate"), 0)
        brief = intent.build_brief(intent.load_state(self.root), [], "", None)
        self.assertEqual(brief["rules"], [])
        self.assertIn("candidate", brief["hint"])
        self.assertIn("active", brief["hint"])

        intent.learn(self.root, feedback(), 1)
        state = intent.load_state(self.root)
        active = intent.build_brief(state, [], "", None)
        self.assertEqual(len(active["rules"]), 1, "确认一次只该留一条判断")
        self.assertEqual(len(state["rules"]), 2, "旧候选留档但状态不再是 candidate")
        self.assertNotIn("hint", active, "候选已被这次 active 关掉，不该再提示")

    def test_candidate_hint_stays_out_of_a_scoped_brief(self) -> None:
        self.add_project("alpha", 0)
        intent.learn(
            self.root,
            feedback(scope="project", project_id="alpha", status="candidate"),
            1,
        )
        global_brief = intent.build_brief(intent.load_state(self.root), [], "", None)
        self.assertNotIn("hint", global_brief, "全局摘要不该管项目里的候选")

    def test_candidate_hint_names_a_global_candidate_in_a_scoped_brief(self) -> None:
        """配方第 4 步的模板是 scope=global；照着走完再看 --project demo，rules 为空。

        只说同一作用域的候选不够：方向反过来（看项目、候选在全局）同样是静默空。
        """
        self.add_project("demo", 0)
        intent.learn(self.root, feedback(status="candidate"), 1)
        brief = intent.build_brief(intent.load_state(self.root), [], "", "demo")
        self.assertEqual(brief["rules"], [])
        self.assertIn("global", brief["hint"])
        self.assertIn("demo", brief["hint"])
        self.assertIn("active", brief["hint"])
    def test_search_carries_the_same_hint(self) -> None:
        self.add_project("alpha", 0)
        intent.learn(
            self.root,
            feedback(
                scope="project",
                project_id="alpha",
                kind="project-decision",
                statement="角度值左对齐",
            ),
            1,
        )
        argv = ["intent.py", "--root", str(self.root), "search", "--query", "角度"]
        out = io.StringIO()
        with patch("sys.argv", argv), contextlib.redirect_stdout(out):
            self.assertEqual(intent.main(), 0)
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["matches"], [])
        self.assertIn("alpha", payload["hint"])


class CliHelpTests(unittest.TestCase):
    """`--help` 是唯一不需要读文档的入口：不许留空。"""

    def test_every_subcommand_explains_itself(self) -> None:
        script = SKILL_ROOT / "scripts/intent.py"
        listing = subprocess.run(
            [sys.executable, "-X", "utf8", str(script), "--help"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(listing.returncode, 0)
        usage = listing.stdout.split("positional arguments:")[0]
        braced = re.search(r"\{([a-z][a-z,\-]+)\}", usage)
        self.assertIsNotNone(braced, "usage 里应该有子命令清单")
        commands = braced.group(1).split(",")
        self.assertGreaterEqual(len(commands), 20, "子命令列表不该只剩几个")
        for command in commands:
            result = subprocess.run(
                [sys.executable, "-X", "utf8", str(script), command, "--help"],
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, command)
            self.assertIn("options:", result.stdout, command)
            # 只看 options 段：usage 段折行也会出现「像选项」的行，但那里没有说明可看
            lines = result.stdout.splitlines()
            lines = lines[lines.index("options:") + 1 :]
            bare = []
            for index, line in enumerate(lines):
                stripped = line.strip()
                if not re.fullmatch(r"-{1,2}[a-z][\w-]*(?: [A-Z\[][^\s]*)?", stripped):
                    continue
                following = lines[index + 1] if index + 1 < len(lines) else ""
                # 只要下一行有缩进就算写了说明：argparse 的缩进宽度随 Python
                # 版本和最长选项变化（3.12 是 24，3.13 是 23），钉死数字会误红。
                if not following.startswith("  ") or not following.strip():
                    bare.append(stripped)
            self.assertEqual(bare, [], f"{command} 有选项没写说明：{bare}")
            # 选项之外还得有一句它做什么：旧版只写 help=（进了父级列表），
            # 子命令自己的 --help 首段是空的，`intent brief --help` 看完仍不知道用途。
            head = result.stdout.split("options:")[0]
            described = [
                line
                for line in head.splitlines()
                if line.strip() and not line.startswith(("usage:", " ")) and "usage:" not in line
            ]
            self.assertTrue(described, f"{command} 的 --help 没有一句说明它做什么")

    def test_quickstart_in_help_matches_the_real_flag_names(self) -> None:
        script = SKILL_ROOT / "scripts/intent.py"
        result = subprocess.run(
            [sys.executable, "-X", "utf8", str(script), "--help"],
            capture_output=True,
            text=True,
        )
        self.assertIn("intent authorize --source", result.stdout)
        self.assertIn("intent learn --input", result.stdout)
        self.assertIn("--project", result.stdout.split("第一次用")[-1])
        self.assertIn(
            "换成真实原话",
            result.stdout.split("第一次用")[-1],
            "配方第 4→5 步之间必须写明模板要先换成真实原话：原样交回必被拒绝",
        )


class AuthorizePayloadTests(unittest.TestCase):
    """`init` 之后第二个命令。旧报错只给内部字段名 authorization.source/quote。"""

    def test_missing_flag_names_the_flag_and_shows_the_shape(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="authorize-payload-")
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name) / "store"
        root.mkdir(parents=True)
        intent.initialize(root)
        for kwargs in (
            {"source": None, "quote": None},
            {"source": "chat", "quote": None},
            {"source": None, "quote": "他们的原话"},
        ):
            with self.assertRaises(ValueError) as caught:
                intent.set_authorization(root, **kwargs)
            message = str(caught.exception)
            self.assertIn("--source", message)
            self.assertIn("--quote", message)
            self.assertIn("intent authorize", message)
            self.assertNotIn("authorization.source", message)


class AssessPayloadTests(unittest.TestCase):
    """README 说 assess 只要「一句原话 + 一个出处」，照这句手写常漏 kind/scope。

    旧报错把这两种情况分别说成 `Unknown event kind None` 与 `Unknown scope None`，
    读到的人只能回头翻文档才知道差的是哪个字段。这里钉住：报错点名缺的字段，
    并给一份能直接改的最小输入。
    """

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="assess-payload-")
        self.home = Path(self.temporary.name)
        self.env = {k: v for k, v in os.environ.items() if k != "INTENT_HOME"}
        self.env["INTENT_HOME"] = str(self.home / "store")
        self.env["HOME"] = str(self.home)
        self.script = str(SKILL_ROOT / "scripts" / "intent.py")
        subprocess.run(
            [sys.executable, "-X", "utf8", self.script, "init"],
            capture_output=True, text=True, env=self.env, check=True,
        )

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def assess(self, payload: dict) -> subprocess.CompletedProcess:
        path = self.home / "q.json"
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return subprocess.run(
            [sys.executable, "-X", "utf8", self.script, "assess", "--input", str(path)],
            capture_output=True, text=True, encoding="utf-8", env=self.env,
        )

    def test_missing_kind_and_scope_are_named(self) -> None:
        result = self.assess(
            {"statement": "把超时改成 20 秒", "source": {"type": "explicit_user"}}
        )
        self.assertEqual(result.returncode, 1)
        said = result.stdout + result.stderr
        self.assertIn("`kind`", said)
        self.assertIn("`scope`", said)
        # 报错外面还套一层 JSON 转义，所以只看关键词是否都在
        self.assertIn("smallest working input", said)
        self.assertIn("preference", said, "要给一份能直接改的输入")

    def test_missing_scope_says_which_field(self) -> None:
        result = self.assess(
            {"kind": "preference", "statement": "把超时改成 20 秒"}
        )
        self.assertEqual(result.returncode, 1)
        said = result.stdout + result.stderr
        self.assertIn("`scope`", said)
        self.assertIn("project_id", said)


class FirstRulePayloadTests(unittest.TestCase):
    """装完包的人手上没有 templates/feedback.json，第一条判断得能自己长出来。

    旧版的第一处坑不是逻辑错，是「第一个该问的人不在屋里」：`learn --input`
    要一份 JSON，帮助里列了七个字段名却不说哪些必填、取值有哪几种；包里的
    七步快速开始第 4 步还指向 `templates/feedback.json`——那个文件不在 wheel
    里。缺文件时报 `[Errno 2]`，坏 JSON 时报 `Expecting value: line 1 column 1`，
    kind 写错时报 `Unknown event kind` 且不说什么才算对。
    """

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="first-rule-")
        self.home = Path(self.temporary.name)
        self.env = {
            key: value
            for key, value in os.environ.items()
            if key not in {"PYTHONUTF8", "PYTHONIOENCODING", "INTENT_HOME"}
        }
        self.env["INTENT_HOME"] = str(self.home / "store")
        self.env["HOME"] = str(self.home)
        self.script = str(SKILL_ROOT / "scripts/intent.py")
        self.run_cli("init")
        self.run_cli("authorize", "--source", "synthetic-fixture", "--quote", "这些话以后照做")

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def run_cli(self, *arguments: str, stdin: str | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-X", "utf8", self.script, *arguments],
            capture_output=True,
            text=True,
            encoding="utf-8",
            input=stdin,
            env=self.env,
        )

    def example(self) -> dict:
        result = self.run_cli("learn", "--example")
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertIn("模板", result.stderr)
        return payload

    def real_rule(self) -> dict:
        """把模板里的示例文字换成真实发生的原话。"""
        payload = self.example()
        payload.update(
            statement="对外发的数字先跑一遍基准，对不上就不发",
            reason="发一次带错数字的版本比晚一天发贵",
            conditions=["这条数字要对外"],
            exclusions=["只是本地看看"],
        )
        payload["source"].update(reference="synthetic-fixture", quote="对不上就不发")
        return payload

    def write(self, name: str, payload: object) -> Path:
        path = self.home / name
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return path

    def test_example_is_refused_verbatim(self) -> None:
        path = self.write("example.json", self.example())
        result = self.run_cli("learn", "--input", str(path), "--expected-revision", "0")
        self.assertEqual(result.returncode, 1)
        message = json.loads(result.stderr)["error"]
        self.assertIn("示例", message)
        self.assertNotIn("revision", message.lower())

    def test_edited_example_teaches_the_first_rule(self) -> None:
        path = self.write("real.json", self.real_rule())
        result = self.run_cli("learn", "--input", str(path), "--expected-revision", "0")
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertFalse(payload["already_applied"])
        self.assertEqual(payload["revision"], 1)

    def test_stdin_is_an_input_too(self) -> None:
        text = json.dumps(self.real_rule(), ensure_ascii=False)
        result = self.run_cli("learn", "--input", "-", "--expected-revision", "0", stdin=text)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["revision"], 1)

    def test_missing_file_names_the_flag_and_the_path(self) -> None:
        missing = self.home / "not-here.json"
        result = self.run_cli("learn", "--input", str(missing), "--expected-revision", "0")
        self.assertEqual(result.returncode, 1)
        message = json.loads(result.stderr)["error"]
        self.assertIn("--input", message)
        self.assertIn("not-here.json", message)
        self.assertIn("--example", message)
        self.assertNotIn("Errno", message)

    def test_bad_json_names_the_file_and_the_position(self) -> None:
        path = self.home / "broken.json"
        path.write_text("{ nope", encoding="utf-8")
        result = self.run_cli("learn", "--input", str(path), "--expected-revision", "0")
        self.assertEqual(result.returncode, 1)
        message = json.loads(result.stderr)["error"]
        self.assertIn("broken.json", message)
        self.assertIn("line 1", message)
        self.assertNotIn("Traceback", result.stderr)

    def test_unknown_kind_lists_what_is_allowed(self) -> None:
        payload = self.real_rule()
        payload["kind"] = "rule"
        path = self.write("kind.json", payload)
        result = self.run_cli("learn", "--input", str(path), "--expected-revision", "0")
        self.assertEqual(result.returncode, 1)
        message = json.loads(result.stderr)["error"]
        for kind in ("preference", "project-decision", "goal-change"):
            self.assertIn(kind, message)

    def test_input_and_example_are_mutually_exclusive(self) -> None:
        result = self.run_cli(
            "learn", "--example", "--input", "x.json", "--expected-revision", "0"
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("not allowed with", result.stderr)


class RecordOutcomePayloadTests(unittest.TestCase):
    """`record` / `outcome` 的帮助只写「JSON 文件」，人被卡在同一处。

    `learn` 在 0.6.27 之前已经有 `--example`，但另外两条写事件的路没有：
    `record --input {}` 只回「Unknown event kind None」，`outcome` 只回
    「outcome requires application with assessment」——都不说 assessment 里
    该有哪几个键。这里钉住三件事：模板可打印、照抄被拒、改了能落地。
    """

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="record-outcome-")
        self.home = Path(self.temporary.name)
        self.env = {
            key: value
            for key, value in os.environ.items()
            if key not in {"PYTHONUTF8", "PYTHONIOENCODING", "INTENT_HOME"}
        }
        self.env["INTENT_HOME"] = str(self.home / "store")
        self.env["HOME"] = str(self.home)
        self.script = str(SKILL_ROOT / "scripts/intent.py")
        self.run_cli("init")
        self.run_cli("authorize", "--source", "synthetic-fixture", "--quote", "这些话以后照做")

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def run_cli(self, *arguments: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-X", "utf8", self.script, *arguments],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=self.env,
        )

    def write(self, name: str, payload: object) -> Path:
        path = self.home / name
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return path

    @staticmethod
    def make_real(payload: dict) -> dict:
        payload = json.loads(json.dumps(payload))
        for field in ("statement", "reason"):
            payload[field] = payload[field].replace("示例：", "")
        for field in ("conditions", "exclusions"):
            payload[field] = [item.replace("示例：", "") for item in payload[field]]
        payload["source"].update(reference="synthetic-fixture", quote="跑出来的，不是原话")
        return payload

    def test_record_example_prints_a_usable_event(self) -> None:
        result = self.run_cli("record", "--example")
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertIn("kind", payload)
        self.assertIn("示例", result.stderr)
        self.assertIn("apply", result.stderr)

    def test_record_refuses_the_template_verbatim(self) -> None:
        example = json.loads(self.run_cli("record", "--example").stdout)
        path = self.write("record-template.json", example)
        result = self.run_cli("record", "--input", str(path))
        self.assertEqual(result.returncode, 1)
        message = json.loads(result.stderr)["error"]
        self.assertIn("record --example", message)
        self.assertIn("示例", message)

    def test_recorded_event_waits_in_the_inbox(self) -> None:
        example = json.loads(self.run_cli("record", "--example").stdout)
        path = self.write("record-real.json", self.make_real(example))
        result = self.run_cli("record", "--input", str(path))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)["event_id"].startswith("e-"))
        check = json.loads(self.run_cli("check").stdout)
        self.assertEqual(check["pending_events"], 1)
        self.assertEqual(check["revision"], 0)

    def test_outcome_example_names_the_assessment_keys(self) -> None:
        result = self.run_cli("outcome", "--example")
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["kind"], "application")
        for key in ("result", "failure_stage", "evidence", "context_chars"):
            self.assertIn(key, payload["assessment"])
        self.assertIn("verified", result.stderr)

    def test_outcome_edited_example_is_applied(self) -> None:
        example = json.loads(self.run_cli("outcome", "--example").stdout)
        path = self.write("outcome-real.json", self.make_real(example))
        result = self.run_cli("outcome", "--input", str(path), "--expected-revision", "0")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["revision"], 1)

    def test_outcome_missing_assessment_points_at_the_example(self) -> None:
        path = self.write("no-assessment.json", {"kind": "application"})
        result = self.run_cli("outcome", "--input", str(path), "--expected-revision", "0")
        self.assertEqual(result.returncode, 1)
        message = json.loads(result.stderr)["error"]
        self.assertIn("assessment", message)
        self.assertIn("outcome --example", message)

    def test_revision_conflict_prints_both_numbers(self) -> None:
        example = json.loads(self.run_cli("record", "--example").stdout)
        path = self.write("conflict.json", self.make_real(example))
        recorded = self.run_cli("record", "--input", str(path))
        event_id = json.loads(recorded.stdout)["event_id"]
        result = self.run_cli("apply", "--event", event_id, "--expected-revision", "7")
        self.assertEqual(result.returncode, 1)
        message = json.loads(result.stderr)["error"]
        self.assertIn("Revision conflict", message)
        self.assertIn("expected 7", message)
        self.assertIn("store is at 0", message)


if __name__ == "__main__":
    unittest.main()
