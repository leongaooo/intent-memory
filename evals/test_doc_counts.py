"""岗位套数：文档里对外写的数字，必须等于生成器里真正有的套数。

套数改过三次（八 → 九 → 十），每次都会漏掉几处 meta、README 或模板注释：
体验页加了一套，og:description 还写着旧的数字，外面转出去的链接就一直是错的。
这里只盯「总套数」的写法（现在 X 套 / X 套预设 / X 套职业 / X 个岗位 / N roles / N presets），
「三套是别人提的」这类子集计数不归这里管。

docs/product-iteration.md 是按日期留档的迭代记录，里面的旧数字属于历史，不在此列。
"""

import importlib.util
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent


def load_scenarios():
    spec = importlib.util.spec_from_file_location("playground_lab", HERE / "playground_lab.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.SCENARIOS

ZH_DIGITS = {
    "一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
    "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
}

EN_DIGITS = {
    "Eight": 8, "Nine": 9, "Ten": 10, "Eleven": 11, "Twelve": 12,
}

ZH_CLAIMS = (
    re.compile(r"现在([一二三四五六七八九十]{1,3})套"),
    re.compile(r"([一二三四五六七八九十]{1,3})套预设"),
    re.compile(r"([一二三四五六七八九十]{1,3})套职业"),
    re.compile(r"([一二三四五六七八九十]{1,3})个岗位"),
    re.compile(r"体验页([一二三四五六七八九十]{1,3})套"),
)

EN_CLAIMS = (
    re.compile(r"\b(eight|nine|ten|eleven|twelve)\s+roles\b", re.IGNORECASE),
    re.compile(r"\b(eight|nine|ten|eleven|twelve)\s+presets\b", re.IGNORECASE),
)

SCANNED = (
    "README.md",
    "README.zh-CN.md",
    "CONTRIBUTING.md",
    "docs/evidence.html",
    "docs/playground.html",
    "docs/playground.template.html",
)


def zh_number(text):
    if text in ZH_DIGITS:
        return ZH_DIGITS[text]
    if text.startswith("十"):
        tail = text[1:]
        return 10 + (ZH_DIGITS.get(tail, 0) if tail else 0)
    return ZH_DIGITS.get(text)


def claims_in(path):
    """返回 (行号, 写出来的数字, 原文片段)。认不出的数字直接跳过。"""
    found = []
    text = path.read_text(encoding="utf-8")
    for lineno, line in enumerate(text.splitlines(), start=1):
        for pattern in ZH_CLAIMS:
            for match in pattern.finditer(line):
                value = zh_number(match.group(1))
                # 「加一套」「落到一套通用场景」是泛指单数，不是总套数
                if value is not None and value >= 3:
                    found.append((lineno, value, match.group(0)))
        for pattern in EN_CLAIMS:
            for match in pattern.finditer(line):
                word = match.group(1).capitalize()
                found.append((lineno, EN_DIGITS[word], match.group(0)))
    return found


class DocCountTest(unittest.TestCase):
    def setUp(self):
        self.total = len(load_scenarios())

    def test_total_matches_generator(self):
        self.assertGreaterEqual(self.total, 3, "生成器里的套数少得不像话")
        problems = []
        scanned = 0
        for name in SCANNED:
            path = ROOT / name
            if not path.exists():
                problems.append(f"{name}: 文件不见了")
                continue
            for lineno, value, fragment in claims_in(path):
                scanned += 1
                if value != self.total:
                    problems.append(
                        f"{name}:{lineno}: 写的是「{fragment}」，实际 {self.total} 套"
                    )
        self.assertGreaterEqual(scanned, 3, "一处套数都没认出来，规则可能已经失效")
        if problems:
            self.fail("对外写的套数和生成器对不上：\n" + "\n".join(problems))


if __name__ == "__main__":
    unittest.main()
