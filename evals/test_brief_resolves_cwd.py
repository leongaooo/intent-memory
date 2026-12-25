"""`intent brief` 站在已登记的仓库里问，就该按这个仓库答。

实测（0.7.12，空库登记项目后）：在同一目录里 `intent check` 认得出项目、
`intent hook` 有输出，而 `intent brief` 回的是 `"project_id": null` 和空规则——
同一个目录三种答案，人只会以为库里没东西。原因是 brief 只认显式的
`--project` / `--workspace`，从不拿当前目录去映射，而 check 与 hook 都拿。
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
    return subprocess.run(
        [sys.executable, "-X", "utf8", str(SCRIPT), *args],
        capture_output=True,
        text=True,
        cwd=str(cwd),
        env=env,
    )


PREFERENCE = {
    "kind": "preference",
    "operation": "upsert",
    "scope": "global",
    "statement": "订单列表默认按 50 条一页",
    "reason": "手机上翻页太多会累",
    "conditions": ["列表页分页"],
    "exclusions": ["导出全量数据"],
    "source": {
        "type": "explicit_user",
        "reference": "synthetic-fixture",
        "quote": "以后订单列表就按 50 条。",
    },
    "status": "active",
}


class BriefResolvesCwdTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())
        self.other = Path(tempfile.mkdtemp())
        for args in (
            ["init"],
            ["authorize", "--source", "2026-12-25 的对话",
             "--quote", "以后订单列表就按 50 条。"],
            ["project", "--id", "shop", "--name", "shop",
             "--intent", "订单后台", "--workspace", str(self.work)],
        ):
            done = run(args, self.home, self.work)
            self.assertEqual(done.returncode, 0, done.stderr)

    def learn(self, event: dict, revision: int) -> None:
        path = self.work / "rule.json"
        path.write_text(json.dumps(event, ensure_ascii=False), encoding="utf-8")
        done = run(
            ["learn", "--input", str(path), "--expected-revision", str(revision)],
            self.home,
            self.work,
        )
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_brief_in_registered_directory_names_the_project(self) -> None:
        self.learn(PREFERENCE, 1)
        done = run(["brief"], self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stderr)
        payload = json.loads(done.stdout)
        self.assertEqual(payload["project_id"], "shop")
        self.assertEqual([rule["statement"] for rule in payload["rules"]],
                         ["订单列表默认按 50 条一页"])

    def test_brief_outside_any_project_stays_global(self) -> None:
        done = run(["brief"], self.home, self.other)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIsNone(json.loads(done.stdout)["project_id"])

    def test_explicit_project_wins_over_directory(self) -> None:
        self.learn(PREFERENCE, 1)
        done = run(["brief", "--project", "shop"], self.home, self.other)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)["project_id"], "shop")


if __name__ == "__main__":
    unittest.main()
