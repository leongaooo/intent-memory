"""命令行参数解析的中文报错。

argparse 自带的 usage / error 是英文（`usage: ...` / `error: the following
arguments are required: --id`），对中文用户等于没说。这里只换措辞，不改解析
行为：必填项、可选值、类型校验全部仍由 argparse 决定。
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path
from typing import Sequence

USAGE_LABEL = "用法："
ERROR_LABEL = "报错："
UNRECOGNIZED_PREFIX = "unrecognized arguments:"
REQUIRED_PREFIX = "the following arguments are required:"

# 「收一句话」的参数名：`gate` 是 `--text`，`search` / `brief` 是 `--query`。
SENTENCE_FLAGS = ("--text", "--query")

# 只敲了 `intent` 时先点这三条：建库 → 体检 → 打开写入，正好是第一次用的顺序。
# `evals/test_argparse_bare_command.py` 会拿真 `-h` 核对这三个名字还在，改名即红。
STARTER_COMMANDS = ("init", "check", "authorize")

# 26 条子命令按用途分六组。只敲 `intent` 的人问的是「这工具能干什么」，回一句
# 「用 -h 看」等于把问题退回给他；把整张表分好组铺出来才算答了。
# `evals/test_argparse_command_catalog.py` 会拿真 `-h` 的子命令全集核对这张表：
# 加了命令忘了归组、或组里写了不存在的名字，都会红。
COMMAND_GROUPS = (
    ("搭库", ("init", "check", "project")),
    ("接客户端", ("hook", "mcp-config", "install-link", "install-skill")),
    ("写判断", ("authorize", "learn", "record", "outcome", "apply", "review")),
    ("查与门禁", ("brief", "search", "show", "assess", "gate", "demo", "index")),
    ("管资产", ("assets", "asset-show", "asset-save", "asset-use")),
    ("搬进搬出", ("import", "export")),
)

# 不带路径分隔符、但后缀一看就是文件的词（`CLAUDE.md`、`判断.json`）。判断
# 「像不像路径」不能只靠「此刻这个文件正好在 cwd 里」——人在别的目录敲、或者
# 文件名打错大小写，那种写法同样该被认出来。
FILE_SUFFIXES = (
    ".md",
    ".mdc",
    ".txt",
    ".json",
    ".jsonl",
    ".yaml",
    ".yml",
    ".toml",
    ".py",
    ".js",
    ".ts",
    ".rst",
    ".csv",
    ".cfg",
    ".ini",
    ".xml",
    # 代码与网页：`main.go`、`分析.ipynb`、`styles.css` 这类同样是「一看就是文件」，
    # 少了它们，同一个错法只因为后缀不同，一句提示就变成光秃秃的「不认识的参数」。
    ".go",
    ".rs",
    ".java",
    ".kt",
    ".swift",
    ".c",
    ".h",
    ".cpp",
    ".hpp",
    ".cs",
    ".rb",
    ".php",
    ".lua",
    ".sh",
    ".ps1",
    ".bat",
    ".sql",
    ".ipynb",
    ".css",
    ".html",
    ".htm",
    ".jsx",
    ".tsx",
    ".vue",
    ".mdx",
)

# 没有后缀、但 `import scan` 自己就按名字认的那几个文件。
BARE_FILE_NAMES = (".cursorrules",)

_TYPE_LABELS = {"int": "整数", "float": "小数"}

# argparse 给 `--version` 自带的英文说明。`-h` 里除了这一行，其余早就是中文了，
# 偏偏这行漏着，中文用户看到的是「show program's version number and exit」。
VERSION_DEFAULT_HELP = "show program's version number and exit"

# 参数名 → 中文说明。只在这些参数没写 `help`（或写的就是 argparse 那句英文）时
# 顶上，调用方自己写了说明就不动。
OPTION_HELP = {"--version": "打印版本号后退出"}


def _localize_action_help(action: argparse.Action) -> None:
    """把 argparse 自带的英文说明换成中文；只动说明文字，不动解析行为。"""
    for option in action.option_strings:
        chinese = OPTION_HELP.get(option)
        if chinese and action.help in (None, VERSION_DEFAULT_HELP):
            action.help = chinese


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


def looks_like_path(token: str) -> bool:
    """这个词像不像一个路径（用来判断多余参数是不是「多给的第二个路径」）。

    只认三种：带路径分隔符的、当前目录下真存在的，以及 Windows 的盘符开头。
    不存在的纯词（`锁`、`--idy`）一律不算——那种多余参数另有含义。
    """
    if not token or token.startswith("-"):
        return False
    if os.sep in token or "/" in token or (os.altsep and os.altsep in token):
        return True
    if re.match(r"^[A-Za-z]:", token):
        return True
    try:
        return Path(token).exists()
    except OSError:
        return False


def looks_like_file_name(token: str) -> bool:
    """不带分隔符的裸文件名（`CLAUDE.md`、`判断.json`、`.cursorrules`）。

    `looks_like_path` 认三种，其中「当前目录下真存在」是最不稳的一条：人从别的
    目录敲、或者文件名大小写跟仓库里的不一致，同一个 `CLAUDE.md` 就忽然不算
    路径了，报错退回光秃秃的「不认识的参数：CLAUDE.md」。所以后缀一看是文件的
    词单独认一遍，不看此刻文件在不在。

    只认常见文本后缀 + `import scan` 自己按名字认的那几个：`v0.7.37`、`1.5`
    这类不是文件，别误判。
    """
    if not token or token.startswith("-"):
        return False
    if os.sep in token or "/" in token or (os.altsep and os.altsep in token):
        return False
    if token.lower() in BARE_FILE_NAMES:
        return True
    name = Path(token)
    if not name.stem:
        return False
    return name.suffix.lower() in FILE_SUFFIXES


def repeated_flag_sentence(paths: Sequence[str], flag: str) -> str:
    """`--from A B` 这种「一个参数想接两个值」的一句中文。

    argparse 只认 `--from A`，第二个路径会被当成另一个参数名，报错于是变成
    「不认识的参数：B」——听起来像 B 这个名字写错了，实际是写法要重复参数。
    """
    example = f"{flag} <第一个> {flag} <第二个>"
    if len(paths) == 1:
        head = f"{paths[0]} 被当成了另一个参数名"
    else:
        head = f"多出来的 {len(paths)} 个路径都被当成了参数名"
    return (
        f"{head}：{flag} 一次只收一个值，多个就重复写这个参数，"
        f"例如 {example}。"
    )


def unrecognized_path_sentence(paths: Sequence[str], flag: str) -> str:
    """`intent import scan CLAUDE.md AGENTS.md` 这种「路径直接甩给命令」的一句中文。

    这是最顺手的写法，可 argparse 把它当成不认识的参数，只回「不认识的参数：
    …（-h 可看该子命令全部参数）」，听起来像文件名写错，其实这条命令只认
    `--from`。此前那类提示只覆盖「已经写了 `--from` 还多给一个」，从头没写
    `--from` 的那种一直没人说。
    """
    if len(paths) == 1:
        head = f"{paths[0]} 看着是个路径"
    elif len(paths) == 2:
        head = f"{paths[0]}、{paths[1]} 看着是路径"
    else:
        head = f"这 {len(paths)} 个词看着是路径"
    return (
        f"{head}；这条命令收路径的是 {flag}（一次收一个，多个就重复写，"
        f"例如 {flag} <第一个> {flag} <第二个>）。"
    )


def unrecognized_text_sentence(words: Sequence[str], flag: str) -> str:
    """`intent gate 发布前先跑全量测试` 这种「把一整句话甩给命令」的一句中文。

    `gate` / `search` / `brief` 的本职就是收一句话，最顺手的写法是直接把它
    跟在命令后面；argparse 只当「不认识的参数」，人以为是那个词写错了。此前的
    提示只覆盖「词是路径」（`import scan CLAUDE.md`），句子不是路径，没人说。
    """
    if len(words) == 1:
        head = f"{words[0]} 不是参数名"
    else:
        head = f"这 {len(words)} 个词看着是一句话"
    return (
        f"{head}；这条命令收一句话的是 {flag}，整句用引号括起来再给，"
        f'例如 {flag} "<那句话>"。'
    )


def command_catalog(names: Sequence[str]) -> str:
    """把子命令按用途铺成几行，给只敲了 `intent` 的人一张地图。

    真子命令里认得的按 `COMMAND_GROUPS` 归组，剩下的一律落到「其它」——将来加
    了命令却忘了归组，至少名字还列得出来，不会凭空空掉一行。
    """
    known = set(names)
    lines: list[str] = []
    listed: set[str] = set()
    for label, members in COMMAND_GROUPS:
        picked = [name for name in members if name in known]
        if not picked:
            continue
        listed.update(picked)
        lines.append("  " + f"{label}：" + "、".join(picked))
    rest = [name for name in names if name not in listed]
    if rest:
        lines.append("  其它：" + "、".join(rest))
    return "\n".join(lines)


def missing_command_sentence(prefix: str, names: Sequence[str]) -> str:
    """只敲了一条命令、没挑下一条时的一句中文（`intent` / `intent import`）。

    argparse 对子命令那一格只报「缺必填参数：command」——`command` 是它给这一格
    起的内部名字，不是一个能敲的东西。刚装完第一次敲 `intent` 看到的正是这句，
    等于没说。该说的是「后面要跟一条子命令」，并把起步那几条（或这一组里的
    全部几条）点出来；顶层命令多，再按用途分好组铺一张表。
    """
    if len(names) <= 4:
        picks = list(names)
        head = f"没说做什么：{prefix} 后面要跟其中一条："
        tail = f"；各自要什么参数用 {prefix} -h 看"
        listed = "、".join(f"{prefix} {name}" for name in picks)
        return f"{head}{listed}{tail}。"
    picks = [name for name in STARTER_COMMANDS if name in names] or list(names)[:3]
    head = (
        f"没说做什么：{prefix} 后面要跟一条子命令，一共 {len(names)} 条，"
        "起步最常用的三条是："
    )
    listed = "、".join(f"{prefix} {name}" for name in picks)
    catalog = command_catalog(names)
    return (
        f"{head}{listed}。其余按用途分在这几组里，"
        f"每条的参数用 {prefix} <名字> -h 看：\n{catalog}"
    )


def stray_option_sentence(flag: str, owners: Sequence[str], file_flag: str | None) -> str:
    """这行命令用了一个「挂在别的命令下」的参数，一句中文点出来。

    `intent import apply --event 候选.json` 是个很容易犯的错：`--event` 属于
    `apply`，`import apply` 收文件的是 `--input`。argparse 只在缺必填参数时
    先报「缺必填参数：--input」，那句 `--event` 从头到尾不出现，人看到的是
    「我明明给了文件」。
    """
    where = "、".join(f"`{name}`" for name in owners)
    sentence = f"{flag} 不是这条命令的参数，它挂在 {where} 下"
    if file_flag:
        return f"{sentence}；这条命令收文件的是 {file_flag}"
    return sentence


def stray_value_sentence(flag: str, token: str, command: str) -> str:
    """值直接甩在命令后面时的一句中文：这条命令要「参数名 值」成对写。

    `intent show 判断 id` 是顺手的写法，可 `show` 收 id 的是 `--id`。argparse
    缺必填参数时只报「缺必填参数：--id」，那串 id 从头到尾不出现，人看到的
    是「我明明给了 id」——和「多给了个路径」是同一件事的另一面。
    """
    example = f"{command} {flag} {token}"
    return (
        f"你后面那个 `{token}` 看着像是 {flag} 要的值：这条命令要写成 "
        f"`{example}`，值前面带上参数名，命令才知道它是给谁的"
    )


def _parser_tree(parser: argparse.ArgumentParser):
    """一整棵解析树：顶层加上它下面所有子命令（含子命令的子命令）。"""
    yield parser
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for child in action.choices.values():
                yield from _parser_tree(child)


def _command_label(parser: argparse.ArgumentParser, root_prog: str) -> str:
    """`intent.py import apply` → `import apply`；顶层 → `整条命令`。"""
    prog = str(parser.prog)
    if prog == root_prog:
        return "整条命令"
    if prog.startswith(f"{root_prog} "):
        return prog[len(root_prog) + 1:].strip()
    return prog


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

    def add_argument(self, *args, **kwargs):
        """建参数时顺手把 argparse 自带的英文说明中文化。

        `--version` 是建完根解析器之后才挂上去的（不像 `-h` 在 `__init__` 里就有），
        所以在 `add_argument` 这里接一下，`-h` 里不再剩英文。
        """
        action = super().add_argument(*args, **kwargs)
        _localize_action_help(action)
        return action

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
        # 子命令的报错由子命令解析器发出，但它看不到兄弟命令；把整棵树交下去，
        # 报错时才能说清「这个参数其实挂在 `apply` 下」。
        root = getattr(self, "_root", self)
        for parser in _parser_tree(self):
            if getattr(parser, "_root", None) is None:
                parser._root = root
        return super().parse_known_args(args, namespace)

    def _empty_positions(self) -> list[int]:
        return [index for index, item in enumerate(self._argv_seen) if not item.strip()]

    def _command_parsers(self) -> list["argparse.ArgumentParser"]:
        """这行命令走到的那一串解析器（顶层 → 子命令 → 子命令的子命令）。

        多余参数的报错由顶层解析器发出，可是 `--from` 这种参数挂在 `import scan`
        下面。指明是哪一个参数之前，得先把走过的子命令找出来。
        """
        parsers: list[argparse.ArgumentParser] = [self]
        tokens = list(self._argv_seen)
        current: argparse.ArgumentParser = self
        while True:
            sub = next(
                (
                    action
                    for action in current._actions
                    if isinstance(action, argparse._SubParsersAction)
                ),
                None,
            )
            if sub is None:
                break
            name = next((token for token in tokens if token in sub.choices), None)
            if name is None:
                break
            current = sub.choices[name]
            parsers.append(current)
            tokens = tokens[tokens.index(name) + 1:]
        return parsers

    def _append_options_used(self) -> list[str]:
        """这行命令里用过、且「可重复给」的参数（`action="append"`）。

        `--from` 这类参数一次只收一个值，多给就得重复写；报错时指得出名字，
        人才知道该重复哪一个。同时用了两个就不猜，宁可不提。
        """
        used = set(self._argv_seen)
        names: list[str] = []
        for parser in self._command_parsers():
            for action in parser._actions:
                if not isinstance(action, argparse._AppendAction):
                    continue
                for option in action.option_strings:
                    if option in used and option not in names:
                        names.append(option)
        return names

    def _root_parser(self) -> "argparse.ArgumentParser":
        return getattr(self, "_root", None) or self

    def _option_owners(self) -> dict[str, dict[str, bool]]:
        """每个参数名挂在哪几条命令下，以及在各处是否必填。

        用来认「这参数是不是别的命令的」。必填的那条优先：`--event` 在
        `apply` 上必填、在 `review` 上可重复可省，指 `apply` 就够了。
        """
        root = self._root_parser()
        owners: dict[str, dict[str, bool]] = {}
        for parser in _parser_tree(root):
            label = _command_label(parser, str(root.prog))
            for action in parser._actions:
                if isinstance(action, argparse._SubParsersAction):
                    continue
                for option in action.option_strings:
                    seen = owners.setdefault(option, {})
                    seen[label] = seen.get(label, False) or bool(action.required)
        return owners

    def _stray_options(self) -> list[str]:
        """这行命令里写了的、但不属于它当前这条命令的参数名。

        只在「缺必填参数」这条路上用：`import apply --event 文件` 里的 `--event`
        不是这条命令的参数，argparse 也不再提它，人就以为文件给对了。
        """
        mine = {
            option
            for parser in self._command_parsers()
            for action in parser._actions
            for option in action.option_strings
        }
        owners = self._option_owners()
        stray: list[str] = []
        for token in self._argv_seen:
            if token.startswith("-") and token in owners and token not in mine and token not in stray:
                stray.append(token)
        return stray

    def _required_file_flag(self) -> str | None:
        """这条命令里唯一那个「必填、且收的是文件」的参数，没有就不猜。"""
        files: list[str] = []
        for action in self._actions:
            if isinstance(action, argparse._SubParsersAction):
                continue
            if action.option_strings and action.required and action.type is Path:
                files.append(action.option_strings[0])
        return files[0] if len(files) == 1 else None

    def _path_flag(self) -> str | None:
        """这条命令里那个「收路径」的参数，认不出唯一一个就不猜。

        `import scan` 有两个 Path 参数：`--from`（可重复，扫哪些文件）和
        `--out`（写到哪）。这里只认可重复的那个——它才对应「想扫好几个文件」。
        只有一个 Path 参数的命令（`record` 的 `--input`）就用它。
        已经写过的参数不再提：人家已经指对了，不该被劝第二遍。
        """
        used = set(self._argv_seen)
        appends: list[str] = []
        files: list[str] = []
        for action in self._command_parsers()[-1]._actions:
            if isinstance(action, argparse._SubParsersAction):
                continue
            if not action.option_strings or action.type is not Path:
                continue
            name = action.option_strings[0]
            if name in used:
                continue
            if isinstance(action, argparse._AppendAction):
                appends.append(name)
            else:
                files.append(name)
        if len(appends) == 1:
            return appends[0]
        if not appends and len(files) == 1:
            return files[0]
        return None

    def _sentence_flag(self) -> str | None:
        """这条命令里那个「收一句话」的参数（`--text` / `--query`），认不出就不猜。

        `gate` 收句子的是 `--text`，`search` / `brief` 是 `--query`。这两个名字
        本身就是「一句话」的意思，所以只认这两个，别的字符串参数一律不当成收句
        子的（`--project`、`--report` 都不是）。已经写过的参数不再提。
        """
        used = set(self._argv_seen)
        names: list[str] = []
        for action in self._command_parsers()[-1]._actions:
            if isinstance(action, argparse._SubParsersAction):
                continue
            for option in action.option_strings:
                if option in SENTENCE_FLAGS and option not in used and option not in names:
                    names.append(option)
        return names[0] if len(names) == 1 else None

    def _example_prefix(self) -> str:
        """给人抄的那条命令该从哪起头：`intent` 还是 `intent show`。"""
        label = _command_label(self._command_parsers()[-1], str(self._root_parser().prog))
        return "intent" if label == "整条命令" else f"intent {label}"

    def _leftover_tokens(self) -> list[str]:
        """这行命令里既不是参数、也不是某个参数的值、也不是子命令的那些词。

        只在「缺必填参数」这条路上用，认的是「值直接甩在命令后面」：
        `intent show abc123` 里的 `abc123`。参数后面的那个词算它的值，不能
        误认成多给的东西（`authorize --source x` 的 `x` 就是 `--source` 的值）。
        """
        takes_value: set[str] = set()
        subcommands: set[str] = set()
        for parser in self._command_parsers():
            for action in parser._actions:
                if isinstance(action, argparse._SubParsersAction):
                    subcommands.update(str(name) for name in action.choices)
                    continue
                if not action.option_strings:
                    continue
                if action.nargs == 0:
                    continue
                takes_value.update(action.option_strings)
        leftovers: list[str] = []
        skip_next = False
        for token in self._argv_seen:
            if skip_next:
                skip_next = False
                continue
            if token.startswith("-"):
                # `--flag=值` 自带值，只有「参数名单独一个词」才吃掉后面那个。
                if token in takes_value:
                    skip_next = True
                continue
            if token in subcommands:
                continue
            leftovers.append(token)
        return leftovers

    def _missing_subcommand(self, missing: Sequence[str]) -> str | None:
        """「缺必填参数」说的就是「没挑子命令」时，返回一句指路的正文。

        argparse 给子命令那一格起名 `command` / `import_command`，报错就变成
        「缺必填参数：command」——可它不是一个能敲的参数，人看到的是「缺一个叫
        command 的东西」。只敲 `intent` 或 `intent import` 时正是这一句。
        """
        parser = self._command_parsers()[-1]
        for action in parser._actions:
            if not isinstance(action, argparse._SubParsersAction):
                continue
            if action.dest not in missing:
                continue
            label = _command_label(parser, str(self._root_parser().prog))
            prefix = "intent" if label == "整条命令" else f"intent {label}"
            return missing_command_sentence(prefix, [str(name) for name in action.choices])
        return None

    def explain(self, message: str) -> str:
        """报错正文：先翻译，再按「空字符串 / 多给的路径 / 别处来的参数」补一句。"""
        text = str(message)
        body = translate(text)
        positions = self._empty_positions()
        if text.startswith(UNRECOGNIZED_PREFIX):
            tail = text[len(UNRECOGNIZED_PREFIX):].strip()
            if not tail:
                return empty_token_sentence(positions)
            paths = [token for token in tail.split() if looks_like_path(token)]
            names = [
                token
                for token in tail.split()
                if looks_like_path(token) or looks_like_file_name(token)
            ]
            flags = self._append_options_used()
            if len(names) == len(tail.split()) and len(flags) == 1:
                hint = repeated_flag_sentence(names, flags[0])
                body = f"{body}（{hint}）"
            elif names and len(names) == len(tail.split()) and not flags:
                # 一个 `--from` 都没写、直接把路径甩给命令：argparse 只当「不认识的
                # 参数」，人以为文件名写错，其实是该写成 `--from <路径>`。裸文件名
                # （`CLAUDE.md`）也算——它在别的目录里敲时同样不是「不存在的词」。
                flag = self._path_flag()
                if flag:
                    body = f"{body}（{unrecognized_path_sentence(names, flag)}）"
                elif not paths:
                    # 全是裸文件名、可这条命令压根不收路径（`gate README.md`）：
                    # 仍按「一句话」说，别把这条命令没有的参数说出来。
                    sentence = self._sentence_flag()
                    if sentence:
                        body = f"{body}（{unrecognized_text_sentence(names, sentence)}）"
            elif not paths and not flags:
                # 把一整句话直接甩给 `gate` / `search` / `brief`：这三条的本职就是
                # 收一句话，argparse 却只当「不认识的参数」。
                words = tail.split()
                flag = self._sentence_flag()
                if words and flag:
                    body = f"{body}（{unrecognized_text_sentence(words, flag)}）"
        if text.startswith(REQUIRED_PREFIX):
            missing = [name.strip() for name in text[len(REQUIRED_PREFIX):].split(",")]
            pointed = self._missing_subcommand(missing)
            if pointed:
                # 「缺必填参数：command」里的 command 不是参数，是子命令那一格：
                # 这句换成「后面要跟一条子命令」，并把该敲的几条点出来。
                body = pointed
            else:
                stray = self._stray_options()
                if len(stray) == 1:
                    seen = self._option_owners().get(stray[0], {})
                    owners = [name for name, required in seen.items() if required] or list(seen)
                    if owners:
                        hint = stray_option_sentence(stray[0], owners, self._required_file_flag())
                        body = f"{body}（{hint}）"
                else:
                    # 值是直接甩在命令后面的：`intent show abc123`。缺的那个又正好
                    # 是带值的参数（`--id`），就把那串词点出来，给出能抄的一行。
                    flags = [name for name in missing if name.startswith("-")]
                    leftovers = self._leftover_tokens()
                    if len(flags) == 1 and len(leftovers) == 1:
                        hint = stray_value_sentence(flags[0], leftovers[0], self._example_prefix())
                        body = f"{body}（{hint}）"
        if positions:
            spots = "、".join(f"第 {index + 1}" for index in positions)
            return f"{body}（这行命令里{spots}个参数是空字符串，也可能就是它）"
        return body

    def _error_owner(self, message: str) -> "argparse.ArgumentParser":
        """这次的报错该印谁的用法行、挂谁的名字。

        「不认识的参数」一律由顶层解析器发出（子命令自己看不到多出来的词），
        可人敲的是 `install-skill`。照顶层印，那行会把 26 条子命令全列一遍——
        等于告诉他「去看这个子命令的参数」，却把别人的参数表贴在上面。
        同一句话（`-h 可看该子命令全部参数`）配一个顶层的用法行，人也找不到
        该看哪一条。所以认得出走到哪条命令，就印那条命令的。
        """
        if not str(message).startswith(UNRECOGNIZED_PREFIX):
            return self
        return self._command_parsers()[-1]

    def error(self, message: str) -> None:  # noqa: D401 - argparse 约定签名
        parser = self._error_owner(message)
        parser.print_usage(sys.stderr)
        self.exit(2, f"{parser.prog}: {ERROR_LABEL}{self.explain(message)}\n")
