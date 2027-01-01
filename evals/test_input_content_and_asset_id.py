"""第 102 轮：`--input` 收到「内容」而不是「路径」、`asset-show --id` 收到空值。

三处都是「参数拿到的不是路径 / 不是 id」，原来却回了一句指向别处的话：

一、`intent asset-use --input '{}'` / `asset-save --input '{"title":"x"}'`——
   回「找不到这个文件：{}  确认路径写对了；库还没建的话，先跑一次 intent init」。
   人给的是 JSON 内容不是路径，库也早就建好了，两条提示都指错方向。
二、`intent asset-use --input ""`——`Path("")` 变成 `.`，于是回
   「这是个目录，不是 JSON 文件：.」。人明明什么都没给。
三、`intent asset-show --id ""`——回「当前范围里没有这个资产：用 intent assets 看
   有哪些」，把人赶去找项目作用域，其实这一格没拿到 id。

三处都只改说法：异常类型不变（仍是 `ValueError`，CLI 仍退出 1、仍回
`{"error": …}`），路径/目录/不存在的文件那三句老话也一句没动（下面的对照组守着）。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "intent.py"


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


def payload(done: subprocess.CompletedProcess) -> str:
    return done.stdout + done.stderr


class InputIsAContentNotAPathTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())
        done = run(["init"], self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_asset_use_with_inline_json(self) -> None:
        done = run(["asset-use", "--input", "{}"], self.home, self.work)
        self.assertEqual(done.returncode, 1, "说法变了，退出码不变")
        text = payload(done)
        self.assertIn("--input 要的是文件路径，不是一段 JSON 内容", text)
        self.assertIn("「{}」", text, "把给的那段原样点出来")
        self.assertNotIn("找不到这个文件", text, "它从来不是文件")
        self.assertNotIn("intent init", text, "库早建好了，别再劝人 init")
        self.assertNotIn("Traceback", text)

    def test_asset_save_with_inline_json(self) -> None:
        done = run(["asset-save", "--input", '{"title":"x"}'], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        text = payload(done)
        self.assertIn("要的是文件路径", text)
        # 这段话外面还包着 {"error": ...}，引号会被转义，按词核不按原文核。
        self.assertIn("title", text)
        self.assertIn("x", text)
        self.assertNotIn("找不到这个文件", text)

    def test_record_with_inline_json(self) -> None:
        """同一条守卫对所有收 --input 的子命令都生效，不只是 asset-*。"""
        done = run(["record", "--input", '{"event_id":"e-1"}'], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        self.assertIn("要的是文件路径", payload(done))

    def test_inline_json_is_truncated_not_flooded(self) -> None:
        long_text = '{"a":"' + "x" * 200 + '"}'
        done = run(["asset-use", "--input", long_text], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        text = payload(done)
        self.assertIn("…", text, "太长要截，别把整段贴回去")
        self.assertLess(len(text), 600, "一句报错别比参数还长")

    def test_empty_input_is_empty_not_a_directory(self) -> None:
        done = run(["asset-use", "--input", ""], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        text = payload(done)
        self.assertIn("--input 后面是空的", text)
        self.assertNotIn("这是个目录", text, "人什么都没给，不是给了个目录")
        self.assertNotIn("Traceback", text)


class OldSentencesStayTest(unittest.TestCase):
    """对照组：真路径、真目录、真「没有这个资产」，一句都不许被这次改动带偏。"""

    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())
        done = run(["init"], self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.folder = self.work / "一个目录"
        self.folder.mkdir()

    def test_missing_file_keeps_its_sentence(self) -> None:
        done = run(["record", "--input", str(self.work / "没有这个.json")], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        self.assertIn("找不到这个文件", payload(done))

    def test_directory_keeps_its_sentence(self) -> None:
        done = run(["record", "--input", str(self.folder)], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        self.assertIn("这是个目录，不是 JSON 文件", payload(done))

    def test_valid_but_unknown_asset_keeps_its_sentence(self) -> None:
        done = run(["asset-show", "--id", "shelf-count-off-by-one"], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        self.assertIn("当前范围里没有这个资产", payload(done))


class AssetShowEmptyIdTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())
        done = run(["init"], self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_empty_id_says_the_id_is_empty(self) -> None:
        done = run(["asset-show", "--id", ""], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        text = payload(done)
        self.assertIn("「资产 id」不是合法 id：「（空）」", text)
        self.assertNotIn("当前范围里没有这个资产", text, "不是作用域问题")
        self.assertNotIn("Traceback", text)

    def test_id_that_is_a_path_says_path(self) -> None:
        done = run(["asset-show", "--id", "events/x.json"], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        text = payload(done)
        self.assertIn("该填 id，不是文件路径", text)
        self.assertNotIn("当前范围里没有这个资产", text)

    def test_uppercase_id_is_not_a_valid_id(self) -> None:
        done = run(["asset-show", "--id", "Shelf-Count"], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        text = payload(done)
        self.assertIn("不是合法 id", text)
        self.assertNotIn("当前范围里没有这个资产", text)

    def test_real_asset_still_shows(self) -> None:
        """真存一份资产，`asset-show` 照常回它——守卫不许挡在正常路径上。"""
        done = run(["authorize", "--source", "测试", "--quote", "打开写入"], self.home, self.work)
        self.assertEqual(done.returncode, 0, payload(done))
        done = run(["asset-save", "--example"], self.home, self.work)
        self.assertEqual(done.returncode, 0, payload(done))
        data = json.loads(done.stdout[done.stdout.index("{"):])
        data["id"] = "shelf-count-off-by-one"
        data["scope"] = "global"
        data.pop("project_id", None)
        source = self.work / "asset.json"
        source.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        done = run(["asset-save", "--input", str(source)], self.home, self.work)
        self.assertEqual(done.returncode, 0, payload(done))
        done = run(["asset-show", "--id", "shelf-count-off-by-one"], self.home, self.work)
        self.assertEqual(done.returncode, 0, payload(done))
        self.assertIn("shelf-count-off-by-one", payload(done))


if __name__ == "__main__":
    unittest.main()
