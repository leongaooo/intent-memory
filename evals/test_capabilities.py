"""验证能力资产的项目隔离、证据门槛、历史与预算，均使用合成资料。"""

from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SPEC = importlib.util.spec_from_file_location(
    "capabilities", Path(__file__).resolve().parents[1] / "scripts/capabilities.py"
)
capabilities = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(capabilities)
PROJECTS = {"alpha": {}, "beta": {}}
NOW = "2026-11-18T00:00:00+00:00"


class CapabilityTemplateCliTests(unittest.TestCase):
    """公开候选示例通过真实CLI；错误输入不能靠放宽契约保存。"""

    def test_templates_and_negative_inputs_through_isolated_cli(self) -> None:
        skill = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            def run(*arguments: str) -> subprocess.CompletedProcess:
                return subprocess.run(
                    [
                        sys.executable,
                        "-B",
                        "-X",
                        "utf8",
                        str(skill / "scripts/intent.py"),
                        "--root",
                        str(root),
                        *arguments,
                    ],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                )

            self.assertEqual(run("init").returncode, 0)
            (root / "data/authorization.json").write_text(
                json.dumps(
                    {
                        "enabled": True,
                        "source": "synthetic test",
                        "quote": "仅授权隔离测试资料写入",
                        "scope": "isolated fixture",
                    }
                ),
                encoding="utf-8",
            )
            registered = run(
                "project",
                "--id", "example-product",
                "--name", "合成项目",
                "--intent", "模板契约验证",
                "--expected-revision", "0",
            )
            self.assertEqual(registered.returncode, 0, registered.stderr)
            payload = root / "input.json"
            for revision, kind in enumerate(("module", "pitfall", "workflow")):
                with self.subTest(kind=kind):
                    example = json.loads(
                        (skill / f"templates/capability-{kind}.json").read_text(
                            encoding="utf-8"
                        )
                    )
                    payload.write_text(json.dumps(example), encoding="utf-8")
                    saved = run(
                        "asset-save",
                        "--input", str(payload),
                        "--expected-revision", str(revision),
                    )
                    self.assertEqual(saved.returncode, 0, saved.stderr)
                    invalid = deepcopy(example)
                    invalid["status"] = "active"
                    payload.write_text(json.dumps(invalid), encoding="utf-8")
                    denied = run(
                        "asset-save",
                        "--input", str(payload),
                        "--expected-revision", str(revision + 1),
                    )
                    self.assertNotEqual(denied.returncode, 0)
                    # 断言只钉「点到 evidence 与 candidate」这件事：
                    # 整句会在下一轮改文案时再红一次（第二十五修把英文翻成了中文）。
                    self.assertIn("evidence", denied.stderr)
                    self.assertIn("candidate", denied.stderr)

            pitfall = json.loads(
                (skill / "templates/capability-pitfall.json").read_text(encoding="utf-8")
            )
            for details in (
                {"trigger": "误用", "precheck": "误用", "recovery": "恢复"},
                {"triggers": "误用", "prechecks": ["前检"], "recovery": "恢复"},
            ):
                pitfall["details"] = details
                payload.write_text(json.dumps(pitfall), encoding="utf-8")
                denied = run(
                    "asset-save",
                    "--input", str(payload),
                    "--expected-revision", "3",
                )
                self.assertNotEqual(denied.returncode, 0)
                # 同上：钉字段名 details.triggers，不钉整句英文。
                self.assertIn("details.triggers", denied.stderr)
            catalog = json.loads((root / "data/capabilities.json").read_text())
            self.assertEqual(catalog["revision"], 3)
            self.assertEqual(len(catalog["assets"]), 3)

    def test_asset_revision_is_not_the_store_revision(self) -> None:
        """资产的 revision 与判断库的 revision 是两本账：名字要分开，被拒时给出该填的数。"""
        skill = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            def run(*arguments: str) -> subprocess.CompletedProcess:
                return subprocess.run(
                    [
                        sys.executable,
                        "-B",
                        "-X",
                        "utf8",
                        str(skill / "scripts/intent.py"),
                        "--root",
                        str(root),
                        *arguments,
                    ],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                )

            def payload(name: str) -> dict:
                return json.loads(
                    (skill / "templates" / name).read_text(encoding="utf-8")
                )

            self.assertEqual(run("init").returncode, 0)
            (root / "data/authorization.json").write_text(
                json.dumps(
                    {
                        "enabled": True,
                        "source": "synthetic test",
                        "quote": "仅授权隔离测试资料写入",
                    }
                ),
                encoding="utf-8",
            )
            registered = run(
                "project",
                "--id", "example-product",
                "--name", "合成项目",
                "--intent", "资产 revision 契约",
            )
            self.assertEqual(registered.returncode, 0, registered.stderr)
            asset_input = root / "capability.json"
            asset_input.write_text(
                json.dumps(payload("capability-module.json"), ensure_ascii=False),
                encoding="utf-8",
            )
            saved = run("asset-save", "--input", str(asset_input), "--expected-revision", "0")
            self.assertEqual(saved.returncode, 0, saved.stderr)
            asset_id = json.loads(saved.stdout)["id"]

            listing = run("assets", "--include-candidates", "--project", "example-product")
            self.assertEqual(listing.returncode, 0, listing.stderr)
            listed = json.loads(listing.stdout)
            self.assertEqual(listed["revision"], 1)          # 判断库的 revision
            self.assertEqual(listed["asset_revision"], 1)     # 资产的 revision
            self.assertNotIn("note", listed, "都列出来了就不该再说「另有候选」")

            # 刚存的资产是候选（没有证据），默认列表藏起来要有话说，否则像存丢了。
            hidden = run("assets", "--project", "example-product")
            self.assertEqual(hidden.returncode, 0, hidden.stderr)
            hidden_doc = json.loads(hidden.stdout)
            self.assertEqual(hidden_doc["matched_count"], 0)
            self.assertEqual(hidden_doc["hidden_candidates"], 1)
            self.assertIn("另有 1 条候选资产", hidden_doc["note"])
            self.assertIn("--include-candidates", hidden_doc["note"])

            outlined = run("asset-show", "--id", asset_id)
            self.assertNotEqual(outlined.returncode, 0)
            self.assertIn("这个资产属于项目「example-product」", outlined.stderr)
            self.assertIn("--project example-product", outlined.stderr)

            shown = run("asset-show", "--id", asset_id, "--project", "example-product")
            self.assertEqual(shown.returncode, 0, shown.stderr)
            inspected = json.loads(shown.stdout)
            self.assertEqual(inspected["asset_revision"], 1)

            missing = run("asset-show", "--id", "not-an-asset")
            self.assertNotEqual(missing.returncode, 0)
            self.assertIn("没有这个资产：not-an-asset", missing.stderr)
            self.assertIn("intent assets", missing.stderr)

            stale = run("asset-save", "--input", str(asset_input), "--expected-revision", "9")
            self.assertNotEqual(stale.returncode, 0)
            self.assertIn("库里现在是 1", stale.stderr)
            self.assertIn("--expected-revision 1", stale.stderr)


def asset(**changes) -> dict:
    return {
        "id": "module-table",
        "kind": "module",
        "scope": "project",
        "project_id": "alpha",
        "status": "active",
        "statement": "复用订单表格列定义",
        "conditions": ["列协议与订单状态一致"],
        "exclusions": ["其他项目需重新核验接口"],
        "keywords": ["表格", "订单"],
        "source": {"reference": "synthetic-task", "quote": "已验证订单列定义可复用"},
        "evidence": ["synthetic-test-report"],
        "authoritative_ref": "synthetic-project/src/order-columns.ts",
        "details": {
            "reuse_points": ["列定义工厂"],
            "interface": "createColumns(orderState)",
        },
        **changes,
    }


def usage(**changes) -> dict:
    return {
        "id": "use-alpha-order",
        "scope": "project",
        "project_id": "alpha",
        "source": {"reference": "synthetic-task-2", "quote": "复用列定义完成订单列表"},
        "retrieved_asset_ids": ["module-table"],
        "used_asset_ids": ["module-table"],
        "result": "unknown",
        "evidence": [],
        **changes,
    }


class CapabilityTests(unittest.TestCase):
    def add(self, catalog=None, **changes) -> dict:
        current = capabilities.empty_catalog() if catalog is None else catalog
        return capabilities.upsert_plan(
            current, asset(**changes), PROJECTS, current["revision"], NOW
        )

    def test_missing_store_is_empty_but_corruption_is_not_reset(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.assertEqual(capabilities.load_catalog(root)["revision"], 0)
            (root / "data").mkdir()
            (root / "data/capabilities.json").write_text(
                '{"schema_version": 99}', encoding="utf-8"
            )
            with self.assertRaises(ValueError):
                capabilities.load_catalog(root)

    def test_project_scope_and_candidate_are_excluded_from_default_retrieval(
        self,
    ) -> None:
        catalog = self.add()
        catalog = self.add(catalog, id="global-table", scope="global", project_id=None)
        catalog = self.add(
            catalog, id="candidate-table", status="candidate", evidence=[]
        )
        for project in (None, "beta"):
            result = capabilities.select_assets(catalog, "订单", project)
            self.assertEqual(
                [item["id"] for item in result["assets"]], ["global-table"]
            )
        own = capabilities.select_assets(catalog, "订单", "alpha")
        self.assertEqual(
            {item["id"] for item in own["assets"]}, {"global-table", "module-table"}
        )
        inspection = capabilities.select_assets(
            catalog, "订单", "alpha", include_candidates=True
        )
        self.assertEqual(len(inspection["assets"]), 3)

    def test_unknown_project_and_active_without_evidence_fail(self) -> None:
        for changes in ({"project_id": "unknown"}, {"evidence": []}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.add(**changes)

    def test_all_three_kinds_preserve_actionable_contracts(self) -> None:
        catalog = self.add()
        catalog = self.add(
            catalog,
            id="pitfall-order",
            kind="pitfall",
            details={
                "triggers": ["订单重复提交"],
                "prechecks": ["检查幂等键"],
                "recovery": "核对服务器提交状态",
            },
        )
        catalog = self.add(
            catalog,
            id="workflow-order",
            kind="workflow",
            details={
                "steps": ["检查契约", "局部验证", "复核结果"],
                "acceptance": ["重复提交仅产生一单"],
            },
        )
        cards = capabilities.select_assets(catalog, "订单", "alpha")["assets"]
        self.assertEqual(
            {item["kind"] for item in cards}, {"module", "pitfall", "workflow"}
        )
        self.assertEqual(cards[0]["exclusions"], asset()["exclusions"])
        self.assertNotIn("quote", json.dumps(cards, ensure_ascii=False))

    def test_updates_keep_history_and_cannot_broaden_scope(self) -> None:
        catalog = self.add()
        updated = self.add(catalog, statement="订单表格列定义 v2")
        self.assertEqual(catalog["assets"][0]["statement"], asset()["statement"])
        self.assertEqual(updated["history"][0]["asset"], catalog["assets"][0])
        self.assertEqual(updated["revision"], 2)
        self.assertEqual(self.add(updated, statement="订单表格列定义 v2"), updated)
        with self.assertRaises(ValueError):
            self.add(catalog, scope="global", project_id=None)

    def test_revision_conflict_does_not_mutate_input(self) -> None:
        catalog = self.add()
        before = deepcopy(catalog)
        with self.assertRaises(ValueError):
            capabilities.upsert_plan(
                catalog, asset(statement="different"), PROJECTS, 0, NOW
            )
        self.assertEqual(catalog, before)
        with self.assertRaises(ValueError):
            capabilities.record_use_plan(catalog, usage(), PROJECTS, 0, NOW)

    def test_small_budget_reports_deferred_without_truncating_contract(self) -> None:
        catalog = self.add()
        result = capabilities.select_assets(catalog, "订单", "alpha", budget=10)
        self.assertEqual(result["assets"], [])
        self.assertEqual(result["deferred_count"], 1)
        self.assertTrue(result["needs_expansion"])
        full = capabilities.select_assets(catalog, "订单", "alpha")
        self.assertEqual(full["assets"][0]["details"], asset()["details"])
        with self.assertRaises(ValueError):
            capabilities.select_assets(catalog, "订单", limit=0)

    def test_usage_requires_known_same_scope_active_assets_and_result_evidence(
        self,
    ) -> None:
        catalog = self.add()
        invalid = [
            usage(project_id="beta"),
            usage(used_asset_ids=["missing"]),
            usage(result="verified"),
            usage(result="corrected"),
        ]
        for item in invalid:
            with self.subTest(usage=item), self.assertRaises(ValueError):
                capabilities.record_use_plan(catalog, item, PROJECTS, 1, NOW)
        candidate = self.add(status="candidate", evidence=[])
        with self.assertRaises(ValueError):
            capabilities.record_use_plan(candidate, usage(), PROJECTS, 1, NOW)

    def test_asset_errors_name_the_problem_not_the_revision(self) -> None:
        """资产不存在时别说「revision 变了」：按它给的号重存照样找不到。"""
        catalog = self.add()
        with self.assertRaisesRegex(ValueError, "没有这些资产：missing") as broken:
            capabilities.record_use_plan(
                catalog, usage(used_asset_ids=["missing"]), PROJECTS, 999, NOW
            )
        self.assertNotIn("revision 变了", str(broken.exception))
        with self.assertRaisesRegex(ValueError, "没有这些资产：missing"):
            capabilities.record_use_plan(
                catalog, usage(used_asset_ids=["missing"]), PROJECTS, 1, NOW
            )
        with self.assertRaisesRegex(ValueError, "属于项目「alpha」"):
            capabilities.record_use_plan(
                catalog, usage(scope="global", project_id=None), PROJECTS, 1, NOW
            )
        candidate = self.add(status="candidate", evidence=[])
        with self.assertRaisesRegex(ValueError, "现在是 candidate", ):
            capabilities.record_use_plan(candidate, usage(), PROJECTS, 1, NOW)
        with self.assertRaisesRegex(ValueError, "不能原地改"):
            self.add(catalog, scope="global", project_id=None)

    def test_use_is_retry_safe_and_retiring_asset_preserves_old_use(self) -> None:
        catalog = self.add()
        result = capabilities.record_use_plan(
            catalog,
            usage(result="verified", evidence=["synthetic-order-check"]),
            PROJECTS,
            1,
            NOW,
        )
        replay = capabilities.record_use_plan(
            result,
            usage(result="verified", evidence=["synthetic-order-check"]),
            PROJECTS,
            2,
            NOW,
        )
        self.assertEqual(replay, result)
        with self.assertRaises(ValueError):
            capabilities.record_use_plan(
                result,
                usage(result="corrected", evidence=["synthetic-correction"]),
                PROJECTS,
                2,
                NOW,
            )
        retired = self.add(result, status="retired")
        capabilities.validate_catalog(retired, PROJECTS)
        self.assertEqual(
            capabilities.select_assets(retired, "订单", "alpha")["assets"], []
        )
        with self.assertRaises(ValueError):
            capabilities.record_use_plan(retired, usage(id="new-use"), PROJECTS, 3, NOW)


class AssetJsonWordingTests(unittest.TestCase):
    """手写一份资产 JSON 交上来，报错要分得清缺哪个键、该填什么、下一步走哪条。"""

    def message(self, **changes) -> str:
        with self.assertRaises(ValueError) as broken:
            capabilities.validate_asset(asset(**changes), PROJECTS)
        return str(broken.exception)

    def active_catalog(self) -> dict:
        return capabilities.upsert_plan(
            capabilities.empty_catalog(), asset(), PROJECTS, 0, NOW
        )

    def use_message(self, item: dict) -> str:
        catalog = self.active_catalog()
        with self.assertRaises(ValueError) as broken:
            capabilities.record_use_plan(
                catalog, item, PROJECTS, catalog["revision"], NOW
            )
        return str(broken.exception)

    def test_kind_missing_and_kind_wrong_tell_different_next_steps(self) -> None:
        missing = self.message(kind=None)
        wrong = self.message(kind="rule")
        self.assertNotEqual(missing, wrong)
        self.assertIn("缺 kind", missing)
        self.assertIn("rule", wrong)
        for text in (missing, wrong):
            for word in ("module", "pitfall", "workflow"):
                self.assertIn(word, text)

    def test_asset_id_missing_and_malformed_both_state_the_rule(self) -> None:
        missing = self.message(id=None)
        bad = self.message(id="A_1")
        self.assertNotEqual(missing, bad)
        self.assertIn("缺 asset.id", missing)
        self.assertIn("A_1", bad)
        for text in (missing, bad):
            self.assertIn("连字符", text)

    def test_statement_says_blank_not_missing(self) -> None:
        text = self.message(statement="  ")
        self.assertIn("statement", text)
        self.assertIn("是空的", text)

    def test_empty_conditions_says_at_least_one(self) -> None:
        text = self.message(conditions=[])
        self.assertIn("conditions", text)
        self.assertIn("至少要写一条", text)

    def test_blank_item_names_the_index(self) -> None:
        text = self.message(conditions=["列协议一致", " "])
        self.assertIn("第 2 项", text)

    def test_details_names_the_fields_for_that_kind(self) -> None:
        text = self.message(kind="workflow", details=None)
        self.assertIn("steps", text)
        self.assertIn("acceptance", text)
        self.assertNotIn("reuse_points", text)

    def test_active_without_evidence_names_the_candidate_way_out(self) -> None:
        text = self.message(evidence=[])
        self.assertIn("active", text)
        self.assertIn("candidate", text)
        self.assertIn("evidence", text)

    def test_status_and_result_list_the_allowed_values(self) -> None:
        status = self.message(status="on")
        self.assertIn("on", status)
        for word in ("candidate", "active", "retired"):
            self.assertIn(word, status)
        result = self.use_message(usage(result="ok"))
        self.assertIn("ok", result)
        for word in ("unknown", "verified", "corrected"):
            self.assertIn(word, result)

    def test_missing_evidence_key_says_empty_is_fine_but_the_key_must_exist(
        self,
    ) -> None:
        item = usage()
        del item["evidence"]
        text = self.use_message(item)
        self.assertIn("evidence", text)
        self.assertIn("空数组 []", text)
        self.assertIn("这个键要在", text)

    def test_verified_use_without_evidence_names_the_unknown_way_out(self) -> None:
        text = self.use_message(usage(result="verified", evidence=[]))
        self.assertIn("unknown", text)
        self.assertIn("evidence", text)

    def test_a_well_formed_asset_still_saves(self) -> None:
        capabilities.validate_asset(asset(), PROJECTS)
        result = self.active_catalog()
        self.assertEqual(result["revision"], 1)


if __name__ == "__main__":
    unittest.main()
