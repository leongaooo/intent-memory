"""站在已登记的仓库里，`assets` 与 `asset-show` 就该按这个仓库找。

实测（0.7.36，真 pip 装的包）：在已登记为项目 `shop` 的目录里
`intent brief` 回 `"project_id": "shop"`，而同一目录

- `intent asset-save --input asset.json --expected-revision 0` 回
  `{"asset_revision": 1, "id": "shelf-count-off-by-one"}`
- `intent assets` 回 `"assets": []`、`matched_count: 0`
- `intent asset-show --id shelf-count-off-by-one` 回
  `{"error": "Unknown asset in current scope"}`

数据确实在 `data/capabilities.json` 里（`--project shop` 一查就有）。人照着
`asset-save` 回的 id 去查，得到"当前作用域里没有这份资产"，只会以为存丢了，
再存一遍。根因与 `brief` / `show` 同一条：读命令只认显式的 `--project` /
`--workspace`，不拿当前目录去映射。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "intent.py"


def run(args: list[str], home: Path, cwd: Path) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["INTENT_HOME"] = str(home)
    env["PYTHONUTF8"] = "1"
    env["INTENT_NO_TIPS"] = "1"
    return subprocess.run(
        [sys.executable, "-X", "utf8", str(SCRIPT), *args],
        capture_output=True,
        text=True,
        cwd=str(cwd),
        env=env,
    )


def asset(asset_id: str, project_id: str | None) -> dict:
    """一份能过校验的项目级资产（pitfall 类，details 三个字段齐）。"""
    payload = {
        "kind": "pitfall",
        "id": asset_id,
        "scope": "project" if project_id else "global",
        "status": "active",
        "statement": "盘货后货架数与系统数差一条时，先怀疑未上架缓冲位",
        "authoritative_ref": "仓管手册 3.2",
        "conditions": ["刚盘完货、系统数比货架数多一条"],
        "exclusions": ["跨仓调拨当天"],
        "keywords": ["盘货", "差一条"],
        "source": {
            "reference": "2026-12-27 周会",
            "quote": "差一条就去看缓冲位",
        },
        "evidence": ["2026-12-27 复现一次，缓冲位有一条"],
        "details": {
            "triggers": ["盘点结束对不上"],
            "prechecks": ["看缓冲位有没有拆零剩件"],
            "recovery": "把缓冲位那条补登记",
        },
    }
    if project_id:
        payload["project_id"] = project_id
    return payload


class AssetsCwdScopeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())
        self.other = Path(tempfile.mkdtemp())
        for args in (
            ["init"],
            ["authorize", "--source", "2026-12-27 周会",
             "--quote", "差一条就去看缓冲位"],
            ["project", "--id", "shop", "--name", "小仓库",
             "--intent", "把库存盘准", "--workspace", str(self.work)],
            ["project", "--id", "depot", "--name", "中转仓",
             "--intent", "管好中转", "--workspace", str(self.other)],
        ):
            done = run(args, self.home, self.work)
            self.assertEqual(done.returncode, 0, done.stderr)

    def save(self, payload: dict, cwd: Path, revision: int) -> dict:
        path = cwd / f"asset-{payload['id']}-{revision}.json"
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        done = run(
            ["asset-save", "--input", str(path),
             "--expected-revision", str(revision)],
            self.home,
            cwd,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def assets(self, cwd: Path, *extra: str) -> dict:
        done = run(["assets", *extra], self.home, cwd)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_assets_lists_project_asset_from_registered_cwd(self) -> None:
        self.save(asset("shelf-count-off-by-one", "shop"), self.work, 0)
        payload = self.assets(self.work)
        self.assertEqual([item["id"] for item in payload["assets"]],
                         ["shelf-count-off-by-one"])
        self.assertEqual(payload["matched_count"], 1)

    def test_asset_show_finds_asset_from_registered_cwd(self) -> None:
        saved = self.save(asset("shelf-count-off-by-one", "shop"), self.work, 0)
        self.assertEqual(saved["id"], "shelf-count-off-by-one")
        done = run(
            ["asset-show", "--id", "shelf-count-off-by-one"], self.home, self.work
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        shown = json.loads(done.stdout)
        self.assertEqual(shown["asset"]["project_id"], "shop")
        self.assertEqual(shown["asset"]["statement"],
                         "盘货后货架数与系统数差一条时，先怀疑未上架缓冲位")

    def test_explicit_project_still_wins(self) -> None:
        self.save(asset("shelf-count-off-by-one", "shop"), self.work, 0)
        # 站在 shop 目录里明确问 depot，就不该把 shop 的资产算进来。
        self.assertEqual(self.assets(self.work, "--project", "depot")["assets"], [])
        done = run(
            ["asset-show", "--id", "shelf-count-off-by-one",
             "--project", "depot"],
            self.home,
            self.work,
        )
        self.assertNotEqual(done.returncode, 0)
        # 0.7.38 起这句改说人话：不再回英文 "Unknown asset in current scope"
        output = done.stdout + done.stderr
        self.assertIn("当前范围里没有这个资产", output)
        self.assertNotIn("Unknown asset", output)

    def test_explicit_workspace_still_resolves(self) -> None:
        self.save(asset("shelf-count-off-by-one", "shop"), self.work, 0)
        # 从一个没登记过的目录出发，显式给 --workspace 仍按它认项目。
        stray = Path(tempfile.mkdtemp())
        payload = self.assets(stray, "--workspace", str(self.work))
        self.assertEqual([item["id"] for item in payload["assets"]],
                         ["shelf-count-off-by-one"])

    def test_unregistered_cwd_sees_global_only(self) -> None:
        self.save(asset("shelf-count-off-by-one", "shop"), self.work, 0)
        self.save(asset("pallet-label-before-putaway", None), self.work, 1)
        stray = Path(tempfile.mkdtemp())
        payload = self.assets(stray)
        self.assertEqual([item["id"] for item in payload["assets"]],
                         ["pallet-label-before-putaway"])

    def test_cwd_does_not_leak_other_project_asset(self) -> None:
        self.save(asset("shelf-count-off-by-one", "shop"), self.work, 0)
        self.save(asset("transit-slot-first", "depot"), self.other, 1)
        ids = [item["id"] for item in self.assets(self.work)["assets"]]
        # 按当前目录只认 shop：别的项目的资产一条都不许跟着出来。
        self.assertNotIn("transit-slot-first", ids)
        self.assertEqual([item for item in ids if item == "shelf-count-off-by-one"],
                         ids)


if __name__ == "__main__":
    unittest.main()
