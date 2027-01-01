"""资产契约的报错要说清「哪一栏、错在哪、照着填什么」。

实测（0.7.37，真 pip 装出来的那份）：`asset-save` 交一份 `exclusions` 写空的资产，
回的是 `{"error": "exclusions is empty: give at least one entry"}` —— 栏名是代码里
的英文键、没有中文名、没有一句能照抄的例子；id 写错只回 `Invalid asset.id`，连
写错的是哪个值都不带。这一片有二十来处校验，全走同一批内部出口，人就一遍遍对
着英文猜。这里钉住四件事：中文栏名、原值回显、能照抄的例子、认不出的栏名不许
静默。
"""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SKILL_ROOT = Path(__file__).resolve().parents[1]
CAP_SPEC = importlib.util.spec_from_file_location(
    "capabilities", SKILL_ROOT / "scripts" / "capabilities.py"
)
capabilities = importlib.util.module_from_spec(CAP_SPEC)
CAP_SPEC.loader.exec_module(capabilities)
SCRIPT = SKILL_ROOT / "scripts" / "intent.py"

ASSET = {
    "id": "shelf-count",
    "kind": "pitfall",
    "scope": "project",
    "project_id": "shop",
    "statement": "盘货时 shelf 计数差一位",
    "authoritative_ref": "/repo/README.md",
    "conditions": ["盘点货架"],
    "exclusions": ["小件混放"],
    "keywords": ["盘货"],
    "source": {"reference": "盘货复盘", "quote": "每次盘货都差一位"},
    "status": "active",
    "details": {
        "triggers": ["货架层数×每层数"],
        "prechecks": ["先核每层实放数"],
        "recovery": "按层回数",
    },
    "evidence": ["2026-12-29 盘货差一位"],
}


class FieldHelpTest(unittest.TestCase):
    def test_known_field_gives_chinese_label_and_example(self) -> None:
        label, what = capabilities.field_help("exclusions")
        self.assertEqual(label, "什么情况下不适用")
        self.assertIn("例：", what)

    def test_nested_field_falls_back_to_leaf_name(self) -> None:
        self.assertEqual(capabilities.field_help("details.prechecks")[0], "动手前先核什么")

    def test_unknown_field_keeps_its_own_name_and_points_at_the_example(self) -> None:
        label, what = capabilities.field_help("brand_new_field")
        self.assertIn("brand_new_field", label)
        self.assertIn("intent asset-save --example", what)

    def test_shown_never_crashes_on_odd_values(self) -> None:
        self.assertEqual(capabilities.shown(""), "（空）")
        self.assertEqual(capabilities.shown("  "), "（空）")
        # 第 99 轮改：没这一栏不再印 Python 的 NoneType，按 intent.py 的说法叫「（没给）」。
        self.assertEqual(capabilities.shown(None), "（没给）")
        self.assertEqual(capabilities.shown(["a"]), "（列表）")
        self.assertEqual(capabilities.shown({"a": 1}), "（对象）")
        self.assertEqual(capabilities.shown(True), "（true）")
        self.assertEqual(capabilities.shown(9), "9")
        self.assertEqual(capabilities.shown("../../state"), "../../state")

    def test_shown_never_says_a_python_type_name(self) -> None:
        """一句话要人看得懂：NoneType / list / dict 这些词不该出现在给人看的值里。"""
        for value in (None, ["a"], {"a": 1}, True, False, object()):
            self.assertNotIn("NoneType", capabilities.shown(value))
            self.assertNotIn("（list）", capabilities.shown(value))
            self.assertNotIn("（dict）", capabilities.shown(value))


def run(args: list[str], home: Path, cwd: Path) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["INTENT_HOME"] = str(home)
    env["INTENT_NO_TIPS"] = "1"
    return subprocess.run(
        [sys.executable, "-X", "utf8", str(SCRIPT), *args],
        capture_output=True,
        text=True,
        cwd=str(cwd),
        env=env,
    )


class CapabilityWordingTest(unittest.TestCase):
    def setUp(self) -> None:
        self.projects = {"shop": {"id": "shop"}}

    def message(self, **changes) -> str:
        asset = json.loads(json.dumps(ASSET))
        asset.update(changes)
        with self.assertRaises(ValueError) as caught:
            capabilities.validate_asset(asset, self.projects)
        return str(caught.exception)

    def test_missing_field_names_the_field_and_shows_an_example(self) -> None:
        message = self.message(statement="   ")
        self.assertIn("缺「一句话结论」这一栏：不能是空的", message)
        self.assertIn("例：盘货时 shelf 计数差一位", message)

    def test_bad_id_shows_the_value_it_got(self) -> None:
        message = self.message(id="Shelf Count")
        self.assertIn("「资产 id」不是合法 id：「Shelf Count」", message)
        self.assertIn("只收小写字母、数字和连字符", message)

    def test_empty_list_says_empty_and_never_a_type_error(self) -> None:
        message = self.message(exclusions=[])
        self.assertIn("「什么情况下不适用」是空列表", message)
        self.assertNotIn("要给一列表", message)

    def test_duplicate_entries_are_named(self) -> None:
        message = self.message(conditions=["盘点货架", "盘点货架"])
        self.assertIn("「什么情况下适用」里有重复条目：盘点货架", message)

    def test_unknown_project_shows_the_id(self) -> None:
        message = self.message(project_id="nope")
        self.assertIn("这个项目 id 在库里找不到：「nope」", message)

    def test_bad_scope_shows_the_value(self) -> None:
        message = self.message(scope="local")
        self.assertIn("「适用范围」(scope) 只有两种", message)
        self.assertIn("「local」", message)

    def test_missing_details_names_the_shape_requirement(self) -> None:
        message = self.message(details={"triggers": ["t"], "prechecks": [], "recovery": ""})
        self.assertIn("「动手前先核什么」是空列表", message)
        self.assertIn("缺「踩了怎么回来」这一栏", message)

    def test_revision_conflict_reports_both_numbers(self) -> None:
        catalog = capabilities.empty_catalog()
        with self.assertRaises(ValueError) as caught:
            capabilities.upsert_plan(
                catalog, json.loads(json.dumps(ASSET)), self.projects, 5, "2026-12-31T00:00:00+00:00"
            )
        message = str(caught.exception)
        self.assertIn("现在是 rev 0", message)
        self.assertIn("这次带的是 5", message)
        self.assertIn("intent assets", message, "得给一条能跑的下一步")


class CapabilityWordingCliTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())
        self.shop = self.work / "shop"
        self.shop.mkdir()
        run(["init"], self.home, self.work)
        run(["authorize", "--source", "本人", "--quote", "自己的账自己记"], self.home, self.work)
        run(
            [
                "project",
                "--name", "shop",
                "--id", "shop",
                "--intent", "店铺盘货",
                "--workspace", str(self.shop),
            ],
            self.home,
            self.shop,
        )

    def save(self, payload: dict, revision: str = "0") -> subprocess.CompletedProcess:
        path = self.work / "asset.json"
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return run(
            ["asset-save", "--input", str(path), "--expected-revision", revision],
            self.home,
            self.shop,
        )

    def test_cli_names_the_chinese_field(self) -> None:
        asset = json.loads(json.dumps(ASSET))
        asset["exclusions"] = []
        result = self.save(asset)
        self.assertEqual(result.returncode, 1)
        self.assertIn("「什么情况下不适用」是空列表", result.stderr)
        self.assertIn("例：小件混放时先分清再数", result.stderr)

    def test_cli_reports_revision_conflict_with_both_numbers(self) -> None:
        result = self.save(ASSET, revision="9")
        self.assertEqual(result.returncode, 1)
        self.assertIn("现在是 rev 0", result.stderr)
        self.assertIn("这次带的是 9", result.stderr)

    def test_cli_lists_the_three_statuses_when_status_is_wrong(self) -> None:
        asset = json.loads(json.dumps(ASSET))
        asset["status"] = "passed"
        result = self.save(asset)
        self.assertEqual(result.returncode, 1)
        for status in ("candidate", "active", "retired"):
            self.assertIn(status, result.stderr)
        self.assertIn("「passed」", result.stderr)


if __name__ == "__main__":
    unittest.main()
