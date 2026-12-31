"""MCP 面：内置命令没给出结果时，客户端读到的得是一句能照着做的中文。

以前这条兜底是英文 `empty CLI output`，而更常撞上的是 CLI 半路崩了——stderr 里
一整段 traceback 被原样丢进 `isError` 的正文。读的人只看到 `FileNotFoundError`，
分不清该重试、该改参数，还是这根本是程序自己的错（第三种，得报 issue）。
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SKILL_ROOT = Path(__file__).resolve().parents[1]


def load_mcp():
    spec = importlib.util.spec_from_file_location(
        "mcp_server", SKILL_ROOT / "scripts/mcp_server.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


mcp = load_mcp()

TRACEBACK = """Traceback (most recent call last):
  File "/opt/intent_memory/intent.py", line 1523, in main
    state = load_state(root)
  File "/opt/intent_memory/intent.py", line 331, in load_state
    return json.loads(path.read_text(encoding="utf-8"))
FileNotFoundError: [Errno 2] No such file or directory: 'data/state.json'
"""


def fake_proc(returncode=1, stdout="", stderr=""):
    return subprocess.CompletedProcess(
        args=["intent"], returncode=returncode, stdout=stdout, stderr=stderr
    )


class CliFailureTextTest(unittest.TestCase):
    def test_traceback_is_named_as_our_bug(self):
        text = mcp.cli_failure_text(fake_proc(1, "", TRACEBACK), "", ["brief", "--query", "锁"])
        self.assertIn("崩了", text)
        self.assertIn("FileNotFoundError: [Errno 2]", text)
        self.assertIn("不是你填的参数不对", text)
        self.assertIn(mcp.ISSUE_URL, text)
        # 不能把整段 traceback 原样丢出去：读的人要的是一句原因。
        self.assertNotIn("Traceback (most recent call last)", text)
        self.assertNotIn("\n  File ", text)

    def test_lenient_traceback_heading_after_log_line(self):
        stderr = "日志：开始\n" + TRACEBACK
        text = mcp.cli_failure_text(fake_proc(1, "", stderr), "", ["check"])
        self.assertIn("崩了", text)
        self.assertIn("FileNotFoundError", text)

    def test_plain_stderr_keeps_its_last_line(self):
        text = mcp.cli_failure_text(
            fake_proc(1, "", "警告：库是空的\n库目录没有 data/state.json\n"), "", ["show", "--id", "e-1"]
        )
        self.assertIn("它报的是：库目录没有 data/state.json", text)
        self.assertIn("`intent show --id e-1`", text)
        self.assertIn(mcp.ISSUE_URL, text)

    def test_non_json_stdout_shows_the_head(self):
        text = mcp.cli_failure_text(
            fake_proc(3, "报错：参数不认识\n第二行"), "报错：参数不认识\n第二行", ["brief"]
        )
        self.assertIn("不是结果 JSON", text)
        self.assertIn("报错：参数不认识", text)
        self.assertIn("退出码 3", text)

    def test_json_error_on_stderr_loses_the_braces(self):
        stderr = json.dumps(
            {"error": "这个文件不是合法 JSON：data/state.json（第 1 行第 28 列：这里缺一个值）\n"
                      "  常见原因：多写了一个逗号、引号用了中文引号、或者文件其实是空的。"},
            ensure_ascii=False,
        )
        text = mcp.cli_failure_text(fake_proc(1, "", stderr), "", ["brief", "--query", "锁"])
        self.assertIn("这个文件不是合法 JSON", text)
        self.assertNotIn('"error"', text)
        self.assertNotIn("\\n", text)
        # 那句话自己就说清了「哪一列、常见原因」，不用再挂一段报 issue 的下一步。
        self.assertNotIn("进 issue", text)

    def test_silent_exit_says_so(self):
        text = mcp.cli_failure_text(fake_proc(9, "", ""), "", ["outcome"])
        self.assertIn("没给结果也没报错", text)
        self.assertIn("退出码 9", text)
        self.assertNotIn("empty CLI output", text)

    def test_long_command_is_truncated(self):
        argv = ["learn", "--statement", "很长的判断" * 20]
        text = mcp.cli_failure_text(fake_proc(1, "", ""), "", argv)
        command_line = text.splitlines()[0]
        self.assertIn("…", command_line)
        self.assertLess(len(command_line), 200)


class RunCliWiringTest(unittest.TestCase):
    """run_cli 得把这份文案真的抛出去，而不是还留着英文兜底。"""

    def setUp(self):
        self.original_run = mcp.subprocess.run

    def tearDown(self):
        mcp.subprocess.run = self.original_run

    def test_crashed_cli_raises_the_chinese_text(self):
        mcp.subprocess.run = lambda *a, **k: fake_proc(1, "", TRACEBACK)
        with self.assertRaises(RuntimeError) as caught:
            mcp.run_cli(Path("/tmp/nowhere"), ["brief", "--query", "锁"])
        message = str(caught.exception)
        self.assertIn("崩了", message)
        self.assertIn(mcp.ISSUE_URL, message)
        # 客户端拿到的是这句话本身，不带 Python 异常类名。
        self.assertEqual(mcp.run_error_text(caught.exception), message)

    def test_empty_output_no_longer_says_empty_cli_output(self):
        mcp.subprocess.run = lambda *a, **k: fake_proc(1, "", "")
        with self.assertRaises(RuntimeError) as caught:
            mcp.run_cli(Path("/tmp/nowhere"), ["record"])
        self.assertNotIn("empty CLI output", str(caught.exception))
        self.assertIn("没给结果也没报错", str(caught.exception))

    def test_json_error_result_still_goes_through_untouched(self):
        payload = json.dumps({"error": "还没有授权：先跑 intent authorize --source …"}, ensure_ascii=False)
        mcp.subprocess.run = lambda *a, **k: fake_proc(1, payload, "")
        with self.assertRaises(RuntimeError) as caught:
            mcp.run_cli(Path("/tmp/nowhere"), ["learn"])
        self.assertEqual(json.loads(str(caught.exception))["error"], json.loads(payload)["error"])


class RealCliFailureTest(unittest.TestCase):
    """真跑一次 CLI 的失败路径，确认正常报错没被这层改写掉。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        subprocess.run(
            [sys.executable, "-X", "utf8", str(SKILL_ROOT / "scripts/intent.py"),
             "--root", str(self.root), "init"],
            check=True, capture_output=True, text=True, encoding="utf-8",
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_unauthorized_learn_keeps_the_cli_sentence(self):
        with self.assertRaises(RuntimeError) as caught:
            mcp.run_cli(self.root, [
                "learn", "--statement", "接口超时不超过 8 秒",
                "--reason", "超过会被网关掐断", "--quote", "这个接口不许超过八秒",
                "--when", "对外接口", "--except", "导出任务",
            ])
        sentence = mcp.run_error_text(caught.exception)
        self.assertTrue(sentence)
        self.assertNotIn("Traceback", sentence)
        self.assertNotIn("exit code", sentence.lower())


if __name__ == "__main__":
    unittest.main()
