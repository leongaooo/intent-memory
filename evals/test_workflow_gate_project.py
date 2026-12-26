"""`check --workflow` 打出来的门禁片段必须带上本库真实的项目 id。"""

from __future__ import annotations

import argparse
from pathlib import Path
import tempfile
import unittest

import test_intent


intent = test_intent.intent


class WorkflowGateProjectTests(unittest.TestCase):
    def setUp(self) -> None:
        runs = test_intent.SKILL_ROOT / "evals/runs"
        runs.mkdir(exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix="wf-test-", dir=runs)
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
        self.workspace = Path(self.temporary.name) / "repo"
        self.workspace.mkdir()

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def register(self, project_id: str, revision: int) -> None:
        intent.register_project(
            self.root,
            argparse.Namespace(
                id=project_id,
                name=project_id,
                intent="合成项目目标",
                workspace=[str(self.workspace)],
                expected_revision=revision,
            ),
        )

    def test_workflow_names_the_real_project(self) -> None:
        self.register("order-backend", 0)
        report = intent.integration_report(self.root, str(self.workspace))
        self.assertEqual(report["project_id"], "order-backend")
        text = intent.workflow_text(report["project_id"])
        self.assertIn("project: order-backend", text)
        self.assertNotIn("project: default", text)

    def test_gate_proposal_uses_that_project_id(self) -> None:
        # 上面那行 `project:` 就是 action 塞进 proposal 的 project_id。
        # 用它 assess 该过；用 action 的默认值 default 该报 Unknown project。
        self.register("order-backend", 0)
        proposal = {
            "kind": "project-decision",
            "operation": "upsert",
            "scope": "project",
            "project_id": "order-backend",
            "statement": "列表按创建时间倒序",
            "reason": "proposed in CI",
            "conditions": ["proposed by a pull request"],
            "exclusions": ["not yet agreed by the owner"],
            "source": {
                "type": "explicit_user",
                "reference": "CI proposal",
                "quote": "列表按创建时间倒序",
            },
            "status": "active",
            "supersedes": None,
            "target": None,
        }
        state = intent.load_state(self.root)
        result = intent.assess_feedback(state, [], proposal, 5)
        self.assertEqual(result["next_action"], "record_new_evidence")
        proposal["project_id"] = "default"
        with self.assertRaises(ValueError):
            intent.assess_feedback(state, [], proposal, 5)

    def test_without_project_falls_back_to_action_default(self) -> None:
        text = intent.workflow_text(None)
        self.assertIn("project: default", text)
        self.assertNotIn("__PROJECT__", text)


if __name__ == "__main__":
    unittest.main()
