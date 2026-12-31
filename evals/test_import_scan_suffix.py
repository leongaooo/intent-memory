"""两处「说清了，但说错方向」：扫不了的文件悄悄算成 0 候选、报错里漏出 None。

真实撞到的场景：

    intent import scan --from main.go
    {"files": [{"path": "…/main.go", "candidates": 0, ...}], "next":
     "这次没认出可沉淀的句子：扫描只认明确的规则表述（如「以后…」）…"}

那句话听着像「我这份文件里没有规矩」，于是人去改写 .go 文件——可 `import
scan` 从头到尾只读 .md/.mdc/.txt 和那几个约定名，改写一百遍也不会有候选。
「一条都没扫成」和「读过但没规矩」必须是两句不同的话，这是本工具存在的理由
（报错说人话），不是文案细节。

----

    intent outcome --input state.json
    {"error": "…：这份事件的 kind 是「None」，assessment 没写"}

kind 是从人手写的 JSON 里读的，没填这一项很常见；`f"「{None}」"` 会把 Python
的 None 印进中文句子，看着像程序坏了。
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
SPEC = importlib.util.spec_from_file_location("intent", SKILL_ROOT / "scripts/intent.py")
intent = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(intent)

SCRIPT = SKILL_ROOT / "scripts" / "intent.py"
GOPROG = "package main\n\nfunc main() {}\n"
RULES_MD = """# 项目规矩

- 一律用大白话写，不写"赋能""抓手"这类词。
- 迁移必须可回滚，先备份再改。
"""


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


class ScanUnsupportedSuffixTests(unittest.TestCase):
    def setUp(self) -> None:
        runs = SKILL_ROOT / "evals/runs"
        runs.mkdir(exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix="scan-suffix-", dir=runs)
        self.root = Path(self.temporary.name)
        intent.initialize(self.root)
        (self.root / "data/authorization.json").write_bytes(
            json.dumps(
                {"enabled": True, "source": "test", "quote": "按这个来"},
                ensure_ascii=False,
            ).encode("utf-8")
        )
        self.work = Path(self.temporary.name) / "work"
        self.work.mkdir()

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def scan(self, *sources: Path) -> dict:
        return intent.import_scan(self.root, list(sources), None, None)

    def test_code_file_is_reported_as_not_readable(self) -> None:
        (self.work / "main.go").write_bytes(GOPROG.encode("utf-8"))
        result = self.scan(self.work / "main.go")
        self.assertEqual(result["candidates_count"], 0)
        self.assertEqual(result["files"][0]["skipped"], "unsupported_suffix")
        self.assertEqual(result["files"][0]["suffix"], ".go")
        # 说「不读」，不说「读了但你的文件里没规矩」。
        self.assertIn("不读", result["next"])
        self.assertIn(".md/.mdc/.txt", result["next"])
        self.assertNotIn("没认出可沉淀的句子", result["next"])
        # 也不该把人支去「拆小超限的文件」——那份文件根本没超限。
        self.assertNotIn("拆小超限", result["next"])

    def test_notebook_suffix_is_named_not_guessed(self) -> None:
        (self.work / "分析.ipynb").write_bytes(b"{}")
        result = self.scan(self.work / "分析.ipynb")
        self.assertEqual(result["files"][0]["skipped"], "unsupported_suffix")

    def test_convention_file_with_a_directory_still_scans(self) -> None:
        github = self.work / ".github"
        github.mkdir()
        (github / "copilot-instructions.md").write_bytes(RULES_MD.encode("utf-8"))
        result = self.scan(github / "copilot-instructions.md")
        self.assertEqual(result["candidates_count"], 2, "约定文件按名字放行，不看后缀")

    def test_file_without_suffix_still_reads(self) -> None:
        (self.work / "notes").write_bytes(RULES_MD.encode("utf-8"))
        result = self.scan(self.work / "notes")
        self.assertEqual(result["candidates_count"], 2, "没后缀的照读，别借此收紧")

    def test_mixed_batch_still_names_the_file_it_could_not_read(self) -> None:
        (self.work / "main.go").write_bytes(GOPROG.encode("utf-8"))
        (self.work / "AGENTS.md").write_bytes(RULES_MD.encode("utf-8"))
        result = self.scan(self.work / "main.go", self.work / "AGENTS.md")
        self.assertEqual(result["candidates_count"], 2)
        self.assertIn("main.go", result["next"])
        self.assertIn("没扫成", result["next"])

    def test_skip_reason_is_a_sentence(self) -> None:
        self.assertIn(".md/.mdc/.txt", intent.scan_skip_reason("unsupported_suffix"))
        self.assertNotIn("unsupported_suffix", intent.scan_skip_reason("unsupported_suffix"))


class KindPhraseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp(prefix="kind-phrase-"))
        self.work = Path(tempfile.mkdtemp(prefix="kind-phrase-"))

    def test_kind_phrase_never_prints_none(self) -> None:
        self.assertNotIn("None", intent.kind_phrase(None))
        self.assertIn("「review」", intent.kind_phrase("review"))

    def test_outcome_on_json_without_kind_does_not_print_none(self) -> None:
        run(["init"], self.home, self.work)
        event = self.work / "no-kind.json"
        event.write_bytes(json.dumps({"statement": "提交前跑全量"}, ensure_ascii=False).encode("utf-8"))
        done = run(["outcome", "--input", str(event)], self.home, self.work)
        self.assertEqual(done.returncode, 1, "不是 application 事件仍该拒")
        output = done.stderr + done.stdout
        self.assertIn("outcome 只登记带 assessment 的 application 事件", output)
        self.assertNotIn("None", output, "别把 Python 的 None 印进中文句子")


if __name__ == "__main__":
    unittest.main()
