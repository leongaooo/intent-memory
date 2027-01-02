"""帮助页里每一个选项，都得有一行说明。

真 CLI 实测（Windows，`intent <子命令> -h` 全 27 面）原来是这样：

    --source SOURCE
    --quote QUOTE
    --off
    --limit {1,2,3,…}
    --include-candidates
    --max-chars MAX_CHARS

50 个选项后面一个字都没有——只有参数名和元变量。第一次装完、站在这里想问
「这一格要填什么、默认是多少」的人，得到的回答是「自己猜」；`--off` 到底是
关掉授权还是关掉别的、`--limit` 不给是 3 条还是 6 条、`export --output` 该写
文件名还是目录，全靠试错撞报错。

这里钉住：
1. 27 面帮助页里不再有「只有参数名、没有说明」的选项行（防新的同类漏回来）；
2. 每类最会撞的几处，说明里必须点名：`--off` 说清关与再开、`--status` 说清
   默认 active、几个 `--limit` 各自写明默认值、`export --output` 说清要写成
   `exports/` 下的文件名；
3. 只动了说明文字：运行面的退出码与报错一字不改（关授权的冲突、导出只给目录、
   授权关着时的拒写、hook 的静默）。
"""

from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "intent.py"

# 27 面：顶层 + 26 个子命令（import 还有三个子子命令；挂在别处的 mcp-server 不在其中）
PAGES: list[tuple[str, ...]] = [
    (),
    ("init",), ("index",), ("authorize",), ("project",), ("learn",), ("record",),
    ("review",), ("brief",), ("assess",), ("demo",), ("search",), ("assets",),
    ("asset-show",), ("asset-save",), ("asset-use",), ("export",),
    ("import", "scan"), ("import", "apply"), ("import", "boundary"),
    ("gate",), ("check",), ("show",), ("mcp-config",), ("install-link",),
    ("install-skill",), ("hook",),
]


def run(args: list[str], home: Path, cwd: Path):
    env = dict(os.environ)
    env["INTENT_HOME"] = str(home)
    env["PYTHONUTF8"] = "1"
    env.pop("INTENT_NO_TIPS", None)
    return subprocess.run(
        [sys.executable, "-X", "utf8", str(SCRIPT), *args],
        capture_output=True,
        text=True,
        cwd=str(cwd),
        env=env,
    )


def help_page(cmd: tuple[str, ...], home: Path, cwd: Path) -> str:
    done = run([*cmd, "-h"], home, cwd)
    assert done.returncode == 0, f"intent {' '.join(cmd) or '(顶层)'} -h 退出码 {done.returncode}"
    return done.stdout


def bare_options(page: str) -> list[str]:
    """只有参数名、后面一个字都没有的选项行。

    argparse 的版式：参数名短于 24 列时，说明写在同一行第 24 列起；
    参数名本身越过 24 列（`--limit {1,…20}` 这种）时，说明换到下一行、
    以 24 个空格开头。两种都算「有说明」，只有两样都没有才算空白。
    """
    lines = page.splitlines()
    found = []
    for index, line in enumerate(lines):
        if not line.startswith("  -"):
            continue
        body = line[2:].rstrip()
        if not body.startswith("-"):
            continue
        if len(re.split(r"\s{2,}", body)) > 1:  # 同行就有说明
            continue
        nxt = lines[index + 1] if index + 1 < len(lines) else ""
        if nxt.startswith(" " * 24):  # 说明在续行
            continue
        found.append(line.rstrip())
    return found


def option_help(page: str, flag: str) -> str:
    """取某个选项的说明（同行那段，或紧跟着的续行），折行先抹平。"""
    lines = page.splitlines()
    for index, line in enumerate(lines):
        if not line.startswith("  " + flag):
            continue
        body = line[2:].rstrip()
        parts = re.split(r"\s{2,}", body)
        text = parts[1] if len(parts) > 1 else ""
        tail = index + 1
        while tail < len(lines) and lines[tail].startswith(" " * 24):
            text += " " + lines[tail].strip()
            tail += 1
        return re.sub(r"\s+", " ", text).strip()
    raise AssertionError(f"帮助页里没有 {flag} 这一格")


class EveryOptionHasALineTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())
        self.pages = {
            " ".join(cmd) or "(顶层)": help_page(cmd, self.home, self.work) for cmd in PAGES
        }

    def test_no_option_line_without_a_line_of_help(self) -> None:
        offenders = []
        for name, page in self.pages.items():
            for line in bare_options(page):
                offenders.append(f"{name}: {line}")
        self.assertEqual(offenders, [], "这些选项还是只有参数名：" + "；".join(offenders))

    def test_scan_would_catch_a_blank_again(self) -> None:
        # 守卫本身要能报警：喂一页去掉说明的假帮助页，必须被抓到。
        fake = "用法：intent demo -h\n\n选项：\n  -h, --help  显示这条帮助并退出\n  --limit LIMIT\n"
        self.assertEqual(bare_options(fake), ["  --limit LIMIT"])

    def test_authorize_three_verbs_each_say_what_they_do(self) -> None:
        page = self.pages["authorize"]
        self.assertIn("来源", option_help(page, "--source"))
        self.assertIn("原话", option_help(page, "--quote"))
        off = option_help(page, "--off")
        self.assertIn("关掉授权", off, "--off 到底关掉什么，得说出来")
        self.assertIn("再开", off, "只说关不说怎么再开，等于让人去试")

    def test_learn_says_what_input_takes_and_what_status_defaults_to(self) -> None:
        page = self.pages["learn"]
        self.assertIn("JSON", option_help(page, "--input"), "--input 收的是文件路径，不是 id")
        self.assertIn("并发写", option_help(page, "--expected-revision"))
        self.assertIn("candidate", option_help(page, "--status"), "要写清候选怎么存")
        self.assertIn("默认 project", option_help(page, "--scope"))
        self.assertIn("当前目录", option_help(page, "--project"))

    def test_every_limit_line_carries_its_default(self) -> None:
        expected = {
            ("brief",): ("--limit", "默认 5"),
            ("search",): ("--limit", "默认 6"),
            ("gate",): ("--limit", "默认 3"),
            ("assets",): ("--limit", "默认 3"),
        }
        for cmd, (flag, phrase) in expected.items():
            text = option_help(self.pages[" ".join(cmd)], flag)
            self.assertIn(phrase, text, f"{cmd[0]} {flag} 得写明默认值")
        self.assertIn("3000", option_help(self.pages["assets"], "--budget"))

    def test_export_says_the_file_goes_under_exports(self) -> None:
        page = self.pages["export"]
        out = option_help(page, "--output")
        self.assertIn("exports/", out, "只给目录会被拒，说明里得先点出来")
        self.assertIn("文件名", out)
        self.assertIn("原话", option_help(page, "--mode"), "public / private 差在原话")

    def test_review_and_import_apply_say_what_the_check_is(self) -> None:
        self.assertIn("ok=false", option_help(self.pages["review"], "--event"))
        self.assertIn(
            "整批", option_help(self.pages["import apply"], "--expected-revision")
        )

    def test_hook_help_describes_all_seven_options(self) -> None:
        page = self.pages["hook"]
        for flag in ("--root", "--cwd", "--limit", "--global", "--max-chars", "--json", "--debug"):
            self.assertTrue(option_help(page, flag), f"hook {flag} 还是空的")
        self.assertIn("0 表示不贴", option_help(page, "--global"))
        self.assertIn("stderr", option_help(page, "--debug"))
        self.assertIn("JSON", option_help(page, "--json"))

    def test_behaviour_is_unchanged(self) -> None:
        # 关授权和再给来源撞在一起，报错仍要指名是「关」这个动词
        done = run(["authorize", "--off", "--source", "x"], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        self.assertIn("--off 是「关掉授权」", done.stderr)
        # 导出只给目录名，仍不许在库根造一个没后缀的包
        done = run(["export", "--mode", "public", "--output", "exports"], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        self.assertIn("要写成一个文件名", done.stderr)
        # 授权关着时写不进去，也不该因为改了说明就放行
        self.assertEqual(run(["init"], self.home, self.work).returncode, 0)
        self.assertEqual(
            run(
                ["authorize", "--source", "2027-01-02 本机对话", "--quote", "先开着，等下关掉"],
                self.home,
                self.work,
            ).returncode,
            0,
        )
        self.assertEqual(
            run(
                ["project", "--id", "demo", "--name", "Demo", "--intent", "试一轮"],
                self.home,
                self.work,
            ).returncode,
            0,
        )
        self.assertEqual(run(["authorize", "--off"], self.home, self.work).returncode, 0)
        done = run(
            [
                "learn", "--statement", "关着的时候写不进", "--reason", "写入默认关",
                "--when", "任何时候", "--except", "没有例外", "--quote", "关掉就别写",
            ],
            self.home,
            self.work,
        )
        self.assertEqual(done.returncode, 1)
        self.assertIn("写入默认是关的", done.stderr)
        # hook 读不到库仍是静默：stdout 与 stderr 都一个字不多
        done = run(["hook"], self.home, self.work)
        self.assertEqual(done.returncode, 0)
        self.assertEqual(done.stdout, "")
        self.assertEqual(done.stderr, "")


if __name__ == "__main__":
    unittest.main()
