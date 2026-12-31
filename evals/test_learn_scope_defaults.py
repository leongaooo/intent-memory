"""learn 的 scope/kind 默认值，以及「缺东西一次说全」的拍门顺序。

第 66 支：真人第一次建库时，`intent learn --scope global` 会撞英文
「Project decision must stay project-scoped」（因为 --kind 默认 project-decision），
而 `intent learn` 在空库上要先撞「缺 --quote」、补齐之后再撞「库里还没有项目」——
同一个门槛分两轮才说完。这里把两件事都钉住。
"""

from __future__ import annotations

import argparse
import importlib.util
import tempfile
import unittest
from pathlib import Path


SKILL_ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "intent", SKILL_ROOT / "scripts/intent.py"
)
intent = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(intent)


class LearnScopeDefaultsTest(unittest.TestCase):
    def setUp(self) -> None:
        runs = SKILL_ROOT / "evals/runs"
        runs.mkdir(exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix="tool-test-", dir=runs)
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

    def flags(self, **overrides) -> argparse.Namespace:
        fields = {
            "statement": "文案改动一律中文",
            "reason": "对外交付的读者就是中文读者",
            "conditions": ["所有用户可见文案"],
            "exclusions": ["代码注释与英文 README"],
            "project": None,
            "scope": "global",
            "kind": None,
            "reference": "2026-12-31 本机对话",
            "quote": "文案一律中文",
            "status": "active",
            "expected_revision": None,
        }
        return argparse.Namespace(**{**fields, **overrides})

    def register_project(self, project_id: str, name: str) -> None:
        intent.register_project(
            self.root,
            argparse.Namespace(
                id=project_id,
                name=name,
                intent="测试项目",
                workspace=[str(self.root)],
                expected_revision=None,
            ),
        )

    def test_global_scope_without_kind_is_recorded_as_a_preference(self) -> None:
        """--scope global 不给 --kind 时按 preference 记，别拿 project-decision 去撞校验。"""
        result = intent.learn_from_flags(self.root, self.flags())
        self.assertTrue(result["event_id"])
        self.assertEqual(result["kind"], "preference")
        self.assertTrue(result.get("kind_from_scope"), "按 scope 推出来的 kind 要说出来，别悄悄定")
        stored = intent.load_state(self.root)["rules"]
        self.assertEqual([rule["kind"] for rule in stored], ["preference"])

    def test_global_scope_keeps_the_kind_it_was_given(self) -> None:
        """给了 --kind 就用给的，别被默认值盖掉。"""
        result = intent.learn_from_flags(self.root, self.flags(kind="goal-change"))
        self.assertEqual(result["kind"], "goal-change")
        self.assertNotIn("kind_from_scope", result)
        self.assertEqual(intent.load_state(self.root)["rules"][0]["kind"], "goal-change")

    def test_project_scope_still_defaults_to_project_decision(self) -> None:
        """项目级不给 --kind 时口径不变，仍是 project-decision。"""
        self.register_project("p1", "订单后台")
        result = intent.learn_from_flags(self.root, self.flags(scope="project"))
        self.assertEqual(result["kind"], "project-decision")
        self.assertIn("--project p1", result["next"])

    def test_empty_store_and_missing_fields_are_reported_in_one_go(self) -> None:
        """空库又缺字段时一轮说完两件事，别让人补齐参数再撞第二个门槛。"""
        with self.assertRaises(ValueError) as caught:
            intent.learn_from_flags(
                self.root,
                self.flags(scope="project", conditions=[], exclusions=[], quote=""),
            )
        message = str(caught.exception)
        self.assertIn("库里还没有项目", message)
        self.assertIn("intent project --name", message)
        for field in ("--when", "--except", "--quote"):
            self.assertIn(field, message)
        self.assertIn("intent learn --example", message)
        self.assertEqual(intent.load_state(self.root)["rules"], [], "被拒的时候不该留半条")

    def test_empty_store_alone_still_says_what_to_do(self) -> None:
        """只缺项目时，原句照旧：说清先登记一句什么。"""
        with self.assertRaises(ValueError) as caught:
            intent.learn_from_flags(self.root, self.flags(scope="project"))
        message = str(caught.exception)
        self.assertIn("库里还没有项目", message)
        self.assertIn("intent project --name", message)

    def test_missing_fields_alone_do_not_mention_projects(self) -> None:
        """全局判断不需要项目，缺字段的提示里别扯到项目上。"""
        with self.assertRaises(ValueError) as caught:
            intent.learn_from_flags(self.root, self.flags(quote=""))
        message = str(caught.exception)
        self.assertIn("--quote", message)
        self.assertNotIn("库里还没有项目", message)

    def test_several_projects_are_named_not_guessed(self) -> None:
        """库里有多个项目就别替人挑（原行为，防回归）。"""
        self.register_project("p1", "订单后台")
        self.register_project("p2", "另一个")
        with self.assertRaises(ValueError) as caught:
            intent.learn_from_flags(self.root, self.flags(scope="project"))
        message = str(caught.exception)
        self.assertIn("p1", message)
        self.assertIn("p2", message)


if __name__ == "__main__":
    unittest.main()
