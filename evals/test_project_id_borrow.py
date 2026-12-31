"""借目录名折出来的项目 id 撞上另一个项目时，不许静默把那个项目改名。

真实撞法：项目名是中文（「结算页」/「库存」），目录叫 `my-proj`，两次 `intent project
--name …` 都折成 `my-proj`；第二次不报错，把「结算页」改名成「库存」还回成功——库里
只剩一个项目，前后两件事谁也不认。
"""

from __future__ import annotations

import argparse
import importlib.util
from pathlib import Path
import tempfile
import unittest


SKILL_ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "intent", SKILL_ROOT / "scripts/intent.py"
)
intent = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(intent)


class ProjectIdBorrowTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name) / "store"
        self.root.mkdir()
        intent.initialize(self.root)
        (self.root / "data/authorization.json").write_bytes(
            intent.json_bytes(
                {"enabled": True, "source": "synthetic-fixture", "quote": "记下来"}
            )
        )
        self.workspace = Path(self.temporary.name) / "my-proj"
        self.workspace.mkdir()

    def register(self, name: str, project_intent: str = "线上结算", project_id=None):
        return intent.register_project(
            self.root,
            argparse.Namespace(
                id=project_id,
                name=name,
                intent=project_intent,
                workspace=[str(self.workspace)],
                expected_revision=None,
            ),
        )

    def test_second_chinese_name_does_not_silently_rename_the_first(self) -> None:
        self.register("结算页", "线上结算")
        with self.assertRaises(ValueError) as caught:
            self.register("库存", "仓库管理")
        message = str(caught.exception)
        self.assertIn("my-proj", message, "得点名这个是借来的 id")
        self.assertIn("结算页", message, "得说清撞上的是哪个项目")
        self.assertIn("--id <小写英文-id>", message, "给了分开两个项目的写法")
        self.assertIn("--id my-proj", message, "也给了「就想改名」的写法")
        state = intent.load_state(self.root)
        self.assertEqual(
            state["projects"]["my-proj"]["name"], "结算页", "库里一个字都不许动"
        )
        self.assertEqual(state["projects"]["my-proj"]["intent"], "线上结算")

    def test_same_name_twice_is_still_idempotent(self) -> None:
        first = self.register("结算页", "线上结算")
        second = self.register("结算页", "线上结算")
        self.assertEqual(first["project_id"], second["project_id"])
        self.assertEqual(intent.load_state(self.root)["projects"]["my-proj"]["name"], "结算页")

    def test_borrowed_id_is_spelled_out_when_it_is_created(self) -> None:
        result = self.register("结算页", "线上结算")
        note = result.get("id_note") or ""
        self.assertIn("my-proj", note, "第一次登记就得告诉人 id 是什么、以后怎么用")
        self.assertIn("--project my-proj", note)

    def test_ascii_name_needs_no_such_note(self) -> None:
        result = self.register("checkout", "线上结算")
        self.assertEqual(result["project_id"], "checkout")
        self.assertNotIn("id_note", result, "能折出 id 的时候别多话")

    def test_explicit_id_still_allows_a_real_rename(self) -> None:
        self.register("结算页", "线上结算")
        result = self.register("库存", "仓库管理", project_id="my-proj")
        self.assertEqual(result["revision"], 2)
        state = intent.load_state(self.root)
        self.assertEqual(state["projects"]["my-proj"]["name"], "库存", "明说 id 的改名照旧")
        self.assertEqual(state["projects"]["my-proj"]["intent"], "仓库管理")

    def test_two_chinese_names_with_two_english_ids_both_survive(self) -> None:
        self.register("结算页", "线上结算", project_id="checkout")
        self.register("库存", "仓库管理", project_id="stock")
        projects = intent.load_state(self.root)["projects"]
        self.assertEqual(sorted(projects), ["checkout", "stock"])


if __name__ == "__main__":
    unittest.main()
