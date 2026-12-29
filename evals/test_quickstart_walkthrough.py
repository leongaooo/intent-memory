"""`docs/quickstart-5min.md` 那五行必须真能走完，不只是参数对得上。

`test_doc_commands` 证明文档里的每个 flag 在 argparse 里存在；它不证明这几条
命令连起来能从一个空目录走到「结论 可用」。0.7.35 之前那几处断链（`project`
要 `--id`/`--expected-revision`、`import` 少子命令）都是参数存在、整条命令跑不通。

这条测试在临时目录里把 quickstart 的命令照抄一遍，按文档写的 revision 递进，
最后要求 `check --text` 给出「1 条，revision 2」和「结论 可用」。文档改了命令而
这里没跟上，`test_doc_lines_are_covered` 会红——它把两边钉在一起。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "intent.py"
DOC = ROOT / "docs" / "quickstart-5min.md"

TEMPLATE = {
    "kind": "project-decision",
    "scope": "project",
    "project_id": "my-repo",
    "status": "active",
    "statement": "订单列表默认每页 50 条",
    "reason": "运营按 50 条核对过导出模板",
    "conditions": ["列表页与导出一次性全量共用同一分页"],
    "exclusions": ["导出一次性全量"],
    "source": {
        "type": "explicit_user",
        "reference": "2026-12-25 的对话",
        "quote": "以后订单列表就按 50 条",
    },
}

# 与文档代码块同一顺序；第 3 步的 --workspace 用运行时目录。
STEPS = (
    ("init",),
    ("authorize", "--source", "2026-12-25 的对话", "--quote", "以后订单列表就按 50 条"),
    ("project", "--id", "my-repo", "--name", "my-repo", "--intent", "这个目录要解决什么"),
    ("learn", "--input", "学习模板.json", "--expected-revision", "1"),
    ("check", "--text"),
)

FENCE = re.compile(r"^```[a-zA-Z0-9-]*$")


def doc_commands() -> list[str]:
    """文档代码块里以 `intent ` 开头的那几行，注释剥掉。"""
    lines: list[str] = []
    inside = False
    for raw in DOC.read_text(encoding="utf-8").splitlines():
        stripped = raw.strip()
        if FENCE.match(stripped):
            inside = not inside
            continue
        if not inside:
            continue
        body = stripped.split("#", 1)[0].strip()
        if body.startswith("intent "):
            lines.append(body)
    return lines


class QuickstartWalkthroughTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())

    def run_intent(self, *argv: str) -> subprocess.CompletedProcess[str]:
        env = dict(os.environ)
        env["INTENT_HOME"] = str(self.home)
        env["PYTHONUTF8"] = "1"
        return subprocess.run(
            [sys.executable, "-X", "utf8", str(SCRIPT), *argv],
            capture_output=True,
            text=True,
            cwd=self.work,
            env=env,
        )

    def test_five_steps_reach_usable(self) -> None:
        (self.work / "学习模板.json").write_text(
            json.dumps(TEMPLATE, ensure_ascii=False, indent=2), encoding="utf-8"
        )

        done = self.run_intent("init")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)["revision"], 0)

        done = self.run_intent(*STEPS[1])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(json.loads(done.stdout)["enabled"], done.stdout)

        done = self.run_intent(*STEPS[2], "--workspace", str(self.work))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)["revision"], 1)

        done = self.run_intent(*STEPS[3])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)["revision"], 2)

        done = self.run_intent(*STEPS[4])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("1 条，revision 2", done.stdout)
        self.assertIn("结论", done.stdout)
        self.assertIn("可用", done.stdout)
        self.assertNotIn("不可用", done.stdout)
        # 四行表的行标签是人读的地方，掉了就等于表没了。
        for row in ("库", "项目", "钩子", "结论"):
            self.assertIn(row, done.stdout)

    def test_doc_lines_are_covered(self) -> None:
        """文档改了命令、这里没跟上，就该红——宁可修文档也别让读者再撞墙。"""
        documented = doc_commands()
        self.assertEqual(len(documented), len(STEPS), documented)
        for line, step in zip(documented, STEPS):
            tokens = line.split()
            self.assertEqual(tokens[0], "intent", line)
            self.assertEqual(tokens[1], step[0], f"文档第几步变了：{line}")
            for flag in step[1:]:
                if flag.startswith("--"):
                    self.assertIn(flag, tokens, f"文档里少了 {flag}：{line}")


if __name__ == "__main__":
    unittest.main()
