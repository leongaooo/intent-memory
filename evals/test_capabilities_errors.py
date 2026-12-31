"""资产契约的报错：空列表不是「类型不对」，缺的字段也不要一次只说一处。

实测（0.7.36，真 pip 装出来的那份）：一份格式完全正确、只是把 `exclusions`
写成空列表的资产，`asset-save` 回
`{"error": "exclusions must be a list of text"}` —— 人给的就是一串文字（空的），
照这句话改只会怀疑自己写错了格式。把空列表填上一句「无」再交，下一条又回
`details.prechecks must be a list of text`；再改，再回 `evidence ...`。契约有九个
必填字段，一次只报一处，人就来回交八趟才知道自己要写什么。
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


class CapabilityErrorReportTest(unittest.TestCase):
    def setUp(self) -> None:
        self.projects = {"shop": {"id": "shop"}}

    def validate(self, **changes) -> str:
        asset = json.loads(json.dumps(ASSET))
        asset.update(changes)
        with self.assertRaises(ValueError) as caught:
            capabilities.validate_asset(asset, self.projects)
        return str(caught.exception)

    def test_empty_list_is_not_a_type_error(self) -> None:
        message = self.validate(exclusions=[])
        self.assertIn("「什么情况下不适用」是空列表", message)
        self.assertNotIn("要给一列表", message)

    def test_wrong_type_still_says_list_of_text(self) -> None:
        message = self.validate(exclusions="无")
        self.assertIn("「什么情况下不适用」要给一列表", message)
        self.assertNotIn("是空列表", message)

    def test_all_missing_fields_reported_once(self) -> None:
        message = self.validate(
            authoritative_ref="",
            evidence=[],
            details={"triggers": ["t"], "prechecks": [], "recovery": ""},
        )
        for name in ("以哪份文件为准", "证据", "动手前先核什么", "踩了怎么回来"):
            self.assertIn(name, message)
        self.assertGreaterEqual(len(message.splitlines()), 4)

    def test_legal_asset_passes(self) -> None:
        capabilities.validate_asset(json.loads(json.dumps(ASSET)), self.projects)

    def test_use_reports_every_problem(self) -> None:
        catalog = {"schema_version": 1, "revision": 1, "assets": [], "history": [], "uses": []}
        usage = {
            "id": "use-1",
            "scope": "project",
            "project_id": "shop",
            "source": {"reference": "r", "quote": "q"},
            "result": "verified",
            "evidence": [],
            "used_asset_ids": ["nope"],
        }
        with self.assertRaises(ValueError) as caught:
            capabilities.validate_use(usage, catalog, self.projects)
        message = str(caught.exception)
        self.assertIn("result 写了 verified 或 corrected 就得给证据", message)
        self.assertIn("「真用了哪些资产」里的 id 在库里找不到：「nope」", message)

    def test_status_lists_the_candidates(self) -> None:
        message = self.validate(status="passed")
        for status in ("candidate", "active", "retired"):
            self.assertIn(status, message)


class CapabilitySaveWordingTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())
        self.shop = self.work / "shop"
        self.shop.mkdir()
        run(["init"], self.home, self.work)
        run(["authorize", "--source", "旅长", "--quote", "自己定的规矩"], self.home, self.work)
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

    def save(self, payload: dict) -> subprocess.CompletedProcess:
        path = self.work / "asset.json"
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return run(
            ["asset-save", "--input", str(path), "--expected-revision", "0"],
            self.home,
            self.shop,
        )

    def test_save_names_empty_fields_in_one_go(self) -> None:
        asset = json.loads(json.dumps(ASSET))
        asset["exclusions"] = []
        asset["details"]["prechecks"] = []
        result = self.save(asset)
        self.assertEqual(result.returncode, 1)
        self.assertIn("「什么情况下不适用」是空列表", result.stderr)
        self.assertIn("「动手前先核什么」是空列表", result.stderr)
        self.assertNotIn("要给一列表", result.stderr)

    def test_save_still_accepts_a_full_asset(self) -> None:
        result = self.save(ASSET)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["asset_revision"], 1)


if __name__ == "__main__":
    unittest.main()
