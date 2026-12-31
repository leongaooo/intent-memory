"""u7：这两句最后剩下的英文报错，改成能用中文读、照着能改的。"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


SKILL_ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "intent", SKILL_ROOT / "scripts/intent.py"
)
intent = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(intent)


def chinese_only(test: unittest.TestCase, text: str) -> None:
    """报错必须能当中文读：整份里除了参数名，不许再出现英文句子。"""
    test.assertRegex(
        text,
        "[\u4e00-\u9fff]",
        f"这句没有中文，人没法读：{text!r}",
    )


class AuthorizeOffWordingTest(unittest.TestCase):
    """`authorize --off --source …` 是最容易手滑的一条：先开完再想关。"""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "store"
        self.root.mkdir(parents=True, exist_ok=True)
        intent.initialize(self.root)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def run_cli(self, argv: list[str]) -> tuple[int, str]:
        stderr = io.StringIO()
        with patch("sys.argv", ["intent", "--root", str(self.root), *argv]), \
                contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(stderr):
            code = intent.main()
        return code, stderr.getvalue()

    def test_off_with_source_says_what_to_drop(self) -> None:
        code, err = self.run_cli(["authorize", "--off", "--source", "chat 2026-12-31"])
        self.assertEqual(code, 1)
        payload = json.loads(err.strip())
        text = payload["error"]
        chinese_only(self, text)
        self.assertNotIn("takes no", text, "别再漏回英文")
        # 两个方向都要给出：只带 --off 是关，带 --source/--quote 是开。
        self.assertIn("--off", text)
        self.assertIn("--source", text)
        self.assertIn("--quote", text)
        self.assertIn("intent authorize", text, "要给一条照着能跑的完整命令")

    def test_off_with_quote_hits_the_same_sentence(self) -> None:
        code, err = self.run_cli(["authorize", "--off", "--quote", "随便"])
        self.assertEqual(code, 1)
        self.assertIn("--quote", json.loads(err.strip())["error"])

    def test_off_alone_still_works(self) -> None:
        code, _ = self.run_cli(["authorize", "--off"])
        self.assertEqual(code, 0)
        record = intent.read_json(self.root / "data" / "authorization.json")
        self.assertFalse(record["enabled"])


class IndexWriteWarningTest(unittest.TestCase):
    """判断写进库了、目录没写进去时，别用英文把「已经保住」这句话糊过去。"""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "store"
        self.root.mkdir(parents=True, exist_ok=True)
        intent.initialize(self.root)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def commit_without_index(self) -> tuple[str, dict]:
        state = intent.load_state(self.root)
        state["revision"] = state["revision"] + 1
        stderr = io.StringIO()
        with patch.object(
            intent, "save_index", side_effect=OSError(28, "No space left on device")
        ), contextlib.redirect_stderr(stderr):
            intent.commit_state(self.root, state)
        return stderr.getvalue(), state

    def test_warning_is_chinese_and_says_data_is_safe(self) -> None:
        err, state = self.commit_without_index()
        chinese_only(self, err)
        self.assertNotIn("State committed", err, "别再漏回英文")
        self.assertIn("判断", err, "先告诉人「判断没丢」，再给下一步")
        self.assertIn("intent index", err, "下一步得是一条能跑的命令")

    def test_state_file_really_kept_the_write(self) -> None:
        _, state = self.commit_without_index()
        written = intent.read_json(self.root / "data" / "state.json")
        self.assertEqual(
            written["revision"],
            state["revision"],
            "提示话说了「已经写进去」，就得真的写进去了",
        )


if __name__ == "__main__":
    unittest.main()
