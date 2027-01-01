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

    def test_ambiguous_workspace_names_both_projects_and_the_next_step(self) -> None:
        """目录重叠时别只说 Ambiguous：点名是哪几个项目、各自绑哪，再给下一步。"""
        parent = str(self.root / "product")
        child = parent + "/shop"
        state = {
            "projects": {
                "outer": {"name": "外层项目", "workspaces": [parent]},
                "inner": {"name": "子项目", "workspaces": [child]},
                "other": {"name": "别的项目", "workspaces": [str(self.root / "x")]},
            }
        }
        with self.assertRaises(ValueError) as caught:
            intent.resolve_project(state, None, child + "/src")
        msg = str(caught.exception)
        self.assertIn("同时登记在 2 个项目下", msg)
        self.assertIn("「outer」（外层项目）", msg)
        self.assertIn("「inner」（子项目）", msg)
        self.assertNotIn("other", msg, "没命中的项目不要列进来")
        self.assertIn("--project <id>", msg, "要给能照抄的指定方式")

    def test_explicit_project_that_does_not_match_the_directory_is_named(self) -> None:
        """显式指定了项目却和目录对不上时，说清是哪个项目对不上。"""
        workspace = str(self.root / "product")
        state = {
            "projects": {
                "alpha": {"name": "甲", "workspaces": [workspace]},
                "beta": {"name": "乙", "workspaces": [str(self.root / "w2")]},
            }
        }
        with self.assertRaises(ValueError) as caught:
            intent.resolve_project(state, "beta", workspace)
        msg = str(caught.exception)
        self.assertIn("你说的项目「beta」跟这个目录对不上", msg)
        self.assertIn("「alpha」（甲）", msg)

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

    def test_show_missing_item_lists_the_ids_the_store_has(self) -> None:
        """`show --id` 打错时，原来只说 not found；现在得把库里有的 id 摆出来。"""
        rule_id = intent.learn(self.root, feedback(), 0)["event_id"]
        state = intent.load_state(self.root)
        with self.assertRaises(ValueError) as caught:
            intent.show_items(
                state, intent.read_events(self.root, state), ["e-nope"], None
            )
        message = str(caught.exception)
        self.assertIn("库里没有 id「e-nope」", message)
        self.assertIn(rule_id, message)
        self.assertIn("intent search --query", message)

    def test_show_missing_item_in_an_empty_store_points_at_record_and_demo(
        self,
    ) -> None:
        """空库打错 id 时，得指向「先记一条」与 `intent demo`，别让人以为库坏了。"""
        state = intent.load_state(self.root)
        with self.assertRaises(ValueError) as caught:
            intent.show_items(
                state, intent.read_events(self.root, state), ["e-nope"], None
            )
        message = str(caught.exception)
        self.assertIn("还没记过任何东西", message)
        self.assertIn("intent record --input", message)
        self.assertIn("intent demo", message)

    def test_show_item_of_another_project_names_the_owner(self) -> None:
        """拿别的项目的 id 查时，要说它属于哪个项目，而不是只说找不到。"""
        self.project("alpha", 0)
        self.project("beta", 1)
        local_id = intent.learn(
            self.root, feedback(scope="project", project_id="alpha"), 2
        )["event_id"]
        state = intent.load_state(self.root)
        with self.assertRaises(ValueError) as caught:
            intent.show_items(
                state, intent.read_events(self.root, state), [local_id], "beta"
            )
        message = str(caught.exception)
        self.assertIn("是项目「alpha」下的判断", message)
        self.assertIn(f"intent show --id {local_id} --project alpha", message)

    def test_brief_candidate_hint_uses_the_id_flag_show_requires(self) -> None:
        """`show` 只吃 --id；提示语必须照着敲得通。"""
        self.project("alpha", 0)
        intent.learn(
            self.root,
            feedback(status="candidate", statement="同类问题优先复用已确认判断（待确认）"),
            1,
        )
        state = intent.load_state(self.root)
        hint = intent.build_brief(state, [], "已确认判断", "alpha")["candidate_hint"]
        self.assertIn("intent show --id <id>", hint["note"])
        self.assertNotIn("intent show <id>", hint["note"])

    def test_plan_event_on_an_unregistered_project_lists_the_registered_ones(
        self,
    ) -> None:
        """往没登记的项目里落事件时，要说清这个项目不存在、库里有哪些、怎么登记。"""
        state = intent.load_state(self.root)
        event = feedback(
            event_id="e-plan-ghost",
            scope="project",
            project_id="ghost",
            kind="project-decision",
        )
        with self.assertRaises(ValueError) as caught:
            intent.plan_event(state, event)
        message = str(caught.exception)
        self.assertIn("项目「ghost」还没登记", message)
        self.assertIn("还没登记过任何项目", message)
        self.assertIn("intent project --id ghost", message)
        self.project("alpha", 0)
        state = intent.load_state(self.root)
        with self.assertRaises(ValueError) as caught:
            intent.plan_event(state, event)
        self.assertIn("alpha（alpha）", str(caught.exception))

    def test_plan_event_supersede_with_an_unknown_target_lists_the_ids(
        self,
    ) -> None:
        """替代一个不存在的 id 时，别只说 missing；把现有判断摆出来。"""
        rule_id = intent.learn(self.root, feedback(), 0)["event_id"]
        state = intent.load_state(self.root)
        with self.assertRaises(ValueError) as caught:
            intent.plan_event(
                state, feedback(event_id="e-plan-1", supersedes="e-nope")
            )
        message = str(caught.exception)
        self.assertIn("「e-nope」在库里不存在", message)
        self.assertIn(rule_id, message)
        self.assertIn("intent search --query", message)

    def test_plan_event_supersede_of_a_retired_rule_names_its_status(self) -> None:
        """拿已经关掉的判断当替代对象时，要说它现在是什么状态、怎么看。"""
        rule_id = intent.learn(self.root, feedback(), 0)["event_id"]
        state = intent.load_state(self.root)
        state["rules"][0]["status"] = "withdrawn"
        with self.assertRaises(ValueError) as caught:
            intent.plan_event(
                state, feedback(event_id="e-plan-2", supersedes=rule_id)
            )
        message = str(caught.exception)
        self.assertIn(f"「{rule_id}」现在已经是 withdrawn", message)
        self.assertIn(f"intent show --id {rule_id}", message)

    def test_plan_event_scope_change_names_both_sides(self) -> None:
        """替代时偷偷换归属，得说清旧的是全局、新的是哪个项目。"""
        self.project("alpha", 0)
        global_id = intent.learn(self.root, feedback(), 1)["event_id"]
        state = intent.load_state(self.root)
        event = feedback(
            event_id="e-plan-3",
            scope="project",
            project_id="alpha",
            kind="project-decision",
            supersedes=global_id,
        )
        with self.assertRaises(ValueError) as caught:
            intent.plan_event(state, event)
        message = str(caught.exception)
        self.assertIn("是全局的", message)
        self.assertIn("项目「alpha」", message)
        self.assertIn("单独发一条明确的判断", message)

    def test_plan_event_derived_from_an_unknown_parent_names_the_id(self) -> None:
        """祖先版 id 写错时，点出这个 id，而不是只说 unknown parent。"""
        state = intent.load_state(self.root)
        with self.assertRaises(ValueError) as caught:
            intent.plan_event(
                state, feedback(event_id="e-plan-4", derived_from=["e-ghost"])
            )
        message = str(caught.exception)
        self.assertIn("「e-ghost」在库里不存在", message)
        self.assertIn("derived_from", message)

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
        with self.assertRaisesRegex(ValueError, "写入默认是关的"):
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
        with self.assertRaisesRegex(ValueError, "只能先记成 candidate") as caught:
            self.save(event)
        self.assertIn("inferred", str(caught.exception), "把来源类型原样说出来")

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
        with self.assertRaisesRegex(ValueError, "库的 revision 已经是"):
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
        with self.assertRaisesRegex(ValueError, "库的 revision 已经是"):
            intent.learn(self.root, feedback(), 3)
        with self.assertRaisesRegex(ValueError, "「unknown」还没登记"):
            intent.learn(self.root, feedback(scope="project", project_id="unknown"), 0)
        self.assertEqual(list((self.root / "data/inbox").glob("*.json")), [])

    def test_learn_preserves_authorization_and_lock_boundaries(self) -> None:
        self.authorize(False)
        with self.assertRaisesRegex(ValueError, "写入默认是关的"):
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
        with self.assertRaisesRegex(ValueError, "归属对不上"):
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
        with self.assertRaisesRegex(ValueError, "只认 1"):
            intent.initialize(self.root)
        self.assertEqual(path.read_bytes(), before)

    def test_malicious_event_id_cannot_escape_inbox(self) -> None:
        with self.assertRaisesRegex(ValueError, "「事件 id」该填 id，不是文件路径：「../../state」"):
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
        with self.assertRaises(intent.StoreCheckError) as caught:
            intent.check(self.root)
        self.assertIn("data/index.md", str(caught.exception))
        self.assertIn("intent index", str(caught.exception), "得给出那条真能修好的命令")
        intent.save_index(self.root, intent.load_state(self.root))
        (self.root / "data/inbox" / f"{event_id}.json").unlink()
        with self.assertRaisesRegex(ValueError, "少了已经应用过的事件"):
            intent.check(self.root)

    def test_history_replay_detects_candidate_promoted_outside_cli(self) -> None:
        event_id = self.save(feedback(status="candidate"))
        intent.apply(self.root, event_id, 0)
        state = intent.load_state(self.root)
        state["rules"][0]["status"] = "active"
        intent.commit_state(self.root, state)
        with self.assertRaisesRegex(ValueError, "判断跟已应用的事件历史对不上"):
            intent.check(self.root)

    def test_drift_report_names_the_rule_and_the_field(self) -> None:
        """只说一句 disagree，用户没法定位；要说清哪条判断的哪个字段、两边各是什么。"""
        event_id = self.save(feedback(status="candidate"))
        intent.apply(self.root, event_id, 0)
        state = intent.load_state(self.root)
        rule_id = state["rules"][0]["id"]
        state["rules"][0]["status"] = "active"
        intent.commit_state(self.root, state)
        with self.assertRaises(ValueError) as caught:
            intent.check(self.root)
        message = str(caught.exception)
        self.assertIn(rule_id, message)
        self.assertIn("status", message)
        self.assertIn("库里", message)
        self.assertIn("重放", message)
        self.assertIn("intent check --repair", message)

    def test_repair_restores_rules_and_keeps_a_backup(self) -> None:
        event_id = self.save(feedback(status="candidate"))
        intent.apply(self.root, event_id, 0)
        state = intent.load_state(self.root)
        state["rules"][0]["status"] = "active"
        intent.commit_state(self.root, state)
        repaired = intent.check(self.root, repair=True)["repaired"]
        self.assertIsNotNone(repaired)
        backup = Path(repaired["backup"])
        self.assertTrue(backup.exists(), "修之前要留原件，否则用户没法回退")
        self.assertEqual(json.loads(backup.read_text(encoding="utf-8"))["rules"][0]["status"], "active")
        self.assertEqual(intent.load_state(self.root)["rules"][0]["status"], "candidate")
        # 修完之后再核一次必须是绿的，而且不该再报 repaired。
        self.assertIsNone(intent.check(self.root)["repaired"])

    def test_repair_reports_rules_only_seen_on_one_side(self) -> None:
        event_id = self.save(feedback(status="candidate"))
        intent.apply(self.root, event_id, 0)
        state = intent.load_state(self.root)
        extra = dict(state["rules"][0], id="g-invented-by-hand", statement="手工塞进来的判断")
        state["rules"].append(extra)
        intent.commit_state(self.root, state)
        repaired = intent.check(self.root, repair=True)["repaired"]
        self.assertEqual(repaired["removed"], ["g-invented-by-hand"])
        self.assertEqual(repaired["restored"], [])
        self.assertEqual([rule["id"] for rule in intent.load_state(self.root)["rules"]], [event_id])

    def test_invalid_rule_status_names_the_rule(self) -> None:
        """库里几百条判断时，「Invalid rule status」等于让人从头翻一遍。"""
        event_id = self.save(feedback(status="candidate"))
        intent.apply(self.root, event_id, 0)
        state = intent.load_state(self.root)
        state["rules"][0]["status"] = "retired"
        intent.commit_state(self.root, state)
        with self.assertRaisesRegex(ValueError, event_id):
            intent.check(self.root)
        with self.assertRaisesRegex(ValueError, "retired"):
            intent.check(self.root)

    def test_broken_store_does_not_advise_init_again(self) -> None:
        """库已经存在却报错时，"再 init 一次"是错的方向。"""
        event_id = self.save(feedback(status="candidate"))
        intent.apply(self.root, event_id, 0)
        state = intent.load_state(self.root)
        state["rules"][0]["status"] = "retired"
        intent.commit_state(self.root, state)
        report = intent.integration_report(self.root, str(self.root))
        library = report["rows"][0]
        self.assertFalse(library["ok"])
        self.assertNotIn("intent init", library["next"])
        self.assertIn("data", library["next"])

    def test_brief_names_a_global_candidate_in_a_scoped_brief(self) -> None:
        """带 --project 查时，一条 global 候选原来完全看不见：库里明明有，brief 回空。"""
        self.project("alpha", 0)
        candidate_id = intent.learn(
            self.root,
            feedback(status="candidate", statement="同类问题优先复用已确认判断（待确认）"),
            1,
        )["event_id"]
        state = intent.load_state(self.root)
        brief = intent.build_brief(state, [], "已确认判断", "alpha")
        self.assertEqual(brief["rules"], [])
        hint = brief["candidate_hint"]
        self.assertEqual(hint["count"], 1)
        self.assertEqual(hint["candidates"][0]["id"], candidate_id)
        self.assertEqual(hint["candidates"][0]["scope"], "global")
        self.assertIn("还没确认", hint["note"])

    def test_brief_does_not_leak_another_projects_candidate(self) -> None:
        """global 查询不该看见别的项目的候选；候选同样有项目边界。"""
        self.project("alpha", 0)
        self.project("beta", 1)
        intent.learn(
            self.root,
            feedback(
                scope="project",
                project_id="beta",
                kind="project-decision",
                statement="beta 的金额列右对齐",
                status="candidate",
            ),
            2,
        )
        state = intent.load_state(self.root)
        self.assertNotIn("candidate_hint", intent.build_brief(state, [], "金额列", "alpha"))
        self.assertNotIn("candidate_hint", intent.build_brief(state, [], "金额列", None))
        self.assertIn("candidate_hint", intent.build_brief(state, [], "金额列", "beta"))

    def test_brief_candidate_hint_stays_inside_the_budget(self) -> None:
        """提示不能把「预算装得下」这件事说错：装不下就只留条数，再装不下就不放。"""
        self.project("alpha", 0)
        intent.learn(self.root, feedback(status="candidate"), 1)
        state = intent.load_state(self.root)
        tight = intent.build_brief(state, [], "已确认判断", "alpha", budget=1)
        self.assertTrue(tight["budget_exceeded"])
        self.assertNotIn("candidate_hint", tight)
        roomy = intent.build_brief(state, [], "已确认判断", "alpha")
        self.assertIn("candidate_hint", roomy)
        self.assertLessEqual(
            len(json.dumps(roomy, ensure_ascii=False, separators=(",", ":"))), 6000
        )

    def test_non_decision_cannot_withdraw_rule(self) -> None:
        with self.assertRaisesRegex(ValueError, "不能拿去撤下判断") as caught:
            self.save(
                feedback(kind="business-fact", operation="withdraw", target="g-test")
            )
        self.assertIn("business-fact", str(caught.exception), "把事件形态原样说出来")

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
        with self.assertRaisesRegex(ValueError, "符号链接"):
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
        # 占位符要换成真名，不然用户还得先想 PROJECT 是什么。
        self.assertIn('intent project --name "repo"', report["rows"][1]["next"])
        self.assertNotIn("--name PROJECT", report["rows"][1]["next"])
        self.assertTrue(report["verdict"].startswith("不可用：项目"), report["verdict"])
        text = intent.format_integration(report)
        self.assertIn("结论", text)
        self.assertIn("下一步", text)

    def test_init_write_hint_shows_the_authorize_shape(self) -> None:
        """写入关着是设计，但第一次 init 的人得看到到底怎么打开。"""
        self.assertIn("intent authorize --source", intent.INIT_WRITE_HINT)
        self.assertIn("--quote", intent.INIT_WRITE_HINT)
        self.assertIn("关", intent.INIT_WRITE_HINT, "得说清是默认关，不是装坏了")

    def test_writes_off_names_the_command_that_opens_it(self) -> None:
        """写入关着时，被拦下来的那条命令得顺手给出开写入的命令，不能只丢一句英文墙。"""
        self.authorize(False)
        with self.assertRaises(ValueError) as caught:
            intent.authorize(self.root)
        message = str(caught.exception)
        self.assertIn("intent authorize --source", message)
        self.assertIn("写入默认是关的", message)
        self.assertIn("--quote", message)

    def test_the_project_command_printed_to_new_users_actually_runs(self) -> None:
        """提示里那条命令要能原样跑通，不然就是把死路写在了脸上。

        `project` 早先还要 --id 和 --expected-revision，新人既不知道 id 规则，
        也拿不到版本号；提示里却只给了 --name。这条测试真的把命令塞进 shell 跑一遍。
        """
        import subprocess
        import sys

        workspace = Path(self.temporary.name) / "my repo"
        workspace.mkdir()
        printed = intent.project_command("my repo", workspace)
        self.assertIn('--intent "', printed, "--intent 是本人那句话，得留给他填")
        self.assertNotIn("PROJECT", printed)
        command = (
            f'"{sys.executable}" -X utf8 "{SKILL_ROOT / "scripts/intent.py"}" '
            f'--root "{self.root}" ' + printed.removeprefix("intent ")
        )
        command = command.replace('"这个仓库在做什么"', '"记这个仓库的判断"')
        done = subprocess.run(
            command, shell=True, capture_output=True, text=True, encoding="utf-8"
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        state = intent.load_state(self.root)
        self.assertIn("my-repo", state["projects"], "id 应该由名字自己折出来")
        self.assertEqual(
            state["projects"]["my-repo"]["workspaces"], [str(workspace)]
        )

    def test_project_without_workspace_binds_the_directory_it_ran_in(self) -> None:
        """站在仓库里跑 project 没给 --workspace：绑当前目录，别建一个死的项目。"""
        here = Path(self.temporary.name) / "repo"
        here.mkdir()
        with patch.object(intent.os, "getcwd", return_value=str(here)):
            result = intent.register_project(
                self.root,
                argparse.Namespace(
                    id="demo",
                    name="demo",
                    intent="合成项目目标",
                    workspace=None,
                    expected_revision=0,
                ),
            )
        self.assertEqual(result["workspaces"], [str(here)], result)
        state = intent.load_state(self.root)
        self.assertEqual(state["projects"]["demo"]["workspaces"], [str(here)])

    def test_chinese_name_in_a_repo_borrows_that_directory_as_id(self) -> None:
        """站在仓库里、名字中文、没给 --workspace：id 借当前目录名，别报「折不出来」。"""
        here = Path(self.temporary.name) / "smoke-shop"
        here.mkdir()
        with patch.object(intent.os, "getcwd", return_value=str(here)):
            result = intent.register_project(
                self.root,
                argparse.Namespace(
                    id=None,
                    name="冒烟店",
                    intent="验证一条命令跑通",
                    workspace=None,
                    expected_revision=0,
                ),
            )
        self.assertEqual(result["project_id"], "smoke-shop")
        self.assertEqual(result["workspaces"], [str(here)])

    def test_chinese_project_name_borrows_the_repo_directory_as_id(self) -> None:
        """中文名的仓库：id 借目录名，不能静悄悄建成占位的 this-repo。"""
        workspace = Path(self.temporary.name) / "w2"
        workspace.mkdir()
        result = intent.register_project(
            self.root,
            argparse.Namespace(
                id=None,
                name="演示",
                intent="把决策沉淀下来",
                workspace=[str(workspace)],
                expected_revision=None,
            ),
        )
        self.assertEqual(result["project_id"], "w2", "没 ASCII 就按目录名折")
        state = intent.load_state(self.root)
        self.assertEqual(state["projects"]["w2"]["name"], "演示")

    def test_unsluggable_name_and_directory_ask_for_an_id_instead(self) -> None:
        """名字和目录都折不出 id 时，明确要 --id，不落一个占位项目。"""
        workspace = Path(self.temporary.name) / "中文目录"
        workspace.mkdir()
        with self.assertRaises(ValueError) as caught:
            intent.register_project(
                self.root,
                argparse.Namespace(
                    id=None,
                    intent="x",
                    name="演示",
                    workspace=[str(workspace)],
                    expected_revision=None,
                ),
            )
        self.assertIn("--id", str(caught.exception))
        self.assertNotIn("this-repo", intent.load_state(self.root)["projects"])

    def test_demo_says_what_it_hit_without_any_setup(self) -> None:
        """装完第一条命令就该看见它拦住一句话，而不是先读一段 JSON。"""
        result = intent.run_demo()
        text = intent.format_demo(result)
        top = result["candidates"][0]
        self.assertIn(top["statement"], text)
        self.assertIn("review_existing", text)
        self.assertIn("intent check --workflow", text, "看完得知道下一步去哪")
        self.assertIn("只读", text, "别让人以为 demo 会写库")
        fresh = intent.format_demo({"candidates": [], "next_action": "record_new_evidence"})
        self.assertIn("record_new_evidence", fresh)
        self.assertIn("不拦", fresh)

    def test_brief_with_unknown_project_lists_the_registered_ones(self) -> None:
        """--project 写错时，点名写错的值、列出已登记的 id、给登记命令。"""
        project_id = self.register_demo_project()
        state = intent.load_state(self.root)
        with self.assertRaises(ValueError) as caught:
            intent.build_brief(state, [], "", "nope", 5, 6000)
        msg = str(caught.exception)
        self.assertIn("「nope」不存在", msg, "要点名写错的那个值")
        self.assertIn(project_id, msg, "要列出已登记的项目 id")
        self.assertIn("intent project", msg, "要给能照抄的登记命令")

    def test_unknown_project_in_an_empty_store_asks_to_register_first(self) -> None:
        """一个项目都没登记时，别拿「已登记的是：」这种空列表糊过去。"""
        state = intent.load_state(self.root)
        msg = intent.unknown_project_message(state, "nope")
        self.assertIn("还没登记过任何项目", msg)
        self.assertIn("intent project", msg)
        self.assertNotIn("已登记的是：", msg)

    def test_a_project_without_workspace_is_flagged_in_the_list(self) -> None:
        """老库里注册过但没绑工作区的项目，按目录找不到它，名单里要点明。"""
        line = intent.registered_projects_line(
            {"projects": {"demo": {"name": "演示项目", "workspaces": []}}}
        )
        self.assertIn("demo（演示项目）", line)
        self.assertIn("没绑工作区，按目录找不到它", line)
        self.assertIn("--workspace <目录>", line, "要给出补目录的命令")
        self.assertNotIn("）：", line, "别在空列表后面留个空括号")

    def test_a_project_bound_to_a_workspace_stays_plain(self) -> None:
        """绑好目录的项目就照旧列名，别加多余注解和补目录提示。"""
        line = intent.registered_projects_line(
            {"projects": {"demo": {"name": "演示项目", "workspaces": ["D:/repo"]}}}
        )
        self.assertEqual(line, "已登记的是：demo（演示项目）")

    def test_gate_answers_the_ci_question_in_one_command(self) -> None:
        """报漏判不该从「照 action.yml 造一份 JSON」开始。"""
        root = SKILL_ROOT / "scripts" / "demo-store"
        hit = intent.gate(root, "订单列表分页改成二十单", "demo-orders")
        self.assertEqual(hit["next_action"], "review_existing")
        self.assertIn("50", hit["top"]["statement"])
        red = intent.format_gate(hit)
        self.assertIn("会红", red)
        self.assertIn("review_existing", red)
        miss = intent.gate(root, "移除固定分页，改成无限滚动", "demo-orders")
        self.assertEqual(miss["next_action"], "record_new_evidence")
        self.assertIsNone(miss["top"])
        fresh = intent.format_gate(miss)
        self.assertIn("漏判", fresh, "不会红时得告诉人这就是漏判")
        self.assertIn("--report", fresh, "并给出生成报告的下一步")

    def test_gate_exit_code_matches_the_action(self) -> None:
        """gate 的退出码得和 action 同进退：撞上看 1，没撞上看 0。

        它自称「本地复现 action」，那就不能只在 tty 里给退出码，也不能把红绿说反——
        脚本拿它当预检时，看得到的只有退出码。
        """
        root = SKILL_ROOT / "scripts" / "demo-store"
        hit = intent.gate(root, "订单列表分页改成二十单", "demo-orders")
        self.assertEqual(intent.gate_exit_code(hit), 1, "会红就得是 1，和 action 的 fail-on 一致")
        miss = intent.gate(root, "移除固定分页，改成无限滚动", "demo-orders")
        self.assertEqual(intent.gate_exit_code(miss), 0, "没撞上就是 0")

    def test_gate_exit_code_survives_a_pipe(self) -> None:
        """管道里（没有 tty）也要给退出码，否则脚本里永远看到 0。"""
        import os
        import subprocess
        import sys

        env = dict(os.environ)
        env["INTENT_HOME"] = str(Path(self.temporary.name) / "fresh-home")
        done = subprocess.run(
            [
                sys.executable,
                str(SKILL_ROOT / "scripts" / "intent.py"),
                "gate",
                "--demo",
                "--text",
                "订单列表每页改成 20 条",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
        )
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("review_existing", done.stdout)

    def test_gate_can_run_on_the_bundled_demo_without_a_store(self) -> None:
        """README 首屏那句得能跑：没建库、不知道项目叫什么，也能试一句。"""
        result = intent.gate(intent.demo_root(), "订单列表每页改成 20 条", None, 3, demo=True)
        self.assertEqual(result["project_id"], "demo-orders", "项目 id 该从自带库里取")
        self.assertEqual(result["next_action"], "review_existing")
        self.assertIn("自带 demo 库", intent.format_gate(result))

    def test_demo_commands_carry_the_flag_that_made_them_work(self) -> None:
        """#70：跑自带库拼出来的命令必须带 --demo，否则照抄的人去查自己的空库。"""
        hit = intent.gate(intent.demo_root(), "订单列表每页改成 20 条", None, 3, demo=True)
        miss = intent.gate(intent.demo_root(), "移除固定分页，改成无限滚动", None, 3, demo=True)
        for result in (hit, miss):
            self.assertTrue(result["demo"])
            line = intent.gate_cli_line(result)
            self.assertIn("--demo", line, "demo 跑出来的命令少了 --demo")
            self.assertIn("--demo", intent.gate_summary(result))
            self.assertIn("--demo", intent.gate_report(result))
        self.assertIn("--demo", intent.format_gate(miss), "漏判那句才给命令，也要带 --demo")
        stored = intent.gate(intent.demo_root(), "订单列表每页改成 20 条", "demo-orders")
        self.assertFalse(stored.get("demo"))
        self.assertNotIn("--demo", intent.gate_cli_line(stored), "读自己的库不该带 --demo")

    def learn_flags(self, **overrides) -> argparse.Namespace:
        """命令行上能敲的那几个字段；缺省值就是一条能过校验的判断。"""
        fields = {
            "statement": "订单列表默认每页 50 条",
            "reason": "运营按 50 条核对过导出模板",
            "conditions": ["列表页与导出一次性全量共用同一分页"],
            "exclusions": ["导出一次性全量"],
            "project": None,
            "scope": "project",
            "kind": "project-decision",
            "reference": "2026-12-26 本机对话",
            "quote": "以后订单列表就按 50 条",
            "status": "active",
            "expected_revision": None,
        }
        return argparse.Namespace(**{**fields, **overrides})

    def register_demo_project(self) -> str:
        intent.register_project(
            self.root,
            argparse.Namespace(
                id="p1", name="订单后台", intent="运营核对订单", workspace=[str(self.root)],
                expected_revision=None,
            ),
        )
        return "p1"

    def test_learn_takes_one_rule_from_flags_and_the_gate_then_hits_it(self) -> None:
        """灌第一条规矩不该从手写十二个字段的 JSON 开始。"""
        project_id = self.register_demo_project()
        result = intent.learn_from_flags(self.root, self.learn_flags())
        self.assertTrue(result["event_id"])
        self.assertIn(f"--project {project_id}", result["next"], "下一步得带项目 id，否则 gate 看不见项目级判断")
        hit = intent.gate(self.root, "订单列表一页显示 50 条", project_id)
        self.assertEqual(hit["next_action"], "review_existing")
        self.assertIn("50", hit["top"]["statement"])

    def test_learn_from_flags_refuses_to_invent_the_parts_it_was_not_told(self) -> None:
        """理由、条件、例外、原话都不代填：替人补上就等于替人做决定。"""
        self.register_demo_project()
        with self.assertRaises(ValueError) as caught:
            intent.learn_from_flags(
                self.root,
                self.learn_flags(conditions=[], exclusions=[], quote=""),
            )
        message = str(caught.exception)
        for field in ("--when", "--except", "--quote"):
            self.assertIn(field, message, f"{field} 缺了得点名，别只说一句 error")
        self.assertIn("intent learn --example", message)
        self.assertEqual(intent.load_state(self.root)["rules"], [], "被拒的时候不该留半条")

    def test_learn_from_flags_says_which_projects_it_could_pick(self) -> None:
        """库里有多个项目就别替人挑。"""
        self.register_demo_project()
        intent.register_project(
            self.root,
            argparse.Namespace(
                id="p2", name="另一个", intent="别的事", workspace=[str(self.root)],
                expected_revision=None,
            ),
        )
        with self.assertRaises(ValueError) as caught:
            intent.learn_from_flags(self.root, self.learn_flags())
        self.assertIn("p1", str(caught.exception))
        self.assertIn("p2", str(caught.exception))

    def test_console_switch_is_a_no_op_off_windows(self) -> None:
        """Windows 控制台换成 UTF-8 才不乱码；别的平台不该被这条碰到。"""
        self.assertTrue(callable(intent._console_speaks_utf8))
        import os as _os

        if _os.name != "nt":
            self.assertIsNone(intent._console_speaks_utf8())

    def test_the_action_summary_points_at_the_local_command(self) -> None:
        """红的那一屏是唯一人人都会读的地方，得在那里告诉人本地怎么复现。"""
        text = (SKILL_ROOT / "action.yml").read_text(encoding="utf-8")
        self.assertIn("Reproduce locally, read-only:", text)
        self.assertIn("intent gate --text", text)
        self.assertIn('lines = [f"### intent-memory: `{next_action}`", ""]', text)
        self.assertIn("--report .` writes a report we want", text, "红过的人最可能报漏判，得在那屏说")

    def test_the_summary_asks_for_a_miss_report_in_both_places(self) -> None:
        """action.yml 和本地 gate_summary 得说同一句话，否则线上和本地两套口径。"""
        store = SKILL_ROOT / "scripts" / "demo-store"
        summary = intent.gate_summary(intent.gate(store, "订单列表每页 20 条", "demo-orders"))
        self.assertIn("Reproduce locally, read-only:", summary)
        self.assertIn("--report .", summary)
        self.assertIn("should have been red", summary)
        action = (SKILL_ROOT / "action.yml").read_text(encoding="utf-8")
        for line in summary.splitlines():
            if line.startswith("Reproduce locally") or "should have been red" in line:
                # action.yml 里项目 id 是占位符，只比对那句话的骨架
                self.assertIn("--report ." if "--report ." in line else "Reproduce locally", action)

    def test_gate_report_names_the_running_version(self) -> None:
        """报上说「用的哪一版」，装出来跑时也不能写成 unknown。"""
        store = SKILL_ROOT / "scripts" / "demo-store"
        self.assertEqual(
            intent.version_of_store(store),
            json.loads((SKILL_ROOT / "version.json").read_text(encoding="utf-8"))["version"],
        )

    def test_check_report_matches_the_beta_template(self) -> None:
        """内测收的是四行原样输出 + 五项环境；命令自己填好，别再让人抄两遍。"""
        report = intent.integration_report(
            SKILL_ROOT / "scripts" / "demo-store", cwd=str(SKILL_ROOT)
        )
        text = intent.check_report(report)
        for field in ("版本", "系统", "Python", "安装", "宿主"):
            self.assertIn(f"- {field}：", text, f"缺字段：{field}")
        self.assertIn("## intent check 原样输出", text)
        self.assertIn("```", text)
        self.assertIn(intent.format_integration(report).splitlines()[0], text, "得是原样输出")
        self.assertIn("结论", text)
        self.assertRegex(text.splitlines()[0], r"^# \S")
        name = intent.check_report_name("leongaooo")
        self.assertRegex(name, r"^\d{4}-\d{2}-\d{2}-[a-z0-9]+-[a-z0-9._-]+\.md$")
        self.assertIn("-" + intent.platform_slug() + "-", name, "平台位得进文件名")
        self.assertEqual(intent.platform_slug("Darwin"), "macos", "macos 不能写成 macosx 或 mac-os")

    def test_install_hint_does_not_call_a_venv_wheel_a_source_run(self) -> None:
        """装成 wheel 跑在 venv 里时，报告不能写「源码里跑」。"""
        from unittest import mock

        with mock.patch.object(intent.sys, "prefix", "/tmp/v/venv"), mock.patch.object(
            intent.sys, "base_prefix", "/usr"
        ), mock.patch.object(intent.sys, "executable", "/tmp/v/venv/bin/python"):
            self.assertIn("pip install", intent.install_hint())
            self.assertNotIn("源码", intent.install_hint())
        with mock.patch.object(intent.sys, "prefix", "/usr"), mock.patch.object(
            intent.sys, "base_prefix", "/usr"
        ), mock.patch.object(intent.sys, "executable", "/repo/scripts/intent.py"):
            self.assertIn("源码", intent.install_hint())

    def test_report_into_a_directory_gets_the_name_ci_accepts(self) -> None:
        """`--report break.md` 交上去第一件事就是被文件名卡住；给目录就替它起名。"""
        pattern = re.compile(r"^\d{4}-\d{2}-\d{2}-[a-z0-9-]+-[a-z0-9._-]+\.md$")
        made = intent.report_name("移除固定分页，改成无限滚动加载", "leongaooo")
        self.assertRegex(made, pattern)
        self.assertTrue(made.endswith("-leongaooo.md"), "署名得进文件名")
        self.assertIn("case-", made, "中文句子没法转拉丁字母时用短哈希，别留空")
        thin = intent.report_name("订单列表每页 20 条", "leongaooo")
        self.assertRegex(thin, pattern)
        self.assertIn("case-", thin, "只抓到个 20 的名字认不出是哪条，也得退到哈希")
        ascii_made = intent.report_name("Drop fixed pagination for infinite scroll", "Ann Lee")
        self.assertRegex(ascii_made, pattern)
        self.assertIn("drop-fixed-pagination", ascii_made)
        self.assertTrue(ascii_made.endswith("-annlee.md"), "署名里不能有空格和大写")
        with tempfile.TemporaryDirectory() as tmp:
            target = intent.report_target(
                tmp + os.sep,
                intent.report_name("移除固定分页", "leongaooo"),
                "testing/break-cases/",
            )
            self.assertEqual(target.parent, Path(tmp), "给目录就落在目录里")
            self.assertRegex(target.name, pattern)

    def test_gate_report_carries_the_fields_ci_checks(self) -> None:
        """报的格式必须和 testing/break-cases 的模板对齐，否则交了也进不来。"""
        root = SKILL_ROOT / "scripts" / "demo-store"
        result = intent.gate(root, "移除固定分页，改成无限滚动", "demo-orders")
        report = intent.gate_report(result)
        for field in (
            "用的哪一版",
            "复现方式",
            "检查的那句话",
            "预期撞上的判断",
            "实际 next-action",
        ):
            self.assertIn(f"- {field}：", report)
        self.assertIn("v" + result["store"], report, "得写清跑的是哪一版")
        self.assertIn("intent gate --text", report, "复现方式得是可跑的本地命令")
        self.assertIn("## summary 原样贴", report)
        self.assertIn("### intent-memory: `record_new_evidence`", report)
        self.assertIn("No recorded judgment collides with this proposal.", report)
        self.assertIn("Reproduce locally, read-only: `intent gate --text", report)
        self.assertIn("<写上你认为它该撞上的那条判断>", report, "漏判那条留给报的人填")
        hit = intent.gate(root, "订单列表分页改成二十单", "demo-orders")
        self.assertIn("[已拦住]", intent.gate_report(hit), "撞上了就不该让人当漏判报")

    def test_the_workflow_we_print_is_a_complete_gate(self) -> None:
        """`check` 通了之后给的下一步，得是一份存下来就能跑的门禁，而不是半个片段。"""
        template = intent.WORKFLOW_TEMPLATE
        self.assertIn("uses: leongaooo/intent-memory@v", template)
        self.assertIn("actions/checkout@v4", template, "少了 checkout 就找不到库")
        self.assertIn("on: pull_request", template)
        self.assertIn("fail-on:", template)
        self.assertIn("permissions:", template, "默认权限要写，别让新人被 GITHUB_TOKEN 绊住")
        self.assertIn(
            "gate-demo/actions/runs/",
            template,
            "先说清跑起来什么样，人才会存这个文件",
        )
        self.assertNotIn("TODO", template)
        text = intent.format_integration(
            {
                "rows": [{"step": "库", "ok": True, "detail": "1 条"}],
                "verdict": "可用：库、项目、钩子都通了",
            }
        )
        self.assertIn("intent check --workflow", text)

    def test_check_workflow_prints_the_gate_in_one_command(self) -> None:
        import subprocess
        import sys

        workspace = Path(self.temporary.name) / "repo"
        workspace.mkdir()
        intent.register_project(
            self.root,
            argparse.Namespace(
                id="repo",
                name="repo",
                intent="合成项目目标",
                workspace=[str(workspace)],
                expected_revision=None,
            ),
        )
        event_id = self.save(feedback(scope="project", project_id="repo"))
        intent.apply(self.root, event_id, 1)
        done = subprocess.run(
            f'"{sys.executable}" -X utf8 "{SKILL_ROOT / "scripts/intent.py"}" '
            f'--root "{self.root}" check --workflow --cwd "{workspace}"',
            shell=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("intent-gate.yml", done.stdout)
        self.assertIn("leongaooo/intent-memory@v", done.stdout)

    def test_printed_workflow_names_the_project_the_gate_will_check(self) -> None:
        """`check --workflow` 打出来的那份，得带上这个目录实际登记的项目 id。

        action 的 `project` 入参默认是 "default"；模板里不写这一行，凡是项目 id
        不是 "default" 的仓库，照文档「存下来就能跑」存好，第一次跑就是
        `Unknown project` 直接红，而人只会以为门禁坏了。
        """
        import subprocess
        import sys

        workspace = Path(self.temporary.name) / "backend"
        workspace.mkdir()
        intent.register_project(
            self.root,
            argparse.Namespace(
                id="orders",
                name="backend-api",
                intent="订单后端",
                workspace=[str(workspace)],
                expected_revision=None,
            ),
        )
        event_id = self.save(feedback(scope="project", project_id="orders"))
        intent.apply(self.root, event_id, 1)
        done = subprocess.run(
            f'"{sys.executable}" -X utf8 "{SKILL_ROOT / "scripts/intent.py"}" '
            f'--root "{self.root}" check --workflow --cwd "{workspace}"',
            shell=True,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("          project: orders", done.stdout, "门禁得查这个仓库自己的项目")
        self.assertNotIn("project: default", done.stdout, "写 default 就是查错项目")
        # 同一份东西里 project 只该出现一次，别把 action 的入参写成两行。
        gate = done.stdout.split("存到 .github/workflows/intent-gate.yml：", 1)[1]
        self.assertEqual(gate.count("project:"), 1)

    def test_workflow_template_without_a_project_stays_untouched(self) -> None:
        """拿不到项目 id 时不许瞎编一个：宁可按模板原样，也不写错项目。"""
        self.assertEqual(intent.workflow_yaml(None), intent.WORKFLOW_TEMPLATE)
        self.assertEqual(intent.workflow_yaml(""), intent.WORKFLOW_TEMPLATE)
        self.assertIn("          project: orders", intent.workflow_yaml("orders"))

    def test_workflow_text_always_names_a_project(self) -> None:
        """打给人存的那份片段里，project 行不许缺：没有项目就显式写 default。"""
        self.assertIn("          project: default", intent.workflow_text(None))
        self.assertNotIn("__PROJECT__", intent.workflow_text(None))
        self.assertIn("          project: orders", intent.workflow_text("orders"))
        self.assertEqual(intent.workflow_text("orders"), intent.workflow_yaml("orders"))

    def test_init_points_at_the_rules_the_repo_already_has(self) -> None:
        plain = Path(self.temporary.name) / "plain"
        plain.mkdir()
        bare = intent.first_run_hint(plain)
        self.assertIn('intent project --name "plain"', bare, "没规矩文件也要给出登记项目那条")
        self.assertNotIn("intent import", bare)
        (plain / "AGENTS.md").write_text("- 提交前先跑测试\n", encoding="utf-8")
        (plain / ".cursor" / "rules").mkdir(parents=True)
        hint = intent.first_run_hint(plain)
        self.assertIn('intent project --name "plain"', hint)
        self.assertIn("intent import scan --from AGENTS.md", hint)
        self.assertIn("只读", hint, "扫描是只读的，别让人以为一跑就写库")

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
        text = intent.format_integration(report)
        self.assertIn("intent check --workflow", text, "通了之后得给下一步：让库去拦 PR")
        blocked = intent.format_integration(
            {"rows": [{"step": "库", "ok": False, "detail": "没初始化", "next": "intent init"}],
             "verdict": "不可用：库（没初始化）"}
        )
        self.assertNotIn("intent-memory@v0", blocked, "没通之前先修这一行，别塞下一步")

    def test_check_names_the_drifted_index_and_the_command_that_rebuilds_it(self) -> None:
        """索引落后是最容易撞的一种库自检失败：说清是索引、给出 intent index，别指去改状态文件。"""
        index_path = self.root / "data/index.md"
        index_path.write_text(index_path.read_text(encoding="utf-8") + "旧内容\n", encoding="utf-8")
        with self.assertRaises(intent.StoreCheckError) as caught:
            intent.check(self.root)
        message = str(caught.exception)
        self.assertIn("data/index.md", message)
        self.assertIn("intent index", message, "得给出那条真能修好的命令")
        self.assertNotIn("Index stale", message, "英文原句不该原样漏给人")
        self.assertIn("intent index", caught.exception.next_step)

        report = intent.integration_report(self.root, str(self.root), dirs=[])
        store_row = report["rows"][0]
        self.assertIn("intent index", store_row["next"])
        self.assertNotIn("data/state.json", store_row["next"], "让用户改状态文件是错的方向")
        self.assertTrue(report["verdict"].startswith("不可用：库"), report["verdict"])

    def test_check_repair_rebuilds_the_index_instead_of_only_pointing_at_it(self) -> None:
        index_path = self.root / "data/index.md"
        index_path.write_text("被手工改过\n", encoding="utf-8")
        result = intent.check(self.root, repair=True)
        self.assertTrue(result["ok"])
        self.assertTrue(result["index_fixed"])
        self.assertEqual(
            index_path.read_text(encoding="utf-8"),
            intent.render_index(intent.load_state(self.root)),
        )
        # 再坏一次，走四行表这条路：修过就得在表里说一句，否则用户看不出库刚被改过。
        index_path.write_text("又改坏了\n", encoding="utf-8")
        report = intent.integration_report(self.root, str(self.root), dirs=[], repair=True)
        self.assertIn("修复", [row["step"] for row in report["rows"]])
        self.assertTrue(report["rows"][0]["ok"], report["rows"][0])

    def test_check_repair_catches_up_a_state_file_left_behind_by_replays(self) -> None:
        """从旧备份恢复过 state.json 时 revision 会落后于事件历史；--repair 说修就得真能修。"""
        event_id = self.save(feedback())
        intent.apply(self.root, event_id, intent.load_state(self.root)["revision"])
        state_path = self.root / "data/state.json"
        state = intent.load_state(self.root)
        behind = state["revision"] - 1
        ahead = state["revision"]
        state["revision"] = behind
        state_path.write_bytes(intent.json_bytes(state))

        with self.assertRaises(intent.StoreCheckError) as caught:
            intent.check(self.root)
        message = str(caught.exception)
        self.assertIn(f"revision 是 {behind}", message)
        self.assertIn("intent check --repair", message)

        result = intent.check(self.root, repair=True)
        self.assertTrue(result["ok"])
        fixed = result["revision_fixed"]
        self.assertEqual((fixed["from"], fixed["to"]), (behind, ahead))
        self.assertTrue(Path(fixed["backup"]).exists(), "原地覆盖必须先留一份原文件")
        self.assertEqual(intent.load_state(self.root)["revision"], ahead)


    def test_import_apply_names_the_candidate_file_it_actually_eats(self) -> None:
        """拿别的 json 去 apply 是最常见的一次误用：说清该喂什么、怎么生成。"""
        payload = {"rules": [], "note": "导出的判断库，不是候选表"}
        with self.assertRaises(ValueError) as caught:
            intent.import_apply(self.root, payload, 0)
        message = str(caught.exception)
        self.assertNotIn("needs a candidates list", message, "英文原句不该原样漏给人")
        self.assertIn("candidates", message)
        self.assertIn("intent import scan", message, "得给出那条能先跑的命令")
        self.assertIn("--out", message)

    def test_import_apply_quotes_the_scope_it_cannot_use(self) -> None:
        payload = {"scope": "workspace", "candidates": []}
        with self.assertRaises(ValueError) as caught:
            intent.import_apply(self.root, payload, 0)
        message = str(caught.exception)
        self.assertIn("workspace", message, "把写错的那个值原样说出来")
        self.assertIn("global", message)
        self.assertIn("project", message)
        self.assertNotIn("scope must be global or project", message)

    def test_import_scan_says_init_when_there_is_no_store(self) -> None:
        empty = self.root / "no-store"
        empty.mkdir()
        with self.assertRaises(ValueError) as caught:
            intent.import_scan(empty, [], None)
        message = str(caught.exception)
        self.assertNotIn("needs an existing store", message)
        self.assertIn("intent init", message)
        self.assertIn("--root", message)

    def test_check_names_the_applied_history_that_is_no_longer_in_inbox(self) -> None:
        """state 记着已应用的事件、inbox 里却没了：只能从备份恢复，别让人去改 state。"""
        event_id = self.save(feedback())
        intent.apply(self.root, event_id, intent.load_state(self.root)["revision"])
        (self.root / "data/inbox" / f"{event_id}.json").unlink()
        with self.assertRaises(ValueError) as caught:
            intent.check(self.root)
        message = str(caught.exception)
        self.assertNotIn("Applied event history is missing", message)
        self.assertIn(event_id, message, "缺哪个事件得点名")
        self.assertIn("data/inbox", message)
        self.assertIn("备份", message)

    def test_check_names_the_rule_whose_source_event_is_gone(self) -> None:
        event_id = self.save(feedback())
        state = intent.load_state(self.root)
        intent.apply(self.root, event_id, state["revision"])
        (self.root / "data/inbox" / f"{event_id}.json").unlink()
        state = intent.load_state(self.root)
        # 事件已应用但 inbox 没了：先摘掉 applied_events 里那条，走到「判断还在、来路没了」。
        state["applied_events"] = [x for x in state["applied_events"] if x != event_id]
        (self.root / "data/state.json").write_bytes(intent.json_bytes(state))
        with self.assertRaises(ValueError) as caught:
            intent.check(self.root)
        message = str(caught.exception)
        self.assertNotIn("Rule source event is missing", message)
        self.assertIn("data/inbox", message)
        self.assertIn("intent check --repair", message, "丢判断这条路得给出命令")


    def test_check_hands_out_authorize_first_when_writes_are_off(self) -> None:
        """写入关着时，「登记项目」那条命令当场就死。

        首跑第二天最常撞的就是这个：check 递了一条看着能跑的命令，跑下去报的是
        一句英文「Learning disabled」，也没说他现在该做什么。这一步只该递一条
        现在能跑的。
        """
        self.authorize(False)
        workspace = Path(self.temporary.name) / "repo"
        workspace.mkdir()
        report = intent.integration_report(self.root, str(workspace), dirs=[])
        row = next(r for r in report["rows"] if r["step"] == "项目")
        self.assertFalse(row["ok"])
        self.assertIn("intent authorize", row["next"], "先给人开写入那条")
        self.assertIn("--quote", row["next"])
        self.assertIn("写入授权还关着", row["detail"], "得说清为什么不是 project")

    def test_check_hands_the_project_command_once_writes_are_on(self) -> None:
        workspace = Path(self.temporary.name) / "repo"
        workspace.mkdir()
        report = intent.integration_report(self.root, str(workspace), dirs=[])
        row = next(r for r in report["rows"] if r["step"] == "项目")
        self.assertIn("intent project", row["next"])
        self.assertNotIn("intent authorize", row["next"], "授权开着就别啰嗦这一步")


if __name__ == "__main__":
    unittest.main()
