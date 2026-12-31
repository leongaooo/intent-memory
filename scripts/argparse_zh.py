"""命令行参数解析的中文报错。

argparse 自带的 usage / error 是英文（`usage: ...` / `error: the following
arguments are required: --id`），对中文用户等于没说。这里只换措辞，不改解析
行为：必填项、可选值、类型校验全部仍由 argparse 决定。
"""

from __future__ import annotations

import argparse
import re
import sys
from typing import Sequence

USAGE_LABEL = "用法："
ERROR_LABEL = "报错："
UNRECOGNIZED_PREFIX = "unrecognized arguments:"

_TYPE_LABELS = {"int": "整数", "float": "小数"}

# 顺序有意义：先认最具体的句式，最后的兜底只加参数名，不动原句。
_PATTERNS = (
    (
        re.compile(r"^the following arguments are required: (?P<names>.+)$"),
        "缺必填参数：{names}（上面「用法」里带方括号的是可选的，其余都要给）",
    ),
    (
        re.compile(r"^unrecognized arguments: (?P<names>.+)$"),
        "不认识的参数：{names}（-h 可看该子命令全部参数）",
    ),
    (
        re.compile(
            r"^argument (?P<name>\S+): invalid choice: (?P<value>.+?) "
            r"\(choose from (?P<choices>.+)\)$"
        ),
        "参数 {name} 给的是 {value}，只能从这些里挑：{choices}",
    ),
    (
        re.compile(r"^argument (?P<name>\S+): expected one argument$"),
        "参数 {name} 后面要跟一个值",
    ),
    (
        re.compile(r"^argument (?P<name>\S+): expected at least one argument$"),
        "参数 {name} 后面至少要跟一个值",
    ),
    (
        re.compile(r"^argument (?P<name>\S+): invalid (?P<type>\w+) value: (?P<value>.+)$"),
        "参数 {name} 要{type}，给的是 {value}",
    ),
    (
        re.compile(r"^argument (?P<name>\S+): not allowed with argument (?P<other>.+)$"),
        "参数 {name} 不能和 {other} 一起给",
    ),
    (
        re.compile(r"^ambiguous option: (?P<name>\S+) could match (?P<cands>.+)$"),
        "参数 {name} 写得太短，能对上好几个：{cands}",
    ),
    (
        re.compile(r"^one of the arguments (?P<names>.+) is required$"),
        "下面这些参数要给其中一个：{names}",
    ),
)


def translate(message: str) -> str:
    """把 argparse 的英文报错换成一句中文；认不出的句子原样保留。"""
    text = " ".join(str(message).split())
    for pattern, template in _PATTERNS:
        match = pattern.match(text)
        if not match:
            continue
        groups = match.groupdict()
        if "type" in groups and groups["type"]:
            groups["type"] = _TYPE_LABELS.get(groups["type"], groups["type"])
        return template.format(**groups)
    return text


def empty_token_sentence(positions: Sequence[int]) -> str:
    """命令行里混进空字符串时的一句中文。

    argparse 拼「多余参数」那句话是把剩下的词用空格连起来，空字符串一进这个
    拼接就消失，报错变成 `unrecognized arguments:` 后面什么都没有——既没换成
    中文，也看不出是哪个词出的问题。空串的现实来源几乎都是 shell 变量没取到
    值（`intent search $Q` 而 Q 为空），所以这句要指出位置并给两条出路。
    """
    if positions:
        spots = "、".join(f"第 {index + 1}" for index in positions)
        head = f"命令行里有 {len(positions)} 个空字符串参数（{spots} 个参数是空的）"
    else:
        head = "命令行里有一个看不见内容的空参数"
    return head + "：多半是变量或引号没写对。去掉它，或者把值填上再跑。"


class ChineseArgumentParser(argparse.ArgumentParser):
    """usage 行用「用法：」，报错行用「报错：」，措辞走 translate()。

    argparse 拼 usage 时自己带 `usage: ` 前缀（formatter 内部），所以这里统一
    在输出文本上做一次替换，不覆盖 add_usage —— 否则会被拼两遍。
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._argv_seen: list[str] = []
        self._positionals.title = "位置参数"
        self._optionals.title = "选项"
        for action in self._actions:
            if action.option_strings == ["-h", "--help"]:
                action.help = "显示这条帮助并退出"

    @staticmethod
    def _localize(text: str) -> str:
        if text.startswith("usage: "):
            text = USAGE_LABEL + text[len("usage: "):]
        for english, chinese in (
            ("位置参数:\n", "位置参数：\n"),
            ("选项:\n", "选项：\n"),
        ):
            text = text.replace(english, chinese)
        return text

    def format_usage(self) -> str:
        return self._localize(super().format_usage())

    def format_help(self) -> str:
        return self._localize(super().format_help())

    def parse_known_args(self, args=None, namespace=None):
        """记下这行命令收到的词，报错时才能指出空字符串在第几个。"""
        self._argv_seen = [str(item) for item in (sys.argv[1:] if args is None else args)]
        return super().parse_known_args(args, namespace)

    def _empty_positions(self) -> list[int]:
        return [index for index, item in enumerate(self._argv_seen) if not item.strip()]

    def explain(self, message: str) -> str:
        """报错正文：先翻译，再按「有没有空字符串」补一句。"""
        text = str(message)
        body = translate(text)
        positions = self._empty_positions()
        if text.startswith(UNRECOGNIZED_PREFIX):
            tail = text[len(UNRECOGNIZED_PREFIX):].strip()
            if not tail:
                return empty_token_sentence(positions)
        if positions:
            spots = "、".join(f"第 {index + 1}" for index in positions)
            return f"{body}（这行命令里{spots}个参数是空字符串，也可能就是它）"
        return body

    def error(self, message: str) -> None:  # noqa: D401 - argparse 约定签名
        self.print_usage(sys.stderr)
        self.exit(2, f"{self.prog}: {ERROR_LABEL}{self.explain(message)}\n")
