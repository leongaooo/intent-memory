"""个人意图资料 CLI：纯规划与检索，集中处理文件读写和互斥边界。

只校验资料结构和声明的证据类型，不判断用户原话是否真实、范围是否合理。
状态以单文件原子替换提交；索引可重建。公共导出使用固定白名单。
"""

from __future__ import annotations

import argparse
import base64
import errno
from contextlib import contextmanager, redirect_stdout
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import platform
import re
import stat
import sys
import tempfile
import uuid
import zipfile
from urllib.parse import quote

# 同目录的兄弟模块（argparse_zh、capabilities…）在「按文件加载」的测试入口与
# 「当脚本直接跑」两种方式下都要能导入，跟 hook_context.py 一样先把自己的目录放前面。
sys.path.insert(0, str(Path(__file__).resolve().parent))

SCHEMA_VERSION = 1
KINDS = {
    "preference",
    "project-decision",
    "goal-change",
    "technical-defect",
    "business-fact",
    "application",
}
RULE_KINDS = {"preference", "project-decision", "goal-change"}
KIND_ORDER = (
    "project-decision",
    "preference",
    "goal-change",
    "technical-defect",
    "business-fact",
    "application",
)


def kind_error(value: object) -> str:
    """kind 写错时点名能写哪几种，而不是只说一句「未知」。"""
    if value is None:
        return (
            "这一条还没给 kind（没说它算哪一类判断）：\n"
            "  能写的只有这几种：" + " / ".join(KIND_ORDER) + "\n"
            "  不想逐个想，就看一份填满的样子：intent learn --example"
        )
    return (
        f"这个 kind 不认识：「{value}」\n"
        "  能写的只有这几种：" + " / ".join(KIND_ORDER) + "\n"
        "  「以后都这么办」这类规则，项目内写 project-decision、跨项目写 preference；"
        "方向变了写 goal-change；记缺陷写 technical-defect；"
        "记业务事实写 business-fact；记哪条判断真被采用了写 application。\n"
        '  例：intent learn --kind preference --statement "<判断>" '
        '--reason "<为什么>" --quote "<本人原话>"'
    )
STATUSES = {"active", "candidate", "superseded", "withdrawn"}
# 给人看的状态说法：list 里那几个英文词（candidate / superseded / withdrawn）在
# 「这条为什么不拦」这句话里必须翻成人话，不然人得回去查文档才知道差别。
# 「像同一件事、但没在拦」这条线要比查重更严：查重宁可多报（漏判是静默的），
# 而这份名单不改判定，误报只会教人以后不看这一行。0.3 是「近同句」的下限，
# 实测同一个意思换个说法通常 0.4 以上，只是同主题（对外文案 / 报错）多在 0.1 上下。
PENDING_SIM = 0.3

STATUS_WORDS = {
    "candidate": "候选",
    "superseded": "已被新判断取代",
    "withdrawn": "已撤下",
}

FAILURE_STAGES = {
    "entry",
    "retrieval",
    "understanding",
    "scope",
    "execution",
    "verification",
    "unknown",
    "none",
}
PUBLIC_FILES = {
    "SKILL.md",
    "README.md",
    "version.json",
    "evals/evals.json",
    "evals/test_intent.py",
    "evals/test_capabilities.py",
    "evals/simulation_lab.py",
    "evals/independent_lab.py",
    "evals/paired_lab.py",
}
PUBLIC_DIRS = {"references": ".md", "templates": ".json", "scripts": ".py"}


def capability_tools():
    """按技能自身路径加载资产工具，支持迁移目录及按文件加载的测试入口。"""
    spec = importlib.util.spec_from_file_location(
        "personal_intent_capabilities", Path(__file__).with_name("capabilities.py")
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def read_capabilities(root: Path, state: dict) -> dict:
    # 与既有资料采用同一路径防护；旧安装没有资产文件时只读返回空库。
    safe_path(root, root / "data/capabilities.json")
    return capability_tools().load_catalog(root, state["projects"])


def save_capability_input(
    root: Path, payload: dict, expected_revision: int | None, usage: bool = False
) -> dict:
    """复用学习授权及全技能锁，独立资产 revision 不改个人判断历史。

    资产库的 revision 是它自己的计数器，跟规则库的 revision 不是一回事；
    不传就取当前值——硬要人先查一个数才肯存，是照模板抄的人第一批撞的墙。
    """
    with write_lock(root):
        authorize(root)
        state = load_state(root)
        catalog = read_capabilities(root, state)
        if expected_revision is None:
            expected_revision = catalog["revision"]
        tools = capability_tools()
        planner = tools.record_use_plan if usage else tools.upsert_plan
        updated = planner(
            catalog, payload, state["projects"], expected_revision, timestamp()
        )
        atomic_write(
            safe_path(root, root / "data/capabilities.json"), json_bytes(updated)
        )
        return {"asset_revision": updated["revision"], "id": payload["id"]}


def attach_capabilities(root: Path, state: dict, result: dict, query: str) -> dict:
    """资产与判断共享摘要预算；完整条件不截断，超限与延后显式返回。"""
    catalog = read_capabilities(root, state)
    if not catalog["assets"]:
        return result
    used_chars = len(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
    result["capabilities"] = capability_tools().select_assets(
        catalog,
        query,
        result["project_id"],
        limit=3,
        budget=max(1, result["budget_chars"] - used_chars - 20),
    )
    result["budget_exceeded"] = (
        len(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
        > result["budget_chars"]
    )
    return result


def timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()


def json_error_reason(msg: str) -> str:
    """Python 的 JSON 解析说法是英文的，翻成能照着改的说法。"""
    table = (
        ("Expecting value", "这里缺一个值"),
        ("Expecting property name enclosed in double quotes", "这里该写字段名，要用英文双引号"),
        ("Expecting ',' delimiter", "这里少了一个逗号"),
        ("Expecting ':' delimiter", "字段名后面少了冒号"),
        ("Extra data", "大括号闭合后还有多余内容"),
        ("Unterminated string", "引号没有闭上"),
        ("Invalid control character", "字符串里有不能直接出现的控制字符"),
        ("Invalid \\escape", "反斜杠转义写错了"),
    )
    for prefix, chinese in table:
        if msg.startswith(prefix):
            return chinese
    return msg


def read_json(path: Path) -> dict:
    """读一个 JSON 文件；文件不在、不是 JSON、顶层不是对象，都说清下一步做什么。

    这几个原来直接把 Python 的说法丢出去：`[Errno 2] No such file or directory:
    '/nope/e.json'`、`Expecting value: line 1 column 1 (char 0)`、
    `Expected JSON object: …`。人都看不懂，更不知道该补哪个 flag。
    """
    def not_a_file() -> ValueError:
        """目录不是文件——两个分支说的是同一句话，别写成两份。"""
        return ValueError(f"这是个目录，不是 JSON 文件：{path}\n  给一个文件，比如 events/<事件 id>.json")

    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise ValueError(
            f"找不到这个文件：{path}\n"
            "  确认路径写对了；库还没建的话，先跑一次 intent init。"
        )
    except IsADirectoryError:
        raise not_a_file()
    except PermissionError:
        # Windows 上读一个目录抛的是 PermissionError（WinError 5），不是
        # IsADirectoryError：人被劝去「改权限」，可他要做的是换成文件。
        # 报错得说「现在是什么」，不是照抄异常的名字。
        if path.is_dir():
            raise not_a_file()
        raise ValueError(f"没有读权限：{path}\n  换一个能读的文件，或先把权限改过来。")
    except UnicodeDecodeError:
        raise ValueError(
            f"这个文件不是 UTF-8：{path}\n"
            "  用记事本或编辑器另存成 UTF-8 再跑，GBK 存下来的 JSON 读不出来。"
        )
    try:
        value = json.loads(text)
    except json.JSONDecodeError as error:
        raise ValueError(
            f"这个文件不是合法 JSON：{path}（第 {error.lineno} 行第 {error.colno} 列：{json_error_reason(error.msg)}）\n"
            "  常见原因：多写了一个逗号、引号用了中文引号、或者文件其实是空的。"
        )
    if not isinstance(value, dict):
        word = {
            dict: "对象", list: "数组", str: "字符串", bool: "布尔值",
            int: "数字", float: "数字", type(None): "空值（null）",
        }.get(type(value), type(value).__name__)
        raise ValueError(
            f"这个 JSON 的顶层不是对象：{path}（现在读到的是{word}，不是 JSON 对象）\n"
            "  要用一对大括号把字段包起来。"
        )
    return value


# 哪条子命令有 --example：说缺文件时只能点这些，点了别的等于教人敲一条不存在的命令。
INPUT_TEMPLATE_HINT = {
    "record": "intent record --example",
    "learn": "intent learn --example",
    "outcome": "intent outcome --example",
    "asset-save": "intent asset-save --example",
    "asset-use": "intent asset-use --example",
}

# 空库那一步：库里一个项目都没有时，写入这条路原来只给「先登记一个项目」。
# 可跨项目的判断本来就该是 global，`--scope global` 当时就能写进去——把人赶去
# 建项目，等于为了记一条「提交信息用中文」先编一个项目名。两条出路口都得给。
NO_PROJECT_LEARN_NOTE = (
    "库里还没有项目，先登记一句："
    "intent project --name <名字> --intent <这个项目要做什么>；"
    "跨项目都成立的判断不用建项目——intent learn 后面加上 --scope global 现在就能记"
)

# record 的模板默认是 project-decision + scope project + 占位项目 id，三样要一起改
# 才能收成一条跨项目事件：kind 不动的话，光把 scope 改成 global 会被「改某个项目
# 怎么做的判断必须落在项目下」拦下——那一步提示只指了另一条路，等于又走一趟。
NO_PROJECT_RECORD_EXAMPLE_NOTE = (
    "库里还没有项目：先 `intent project --workspace . --intent <一句>`，"
    "再把模板里的 project_id 换成登记的那个；"
    "跨项目都成立的事件不用建项目——把模板里的 kind 写成 preference、"
    "scope 写成 global、project_id 那一行去掉，就能直接收进 inbox。"
)


def read_input_json(raw, command: str) -> dict:
    """`--input` 这一格给人填的路径读不到时，说的是「这一格收什么」。

    为什么单拎一份：`read_json` 那句「确认路径写对了；库还没建的话，先跑一次
    intent init」本来是给库内部的文件（`data/state.json`、`authorization.json`）
    写的——那些真缺就是没建库。`--input` 是人自己写的 JSON，文件不在的原因几乎
    只有一个：相对路径敲错了、或者站在别的目录里敲。库早就建好了，却被劝去再
    `init` 一遍，人照着做只会更糊涂（`apply --event` 指错 id 那回已经把同一个
    坑封掉了，见 missing_event_message）。

    只换说法：路径原样回显，退出码与 stdout 交给上层，一个字都不动。
    """
    path = Path(raw)
    if path.exists():
        return read_json(path)
    shown = str(raw)
    tail = (
        f"要一份能过校验的模板：{INPUT_TEMPLATE_HINT[command]}"
        if command in INPUT_TEMPLATE_HINT
        else f"字段要求：intent {command} -h"
    )
    raise ValueError(
        f"找不到这个文件：{shown}\n"
        f"  {command} 的 --input 收的是一个 JSON 文件的路径（不是 id、不是一句话）："
        "相对路径按当前目录算，确认这个文件真在、名字没写错。\n"
        f"  {tail}"
    )


def json_bytes(value: dict) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


# 栏名 →（中文名，这一栏该填什么）。报错必须让人知道改哪一栏、照着填什么：
# 只回 "Missing non-empty text: statement"，人得回代码里找 statement 是什么。
FIELD_HELP = {
    "authorization.source": ("授权来源", "填谁说的：「用户原话」，或出处如「README」「评审意见」。"),
    "authorization.quote": ("授权原话", "填人当时说的那一句，照抄不改写，比如「导出别分页」。"),
    "statement": ("判断本身", "填一句能被执行的要求，不是话题，比如「导出按 500 条分页」。"),
    "reference": ("来源标号", "填这条来自哪：事件或文档的标识，比如「chat-2026-12-31」。"),
    "project_id": ("项目 id", "填项目短名，比如「dual-rail」。"),
    "project ID": ("项目 id", "填项目短名，比如「dual-rail」。"),
    "project.name": ("项目名", "填人看得懂的名字，中文可以，比如「双轨廓形测量」。"),
    "project name": ("项目名", "填人看得懂的名字，中文可以，比如「双轨廓形测量」。"),
    "project.intent": ("项目意图", "填一句话说这项目要干什么，比如「把轨面病害标出来给人复核」。"),
    "project intent": ("项目意图", "填一句话说这项目要干什么，比如「把轨面病害标出来给人复核」。"),
    "rule.id": ("判断 id", "填这条判断的短名，比如「r-export-paging」。"),
    "item ID": ("条目 id", "填判断 id 或事件 id，比如「r-export-paging」。"),
    "asset id": ("资产 id", "填资产 id，比如「shelf-count-off-by-one」。"),
    "event_id": ("事件 id", "填形如「e-3f2a91c4」的事件 id。"),
    "event ID": ("事件 id", "填形如「e-3f2a91c4」的事件 id。"),
    "applied event ID": ("已写入的事件 id", "填形如「e-3f2a91c4」的事件 id。"),
    "required event ID": ("要处理的事件 id", "填形如「e-3f2a91c4」的事件 id。"),
    "decision": ("结论", "填人照着做的判断，比如「删除数据前先备份」。"),
    "condition": ("条件", "填什么时候适用，比如「改 data/state.json 时」。"),
    "exclusion": ("例外", "填什么时候不适用，比如「只读查看时」。"),
    "reason": ("理由", "填为什么这么定，一句话，别把结论再抄一遍。"),
    "evidence": ("证据", "填证据的标识，比如「gate_bench.py 输出」或一个事件 id。"),
    "feedback_event_ids": ("反馈事件 id", "填形如「e-3f2a91c4」的事件 id，得先 record 再 outcome。"),
    "retrieved_rule_ids": ("检索到的判断 id", "填形如「r-export-paging」的判断 id。"),
    "used_rule_ids": ("用上的判断 id", "填形如「r-export-paging」的判断 id。"),
    "affected_rule_ids": ("受影响的判断 id", "填形如「r-export-paging」的判断 id。"),
}

FIELD_HELP_FALLBACK = "填这一栏对应的值，先看一份填满的样子：intent learn --example。"


def field_help(name: str) -> tuple[str, str]:
    return FIELD_HELP.get(name, (name, FIELD_HELP_FALLBACK))


def require_text(value: object, name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        label, what = field_help(name)
        raise ValueError(f"缺「{label}」这一栏：不能是空的。{what}")


def require_id(value: object, name: str) -> None:
    if not isinstance(value, str) or not re.fullmatch(
        r"[a-z0-9][a-z0-9-]{0,95}", value
    ):
        label, what = field_help(name)
        if isinstance(value, str):
            shown = value if value.strip() else "（空）"
        else:
            shown = f"（{type_phrase(value)}）"
        if isinstance(value, str) and looks_like_a_path(value):
            # 传进来的是个文件（`apply --event events/x.json`）。再说「不是合法 id」
            # 只能让人以为自己拼错了 id，而其实这一步根本不读文件。
            raise ValueError(
                f"「{label}」该填 id，不是文件路径：「{shown}」。\n"
                "  这个参数收的是库里的 id（形如「e-3f2a91c4」），不读文件。"
                "要收文件，先用 intent record --input <文件> 把它收进 inbox，"
                "命令会把 event_id 打出来；要按 id 查，先用 intent search 找。"
            )
        raise ValueError(
            f"「{label}」不是合法 id：「{shown}」。"
            "只收小写字母、数字和连字符，最长 96 位，不能以连字符开头或结尾。"
            f"{what}"
        )


EVENT_KIND_NAMES = " / ".join(sorted(KINDS))
SOURCE_TYPE_HELP = (
    "explicit_user（本人原话，只有它能置为 active） / observed（看到的） / inferred（推断的）"
)


def _said(value: object) -> str:
    """把写错的那个值原样说出来；压根没给就直说没给。"""
    if value is None:
        return "（没给）"
    if isinstance(value, str):
        return f"「{value}」"
    return f"「{value!r}」"


# JSON 里的值是什么类型。报「现在是 NoneType」等于把 Python 的话直接印出去：
# 人要知道的是这一栏被写成了空、还是写成了列表。
JSON_TYPE_WORDS = {
    dict: "对象",
    list: "列表",
    str: "文本",
    int: "整数",
    float: "小数",
    bool: "真假值",
    type(None): "空值",
}


def type_phrase(value: object) -> str:
    """把一栏的类型说成中文（NoneType / str / dict 这些词不进给人看的句子）。"""
    return JSON_TYPE_WORDS.get(type(value), f"认不出的类型（{type(value).__name__}）")


def shown_value(value: object) -> str:
    """把写坏的那一栏现在是什么说出来。

    None 以前会被 `!r` 印成 `None`，人读到「schema_version 是 None」只能猜
    「None 是什么、谁写的」；现在说「没有这一项（null）」。字符串带上类型，
    免得把 `'1'` 和 `1` 看成同一个值。
    """
    if value is None:
        return "空值（null）"
    if isinstance(value, bool):
        return f"真假值 {value}"
    if isinstance(value, str):
        return f'文本 "{value}"'
    if isinstance(value, (int, float)):
        return f"数字 {value}"
    if isinstance(value, list):
        return f"列表（{len(value)} 项）"
    if isinstance(value, dict):
        return f"对象（{len(value)} 栏）"
    return f"{type_phrase(value)} {value!r}"


def looks_like_a_path(value: str) -> bool:
    """这个值像不像一个文件路径（`--event` 收 id，有人会把事件文件路径塞进来）。"""
    try:
        from argparse_zh import looks_like_file_name, looks_like_path
    except ImportError:  # 单文件跑测试时路径里可能没有 scripts/
        return bool(re.search(r"[\\/]", value)) or value.lower().endswith(".json")
    return looks_like_path(value) or looks_like_file_name(value)


def _require_ref_id(value: object, label: str, flag: str) -> None:
    """事件里引用另一个 id：说清是哪一处、写错的值是什么、这个 flag 收什么。"""
    if not isinstance(value, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,95}", value):
        raise ValueError(
            f"{label} {_said(value)} 不能当 id：{flag} 只能填小写字母、数字和连字符，且以字母或数字开头"
        )


# 空着和写错格式是两件事。`scope=project` 却回「只能填小写字母」，人会去改字符集，
# 而他要做的是先登记一个项目、把命令打出来的 id 抄过来。
PROJECT_MISSING_HELP = (
    "--project 没给：scope=project 的判断得写清它属于哪个项目。\n"
    '  先登记：intent project --name "<项目名>" --intent "<这个目录要解决什么>"，'
    "命令会把项目 id 打出来；登记过哪些项目，intent check 里能看到。"
)


def require_project_id(value: object, json_from: str | None = None) -> None:
    """项目 id 这一格：没给说没给，写错了才说字符集。

    json_from 是这份事件从哪条命令的 --input 读进来的。走 --input 时项目 id
    写在 JSON 的 "project_id" 那一栏，命令行上的 --project 压根不读；原来一律
    回「--project 没给」，人明明在命令行上给了 --project，照着报错再加一遍
    还是同一句，来回跑。
    """
    if value is None or (isinstance(value, str) and not value.strip()):
        if json_from:
            where = (
                "  走 --input 的时候，命令行上的 --project 不读：这个 id 要写进这份 JSON。"
                if json_from == "learn"
                else f"  {json_from} 的 --input 只读这份 JSON：把 id 写进那一栏。"
            )
            raise ValueError(
                '--input 的 JSON 里 "project_id" 没给：'
                "scope=project 的判断得写清它属于哪个项目。\n"
                '  先登记：intent project --name "<项目名>" --intent "<这个目录要解决什么>"，'
                "命令会把项目 id 打出来；登记过哪些项目，intent check 里能看到。\n"
                + where
            )
        raise ValueError(PROJECT_MISSING_HELP)
    _require_ref_id(
        value,
        "项目 id",
        '--input 的 JSON 里 "project_id"' if json_from else "--project",
    )


NEAR_MISS_KEYS = {
    "statement": ("text", "judgement", "judgment", "decision", "rule", "content", "summary", "intent"),
    "reason": ("why", "because", "rationale", "basis", "reasoning"),
    "conditions": ("when", "condition", "whens", "criteria", "case", "cases", "context"),
    "exclusions": ("except", "exception", "exceptions", "exclusion", "exempt", "scope_out"),
}


def near_miss_key_hint(event: dict, name: str) -> str:
    """缺的这一栏没写，但写了个意思相近的别的键名：把他自己写的名字念出来。

    `--input` 的 JSON 是照 `--example` 抄的，最容易把一栏写成近义词：
    「什么情况下成立」抄成 `when`、「什么时候不适用」抄成 `except`、
    「这一句判断」抄成 `text`。原来只回一句「"conditions" 没给」——他明明
    写了，回头核对半天看不出哪不对；这里点出他写的键名与该改成哪个，
    值一个都不用动。没写近义词就一个字都不加。
    """
    aliases = NEAR_MISS_KEYS.get(name, ())
    for key in event:
        if key == name or key not in aliases:
            continue
        return (
            f'你这份 JSON 里写的是 "{key}"——这一栏的名字是 "{name}"，'
            "把键名改过来就行，值不用动。\n"
        )
    return ""


def validate_event(
    event: dict,
    json_from: str | None = None,
    library: str | None = None,
    batch: str | None = None,
    example_from: str | None = None,
) -> None:
    """校验可记录事件；语义真实性与使用范围由调用方根据原始对话负责。

    json_from 是这条事件从哪条命令的 --input 读进来的（"record" / "learn"）。
    从 JSON 进来时缺一栏不能再点名 --statement / --when 这类命令行旗标：
    record 根本没有这些旗标，人照着加只会被回一句 unrecognized arguments，
    来回来跑一趟；该点的是 JSON 里那一栏的名字。

    library 是这条事件已经躺在库里的哪份文件（"data/inbox/ev-…json"、
    "data/state.json 里「ev-…」那条判断"）。这种时候同样不能点名旗标：
    人是打开编辑器改文件，命令行上一个参数也给不上，照着报错去敲命令
    只会再撞一次同一句；该点的是文件里那一栏。

    batch 是这条事件写在谁的批量文件里（"import apply 的候选文件里"）。
    这种时候同样不能点名旗标：import apply 只收 --input 与
    --expected-revision，没有 --statement / --when / --except，人照着敲
    只会被回一句 unrecognized arguments；该点的是那条候选里的栏名。

    example_from 是「想看一份填满的样子」该敲哪条命令。默认就是 json_from
    那条，但 assess 只有 --input、没有 --example：照着敲只会被回一句
    unrecognized arguments。这种命令由调用方指到真有 --example 的那条。
    """

    def _label(name: str, flag: str) -> str:
        if json_from:
            return f'--input 的 JSON 里 "{name}"'
        if library:
            # 整条路径结尾的（data/inbox/ev-…json）留一个空格再「里的」，
            # 「…那条判断」这种中文字尾就不要再插空格，两种读起来都不夹生。
            joiner = " 里的" if library.endswith(".json") else "里的"
            return f'{library}{joiner} "{name}"'
        if batch:
            return f'{batch}的 "{name}"'
        return flag

    json_like = bool(json_from or batch)
    if json_from:
        template = f"  先看一份填满的样子：intent {example_from or json_from} --example"
    elif library:
        template = "  这一栏在库里的文件上，用编辑器补上；改完跑一次 intent check 复核"
    elif batch:
        template = "  这一栏写在那份候选文件每一条的 JSON 里，改完重新跑一次 import apply"
    else:
        template = "  先看一份填满的样子：intent learn --example"
    kind = event.get("kind")
    if kind not in KINDS:
        raise ValueError(kind_error(kind))
    operation = event.get("operation", "upsert")
    if operation not in {"upsert", "withdraw"}:
        raise ValueError(
            f"operation {_said(operation)} 只有两种："
            "upsert（新增或改一条判断）、withdraw（撤下已有的判断）"
        )
    scope = event.get("scope")
    if scope not in {"global", "project"}:
        raise ValueError(
            f"scope {_said(scope)} 只有两种："
            "global（跨项目都算）、project（只算某个项目，要同时给 --project）"
        )
    if scope == "project":
        require_project_id(event.get("project_id"), json_from=json_from)
    elif event.get("project_id") is not None:
        raise ValueError(
            f"scope=global 的事件不能带项目 id（现在带了 {_said(event['project_id'])}）："
            "要么把 scope 改成 project，要么把项目 id 去掉"
        )
    if kind == "project-decision" and scope != "project":
        raise ValueError(
            "project-decision（改某个项目怎么做的判断）必须落在项目下："
            "加 --project <项目 id>，别用 --scope global"
        )
    # 「没给」「给错了类型」「给了但空着」是三件事，三句不同的话。
    # 挤成一句「不能是空的」，人给了 123 也读到「是空的」，会回去补一遍同一个值。
    for name, flag, gloss, example in (
        ("statement", "--statement", "这一句判断本身", "订单列表默认每页 50 条"),
        ("reason", "--reason", "为什么这么定", "运营按 50 条核对过导出模板"),
    ):
        value = event.get(name)
        label = _label(name, flag)
        if value is None:
            raise ValueError(
                f"{label} 没给：{gloss}得写出来，写不出这句说明这次还不该记。\n"
                f"{near_miss_key_hint(event, name) if json_like else ''}"
                f"{template}"
            )
        if not isinstance(value, str):
            sample = f'"{name}": "{example}"' if json_like else f'{flag} "{example}"'
            raise ValueError(
                f"{label} 给的是{type_phrase(value)}，这一格要一句话（字符串）：{_said(value)}\n"
                f"  例：{sample}"
            )
        if not value.strip():
            raise ValueError(f"{label} 不能是空的：这一句写不出来，说明这次还不该记")
    for name, flag, gloss in (
        ("conditions", "--when", "什么情况下成立"),
        ("exclusions", "--except", "什么情况下不适用"),
    ):
        value = event.get(name)
        label = _label(name, flag)
        # 库里的文件与批量候选都只能改文件，不能说「可以给多次」——那是命令行才有的动作。
        repeated = "" if (json_like or library) else "（可以给多次）"
        if value is None:
            if json_like or library:
                raise ValueError(
                    f"{label} 没给：{gloss}，至少要一条。\n"
                    f"{near_miss_key_hint(event, name) if json_like else ''}"
                    f'  例："{name}": ["第一句", "第二句"]'
                )
            raise ValueError(f"{label} 没给：{gloss}，至少要一条{repeated}")
        if isinstance(value, str):
            # JSON 里把数组写成一句话，是最常见的一次：回「至少要一条」等于没听见他给了什么。
            tail = (
                f'  写成 ["第一句", "第二句"]。'
                if (json_like or library)
                else f'  --input 的 JSON 里写成 ["第一句", "第二句"]；命令行里就给两次 {flag}。'
            )
            raise ValueError(
                f"{label} 给的是一个字符串，不是列表：一条一条分开写。\n"
                f"{tail}"
                f"现在给的是「{value}」"
            )
        if not isinstance(value, list) or not value:
            raise ValueError(f"{label} 至少要一条：{gloss}{repeated}")
        for item in value:
            if not isinstance(item, str) or not item.strip():
                raise ValueError(f"{label} 里有空的一条：{gloss}，把那一句话补上")
    source = event.get("source")
    source_type = source.get("type") if isinstance(source, dict) else source
    if not isinstance(source, dict) or source_type not in {
        "explicit_user",
        "observed",
        "inferred",
    }:
        raise ValueError(
            f"来源类型 {_said(source_type)} 只有三种：{SOURCE_TYPE_HELP}\n"
            '  例：--source explicit_user --quote "本人的原话，照抄"'
        )
    reference = source.get("reference")
    if reference is None or (isinstance(reference, str) and not reference.strip()):
        # 原来这句说的是 `--source 不能是空的`，可人明明给了 source（还带了 quote）：
        # 他说的是这格错了，人却去改另一格。这一格在 JSON 里叫 source.reference，
        # 命令行里对应 --reference（来源标号）。
        raise ValueError(
            "--reference 没给：「来源标号」要写清这句话从哪来（哪天哪次对话、哪份文档），"
            '比如「2026-12-25 的对话」。\n'
            "  这一格是 JSON 里的 source.reference，和 --source（来源类型）不是同一格。"
        )
    if not isinstance(reference, str):
        raise ValueError(
            f"--reference 给的是{type_phrase(reference)}，这一格要一段出处说明（字符串）：{_said(reference)}\n"
            '  例：--reference "2026-12-25 的对话"'
        )
    if not isinstance(source.get("quote"), str) or not source["quote"].strip():
        raise ValueError("--quote 不能是空的：把本人的原话照抄进来，不要改写")
    status = event.get("status", "candidate")
    if status not in {"active", "candidate"}:
        raise ValueError(
            f"状态 {_said(status)} 只有两种：active（已生效）、candidate（候选，等本人确认）"
        )
    if status == "active" and source["type"] != "explicit_user":
        raise ValueError(
            f"来源是 {_said(source['type'])} 的判断只能先记成 candidate："
            "要 active，得本人原话（--source explicit_user 并给 --quote）"
        )
    for name, label, flag in (
        ("target", "要撤下的判断 id", "--target"),
        ("supersedes", "要取代的判断 id", "--supersedes"),
    ):
        if event.get(name) is not None:
            _require_ref_id(event[name], label, flag)
    if operation == "withdraw":
        _require_ref_id(event.get("target"), "要撤下的判断 id", "--target")
        if source["type"] != "explicit_user":
            raise ValueError(
                "撤下（withdraw）必须带本人原话：--quote 照抄原话，来源类型只能是 explicit_user"
            )
        if event.get("supersedes"):
            raise ValueError(
                "一条事件不能既撤下又取代：withdraw 只带 --target；"
                "要换成新的，用 --supersedes 记一条新的"
            )
    elif event.get("target"):
        raise ValueError("--target 只在撤下时用（operation=withdraw）：要新增或改判断，别带 --target")
    if "assessment" in event:
        validate_assessment(event)
    if event.get("supersedes") and status != "active":
        raise ValueError(
            "候选（candidate）不能取代已生效的判断：先把新的置为 active，或先撤下旧的"
        )
    if (operation == "withdraw" or event.get("supersedes")) and kind not in RULE_KINDS:
        raise ValueError(
            "只有三类判断能撤下或取代（"
            + " / ".join(sorted(RULE_KINDS))
            + f"）；{_said(kind)} 是事实类，不能拿去撤下判断"
        )


def validate_query(event: dict) -> None:
    """查重请求只需要一句原话：理由、条件、例外和状态都可以不带。"""
    kind = event.get("kind")
    if kind not in KINDS:
        raise ValueError(kind_error(kind))
    scope = event.get("scope")
    if scope not in {"global", "project"}:
        raise ValueError(
            f"scope {_said(scope)} 只有两种："
            "global（跨项目都算）、project（只算某个项目，要同时给 --project）"
        )
    if scope == "project":
        require_project_id(event.get("project_id"))
    elif event.get("project_id") is not None:
        raise ValueError(
            f"scope=global 的事件不能带项目 id（现在带了 {_said(event['project_id'])}）："
            "要么把 scope 改成 project，要么把项目 id 去掉"
        )
    if kind == "project-decision" and scope != "project":
        raise ValueError(
            "project-decision（改某个项目怎么做的判断）必须落在项目下："
            "加 --project <项目 id>，别用 --scope global"
        )
    if not isinstance(event.get("statement"), str) or not event["statement"].strip():
        raise ValueError("--statement 不能是空的：查重要的是那一句判断本身")
    source = event.get("source")
    source_type = source.get("type") if isinstance(source, dict) else source
    if not isinstance(source, dict) or source_type not in {
        "explicit_user",
        "observed",
        "inferred",
    }:
        raise ValueError(
            f"来源类型 {_said(source_type)} 只有三种：{SOURCE_TYPE_HELP}\n"
            '  例：--source explicit_user --quote "本人的原话，照抄"'
        )


def empty_state() -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "revision": 0,
        "projects": {},
        "rules": [],
        "applied_events": [],
    }


def validate_state(state: dict) -> None:
    """拒绝未知版本和不一致引用，防止损坏数据被静默重置。"""
    if state.get("schema_version") != SCHEMA_VERSION:
        raise state_error(
            f"data/state.json 里的 schema_version 对不上：{shown_value(state.get('schema_version'))}，"
            f"这份代码只认 {SCHEMA_VERSION}。",
            "数据一个字没动：要么换回能读它的旧版本，要么按 docs 里的迁移说明升一次。",
        )
    if type(state.get("revision")) is not int or state["revision"] < 0:
        raise state_error(
            f"data/state.json 的 revision 不是非负整数（现在是 {shown_value(state.get('revision'))}）。\n"
            "/ revision 每次写入 +1，是判断并发的版本号：手改成小数或字符串之后，后面的写入就判不了先后。"
        )
    if not isinstance(state.get("projects"), dict):
        raise state_error(
            f"data/state.json 的 projects 该是「项目 id → 项目」的对象，现在是 {type_phrase(state.get('projects'))}。\n"
            "/ 一个项目都没有时写 {}，写成 null 读不动。"
        )
    for project_id, project in state["projects"].items():
        require_id(project_id, "project_id")
        for name in ("name", "intent"):
            require_text(project.get(name), f"project.{name}")
        if not isinstance(project.get("workspaces"), list):
            raise state_error(
                f"data/state.json 里项目「{project_id}」的 workspaces 不是列表"
                f"（现在是 {type_phrase(project.get('workspaces'))}）。\n"
                "/ 它是这个项目认的目录：没有就给 []，别删这一栏。"
            )
    if not isinstance(state.get("rules"), list):
        raise state_error(
            f"data/state.json 的 rules 不是列表（现在是 {type_phrase(state.get('rules'))}）。"
        )
    ids = []
    for rule in state["rules"]:
        require_id(rule.get("id"), "rule.id")
        ids.append(rule["id"])
        if rule.get("status") not in STATUSES:
            # 报错必须带 id：库里几百条判断时，「Invalid rule status」等于让人从头翻。
            raise ValueError(
                f"「{rule['id']}」这条判断的 status 认不出来：现在是 {shown_value(rule.get('status'))}，"
                f"只认 {', '.join(sorted(STATUSES))}"
            )
        event = {**rule, "status": "candidate"}
        event["supersedes"] = None
        validate_event(event, library=f'data/state.json 里「{rule["id"]}」这条判断')
        if rule["kind"] not in RULE_KINDS:
            raise state_error(
                f"rule「{rule['id']}」的 kind 是 {shown_value(rule['kind'])}，不是判断类事件，不能当规则用。\n"
                f"/ 能当规则的只有 {', '.join(sorted(RULE_KINDS))} 这三种：改它的 kind，或把它从 rules 挪回 inbox。"
            )
        if rule["status"] == "active" and rule["source"]["type"] != "explicit_user":
            raise state_error(
                f"rule「{rule['id']}」是 active，但 source.type 是 {shown_value(rule['source']['type'])}，不是 explicit_user。\n"
                "/ active 表示「本人明确说过」：观察到的、推出来的只能留 candidate。改成 candidate，或补上本人的原话。"
            )
        if rule["scope"] == "project" and rule["project_id"] not in state["projects"]:
            raise state_error(
                f"rule「{rule['id']}」指向的项目「{rule['project_id']}」不在 projects 里。\n"
                "/ 项目名被改过或删过：要么把项目补回 projects，要么把这条判断挪到已有项目或改成全局。"
            )
    if len(ids) != len(set(ids)):
        dup = next(i for i in ids if ids.count(i) > 1)
        raise state_error(
            f"data/state.json 里有重复的 rule id：「{dup}」（{ids.count(dup)} 条）。\n"
            "/ 同一 id 只能有一条判断：留最新那条，另一条的 superseded_by 指向它。"
        )
    for rule in state["rules"]:
        if rule.get("superseded_by") and rule["superseded_by"] not in ids:
            raise state_error(
                f"rule「{rule['id']}」的 superseded_by 指向「{rule['superseded_by']}」，但库里没有这个 id。\n"
                "/ 它标记「这条已被哪条取代」：指向要写成现存规则的 id；没有取代关系就删掉这一栏。"
            )
    applied = state.get("applied_events")
    if not isinstance(applied, list) or len(applied) != len(set(applied)):
        raise state_error(
            "data/state.json 的 applied_events 不是「已写进去的事件 id」列表，或里面有重复。\n"
            "/ 它是审计账：只增不改。对不上时按事件重放：intent check --repair。",
        )
    for event_id in applied:
        require_id(event_id, "applied event ID")


def registered_projects_line(state: dict) -> str:
    """已登记项目的短名单；空库直说没有，没绑工作区的点名说明并按目录找不到。"""
    projects = state.get("projects") or {}
    if not projects:
        return "这个库还没登记过任何项目。"
    listed = []
    loose = 0
    for pid, info in list(projects.items())[:8]:
        label = f"{pid}（{info.get('name') or pid}）"
        if not info.get("workspaces"):
            label += "（没绑工作区，按目录找不到它）"
            loose += 1
        listed.append(label)
    line = f"已登记的是：{'、'.join(listed)}"
    if loose:
        line += (
            "\n  补目录：`intent project --id <项目> --name <名字> "
            "--intent <这个项目要做什么> --workspace <目录>`"
        )
    return line


def rule_ids_line(state: dict, statuses: set, limit: int = 5) -> str:
    """把这几种状态的判断 id 摆出来，好照着改。"""
    ids = [
        rule["id"] for rule in state.get("rules", []) if rule["status"] in statuses
    ]
    if not ids:
        return "（库里现在没有这几种状态的判断）"
    shown = "、".join(ids[:limit])
    if len(ids) > limit:
        shown += f" 等 {len(ids)} 条"
    return f"有这些：{shown}"


def plan_event(state: dict, event: dict, library: str | None = None) -> dict:
    """纯函数：规划一次提交，旧规则替代和新规则生效位于同一状态中。

    library 是这条事件这次是从库里哪份文件读出来的（`apply` 读的是
    `data/inbox/ev-….json`）。走到这里时人是打开编辑器改文件：`apply`
    只收 `--event` 与 `--expected-revision`，点名 `--statement` 等于让人
    去敲一个这命令没有的参数，来回来跑一趟；该点的是文件里那一栏。
    """
    validate_state(state)
    validate_event(event, library=library)
    if "assessment" in event:
        validate_application_links(state, event)
    require_id(event.get("event_id"), "event_id")
    if event["event_id"] in state["applied_events"]:
        return deepcopy(state)
    if event["scope"] == "project" and event["project_id"] not in state["projects"]:
        raise ValueError(
            f"项目「{event['project_id']}」还没登记：这条是项目级事件，得先让库认得它。\n"
            f"  {registered_projects_line(state)}\n"
            f"  要登记：`intent project --id {event['project_id']} --name <名字> "
            "--intent <这个项目要做什么> --workspace <目录>`\n"
            "  本该全局的就改：scope 写 global、去掉 project_id。\n"
            "  照 templates/ 里的样例跑时，example-product 是占位，换成你自己项目的 id。"
        )
    result = deepcopy(state)
    operation = event.get("operation", "upsert")
    if operation == "withdraw" or event.get("supersedes"):
        target = event.get("target") if operation == "withdraw" else event["supersedes"]
        old = next((rule for rule in result["rules"] if rule["id"] == target), None)
        if not old:
            raise ValueError(
                f"要替代的对象 id「{target}」在库里不存在。\n"
                f"  {rule_ids_line(result, {'active', 'candidate'})}\n"
                "  要按关键词找：`intent search --query <关键词>`"
            )
        if old["status"] not in {"active", "candidate"}:
            raise ValueError(
                f"要替代的 id「{target}」现在已经是 {old['status']}，不能拿它当替代对象。\n"
                f"  看它当时为什么关：`intent show --id {target}`\n"
                f"  {rule_ids_line(result, {'active', 'candidate'})}"
            )
        if (old["scope"], old.get("project_id")) != (
            event["scope"],
            event.get("project_id"),
        ):
            mine = (
                "全局" if not old.get("project_id") else f"项目「{old['project_id']}」"
            )
            yours = (
                "全局"
                if not event.get("project_id")
                else f"项目「{event['project_id']}」"
            )
            raise ValueError(
                f"归属对不上：id「{target}」是{mine}的，这条事件写的是{yours}。\n"
                "  换归属等于改这条判断的范围，得单独发一条明确的判断（本人点头），"
                "不能在替代时顺手改。"
            )
        old["status"] = "withdrawn" if operation == "withdraw" else "superseded"
        old["closed_by_event"] = event["event_id"]
        if operation != "withdraw":
            old["superseded_by"] = event["event_id"]
    if operation != "withdraw" and event["kind"] in RULE_KINDS:
        rule = {
            **deepcopy(event),
            "id": event["event_id"],
            "status": event.get("status", "candidate"),
        }
        # 来源判断的例外要继承：祖先版落盘时做过一次并集，重放得复现同一结果，
        # 否则任何带 derived_from 的库都会在 check 里被判成漂移。
        inherited = []
        for parent_id in rule.get("derived_from") or []:
            parent = next((r for r in result["rules"] if r["id"] == parent_id), None)
            if parent is None:
                raise ValueError(
                    f"derived_from 里的 id「{parent_id}」在库里不存在。\n"
                    "  先确认祖先版 id 有没有写错；祖先还没落盘的，先把祖先那条落进来。"
                )
            for exclusion in parent.get("exclusions") or []:
                if exclusion not in inherited:
                    inherited.append(exclusion)
        own = [e for e in rule.get("exclusions") or [] if e not in inherited]
        rule["exclusions"] = inherited + own
        result["rules"].append(rule)
    result["applied_events"].append(event["event_id"])
    result["revision"] += 1
    validate_state(result)
    return result


STOPWORDS = frozenset(
    """a an the and or but if then than so not no do does did is are was were be been
    being it its this that these those in on at by for with from to of as into over under
    again very can could should would will shall may might must have has had i you he she
    they we them us me my our your their his her what which who whom whose how many much
    still fine also just only same back up down off out away""".split()
)

# 只靠一个专指词、整句相似度低于这个数时，标成 weak_match：红照旧，但输出要说清
# "依据只有一个词"。这个数是量出来的不是拍的：真红的单锚例句相似度多在 0.13 以上，
# 误红那句是 0.033（`method 页`），中间要留够距离，别让噪声骑在线上。
WEAK_ANCHOR_SIM = 0.08


def stem(word: str) -> str:
    """英文只做去复数：requests / request 视为同一个词，不猜时态与复合词。"""
    if len(word) >= 4 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def terms(text: str) -> set[str]:
    """保留英文词及中文双字片段；只做透明词匹配，不宣称语义检索。"""
    words = {
        stem(word)
        for word in re.findall(r"[a-z0-9_-]+", text.lower())
        if (len(word) > 1 or word.isdigit()) and word not in STOPWORDS
    }
    for segment in re.findall(r"[\u3400-\u9fff]+", text):
        if len(segment) == 1:
            words.add(segment)
        words.update(segment[index : index + 2] for index in range(len(segment) - 1))
    return words


def spelling_grams(text: str, size: int = 4) -> set[str]:
    """去掉空格与标点后的字符片段，用来接住 timeout / time out、second / seconds。"""
    compact = re.sub(r"[^a-z0-9\u3400-\u9fff]+", "", text.lower())
    if len(compact) < size:
        return {compact} if compact else set()
    return {compact[index : index + size] for index in range(len(compact) - size + 1)}


def overlap_scores(needle: set[str], grams: set[str], text: str) -> dict:
    """一次算词面重合、覆盖率与字符片段重合；三者都只看字面，不做同义扩展。"""
    haystack = terms(text)
    overlap = len(needle & haystack)
    haystack_grams = spelling_grams(text)
    return {
        "overlap": overlap,
        "similarity": overlap / max(1, len(needle | haystack)),
        "coverage": overlap / max(1, len(needle)),
        "spelling": len(grams & haystack_grams) / max(1, len(grams | haystack_grams)),
    }


def looks_duplicate(scores: dict, relaxed: bool = False) -> bool:
    """查重线：词面优先；拼写片段只在同时有整词重合时兜底，避免撞上常用词。"""
    floor_similarity = 0.2 if relaxed else 0.25
    floor_coverage = 0.2 if relaxed else 0.25
    if scores["similarity"] >= floor_similarity:
        return True
    if scores["overlap"] >= 2 and scores["coverage"] >= floor_coverage:
        return True
    return scores["spelling"] >= 0.45 and scores["overlap"] >= 1


def rule_searchable(rule: dict) -> str:
    """一条判断能参与比对的全部文字：结论、理由、条件、例外。"""
    return " ".join(
        [
            rule["statement"],
            rule.get("reason") or "",
            *(rule.get("conditions") or []),
            *(rule.get("exclusions") or []),
        ]
    )


def term_frequency(rules: list[dict]) -> dict[str, int]:
    """每个词在这批判断里出现在几条中，用来把通用词和专指词分开。"""
    seen: dict[str, int] = {}
    for rule in rules:
        for term in terms(rule_searchable(rule)):
            seen[term] = seen.get(term, 0) + 1
    return seen


def anchor_is_strong(term: str) -> bool:
    """代码标识符、配置项、包名、数字这类词：一条就够，不必凑第二条。

    只认拉丁串；中文靠下面那条"两条才够"的规则，避免一个常用名词就开红。
    """
    return term.isascii() and (len(term) >= 3 or term.isdigit())


def anchor_is_code(term: str) -> bool:
    """带点、下划线、路径符号或数字的串：`next.js`、`RULES_VERSION`、`78`。

    纯拉丁单词（`method`、`title`）算弱一档：它常是页面名或字段名，单独出现
    说明不了两句在讲同一件事，还得配一个中文命中。
    """
    if any(ch in term for ch in "._-/:@"):
        return True
    return any(ch.isdigit() for ch in term)


def anchor_hits(
    needle: set[str], rule: dict, frequency: dict[str, int], rare: int = 2
) -> tuple[int, int, list[str]]:
    """提案与某条判断共享的"专指词"：库里少见的才算数，通用词不算。

    返回 (强锚点数, 中文双字命中数, 命中的词)。相似度衡量整句像不像，
    这一项衡量两句是不是在讲同一个具体东西——换过说法的提案往往只在
    这里对得上。
    """
    shared = needle & terms(rule_searchable(rule))
    in_statement = needle & terms(rule["statement"])
    in_reason = needle & terms(rule.get("reason") or "")
    distinctive = [term for term in shared if frequency.get(term, 0) <= rare]
    # 数字只在撞上判断本身时算强锚点：`日志保留 30 天` 和「接口超时不能超过 8 秒」
    # 只在后者的例外栏共用一个数字，拿它开红是巧合，不是发现。
    strong = 0
    soft = 0
    for term in distinctive:
        if not anchor_is_strong(term):
            soft += 1
            continue
        # 数字、带点划线的串（`78`、`registry.db`、`next.js`）在条件或例外里撞上就算；
        # 纯字母单词要长（`linkcheck`）、且写在判断或理由里——条件栏里的
        # `title`、`export` 这种通用词在小库天然"少见"，靠它开红等于把无关任务算成有关。
        if anchor_is_code(term):
            if term in in_statement or not term.isdigit():
                strong += 1
            else:
                soft += 1
        elif term in in_statement:
            # 写在判断本身里的英文词算专指（`judge`、`offer`）；只在理由里顺带出现的，
            # 要么够长（`linkcheck`），要么上下文不止一处，否则算软词。
            strong += 1
        elif term in in_reason and (len(term) >= 6 or len(shared) >= 2):
            strong += 1
        else:
            soft += 1
    return strong, soft, sorted(distinctive)


def search_state(state: dict, query: str, project_id: str | None, limit: int) -> list:
    query_terms = terms(query)
    results = []
    for rule in state["rules"]:
        if rule["status"] != "active":
            continue
        if rule["scope"] == "project" and rule["project_id"] != project_id:
            continue
        searchable = " ".join(
            [
                rule["statement"],
                rule["reason"],
                *rule["conditions"],
                *rule["exclusions"],
            ]
        )
        score = len(query_terms & terms(searchable))
        if query_terms and score == 0:
            continue
        results.append({"score": score, "rule": deepcopy(rule)})
    return sorted(results, key=lambda item: (-item["score"], item["rule"]["id"]))[
        :limit
    ]


def search_query_note(query: str) -> str:
    """`search` 拿不到能检索的词时，先说清这一屏为什么一条命中都没有。

    `search` 是「按问题找判断」。话里没有词时 `search_state()` 会跳过词过滤，
    把在用的判断按 id 原样铺前几条——`brief` 正是靠这个语义铺「本目录该用的
    判断」。可在 search 这一屏照铺，人会把「前几条」当成「命中」，以为要问的
    那件事库里真有对应判断，然后按不相干的话去改主意。所以这里把两种「没有
    词」分开说，各给一条出路；有词时一个字不加。
    """
    if terms(query):
        return ""
    if not query.strip():
        return (
            "search 没给要查的问题：--query 是空的（或者只有空白），这回一条判断都不算命中。\n"
            "  以前这一格空着会把库里在用的判断按 id 铺前几条，看着像命中，其实跟你要问的事无关。\n"
            "  要问一句话：intent search --query 发布前要不要跑全量测试\n"
            "  要看这个目录该用的判断：intent brief\n"
            "  要看全部清单：intent assets"
        )
    return (
        f"search 的 --query 里有字，但拆不出能检索的词：给的是{_said(query.strip())}——"
        "标点、单个字母、以及 the / and 这类虚词都不进检索。\n"
        "  换成说得具体的词：intent search --query 导出重名\n"
        "  不知道该问什么，先看这个目录该用的判断：intent brief"
    )


def search_miss_note(state: dict, query: str, project_id: str | None) -> str:
    """有词、也确实比过，但一条都没命中时，说清这一屏空的原因。

    `search` 原来只在「拆不出词」时说一句；有词但零命中就把 `"matches": []`
    原样交出去，屏幕上和「库里根本没有判断」「库指错了」「安装坏了」长得一样。
    人最常见的动作是照着更含糊的话再搜一遍，或者以为判断没记上而重记一条。
    所以这里按「词落在谁的范围内」分开说，并把出路写成能直接粘的命令。
    """
    query_terms = terms(query)
    if not query_terms:
        # 拆不出词那种另有一条（search_query_note），这里不重复。
        return ""
    inside = 0
    outside = 0
    for rule in state["rules"]:
        if rule["status"] != "active":
            continue
        if not query_terms & terms(rule_searchable(rule)):
            continue
        if rule["scope"] == "project" and rule.get("project_id") != project_id:
            outside += 1
        else:
            inside += 1
    if not inside and not outside:
        return (
            f"search 比过了：库里现在没有一条判断含这些词（{_said(query.strip())}）。\n"
            "  不是装坏了，也不是没搜对——只是没人记过这件事。\n"
            "  换更贴近的说法再搜：intent search --query 发布前 全量测试\n"
            "  看这个目录该用的判断：intent brief\n"
            "  看库里全部判断：intent assets"
        )
    if not inside:
        return (
            f"search 比过了：这些词在这个范围里一条都没有，但库里有 {outside} 条含它们——"
            "那些判断记在别的项目下，不在这个目录的范围里。\n"
            "  跨项目那份（scope=global）：intent brief --global\n"
            "  到记它的那个项目目录里搜，或给 --project <项目名>"
        )
    return ""


def project_list_phrase(state: dict, ids: list) -> str:
    """把项目 id 念成人认得的样子：最多三个，后面只报个数。

    只印 id 的话，人得自己回忆 demo 是哪个仓库；只印名字又没法直接粘进
    `--project`。两个都给，超出的折成「等 N 个」。
    """
    named = []
    for project_id in ids[:3]:
        name = (state["projects"].get(project_id) or {}).get("name") or "没起名"
        named.append(f"{project_id}（{name}）")
    phrase = "、".join(named)
    if len(ids) > 3:
        phrase += f" 等 {len(ids)} 个"
    return phrase


def brief_empty_note(
    state: dict,
    project_id: str | None,
    only_global: bool,
    query: str,
    rules: list,
) -> str:
    """`brief` 一条都没选出来时，说清这一屏为什么是空的。

    `brief` 是「这个目录该用的判断」，也是新库的第一次正脸。原来零条时只把
    `"rules": []` 交出去，屏幕上和「库是空的」「判断记在别的项目下」「这轮的
    --query 没命中」长得一样：新用户会以为没装好，老用户会以为刚记的那条丢了、
    于是重记一遍。所以照 `search` 的两句话思路，这里按四种空法分开说，出口
    仍走 stderr，stdout 那份 JSON 一个字段不动。
    """
    if rules:
        # 选出来了就不说话：有内容的一屏不需要解释。
        return ""
    active = [rule for rule in state["rules"] if rule["status"] == "active"]
    if not active:
        # 「零条在用」也不止一种现场：真的一次没记过，和记过了但停在候选
        # （import scan / apply 进去的，或来源不是本人原话、只能先记 candidate 的）。
        # 两种都递「库里一条判断都没有、先 authorize」，等于把已经记过的话再教一遍，
        # 而那条候选就躺在这一屏 JSON 的 candidate_hint 里。
        pending = pending_rules_in_scope(state, project_id)
        if pending:
            return (
                f"brief 这一屏是空的：库里（revision {state['revision']}）"
                f"{pending} 条判断停在候选（status=candidate），候选不进 brief。\n"
                "  看那条候选写了什么：intent show --id <候选 id>"
                "（id 就在这一屏 JSON 的 candidate_hint 里）\n"
                '  确认它就是在用的判断：按本人原话重记一遍、写成 active —— '
                'intent learn --status active --quote "<你当时说的那句>"\n'
                "  候选是「等本人确认」的一格，不是装坏了：只有本人原话能置为 active。"
            )
        return (
            f"brief 这一屏是空的：库里（revision {state['revision']}）现在一条判断都没有。\n"
            "  写入默认是关的（这是产品设计，不是装坏了）：先给来源和你的原话，再记第一条。\n"
            '  第一步：intent authorize --source "2026-12-25 的对话" '
            '--quote "以后订单列表就按 50 条"\n'
            "  第二步：intent learn --example 看模板，填好再传；"
            "想先看整套示例：intent demo（临时库，不动你自己的库）"
        )
    elsewhere: dict = {}
    for rule in active:
        if rule["scope"] != "project":
            continue
        owner = rule.get("project_id")
        if owner != project_id:
            elsewhere[owner] = elsewhere.get(owner, 0) + 1
    others = sorted(pid for pid in elsewhere if pid)
    if only_global:
        return (
            "brief --global 这一屏是空的：库里现在没有跨项目（scope=global）的判断。\n"
            f"  在用的 {len(active)} 条都记在具体项目下：{project_list_phrase(state, others)}\n"
            "  到那些项目的目录里跑 brief，或指名：intent brief --project <项目 id>"
        )
    if project_id is None:
        return (
            "brief 没认出这个目录属于哪个项目，这一屏只放跨项目判断——"
            "而库里一条跨项目的都没有。\n"
            f"  在用的 {len(active)} 条都记在具体项目下：{project_list_phrase(state, others)}\n"
            "  站到登记过的目录里再跑，或指名：intent brief --project <项目 id>"
            "（那个目录还没登记就先 intent project --id … --workspace …）"
        )
    mine = [rule for rule in active
            if rule["scope"] == "project" and rule.get("project_id") == project_id]
    if mine:
        return (
            f"brief 比过了：项目 {project_id} 下有 {len(mine)} 条在用判断，"
            f"但 --query 里这些词{_said(query.strip())}一条都没命中。\n"
            "  不加 --query 看这个项目该用的判断：intent brief\n"
            "  换更贴近的说法：intent brief --query 订单列表"
        )
    if not others:
        # 到得了这里只剩一种空法：库里在用的判断全落在别的项目下（没有跨项目的）。
        # 一个都没有的情形已经被「库里一条判断都没有」那句接走了。
        return (
            f"brief 这一屏是空的：项目 {project_id} 下现在没有判断。\n"
            "  记一条：intent learn --example 看模板；想先看整套示例：intent demo"
        )
    return (
        f"brief 这一屏是空的：项目 {project_id} 下现在没有判断，也没有跨项目的判断。\n"
        f"  在用的 {len(active)} 条都记在别的项目下：{project_list_phrase(state, others)}\n"
        "  看跨项目那份：intent brief --global；换项目：intent brief --project <项目 id>"
    )


def kind_phrase(kind: object) -> str:
    """报错里提 kind 时的一句话。

    事件是从人手写的 JSON 里读出来的，没填 kind 的很多；`f"「{None}」"` 会把
    Python 的 None 直接印进中文句子（「这份事件的 kind 是「None」」），看着像
    程序出错，实际只是人没填这一项。
    """
    if kind is None or kind == "":
        return "没写（这份 JSON 里没有 kind 这一项）"
    return f"「{kind}」"


def validate_assessment(event: dict) -> None:
    """新结果契约只约束带 assessment 的 application，兼容既有历史事件。"""
    assessment = event["assessment"]
    if event["kind"] != "application":
        raise ValueError(
            f"assessment 只有 application 事件能带：这条事件的 kind {kind_phrase(event['kind'])}，"
            "要么改成 application（记一次应用结果），要么去掉 assessment"
        )
    if not isinstance(assessment, dict):
        raise ValueError(
            f"assessment 要写成对象（{{...}}），这次是 {type_phrase(assessment)}"
        )
    result = assessment.get("result")
    if result not in {"verified", "corrected", "unknown"}:
        raise ValueError(
            "assessment.result 只能是 verified（照做就成了）/ corrected（被纠正过）/ "
            f"unknown（还没确认），这次是「{result}」"
        )
    stage = assessment.get("failure_stage")
    if stage not in FAILURE_STAGES:
        raise ValueError(
            f"assessment.failure_stage 不认识「{stage}」，可选："
            + " / ".join(sorted(FAILURE_STAGES))
        )
    if result != "corrected" and stage != "none":
        raise ValueError(
            f"只有 result=corrected 才带 failure_stage：这次 result 是「{result}」，"
            "failure_stage 要写 none"
        )
    if result == "corrected" and stage == "none":
        raise ValueError(
            "result=corrected 必须写 failure_stage：没确认是哪一步出错，"
            "就把 result 改成 unknown"
        )
    for field in (
        "retrieved_rule_ids",
        "used_rule_ids",
        "feedback_event_ids",
        "evidence",
        "affected_rule_ids",
    ):
        values = (
            assessment.get(field, [])
            if field == "affected_rule_ids"
            else assessment.get(field)
        )
        if not isinstance(values, list):
            raise ValueError(
                f"assessment.{field} 要写成列表（[...]），这次是 {type_phrase(values)}"
            )
        for value in values:
            require_text(value, field)
            if field != "evidence":
                require_id(value, field)
        if len(values) != len(set(values)):
            raise ValueError(f"assessment.{field} 里有重复项：同一项只写一次")
    if result == "verified" and not assessment["evidence"]:
        raise ValueError(
            "result=verified 必须给 evidence：至少写一条你拿什么验证过（命令、测试名、页面链接）"
        )
    if result == "corrected" and not assessment["feedback_event_ids"]:
        raise ValueError(
            "result=corrected 必须给 feedback_event_ids：先把纠正事件记下来，再登记它的结果"
        )
    for field in ("context_chars", "rework_minutes"):
        value = assessment.get(field)
        if value is not None and (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not 0 <= value < float("inf")
        ):
            raise ValueError(
                f"assessment.{field} 要是非负的有限数字（这次是 {value!r}）"
            )
    if assessment.get("context_chars") is not None and not isinstance(
        assessment["context_chars"], int
    ):
        raise ValueError("context_chars 要整数（按字符数算，不是 token）")


def validate_application_links(state: dict, event: dict) -> None:
    """提交时检查引用存在及项目边界；引用不等于证据内容已经通过审查。"""
    assessment = event["assessment"]
    rules = {rule["id"]: rule for rule in state["rules"]}
    for rule_id in set(
        assessment["retrieved_rule_ids"]
        + assessment["used_rule_ids"]
        + assessment.get("affected_rule_ids", [])
    ):
        rule = rules.get(rule_id)
        if rule is None or (
            rule["scope"] == "project"
            and rule.get("project_id") != event.get("project_id")
        ):
            raise ValueError(
                f"应用里引用的判断「{rule_id}」库里找不到，或属于别的项目"
                f"（这条事件的项目是 {event.get('project_id') or '未指定'}）：先 brief 拿到能引用的 id"
            )
    if not set(assessment["feedback_event_ids"]).issubset(state["applied_events"]):
        raise ValueError(
            "先记下这次纠正的反馈事件（feedback_event_ids 里的 id 还没提交），再登记它的结果"
        )


def validate_feedback_sources(root: Path, event: dict) -> None:
    """缺陷不在规则表中，故在 I/O 边界另查纠正事件的项目归属。"""
    for event_id in event.get("assessment", {}).get("feedback_event_ids", []):
        feedback = read_json(safe_path(root, root / "data/inbox" / f"{event_id}.json"))
        if feedback.get("event_id") != event_id or (
            feedback["scope"],
            feedback.get("project_id"),
        ) != (event["scope"], event.get("project_id")):
            raise ValueError(
                f"纠正反馈事件「{event_id}」属于别的范围或项目，不能当这次纠正的证据"
            )


def read_events(root: Path, state: dict) -> list[dict]:
    """只读取已提交历史，不把中断待提交事件计入效果或排序依据。"""
    events = []
    for event_id in state["applied_events"]:
        event = read_json(safe_path(root, root / "data/inbox" / f"{event_id}.json"))
        validate_event(event, library=f'data/inbox/{event_id}.json')
        if event.get("event_id") != event_id:
            raise ValueError(filename_mismatch_message(event_id + ".json", event.get("event_id"), event_id))
        events.append(event)
    return events


def collection_focus(events: list[dict], project_id: str | None) -> dict:
    """从已记录的纠正环节提取检查重点，不生成偏好或猜测未确认的根因。"""
    stages = {}
    corrected_rules = {}
    # 同一任务结果可追加更新；同一组纠正也可补充已查明的失败环节。
    # 已修复不抹去曾经失效的检查重点，但同一反馈不反复累计。
    latest = {
        event["source"]["reference"]: event
        for event in events
        if event.get("project_id") == project_id and "assessment" in event
    }
    corrections = {
        (
            event["source"]["reference"],
            tuple(sorted(event["assessment"]["feedback_event_ids"])),
        ): event
        for event in events
        if event.get("assessment", {}).get("result") == "corrected"
        and (
            event.get("project_id") == project_id
            # 全局判断在任何项目视图里都会出现在 brief 的规则里，它的纠正也得跟着出现，
            # 否则那张卡片永远没有前科。但全局纠正不混进这个项目的失败频数。
            or (project_id is not None and event.get("project_id") is None)
        )
    }
    for event in corrections.values():
        assessment = event["assessment"]
        # 采用过不等于导致这次纠正；只调整已明确关联的判断。
        for rule_id in assessment.get("affected_rule_ids", []):
            corrected_rules[rule_id] = corrected_rules.get(rule_id, 0) + 1
        if project_id is not None and event.get("project_id") is None:
            continue
        stage = assessment["failure_stage"]
        stages[stage] = stages.get(stage, 0) + 1
    return {
        "measured_applications": len(latest),
        "failure_stages": stages,
        "corrected_rules": corrected_rules,
    }


def unknown_project_message(state: dict, project_id: str) -> str:
    """--project 指到不存在的项目时：点名写错的值、列出已登记的、给出登记命令。"""
    known = state.get("projects") or {}
    tip = (
        "要登记新的：`intent project --id <id> --name <名字> "
        "--intent <这个项目要做什么> --workspace <目录>`"
    )
    if not known:
        return f"项目「{project_id}」不存在：这个库还没登记过任何项目。\n  {tip}"
    rows = "、".join(
        f"{pid}（{project.get('name') or pid}）"
        for pid, project in sorted(known.items())
    )
    return (
        f"项目「{project_id}」不存在：这个库里没有这个项目。\n"
        f"  已登记的是：{rows}\n"
        f"  {tip}"
    )


def resolve_project(
    state: dict, project_id: str | None, workspace: str | None
) -> str | None:
    """只按明确映射识别工作区；重叠映射歧义或显式项目冲突时拒绝猜测。"""
    if project_id and project_id not in state["projects"]:
        raise ValueError(unknown_project_message(state, project_id))
    if not workspace:
        return project_id
    current = os.path.normcase(os.path.abspath(workspace))
    matches = set()
    for candidate_id, project in state["projects"].items():
        for registered in project["workspaces"]:
            registered = os.path.normcase(os.path.abspath(registered))
            try:
                if os.path.commonpath([current, registered]) == registered:
                    matches.add(candidate_id)
            except ValueError:
                continue
    if len(matches) > 1 or (project_id and matches and project_id not in matches):
        # 只说 Ambiguous 等于把球踢回给人：不说同时命中哪几个、各自绑的哪个目录、
        # 下一步写什么。目录重叠多半是「先登记了父目录，又登记了子目录」。
        rows = "\n".join(
            f"  - 「{pid}」（{state['projects'][pid].get('name') or pid}）"
            f" → {'、'.join(state['projects'][pid]['workspaces'])}"
            for pid in sorted(matches)
        )
        if project_id and matches and project_id not in matches:
            head = (
                f"你说的项目「{project_id}」跟这个目录对不上："
                f"这个目录登记在下面 {len(matches)} 个项目下"
            )
        else:
            head = f"这个目录同时登记在 {len(matches)} 个项目下，我不替你挑"
        raise ValueError(
            f"{head}：\n{rows}\n"
            "  要指定就加 --project <id>；或者把父目录那个项目的 --workspace "
            "收窄到它自己的目录，别罩住子目录。"
        )
    return project_id or next(iter(matches), None)


def scan_project(
    state: dict, sources: list[Path], project: str | None
) -> tuple[str | None, str]:
    """扫描出来的规矩记到哪个项目：显式给了就用它，否则按扫到的文件所在目录认。

    `brief`/`hook`/`check` 都认当前目录，`import scan` 原来只认 `--project`，
    于是站在自己已经登记的仓库里扫 CLAUDE.md，规矩会落成全局——本该只属于
    这个项目的判断跑到别的项目里去，正是这个库要防的那件事。
    返回 (项目 id 或 None, 用来判断的那个目录)，调用方据此把「这次落在哪」写给人看。
    """
    if project:
        return resolve_project(state, project, None), ""
    found: dict[str, str] = {}
    for source in sources or [Path.cwd()]:
        base = source if source.is_dir() else source.parent
        base = str(base.resolve())
        project_id = resolve_project(state, None, base)
        if project_id:
            found.setdefault(project_id, base)
    if len(found) > 1:
        names = "、".join(sorted(found))
        raise ValueError(
            f"Scanned files belong to several projects ({names}); "
            "pass --project to say which one this scan is for"
        )
    if found:
        project_id = next(iter(found))
        return project_id, found[project_id]
    return None, ""


def rule_card(rule: dict, corrected_times: int = 0) -> dict:
    """摘要保留完整判断、条件和例外；原因及原话通过 show 按需展开。

    corrected_times 只在 >0 时出现：这条判断被明确纠正过几次。它同时也是 brief
    同分排序的依据——算出来却不说，读的人看到被纠正过的判断排在第一位，会当成
    首选要求照做，而那正是已经被否掉的口径。零次的判断输出与以前完全一致。
    """
    card = {
        "id": rule["id"],
        "kind": rule.get("kind") or "unknown",
        "scope": rule.get("project_id") or "global",
        "statement": rule["statement"],
        "conditions": rule["conditions"],
        "exclusions": rule["exclusions"],
    }
    if corrected_times > 0:
        card["corrected_times"] = corrected_times
    return card


def candidate_hint(state: dict, query: str, project_id: str | None) -> dict | None:
    """候选判断不进要求，但「有一条还在等确认的相关判断」不能不说。

    #29 那版只找「和查询同 scope 的候选」，于是带 `--project` 查时一条 global 候选
    完全看不见：库里明明有，`brief` 回 `rules: []`，读的人以为什么都没记过。
    反过来也一样，global 查询不该看见别的项目的候选。这里只放行对本查询可见的：
    同项目的候选，以及任何项目都能看见的 global 候选。
    """
    query_terms = terms(query)
    hints = []
    for rule in state["rules"]:
        if rule["status"] != "candidate":
            continue
        if rule["scope"] == "project" and rule["project_id"] != project_id:
            continue
        searchable = " ".join(
            [rule["statement"], rule["reason"], *rule["conditions"], *rule["exclusions"]]
        )
        score = len(query_terms & terms(searchable))
        if query_terms and score == 0:
            continue
        hints.append(
            {
                "id": rule["id"],
                "scope": rule.get("project_id") or "global",
                "statement": rule["statement"],
                "score": score,
            }
        )
    if not hints:
        return None
    hints.sort(key=lambda item: (-item["score"], item["id"]))
    return {
        "count": len(hints),
        "candidates": hints[:3],
        "note": (
            f"另有 {len(hints)} 条候选判断与这次相关，还没确认成要求；"
            "看内容：intent show --id <id>"
        ),
    }


def build_brief(
    state: dict,
    events: list[dict],
    query: str,
    project_id: str | None,
    limit: int = 5,
    budget: int = 6000,
) -> dict:
    """纯函数生成有字符预算的任务摘要；不截断规则，也不隐藏预算溢出。

    通用要求独立于关键词。纠正次数仅在相同词匹配分数间提高关注度，不能
    将不相关要求或历史候选提升为当前判断。字符数不是模型 token 计费量。
    """
    if project_id and project_id not in state["projects"]:
        raise ValueError(unknown_project_message(state, project_id))
    if limit < 1 or budget < 1:
        raise ValueError(
            f"--limit 和 --budget 都要给正整数：现在是 limit={limit}、budget={budget}"
        )
    focus = collection_focus(events, project_id)
    globals_ = [
        r for r in state["rules"] if r["scope"] == "global" and r["status"] == "active"
    ]
    matches = search_state(state, query, project_id, len(state["rules"]))
    matches = [m for m in matches if m["rule"]["scope"] == "project"]
    matches.sort(
        key=lambda m: (
            -m["score"],
            -min(focus["corrected_rules"].get(m["rule"]["id"], 0), 2),
            m["rule"]["id"],
        )
    )
    def card(rule: dict) -> dict:
        # 排序已经按纠正次数加权，卡片上必须能看见这个数，否则顺序像在随机挑。
        return rule_card(rule, focus["corrected_rules"].get(rule["id"], 0))

    result = {
        "revision": state["revision"],
        "project_id": project_id,
        "rules": [card(r) for r in globals_],
        "collection_focus": {
            "measured_applications": focus["measured_applications"],
            "failure_stages": focus["failure_stages"],
        },
        "deferred_count": len(matches),
        "needs_expansion": bool(matches),
        "budget_chars": budget,
        "budget_exceeded": False,
    }

    def encoded_size(value: dict) -> int:
        return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")))

    selected = 0
    stop_reason = None
    for match in matches:
        if selected >= limit:
            stop_reason = "limit" if selected < len(matches) else None
            break
        candidate = deepcopy(result)
        candidate["rules"].append(card(match["rule"]))
        candidate["deferred_count"] -= 1
        candidate["needs_expansion"] = candidate["deferred_count"] > 0
        if encoded_size(candidate) > budget:
            # 保持相关性顺序；不能用更短但不相关的条目挤掉高优先级要求。
            stop_reason = "budget"
            break
        result = candidate
        selected += 1
    # 两个字段分工不同，必须一起读：
    # budget_exceeded 表示「连基础负载都装不下」，truncated_by 表示「本次到底因为
    # 预算还是因为 limit 少给了条目」。只读其中一个都会把「被截断」误判成「没有」。
    result["budget_exceeded"] = encoded_size(result) > budget
    result["truncated_by"] = "budget" if result["budget_exceeded"] else stop_reason
    hint = candidate_hint(state, query, project_id)
    if hint:
        # 候选提示也要守预算：装不下完整条目就只留条数和入口，连条数都装不下就不放，
        # 免得为了提醒一句话把「预算是否溢出」这件事本身说错。
        full = {**result, "candidate_hint": hint}
        if encoded_size(full) <= budget:
            result = full
        else:
            short = {**result, "candidate_hint": {"count": hint["count"], "note": hint["note"]}}
            if encoded_size(short) <= budget:
                result = short
    return result


def assess_feedback(
    state: dict, events: list[dict], event: dict, limit: int = 5
) -> dict:
    """提供同范围词匹配查重线索；不会自动跳过反馈、合并原话或改变状态。"""
    if all(event.get(name) for name in ("reason", "conditions", "exclusions")):
        # assess 只有 --input，没有 --statement / --when，也没有 --example：
        # 缺栏时该点 JSON 栏名，示例指向真能打出 JSON 的 record --example。
        validate_event(event, json_from="assess", example_from="record")
    else:
        validate_query(event)
    project_id = event.get("project_id")
    if project_id and project_id not in state["projects"]:
        raise ValueError(unknown_project_message(state, project_id))
    needle = terms(event["statement"])
    grams = spelling_grams(event["statement"])
    candidates = []
    # 第一遍只看判断本身；这一遍有结果就和旧版一致，不改已有查重口径。
    for rule in state["rules"]:
        if rule["status"] != "active" or (rule["scope"], rule.get("project_id")) != (
            event["scope"],
            project_id,
        ):
            continue
        # 用户短句常省略既有判断的页面限定；补充短句覆盖率，仍仅作为查重线索。
        scores = overlap_scores(needle, grams, rule["statement"])
        if looks_duplicate(scores, relaxed=True):
            candidates.append(
                {
                    "similarity": round(scores["similarity"], 3),
                    "query_coverage": round(scores["coverage"], 3),
                    "matched_in": "statement",
                    **rule_card(rule),
                }
            )
    if not candidates:
        # 第二遍才看理由、条件与例外：新句子往往对不上判断本身，对得上它记下的例外。
        for rule in state["rules"]:
            if rule["status"] != "active" or (
                rule["scope"],
                rule.get("project_id"),
            ) != (event["scope"], project_id):
                continue
            fields = [("reason", rule["reason"])] if rule.get("reason") else []
            fields += [("condition", item) for item in rule["conditions"]]
            fields += [("exception", item) for item in rule["exclusions"]]
            best = None
            for name, text in fields:
                if not text:
                    continue
                scores = overlap_scores(needle, grams, text)
                if looks_duplicate(scores, relaxed=True) and (
                    best is None or scores["similarity"] > best[0]
                ):
                    best = (scores["similarity"], scores["coverage"], name)
            if best:
                candidates.append(
                    {
                        "similarity": round(best[0], 3),
                        "query_coverage": round(best[1], 3),
                        "matched_in": best[2],
                        **rule_card(rule),
                    }
                )
    # 第三遍看"专指词"：换过说法的提案整句不像，但常和某条判断共享同一个
    # 具体东西（配置项、包名、数字、少见的双字词）。库里少见的词才算数。
    scoped = [
        rule
        for rule in state["rules"]
        if rule["status"] == "active"
        and (rule["scope"], rule.get("project_id")) == (event["scope"], project_id)
    ]
    frequency = term_frequency(scoped)
    known = {item["id"] for item in candidates}
    for rule in scoped:
        if rule["id"] in known:
            continue
        strong, soft, hits = anchor_hits(needle, rule, frequency)
        scores = overlap_scores(needle, grams, rule["statement"])
        # 英文/数字专指词对得上就够（`linkcheck`、`78`、`registry.db`）；中文双字要两条，
        # 而且整句得沾一点边。中文双字撞车最凶：演示库里「数据 / 时间」「协议 / 模板」
        # 这种同主题不同结论，曾经在相似度 0.03 上被单独开红，那是误红不是发现。
        if strong < 1 and not (soft >= 2 and scores["similarity"] >= 0.12):
            continue
        # 只靠一个词、整句又几乎不像时，这条红是"值得人看一眼"而不是"一定冲突"。
        # 判它红仍然是对的（漏判是静默的，误红是可见的），但输出要说清依据只有
        # 一个词，人才知道两秒内怎么判、怎么把它消掉。
        weak = len(hits) <= 1 and scores["similarity"] < WEAK_ANCHOR_SIM
        candidates.append(
            {
                "similarity": round(scores["similarity"], 3),
                "query_coverage": round(scores["coverage"], 3),
                "matched_in": "anchors",
                "anchors": hits,
                "weak_match": weak,
                **rule_card(rule),
            }
        )
    candidates.sort(key=lambda item: (-bool(item.get("anchors")), -item["similarity"], item["id"]))
    return {
        "revision": state["revision"],
        "candidates": candidates[:limit],
        "collection_focus": collection_focus(events, project_id),
        "next_action": "review_existing" if candidates else "record_new_evidence",
        "must_preserve_feedback": True,
    }


def pending_rules(
    state: dict, text: str, scope: str, project_id: str | None, limit: int = 3
) -> list[dict]:
    """同一范围里「像同一件事、但不在拦」的判断：候选 / 已被取代 / 已撤下。

    为什么不拦是对的：这些判断本来就不进默认建议（生成出来的 data/index.md 第一句
    就写着「候选和历史不进入默认建议」）。可 gate 的结论句只有两种，「没命中」和
    「命中了但还没生效」长得一模一样——前者的下一步是写一条新证据，后者是去确认
    那条已有判断的口径，指错方向就白改一遍。

    所以这份名单只回答一件事：它是不是已经像同一件事、只是还没在拦。
    不参与 next_action、不参与退出码，也绝不把候选算进 rows。
    """
    needle = terms(text)
    grams = spelling_grams(text)
    same_scope = lambda rule: (rule["scope"], rule.get("project_id")) == (scope, project_id)  # noqa: E731
    active = [rule for rule in state["rules"] if rule["status"] == "active" and same_scope(rule)]
    frequency = term_frequency(active)
    rows = []
    for rule in state["rules"]:
        if rule["status"] == "active" or not same_scope(rule):
            continue
        scores = overlap_scores(needle, grams, rule["statement"])
        by_statement = looks_duplicate(scores, relaxed=True)
        strong, soft, hits = anchor_hits(needle, rule, frequency)
        # 门槛比 active 那条高：这份名单不改判定，误报只会教人以后不看这一行。
        # 只认「整句像」、明确的专指词（英文/数字/包名），或两个词都在且整句沾边较多。
        by_anchor = strong >= 1
        by_text = (by_statement or soft >= 2) and scores["similarity"] >= PENDING_SIM
        if not (by_text or by_anchor):
            continue
        rows.append(
            {
                "id": rule["id"],
                "status": rule["status"],
                "statement": rule["statement"],
                "similarity": round(scores["similarity"], 3),
                "matched_in": "statement" if by_text else "anchors",
                "anchors": hits if by_anchor and not by_text else [],
            }
        )
    rows.sort(key=lambda item: (-item["similarity"], item["id"]))
    return rows[:limit]


class StoreCheckError(ValueError):
    """自检发现的问题里，能自己动手修的那类：带一句可粘的下一步。

    为啥要带：`check` 的四行表末尾本来会写"下一步"，但以前所有库错都落到同一句
    "修 data/state.json 或从备份覆盖"，索引落后这种重生成一下就好的事也被指去改状态文件，
    照着做反而更糟。
    """

    def __init__(self, message: str, next_step: str):
        super().__init__(message)
        self.next_step = next_step


STATE_HELP = (
    "数据没动。最近的备份在 data/backups/：挑一份覆盖回 data/state.json 就能回到写坏之前；"
    "能按事件重放的库，用 intent check --repair 重建规则（会先备份）。"
)


def state_error(message: str, help_text: str = STATE_HELP) -> "StoreCheckError":
    """库里的数据自相矛盾时：第一句说哪一块、值是什么，第二行给自救办法。

    为啥要带：这段被 load_state 调用，check 会把 next_step 抽出来单独显示；
    以前只回一句 "projects must be an object"，人不知道是哪个文件哪一栏，
    也不知道该改还是该从备份覆盖。
    """
    return StoreCheckError(
        f"{message}\n/ {help_text}" if help_text else message, help_text
    )


def revision_conflict_message(
    current: int, expected: int, retry: str, *, event_in_inbox: bool | None = True
) -> str:
    """版本对不上时，说清库里是多少、手上是多少、下一步敲什么。

    `event_in_inbox=False` 用在「这个事件压根不在收件箱」的时候（#134 复测指出）：
    那时原句「事件还留在 inbox 里，不用重敲内容」是假的——先把事件补齐才谈得上
    重试，照着那句只是想再撞同一道门。

    `event_in_inbox=None` 用在「这条命令根本不碰收件箱」的时候（#138 指出，`project`
    与要新写事件的 `learn`）：inbox 里一个文件都没有，谈「还留在 inbox 里」是假的，
    说「事件补齐之后再重试」也不对——这两条命令本来就不要求先 `record`。那时该说的是
    参数还在你手上，核对最新 revision 之后原样再敲一次。

    方向也要分（第 98 轮自理）：原句只说「中间有人写过」，那只在「手上的号比库里旧」
    （expected < current）时成立。号给大了（expected > current）时库里还没写过这一版，
    没人抢在中间写，也不存在要覆盖谁——那句会把人的注意力引去查「谁改了我的库」。
    """
    if event_in_inbox is None:
        kept = "你那一步没落库，参数还在你手上：核对最新 revision 之后原样再敲一次。"
    elif event_in_inbox:
        kept = "你那一步没落库，事件还留在 inbox 里，不用重敲内容。"
    else:
        kept = "你那一步没落库；事件补齐之后再重试才作数。"
    if expected > current:
        cause = (
            "库里还没写过这一版——你带的号比库里新，多半是从另一个库/另一台机器"
            "抄来的、--root 指到了别的库，或者数字敲大了"
        )
        why = "这不是错，也不是有人抢着写：" + kept
    else:
        cause = "中间有人写过（另一次 learn/project、另一个终端、或 check --repair）"
        why = "这是防覆盖，不是错：" + kept
    return (
        f"库的 revision 已经是 {current}，你这次带的是 {expected}：{cause}，版本号没对上。\n"
        f"/ {why}\n"
        f"/ 下一步：{retry}"
    )


def numbered_problems(lead: str, problems: list[str]) -> str:
    """同一门槛上有多件事说错时，按 ①②③ 排在一条报错里，让人一趟改完。

    为啥要抽出来：`learn` 与 `apply` 都会撞到「好几件事同时不对」，
    分开各写一遍编号排版，迟早两边不一致（一条用①、一条用1.）。
    """
    numbered = "\n".join(
        "  " + "①②③④⑤"[index - 1] + text.replace("\n", "\n    ")
        for index, text in enumerate(problems, 1)
    )
    return lead + "\n" + numbered


def inbox_event_ids(root: Path, applied: set[str] | None = None) -> list[str]:
    """收件箱里还等着 apply 的事件 id：`apply` 找不到 id 时点名用，省得人去猜抄错哪个字。

    `applied` 传进来就滤掉已应用的：收件箱里的文件 apply 之后不会删，
    连「已经应用过的」一起点名，人会拿着一个再 apply 一遍、只换来 already_applied。
    """
    inbox = safe_path(root, root / "data/inbox")
    if not inbox.is_dir():
        return []
    ids = sorted(path.stem for path in inbox.glob("*.json"))
    if applied is None:
        return ids
    return [item for item in ids if item not in applied]


def missing_event_message(event_id: str, known: list[str]) -> str:
    """`apply --event` 指了一个收件箱里没有的 id：说清给的是哪个、现有的是哪些、下一步敲什么。

    为啥要有这句：`apply` 原先直接去读 `data/inbox/<id>.json`，读不到就落进
    「找不到这个文件：D:\\…\\data\\inbox\\xxx.json 确认路径写对了；库还没建的话，
    先跑一次 intent init」——人给的是 id 不是路径，库也就建好了，这两条都指错方向。
    """
    head = (
        f"收件箱里没有事件「{event_id}」：apply 只认已经收进收件箱的事件 id，"
        "不按文件路径找，也不会替你新建。"
    )
    if known:
        shown = "、".join(f"「{item}」" for item in known[:3])
        more = f" 等 {len(known)} 个" if len(known) > 3 else ""
        tail = f"\n  现在还没 apply 的有：{shown}{more}"
    else:
        tail = "\n  现在没有等着 apply 的事件（收件箱是空的，或里面的都已经应用过）"
    return (
        head + tail
        + "\n  收一份：`intent record --input <事件 JSON>`（模板：`intent record --example`），"
        "命令会把 event_id 打出来，再拿它 apply"
    )


def filename_mismatch_message(filename: str, inside: object, want: str) -> str:
    """事件文件名与里面写的 event_id 对不上：报出两边真值，给两条改法。"""
    return (
        f"事件文件名和里面的 event_id 对不上：文件叫「{filename}」，"
        f"里面写的是 {inside!r}，按文件名该是「{want}」。\n"
        "/ 文件名去掉 .json 就是 event_id，两边必须一模一样；对不上时我分不清该信哪边，索性不写。\n"
        f"/ 改法（挑一条）：把文件名改成「{want}.json」；或把 JSON 里的 \"event_id\" 改成「{want}」。"
    )



def missing_item_message(
    state: dict, events: list[dict], item_id: str, project_id: str | None
) -> str:
    """按 --id 找不到时，说清是哪个 id、库里现有哪些、下一步敲什么。"""
    known: dict[str, dict] = {}
    for rule in state.get("rules", []):
        known.setdefault(rule["id"], rule)
    for event in events:
        known.setdefault(event["event_id"], event)
    item = known.get(item_id)
    if item is not None:
        owner = item.get("project_id")
        what = "判断" if item.get("statement") else "记录"
        if owner:
            return (
                f"id「{item_id}」是项目「{owner}」下的{what}，不在你说的「{project_id or '全局'}」里。\n"
                f"  按它自己的项目看：`intent show --id {item_id} --project {owner}`\n"
                f"  不带 --project 看全部：`intent show --id {item_id}`"
            )
        return (
            f"id「{item_id}」是全局的{what}，不在你说的「{project_id}」里。\n"
            f"  不带 --project 就能看：`intent show --id {item_id}`"
        )
    rules = state.get("rules", [])
    if not rules and not events:
        return (
            f"库里没有 id「{item_id}」：这个库还没记过任何东西。\n"
            "  先记一条：`intent record --input <事件.json>`；"
            "不知道模板长什么样，`intent record --example` 会打一份填满的（只读，不写库）。\n"
            "  想先看整套示例：`intent demo`（灌进临时库，不动你自己的库）。"
        )
    listed = []
    for known_id, record in known.items():
        statement = record.get("statement")
        if statement:
            short = statement if len(statement) <= 16 else statement[:16] + "…"
            listed.append(f"{known_id}（规则：{short}）")
        else:
            listed.append(f"{known_id}（记录）")
        if len(listed) >= 8:
            break
    return (
        f"库里没有 id「{item_id}」。现有的是：\n  "
        + "\n  ".join(listed)
        + "\n  要按关键词找：`intent search --query <关键词>`"
    )


def show_items(
    state: dict, events: list[dict], ids: list[str], project_id: str | None
) -> dict:
    """按 ID 展开来源；历史规则返回当前状态，避免误将旧原文视为有效判断。"""
    if project_id and project_id not in state["projects"]:
        raise ValueError(unknown_project_message(state, project_id))
    items = {event["event_id"]: event for event in events}
    items.update({rule["id"]: rule for rule in state["rules"]})
    selected = []
    for item_id in ids:
        require_id(item_id, "item ID")
        item = items.get(item_id)
        if item is None or (
            item["scope"] == "project" and item.get("project_id") != project_id
        ):
            raise ValueError(missing_item_message(state, events, item_id, project_id))
        selected.append(deepcopy(item))
    return {"revision": state["revision"], "items": selected}


def outside_library_message(root: Path, path: Path) -> str:
    """同一件事只有一种说法：路径跑到库外，无论从哪一道检查发现。

    两道检查分开写的时候，第二道（`..` 解析后才越界）漏接过 ValueError，
    于是 `export --output ../x.md` 漏出 Python 的
    `'…\\lib\\..\\escape.md' is not in the subpath of '…\\lib'`——
    两重转义加一句英文，看不出该改成 exports/ 下。
    """
    return f"这个路径在库目录之外：{path}（库是 {root}）\n  库只读写自己目录里的文件。"


def safe_path(root: Path, path: Path) -> Path:
    """限制内部访问于技能根目录，并拒绝符号链接/Windows 重解析路径。"""
    try:
        relative = path.absolute().relative_to(root)
    except ValueError as error:
        # 原来直接把 Python 的 relative_to 说法丢出去：
        # `'/tmp/x.zip' is not in the subpath of '/tmp/p80'`。
        raise ValueError(outside_library_message(root, path)) from error
    current = root
    for part in relative.parts:
        current = current / part
        if current.exists() or current.is_symlink():
            attributes = current.lstat()
            if current.is_symlink() or (
                getattr(attributes, "st_file_attributes", 0)
                & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
            ):
                raise ValueError(
                    f"这个路径是符号链接（或 Windows 重解析点），库只认真实文件：{current}\n"
                    "  换成真实的文件/目录，别用链接指过去。"
                )
    # macOS 的 /var 是指向 /private/var 的符号链接：根与目标都解析后再比，
    # 否则临时目录里建的库一律被判成「越界」。
    try:
        path.resolve().relative_to(root.resolve())
    except ValueError as error:
        # `..` 在第一道检查眼里还在库内（absolute() 不折叠），解析完才越界。
        raise ValueError(outside_library_message(root, path)) from error
    return path


def lock_holder(lock: Path) -> str:
    """锁文件里就写着谁占着、从什么时候开始；读不出来也说清楚，别让人去猜。"""
    try:
        lines = lock.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return "（读不出里面的内容）"
    fields = {}
    for line in lines:
        key, separator, value = line.partition("=")
        if separator and key.strip() and value.strip():
            fields[key.strip()] = value.strip()
    if "pid" in fields and "time" in fields:
        return f"，里面写着 pid={fields['pid']}、开始于 {fields['time']}"
    if fields:
        return "，里面写着 " + "、".join(f"{key}={value}" for key, value in fields.items())
    return "（里面没有写谁占着）"


def lock_pid(lock: Path) -> int | None:
    """锁文件里记的那个 pid；读不出来就别乱猜。"""
    try:
        lines = lock.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    for line in lines:
        key, separator, value = line.partition("=")
        if separator and key.strip() == "pid" and value.strip().isdigit():
            return int(value.strip())
    return None


def pid_is_running(pid: int) -> bool | None:
    """这个 pid 在本机还在不在；判不了就返回 None，别让人以为已经查过了。

    只送信号 0（不真发信号）。pid<=0 一律不送：0 打到的是整个进程组、-1 打到的是
    所有进程。Windows 上 os.kill 的语义不同，这条路不判。
    """
    if pid <= 0 or os.name == "nt":
        return None
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return None
    return True


def lock_owner_note(lock: Path) -> str:
    """把「那个 pid 还在不在」的结论直接说出来，别让读的人自己去翻进程列表。"""
    pid = lock_pid(lock)
    if pid is None:
        return ""
    running = pid_is_running(pid)
    if running is False:
        return (
            f"  这个 pid（{pid}）在本机已经没有了：基本是上次写到一半被打断留下的，"
            "删掉这个锁文件再重试就行。\n"
        )
    if running is True:
        return f"  这个 pid（{pid}）在本机还在跑：先等一下，别删。\n"
    return ""


def locked_message(lock: Path) -> str:
    """崩溃留下的锁会挡住之后每一次写入；把是哪把锁、谁占的、该不该删一次说完。

    0.7.36 只有 `Data is locked; check the writer before removing a stale lock`
    这一句：不说锁文件在哪、谁占着、从什么时候开始，人只有两条错路——一直等下去，
    或者直接把锁删了、正好撞上另一个进程在写（库可能是半份的）。锁本身不自动清是
    故意的，所以更要让人敢判断它是不是残留。
    """
    # 第一句保持原样：它已经是用例与脚本认的稳定标识，换了等于悄悄改契约。
    return (
        "Data is locked; check the writer before removing a stale lock\n"
        f"  锁文件 data/.write.lock 还在{lock_holder(lock)}。\n"
        + lock_owner_note(lock)
        + "  它写完了会自己删掉这个文件，正常情况等一下再跑就行。\n"
        "  如果那是上次中断留下的（比如那个 pid 已经不在了、或者时间过去很久），"
        "删掉这个锁文件再重试；不确定就先别删——正撞上别人在写，库可能是半份的。"
    )


def lock_holds_pid(lock: Path, pid: int) -> bool:
    """这把锁里写的是不是 `pid` 占的。

    认自己那把锁只看写在文件里的 pid，不看 inode：删掉再建时 Windows 会把文件号
    回收给下一个文件，靠 inode 认领会把别人那把当成自己的删掉。
    """
    try:
        text = lock.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return any(line.strip() == f"pid={pid}" for line in text.splitlines())


def release_lock(lock: Path, pid: int | None = None) -> None:
    """收尾只删自己那把锁：被外部删掉不算失败，被换成别人那把就不动。

    0.7.37 这里是一句裸 `lock.unlink()`，而 `locked_message` 教人的正是「删掉这个
    锁文件再重试」：人按提示手动删、编辑器或清理工具顺手删、另一次运行把残留锁
    清掉，都会让收尾抛 FileNotFoundError。那时正文多半已经写进库了——命令报失败、
    库里其实写成了，人再跑一次就记两条；正文自己出错时，原错误也会被这句顶掉，
    真正的原因（比如缺 quote）连影子都没有。锁是互斥用的，不是自己的不能替人解开。
    """
    pid = os.getpid() if pid is None else pid
    if lock.exists() and not lock_holds_pid(lock, pid):
        return
    try:
        lock.unlink()
    except FileNotFoundError:
        pass


@contextmanager
def write_lock(root: Path):
    """快速失败的本机写锁；崩溃锁不自动删除，以免误破坏活动写入。"""
    data = safe_path(root, root / "data")
    data.mkdir(exist_ok=True)
    lock = safe_path(root, data / ".write.lock")
    try:
        descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as error:
        raise ValueError(locked_message(lock)) from error
    identity = os.getpid()
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(f"pid={identity}\ntime={timestamp()}\n")
        yield
    finally:
        release_lock(lock, identity)


def atomic_write(path: Path, content: bytes) -> None:
    descriptor, temporary = tempfile.mkstemp(prefix=".intent-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def publish_new(path: Path, content: bytes) -> None:
    """完整写入后独占发布；中断时最多遗留隐藏临时文件，不暴露半份事件。"""
    descriptor, temporary = tempfile.mkstemp(prefix=".intent-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def require_state_path(root: Path) -> Path:
    """库还没建的时候，说人话，别把 Errno 2 和转义过的路径丢给人。

    `brief` / `search` / `assets` / `index` 一装完就可能被先跑一遍，那时 `data/state.json`
    还不存在。原来的输出是 `{"error": "[Errno 2] No such file or directory: 'D:\\\\…\\\\state.json'}"`，
    两重转义加一个 errno，看不出「先 init 一下」这件事。
    """
    path = safe_path(root, root / "data/state.json")
    if not path.exists():
        raise ValueError(
            f"这个库还没建：{root}（找的是 {path}）。\n"
            "  先跑一次 intent init，再回来。"
        )
    return path


ROOT_HINT = (
    "  库是一整个目录（data/state.json 都在里面），得找一个能建、也能写的位置。"
    "换一个路径给 --root；在客户端里配着的，改那个客户端里的 INTENT_HOME"
    "（它和 --root 说的是同一个库）。"
)


def blocking_file(path: Path) -> Path | None:
    """路径上已经存在、却不是目录的那一级；都没有就返回 None。

    `mkdir(parents=True)` 撞上「某一级是文件」时，Linux 报 ENOTDIR、Windows 报 EEXIST，
    同一件事两个平台两句话，所以先自己走一遍上级。
    """
    for candidate in [path, *path.parents]:
        if candidate.exists() and not candidate.is_dir():
            return candidate
    return None


def root_reason(error: OSError) -> str:
    """建目录失败的原因是哪一类，用人话说。"""
    # EPERM / EACCES / EROFS 是一件事：系统不让在这写。ENOSPC 是磁盘满。
    if error.errno in (1, 13, 30):
        return "系统没让写"
    if error.errno == 28:
        return "磁盘满了"
    if error.errno == 20:
        return "路径里有一级是文件，不是目录"
    return "目录没建成"


def ensure_root(path: Path) -> Path:
    """把 `--root` 指到的位置准备成库目录；建不成时说清是哪一类、该换成什么。

    `--root` 指到一个已经存在的文件时，原来是把 `FileExistsError` 整个抛出去：
    一屏 Python 回溯，连「它指的是个文件」都看不出来，也没说下一步该干嘛。
    只读目录、父目录是文件、磁盘满，都是同一类失败，都能说成人话。
    """
    if path.exists() and not path.is_dir():
        raise ValueError(
            f"建不了库目录：--root 指的 {path} 已经是个文件，不是目录。\n"
            f"{ROOT_HINT}"
        )
    blocking = blocking_file(path)
    if blocking is not None:
        raise ValueError(
            f"建不了库目录：{path}\n"
            f"  路径里的 {blocking} 是个文件，不是目录（那一截本该是目录）。\n"
            f"{ROOT_HINT}"
        )
    try:
        path.mkdir(parents=True, exist_ok=True)
        return path.resolve(strict=True)
    except OSError as error:
        raise ValueError(
            f"建不了库目录：{path}\n"
            f"  {root_reason(error)}（{error.strerror or error}）。\n"
            f"{ROOT_HINT}"
        ) from error


def load_state(root: Path) -> dict:
    state = read_json(require_state_path(root))
    validate_state(state)
    return state


WRITE_HINT = (
    "写入默认是关的（这是产品设计，不是装坏了），没开之前什么都不替你写。\n"
    "  要开就你本人给出两样东西：来源和原话——这两样代填等于替你拍板。\n"
    "  init 用的是哪个库，这条也得在同一个库上跑。"
)

# 人在终端里第一次 init 时看到的那句：库建好了但写入是关着的，这一步不该靠猜。
INIT_WRITE_HINT = (
    "写入默认是关的（这是产品设计，不是装坏了）。\n"
    "  要打开，得你本人给出两样东西：来源和你的原话。例如：\n"
    '  intent authorize --source "2026-12-25 的对话" --quote "以后订单列表就按 50 条"'
)


def authorize(root: Path) -> None:
    authorization = read_json(safe_path(root, root / "data/authorization.json"))
    if authorization.get("enabled") is not True:
        raise ValueError(f"{WRITE_HINT}\n  例如：\n  {authorize_command()}")
    require_text(authorization.get("source"), "authorization.source")
    require_text(authorization.get("quote"), "authorization.quote")


def set_authorization(root: Path, source: str | None, quote: str | None) -> dict:
    """打开写入授权：来源和原话缺一不可，其余字段原样保留。"""
    # 缺参数时报出的是两个 flag，不是内部字段名——第一次用的人只看得懂前者。
    missing = [
        flag
        for flag, value in (("--source", source), ("--quote", quote))
        if not (value or "").strip()
    ]
    if missing:
        raise ValueError(
            f"授权缺 {'、'.join(missing)}：这两样得一起给，缺一样写入就不开（这是产品红线，不代填）。\n"
            "  --source 说这话从哪来，--quote 是本人当时说的那句原话。\n"
            "  能直接抄的一条：\n"
            f"  {authorize_command()}"
        )
    data = safe_path(root, root / "data")
    data.mkdir(parents=True, exist_ok=True)
    path = safe_path(root, data / "authorization.json")
    with write_lock(root):
        try:
            current = read_json(path)
        except (OSError, ValueError):
            current = {}
        record = {**current, "enabled": True, "source": source, "quote": quote}
        atomic_write(path, json_bytes(record))
    return record


def clear_authorization(root: Path) -> dict:
    """关掉写入授权，source 和 quote 留着，说明它曾经被谁授权过。"""
    data = safe_path(root, root / "data")
    data.mkdir(parents=True, exist_ok=True)
    path = safe_path(root, data / "authorization.json")
    with write_lock(root):
        try:
            current = read_json(path)
        except (OSError, ValueError):
            current = {}
        record = {**current, "enabled": False}
        atomic_write(path, json_bytes(record))
    return record


def render_index(state: dict) -> str:
    lines = [
        "# 个人判断索引",
        "",
        f"资料版本 revision: {state['revision']}",
        "",
        "由 CLI 生成；state.json 为权威状态。仅显示有效判断的标题，使用前读取条件、例外与来源。",
        "候选和历史不进入默认建议；项目不明时仅使用适用的 global 判断。",
        "",
    ]
    for rule in state["rules"]:
        if rule["status"] == "active":
            scope = rule.get("project_id") or "global"
            statement = rule["statement"].replace("\n", " ")
            lines.append(f"- {rule['id']} [{scope}] {statement}")
    lines.extend(["", "## 项目", ""])
    for project_id, project in state["projects"].items():
        lines.append(f"- {project_id}: {project['name']}")
    return "\n".join(lines) + "\n"


def save_index(root: Path, state: dict) -> None:
    atomic_write(
        safe_path(root, root / "data/index.md"), render_index(state).encode("utf-8")
    )


def commit_state(root: Path, state: dict) -> None:
    atomic_write(safe_path(root, root / "data/state.json"), json_bytes(state))
    try:
        save_index(root, state)
    except OSError as error:
        # 这句的关键信息是「判断已经保住」——先说这句，人才能判断要不要重来。
        # 原来是一句英文（State committed; rebuild index …），看着像整件事失败了。
        print(
            f"判断已经写进库了（不会丢），只是目录 data/index.md 没更新成功：{error}\n"
            f"  目录只是给人看的清单，跑一次 intent index 就能补上："
            f"intent index --root {root}",
            file=sys.stderr,
        )


def initialize(root: Path) -> dict:
    with write_lock(root):
        path = safe_path(root, root / "data/state.json")
        if not path.exists():
            atomic_write(path, json_bytes(empty_state()))
        state = load_state(root)
        authorization = safe_path(root, root / "data/authorization.json")
        if not authorization.exists():
            atomic_write(
                authorization, json_bytes({"enabled": False, "source": "", "quote": ""})
            )
        safe_path(root, root / "data/inbox").mkdir(exist_ok=True)
        save_index(root, state)
        return state


RULE_FILES = ("AGENTS.md", "CLAUDE.md", "AGENTS.override.md", ".cursorrules")


def slugify(text: str) -> str:
    """目录名变项目 id：小写、非字母数字折成连字符，空则退回 this-repo。"""
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:96]
    return slug or "this-repo"


def project_command(name: str, here: Path | str) -> str:
    """登记仓库那条命令，逐字可跑：id 从名字推、版本号自己读，人只出 --intent 那句。

    `--intent` 是本人对"这个仓库在做什么"的一句话，只能他来写，所以留着；
    其余参数都不该让人猜。
    """
    slug = slugify(name)
    return (
        f'intent project --name "{name}" --id {slug} '
        f'--intent "这个仓库在做什么" --workspace "{here}"'
    )


def writes_enabled(root: Path) -> bool:
    """写入授权开没开。没开时「登记项目」那条命令当场就死，不该先递它。"""
    path = root / "data/authorization.json"
    if not path.exists():
        return False
    try:
        return read_json(path).get("enabled") is True
    except (OSError, ValueError):
        # 授权文件坏了等同于关着：宁可多让人点一次头，也不替他开。
        return False


def authorize_command() -> str:
    """开写入那条命令，同样逐字可跑，只留两处必须由人给的东西。"""
    return 'intent authorize --source "<来源：哪次对话或哪份文件>" --quote "<你的原话>"'


def first_run_hint(cwd: Path) -> str | None:
    """init 之后最该做的两步，把占位符填成真名。

    空库对人是没法用的：`check` 会停在"没登记项目"那一行，而项目要人点头才写得进去
    （写入授权是产品红线，不能替人开）。所以这里只把命令备好，名字用目录名，
    不让他去猜 PROJECT 该填什么。
    """
    name = cwd.resolve().name or "this-repo"
    lines = [
        "下一步（都在这个目录里跑）：",
        "  # 1) 先按上面那条打开写入授权",
        "  # 2) 登记这个仓库，--intent 换成你自己的一句话",
        f"  {project_command(name, cwd)}",
    ]
    found = [name for name in RULE_FILES if (cwd / name).is_file()]
    if (cwd / ".cursor" / "rules").is_dir():
        found.append(".cursor/rules")
    if found:
        lines.append(
            f"  intent import scan --from {found[0]} --project {slugify(name)}"
            " --out import-candidates.json"
            "   # 扫已有规矩（只读，改完候选再 apply 才入库）"
        )
    return "\n".join(lines) + "\n"


def record(root: Path, event: dict) -> dict:
    # record 只有 --input 一个入口，缺栏要点 JSON 里的栏名而不是命令行旗标。
    validate_event(event, json_from="record")
    saved = {
        **deepcopy(event),
        "event_id": f"e-{uuid.uuid4()}",
        "recorded_at": timestamp(),
    }
    with write_lock(root):
        authorize(root)
        load_state(root)
        inbox = safe_path(root, root / "data/inbox")
        inbox.mkdir(exist_ok=True)
        path = safe_path(root, inbox / f"{saved['event_id']}.json")
        publish_new(path, json_bytes(saved))
    return saved


def apply(root: Path, event_id: str, expected_revision: int) -> dict:
    require_id(event_id, "event ID")
    with write_lock(root):
        authorize(root)
        state = load_state(root)
        if event_id in state["applied_events"]:
            return {"revision": state["revision"], "already_applied": True}
        path = safe_path(root, root / "data/inbox" / f"{event_id}.json")
        event_present = path.exists()
        problems: list[str] = []
        if not event_present:
            # 先看事件在不在：库里没有这个 id 时，版本那句「你那一步没落库，事件还留在
            # inbox 里，不用重敲内容」就是假的（压根没有这个事件）。
            problems.append(missing_event_message(
                event_id, inbox_event_ids(root, set(state["applied_events"]))
            ))
        if state["revision"] != expected_revision:
            if event_present:
                retry = (
                    "重跑 intent brief 看最新 revision，"
                    "再带新的 --expected-revision 重做这次 apply"
                )
            else:
                retry = (
                    "先按①把事件收进收件箱（或把 id 改对），再重跑 intent brief 看最新 revision，"
                    "带新的 --expected-revision 重做这次 apply"
                )
            problems.append(revision_conflict_message(
                state["revision"], expected_revision, retry,
                event_in_inbox=event_present,
            ))
        if len(problems) == 1:
            raise ValueError(problems[0])
        if problems:
            # id 抄错和版本过时同时撞上时一次说全：改对 id 之后还得再撞一次版本，等于两轮。
            raise ValueError(numbered_problems(
                f"apply 这一步现在有 {len(problems)} 件事要说清，一次说全：", problems
            ))
        event = read_json(path)
        if event.get("event_id") != event_id:
            raise ValueError(filename_mismatch_message(event_id + ".json", event.get("event_id"), event_id))
        validate_feedback_sources(root, event)
        planned = plan_event(state, event, library=f"data/inbox/{event_id}.json")
        commit_state(root, planned)
        return {"revision": planned["revision"], "already_applied": False}


def importer_tools():
    """按技能自身路径加载导入解析器，支持迁移目录与按文件加载的测试入口。"""
    spec = importlib.util.spec_from_file_location(
        "personal_intent_importer", Path(__file__).with_name("importer.py")
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def scan_skip_reason(reason: str) -> str:
    """跳过原因说成人话；`too_large` 这种内部串直接印出去等于没说。"""
    if reason == "too_large":
        return "超过单文件上限"
    if reason == "unsupported_suffix":
        return "这类文件不读，只读 .md/.mdc/.txt"
    return reason


def scan_skip_note(result: dict) -> str:
    """扫描里没读到的部分单独说一句：路径没找到、文件被跳过，都要点名。"""
    parts = []
    if result.get("missing"):
        parts.append("没找到：" + "、".join(result["missing"]))
    skipped = [
        f"{item['path']}（{scan_skip_reason(item['skipped'])}）"
        for item in result.get("files", [])
        if item.get("skipped")
    ]
    if skipped:
        parts.append("没扫成：" + "、".join(skipped))
    return "；".join(parts) + "。" if parts else ""


def scan_empty_advice(tools, sources: list[Path], result: dict) -> str:
    """一条候选都没有时，说清到底卡在哪一步。

    把「文件没找到」「目录里没有可扫的文件名」「文件被跳过」混成一句
    「没认出可沉淀的句子」，人就会照那句话去改写自己的规则文件——改一百遍
    也不会变绿，因为那几份文件从头到尾没被读过。
    """
    where = "、".join(str(path) for path in sources[:3])
    files = result.get("files", [])
    scanned = [item for item in files if "candidates" in item]
    if not files:
        if result.get("missing"):
            return (
                f"这些路径没找到：{'、'.join(result['missing'])}。相对路径按当前目录算，"
                "确认真实位置再扫；--from 也可以直接给一个文件或一个目录。"
            )
        names = "、".join(tools.DEFAULT_NAMES)
        dirs = "、".join(tools.DEFAULT_DIRS)
        return (
            f"没找到能扫的规则文件：{where} 里只认 {names} 这几个文件名，"
            f"以及 {dirs} 目录下的 .md/.mdc/.txt。"
            "用 --from 指定具体文件，或把规则放进上面这些文件名之一。"
        )
    if not scanned:
        detail = "、".join(
            f"{item['path']}（{scan_skip_reason(item['skipped'])}）"
            for item in files
            if item.get("skipped")
        )
        if all(item.get("skipped") == "unsupported_suffix" for item in files):
            # 一份都没读：再说「拆小超限的文件」就是把人支去干没用的事，
            # 该说的是这类文件本工具不读、规矩要挪到能读的那种文件里。
            return (
                f"这些文件都不在能读的类型里：{detail}。把规矩放进 .md/.mdc/.txt"
                "（或 CLAUDE.md、AGENTS.md 这类约定文件），或用 intent record --input "
                "手写一条。"
            )
        return (
            f"这些文件一个都没扫成：{detail}。拆小超限的文件再扫，"
            "或直接 intent record --input 手写一条。"
        )
    note = scan_skip_note(result)
    return (
        "这次没认出可沉淀的句子：扫描只认明确的规则表述"
        "（如「以后…」「一律…」「不要…」），说明文和清单不算。"
        "换一份文件用 --from 重扫，或直接 intent record --input 手写一条。"
        + (f"（{note.rstrip('。')}）" if note else "")
    )


def import_scan(
    root: Path,
    sources: list[Path],
    project: str | None,
    out: Path | None = None,
) -> dict:
    """只读扫描旧规则文件：给候选判断和库内查重线索，不写库。

    先读库再扫描，是为了不把“库里没有”说成“没有重复”；库没建好就直接报错。
    给了 --out 才落一个候选文件——人在上面改 accept/reason，再 apply 进库。
    """
    tools = importer_tools()
    try:
        state = load_state(root)
    except (OSError, ValueError):
        # 空库时的原始 errno 会把 Windows 路径再转义一遍，读起来像程序坏了；
        # 这里说清缺的是什么、下一步做什么。
        raise ValueError(
            f"这个目录还没有判断库（{root}）：扫描要拿库里的判断查重。"
            "先 intent init 建库，或把 --root 指到你已经有的那个库。"
        ) from None
    project_id, scope_basis = scan_project(state, sources, project)
    scope = "project" if project_id else "global"
    result = tools.scan_paths(sources or [Path.cwd()], Path.cwd())
    active = [
        rule
        for rule in state["rules"]
        if rule["status"] == "active"
        and (rule["scope"], rule.get("project_id")) == (scope, project_id)
    ]
    for item in result["candidates"]:
        needle = terms(item["statement"])
        grams = spelling_grams(item["statement"])
        best = None
        for rule in active:
            scores = overlap_scores(needle, grams, rule["statement"])
            if looks_duplicate(scores) and (
                best is None or scores["similarity"] > best["similarity"]
            ):
                best = {
                    "id": rule["id"],
                    "statement": rule["statement"],
                    "similarity": round(scores["similarity"], 3),
                }
        item["duplicate_of"] = best
    result.update(
        {
            "scope": scope,
            "project_id": project_id,
            "revision": state["revision"],
            "candidates_count": len(result["candidates"]),
        }
    )
    advice = (
        "逐条决定 accept，并补 reason / conditions / exclusions；"
        "原文只有结论时这三项只能由人给，编出来的理由比没有理由更危险。"
    )
    if project_id and scope_basis:
        # 落点是人最容易被忽略的一步：扫完只看到一串句子，apply 之后才发现记到了全局。
        landing = f"这次扫到的句子会记到项目 {project_id}（按 {scope_basis} 认出来的）。"
    elif project_id:
        landing = f"这次扫到的句子会记到项目 {project_id}。"
    else:
        landing = (
            "这次扫到的句子会记到全局：扫到的文件不在任何已登记的工作区里，"
            "apply 后对所有项目都生效。"
        )
    if not result["candidates"]:
        # 一条都没认出来时说清卡在哪一步：文件没找到、目录里没有可扫的文件名、
        # 文件被跳过，都不等于「你的规则不算规矩」。没有可记的东西时不说落点，
        # 免得人以为已经记进去了。
        advice = scan_empty_advice(tools, sources or [Path.cwd()], result)
    else:
        # 有候选就把「这次会记到哪」放在最前：扫完只看到一串句子，
        # apply 之后才发现记到全局，是这一步最容易踩的坑。
        advice = landing + advice
        if result["missing"] or any(item.get("skipped") for item in result["files"]):
            advice = scan_skip_note(result) + advice
    if not result["candidates"]:
        # 一条都没认出来就没什么可改的：说清是文件里没有，也不必落一份空候选。
        result["next"] = advice
        return result
    if out is None:
        result["next"] = (
            f"{advice}要一份能直接改的文件就加 --out 候选.json 重跑（扫描本身不写库），"
            "然后 intent import apply --input 候选.json --expected-revision "
            f"{state['revision']}"
        )
    else:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(json_bytes(result | {"next": ""}))
        result["written_to"] = str(out)
        result["next"] = (
            f"{advice}改 {out} 里的 accept / reason，然后跑："
            f'intent import apply --input "{out}" --expected-revision {state["revision"]}'
        )
    return result


BOUNDARY_TEXT_FIELDS = (
    ("decision", "结论", "要写下你定下来的那句话"),
    ("condition", "适用条件", "要写这条结论在什么前提下成立"),
    ("exclusion", "例外", "要写清什么情况下不该套用这条结论"),
    ("reason", "理由", "要写为什么这么定"),
)


def require_boundary_fields(sample: dict) -> None:
    """边界样本缺项时，点名缺哪一项、中文叫什么、怎么补。

    这里不走通用 require_text：那只会回 `Missing non-empty text: exclusion`，
    拒了却没说缺什么、中文叫什么；而这条命令的卖点正是「缺哪项就报哪项，不代填」。
    """
    missing = [
        (key, label, what)
        for key, label, what in BOUNDARY_TEXT_FIELDS
        if not isinstance(sample.get(key), str) or not sample.get(key, "").strip()
    ]
    if not missing:
        return
    names = "、".join(f"「{label}」（{key}）" for key, label, _ in missing)
    asks = "；".join(f"「{label}」{what}" for _, label, what in missing)
    raise ValueError(
        f"这条边界样本缺{names}：{asks}。"
        "边界样本是「结论 + 适用条件 + 例外 + 理由 + 原话」，缺哪项就报哪项，不代填——"
        "空例外比没样本更坏。补上再跑一次：intent import boundary --input <文件>；"
        "七字段说明见 examples/boundaries/README.md。"
    )


def import_boundary(
    root: Path,
    sample: dict,
    expected_revision: int | None = None,
    project: str | None = None,
) -> dict:
    """把一条边界样本（examples/boundaries 的七字段）直接写进库。

    样本本来就是「结论 + 条件 + 例外 + 原因 + 原话」，正好是 learn 要的东西；
    所以这里不猜也不补，缺哪项就报哪项——空例外比没样本更坏。
    """
    require_boundary_fields(sample)
    state = load_state(root)
    project_id = resolve_project(state, project, None)
    scope = "project" if project_id else "global"
    revision = state["revision"] if expected_revision is None else expected_revision
    statement = sample["decision"]
    event = {
        "kind": "project-decision" if scope == "project" else "preference",
        "operation": "upsert",
        "scope": scope,
        "statement": statement,
        "reason": sample["reason"],
        "conditions": [sample["condition"]],
        "exclusions": [sample["exclusion"]],
        "source": {
            "type": "explicit_user",
            "reference": f"import:boundary:{sample.get('source') or 'unknown'}",
            "quote": sample.get("quote") or statement,
        },
        "status": "active",
    }
    if scope == "project":
        event["project_id"] = project_id
    outcome = learn(root, event, revision)
    return {
        "revision": outcome["revision"],
        "event_id": outcome["event_id"],
        "statement": statement,
        "already_applied": outcome["already_applied"],
        "scope": scope,
        "project_id": project_id,
        "next": (
            "这条已经能影响判断了。一句话验证：intent gate --text \"<要做的决定>\"，"
            "命中里会带着它的条件与例外。"
        ),
    }


def candidate_event(scope: str, project_id: object, item: dict) -> dict:
    """把一条候选折成 learn 吃的事件；不自作主张改字段。"""
    statement = item.get("statement")
    event = {
        "kind": "project-decision" if scope == "project" else "preference",
        "operation": "upsert",
        "scope": scope,
        "statement": statement,
        "reason": item.get("reason"),
        "conditions": item.get("conditions"),
        "exclusions": item.get("exclusions"),
        "source": {
            "type": "explicit_user",
            "reference": f"import:{item.get('source') or 'unknown'}",
            "quote": item.get("quote") or statement,
        },
        "status": item.get("status", "active"),
    }
    if scope == "project":
        event["project_id"] = project_id
    return event


def candidate_gaps(scope: str, project_id: object, item: dict) -> list[str]:
    """一条候选现在还不能入库的所有原因；一次说全，别让人补一项跑一遍。

    import apply 只收 --input 与 --expected-revision，没有 --when / --except /
    --statement 这些旗标：这些缺口一律点 JSON 栏名，不教人敲一条这命令没有的命令。
    """
    gaps: list[str] = []
    if not str(item.get("reason") or "").strip():
        gaps.append("reason 是空的——一句话说清这条为什么这么定，别拿结论本身当理由")
    if not item.get("conditions"):
        gaps.append(
            "conditions 是空列表（不是没填）——无条件规则也要写明适用范围，"
            '比如 "conditions": ["所有用户可见文案"]'
        )
    if not item.get("exclusions"):
        gaps.append(
            "exclusions 是空列表（不是没填）——写明什么情况下不该照这条做，"
            '比如 "exclusions": ["代码标识符、日志键名"]'
        )
    status = item.get("status", "active")
    if status not in STATUSES:
        gaps.append(
            f"status 是「{status}」：只认 active（已生效）或 candidate（候选，等本人确认）"
        )
    if gaps:
        # 上面这几项先说人话；说清了就先别让下面的通用校验再叠一遍同样的意思。
        return gaps
    # 逐条按 learn 的校验先跑一遍：批里第 2 条字段不对，第 1 条不该先进库。
    try:
        validate_event(
            candidate_event(scope, project_id, item), batch="import apply 的候选文件里"
        )
    except ValueError as error:
        return [str(error)]
    return gaps


def import_apply(root: Path, payload: dict, expected_revision: int) -> dict:
    """把已确认的候选逐条走 learn；有一条填不全就整批不动，不猜、不代填。"""
    if not isinstance(payload.get("candidates"), list):
        raise ValueError(
            "这份文件里没有 candidates 数组：apply 只吃 intent import scan 扫出来的候选表。"
            "先扫一份：intent import scan --from <目录或文件> --out 候选.json，"
            "把 accept / reason / conditions / exclusions 填好再 apply；"
            "导出文件（export 产的那份）和别的 json 都不能拿来 apply。"
        )
    scope = payload.get("scope", "global")
    if scope not in {"global", "project"}:
        raise ValueError(
            f"候选文件里的 scope 是「{scope}」：只认 global（全库）或 project（某个项目），"
            "改这一行再 apply。"
        )
    project_id = payload.get("project_id")
    accepted = [item for item in payload["candidates"] if item.get("accept") is True]
    incomplete: dict[tuple[str, ...], list[object]] = {}
    for position, item in enumerate(accepted, start=1):
        gaps = candidate_gaps(scope, project_id, item)
        if gaps:
            incomplete.setdefault(tuple(gaps), []).append(item.get("index", position))
    if incomplete:
        blocks: list[str] = []
        for gaps, indexes in incomplete.items():
            # 缺的东西一样的候选并成一行：三条同缺时不该把同一句解释印三遍。
            names = "、".join(str(index) for index in indexes)
            blocks.append(
                f"第 {names} 条\n" + "\n".join(f"  - {gap}" for gap in gaps)
            )
        raise ValueError(
            "这些候选还不能入库，整批没写（一条都没进去）：只填了结论的规矩会被照着"
            "当命令执行，所以入口一律拦住，不代填。\n"
            + "\n".join(blocks)
            + "\n改这一份候选文件再 apply；字段怎么填看一份实例：intent learn --example"
        )
    imported: list[dict] = []
    applied: list[dict] = []
    revision = expected_revision
    for position, item in enumerate(accepted, start=1):
        statement = item.get("statement")
        try:
            outcome = learn(root, candidate_event(scope, project_id, item), revision)
        except (OSError, ValueError) as error:
            # 上面的预检已经把可预见的缺项挡住了；到这里出错是写盘一类真意外，
            # 那就说清已经进去几条、还剩几条，别让人以为整批都白跑。
            done = len(imported) + len(applied)
            if done == 0:
                raise
            raise ValueError(
                f"第 {item.get('index', position)} 条没写进去：{error}\n"
                f"  它前面的 {done} 条已经入库，revision 现在是 {revision}。"
                "改好这一条再 apply：已经入库的同样内容会被认出来，不会重复记。"
            ) from error
        revision = outcome["revision"]
        row = {"event_id": outcome["event_id"], "statement": statement}
        (applied if outcome["already_applied"] else imported).append(row)
    return {
        "revision": revision,
        "imported": imported,
        "already_applied": applied,
        "skipped": len(payload["candidates"]) - len(accepted),
    }


def slugify_optional(text: str) -> str | None:
    """能折出 id 就给，全中文／全符号这类折不出来的返回 None。

    与 slugify 的区别只在"折不出来怎么办"：这里交回调用方决定，别静默用占位符。
    """
    slug = slugify(text)
    return None if slug == "this-repo" else slug


def project_id_from(name: str, workspaces: list[str] | None) -> str:
    """从名字折项目 id；名字折不出来就借仓库目录名。都不行就问人要。

    以前一律退回占位符 `this-repo`：中文名的仓库登记完，learn / brief 里全是
    this-repo，人会以为就是自己取的名。
    """
    slug = slugify_optional(name)
    if slug:
        return slug
    for workspace in workspaces or []:
        slug = slugify_optional(Path(workspace).name)
        if slug:
            return slug
    raise ValueError(
        f"项目 id 折不出来：名字「{name}」里没有能当 id 的字母或数字，"
        f"目录名（{'、'.join(workspaces or []) or '没绑目录'}）也一样。\n"
        "  直接指定一个：intent project --id <小写英文-id> "
        f'--name "{name}" --intent <这个项目要做什么> --workspace <目录>'
    )


def borrowed_id_conflict_message(project_id: str, existing: dict, name: str) -> str:
    """借来的 id 撞上已登记的另一个项目：说清两件事是同一件还是两件，别静默改名。

    真发生过：名字是中文、目录叫 `my-proj`，先登记「结算页」，再登记「库存」——两次都
    折成 `my-proj`，第二次把「结算页」改名成「库存」还回了个成功，库里只剩一个项目。
    """
    return (
        f"这个 id「{project_id}」是从目录名借来的（名字「{name}」里没有能当 id 的字母数字），"
        f"而它已经登记过另一个项目：名字「{existing.get('name') or '（空）'}」、"
        f"要做什么「{existing.get('intent') or '（空）'}」。\n"
        "  要是两个项目：给新的那个一个英文 id，别让它们共用一个——"
        f'intent project --id <小写英文-id> --name "{name}" --intent <这个项目要做什么> '
        "--workspace <目录>\n"
        f"  要是你想把原来那个改名叫「{name}」：明说 id 再跑一次，"
        f'intent project --id {project_id} --name "{name}" --intent <这个项目要做什么>'
        "（已存的判断不动，只改名字）"
    )


def workspace_entries(values: list[str]) -> tuple[list[str], list[str]]:
    """把 --workspace 逐项折成绝对路径，并把该说的话交回去（话由调用方走 stderr）。

    空值不能存进库：库里存的是字符串，匹配时 `os.path.abspath("")` 就是「当前目录」，
    于是这个项目在人以后敲命令的任何一个目录里都算命中——看着像绑上了，其实绑成了所有目录。
    相对路径也要当场折成绝对路径：存「.」等于存了「谁问就是谁」，换台机器换个目录全变。
    """
    entries: list[str] = []
    notes: list[str] = []
    for value in values:
        if not value.strip():
            raise ValueError(
                "project 的 --workspace 后面是空的：这一格要的是一个目录。\n"
                "  空着会存成一个空字符串，而空字符串按「当前目录」解释——这个项目在你以后跑"
                "命令的任何一个目录里都会算命中，看着像绑上了，其实绑成了所有目录。\n"
                "  站在要绑的目录里跑、整个省掉 --workspace，绑的就是这个目录；"
                "要指定就写全，比如 --workspace ~/code/demo。"
            )
        resolved = Path(os.path.abspath(value))
        if str(resolved) != value.strip():
            notes.append(
                f"project 的 --workspace 给的是「{value}」，按现在这个目录解析成：{resolved}"
                "（存的是这个绝对路径，之后在别的目录里跑也认得它）。"
            )
        if not resolved.is_dir():
            notes.append(
                f"project 的 --workspace 在这台机器上现在不是目录：{resolved}\n"
                "  这一格存的是宿主以后用来把「当前目录」对到项目的路径。写歪了，登记照样成功，"
                "之后 check 那一屏只会说「这个目录没对到项目」，看不出是这里写错了。\n"
                "  还没建：建好再跑一次这条命令；本来就在别的机器或别的 clone：把那个路径写全，"
                "或站在那个目录里整个省掉 --workspace。"
            )
        if str(resolved) not in entries:
            entries.append(str(resolved))
    return entries, notes


def register_project(root: Path, args: argparse.Namespace) -> dict:
    # 站在仓库里登记却没给 --workspace（None）：直接绑当前目录。否则建成一个不绑任何
    # 目录的项目，之后在这仓库里 learn / brief 还是认不出它，等于白登记一次。
    # 显式给空列表 [] 是"刻意不绑"，照旧不绑。
    # 先定 workspaces 再折 id：折 id 要借目录名，站在仓库里没给 --workspace 时
    # 那个目录就是当前目录——两边用同一份，别一边借用、一边当"没给"。
    workspaces, workspace_notes = (
        ([str(Path(os.getcwd()))], [])
        if args.workspace is None
        else workspace_entries(list(args.workspace))
    )
    # --name / --intent 不再由 argparse 强制：给已在库里的项目补一个目录（或改个名字）
    # 时，人手上没有这两样，被迫重敲一遍就等于重新登记一次——名字写歪、intent 写丢，
    # 库里就悄悄换了一份。只在"新建"时才追问。
    given_name = (args.name or "").strip()
    given_intent = (args.intent or "").strip()
    project_id = (args.id or "").strip()
    if not project_id:
        if not given_name:
            raise ValueError(
                "登记新项目要 --name（项目叫什么）和 --intent（这个项目要做什么），"
                "例如：intent project --name 双轨廓形测量 --intent 站内廓形数据可视化；"
                "只想给已有项目补目录：intent project --id <项目> --workspace <目录>"
            )
        # 名字折不出 id、借了目录名的时候要记住这件事：借来的 id 很容易撞上同一个
        # 目录里已经登记过的另一个项目，那时静默改名等于把别人的判断换到另一个名下。
        borrowed = slugify_optional(given_name) is None
        project_id = project_id_from(given_name, workspaces)
    else:
        borrowed = False
    require_id(project_id, "project ID")
    with write_lock(root):
        authorize(root)
        state = load_state(root)
        existing = state["projects"].get(project_id)
        if borrowed and existing and (existing.get("name") or "").strip() != given_name:
            raise ValueError(borrowed_id_conflict_message(project_id, existing, given_name))
        name = given_name or (existing or {}).get("name") or ""
        intent = given_intent or (existing or {}).get("intent") or ""
        missing = [
            flag
            for flag, value in (
                ("--name（项目叫什么）", name),
                ("--intent（这个项目要做什么）", intent),
            )
            if not value
        ]
        if missing:
            hint = (
                f"库里还没有项目「{project_id}」："
                if not existing
                else f"项目「{project_id}」里这两样是空的："
            )
            raise ValueError(
                hint + "登记它要 " + "、".join(missing) + "。例如："
                f"intent project --id {project_id} --name <名字> "
                "--intent <这个项目要做什么> --workspace <目录>"
            )
        expected = args.expected_revision
        if expected is None:
            expected = state["revision"]
        if state["revision"] != expected:
            raise ValueError(revision_conflict_message(
                state["revision"], expected,
                "重跑 intent brief 看最新 revision，再带新的 --expected-revision 重做这次 project",
                event_in_inbox=None,
            ))
        # 只补目录 / 只改名时，没给的那几项沿用库里的原值，别清空。
        state["projects"][project_id] = {
            "name": name,
            "intent": intent,
            "workspaces": workspaces,
            "updated_at": timestamp(),
        }
        state["revision"] += 1
        commit_state(root, state)
        for note in workspace_notes:
            print(note, file=sys.stderr)
        result = {
            "revision": state["revision"],
            "project_id": project_id,
            "workspaces": workspaces,
        }
        if existing and not (given_name and given_intent):
            result["note"] = (
                "没给的那几项沿用原来的：名字「" + name + "」、"
                "这个项目要做什么「" + intent + "」；"
                "要让这个目录被认出来，跑 intent check --cwd <这个目录> 核一遍。"
            )
        if borrowed:
            result["id_note"] = (
                f"项目 id「{project_id}」是从目录名借的（名字「{given_name}」里没有能当 id "
                f"的字母数字）。以后 learn / brief / gate 都用 --project {project_id}；"
                "想换个英文 id：intent project --id <小写英文-id> --name "
                f'"{given_name}" --intent <这个项目要做什么>'
            )
        return result


def event_content(event: dict) -> dict:
    """去掉工具生成字段，按完整反馈内容识别同一请求的重试。"""
    return {
        key: value
        for key, value in event.items()
        if key not in {"event_id", "recorded_at"}
    }


def learn_example(root: Path) -> dict:
    """第一份判断的模板：字段全填好，只把原话和项目名留给人改。

    只打印，不写库；`intent learn --example > first-rule.json` 就能拿到
    一份能过校验的输入，省得第一次用的人对着 help 猜 conditions / exclusions。
    """
    try:
        state = load_state(root)
        projects = state.get("projects") or {}
    except (OSError, ValueError):
        projects = {}
    project_id = sorted(projects)[0] if projects else "your-project-id"
    return {
        "kind": "project-decision",
        "scope": "project",
        "project_id": project_id,
        "statement": "订单列表默认每页 50 条",
        "reason": "运营按 50 条核对过导出模板",
        "conditions": ["列表页与导出一次性全量共用同一分页"],
        "exclusions": ["导出一次性全量"],
        "source": {
            "type": "explicit_user",
            "reference": "2026-12-25 的对话",
            "quote": "以后订单列表就按 50 条",
        },
        "status": "active",
    }


def record_example(root: Path) -> dict:
    """收进 inbox 的模板：字段全填好，只把原话和项目名留给人改。

    只打印，不写库；`intent record --example > inbox-event.json` 就能拿到一份
    能过校验的输入。record 的 --input 只吃 JSON，以前没给样例，第一次用的人
    只能对着 help 猜 conditions / exclusions 要不要写、来源该填哪几项。
    """
    try:
        state = load_state(root)
        projects = state.get("projects") or {}
    except (OSError, ValueError):
        projects = {}
    project_id = sorted(projects)[0] if projects else "your-project-id"
    return {
        "kind": "project-decision",
        "operation": "upsert",
        "scope": "project",
        "project_id": project_id,
        "statement": "订单列表默认每页 50 条",
        "reason": "运营按 50 条核对过导出模板",
        "conditions": ["列表页与导出一次性全量共用同一分页"],
        "exclusions": ["导出一次性全量"],
        "source": {
            "type": "explicit_user",
            "reference": "2026-12-25 的对话",
            "quote": "以后订单列表就按 50 条",
        },
        "status": "active",
        "supersedes": None,
        "target": None,
    }


def outcome_example(root: Path) -> dict:
    """应用结果的模板：引用库里一条真判断，其余字段填满。

    只打印，不写库。库里还没有能引用的判断时直接说明白——模板里编一个不存在的
    rule id，人照着交上来只会再被「这条判断库里找不到」挡一次。
    """
    try:
        state = load_state(root)
    except (OSError, ValueError):
        state = {"rules": [], "projects": {}}
    rules = [rule for rule in state.get("rules", []) if rule.get("status") == "active"]
    if not rules:
        raise ValueError(
            "库里还没有能引用的判断：outcome 记的是「这条判断被用上了」，"
            "得先有一条生效的判断。\n"
            "  先记一条：`intent learn --example > first-rule.json`，"
            "再 `intent learn --input first-rule.json`\n"
            "  想先看整套示例：`intent demo`（灌进一个临时库，不动你自己的库）"
        )
    scoped = [rule for rule in rules if rule.get("project_id")]
    rule = scoped[0] if scoped else rules[0]
    project_id = rule.get("project_id") or (
        sorted(state.get("projects") or {}) or ["your-project-id"]
    )[0]
    return {
        "kind": "application",
        "scope": "project",
        "project_id": project_id,
        "status": "candidate",
        "statement": "照「" + rule.get("statement", "") + "」做过一次，检查对得上",
        "reason": "记录这次实际采用与检查结果；没确认的部分留 unknown，不当成本人认可",
        "conditions": ["当前任务真用到了这条判断"],
        "exclusions": ["不把这次结果扩展成新的偏好"],
        "source": {
            "type": "observed",
            "reference": "2026-12-31 的这次任务",
            "quote": "照库里那条判断做的，检查结果一致",
        },
        "rule_id": [rule["id"]],
        "decision_effect": "沿用既有判断，没有另立新规",
        "outcome": "unknown",
        "user_correction": "unknown",
        "assessment": {
            "result": "unknown",
            "failure_stage": "none",
            "retrieved_rule_ids": [rule["id"]],
            "used_rule_ids": [rule["id"]],
            "affected_rule_ids": [],
            "feedback_event_ids": [],
            "evidence": [],
            "context_chars": None,
            "rework_minutes": None,
        },
    }


ASSET_KINDS = ("module", "pitfall", "workflow")

ASSET_EXAMPLES = {
    "module": {
        "id": "example-module",
        "kind": "module",
        "scope": "project",
        "project_id": "your-project-id",
        "status": "candidate",
        "statement": "复用日期显示模块，统一分钟精度与空值显示",
        "conditions": ["当前日期接口与调用约定已核对"],
        "exclusions": ["接口、依赖或空值约定变化时停止采用并重新核验"],
        "keywords": ["日期", "date_api"],
        "source": {
            "reference": "2026-12-25 的对话",
            "quote": "日期显示别看文件名，走 date_api 那个入口",
        },
        "evidence": [],
        "authoritative_ref": "src/tools/date_api.py",
        "details": {
            "reuse_points": ["统一分钟精度和空值显示"],
            "interface": "minute(value: str | None) -> str；纯计算，不执行 I/O",
        },
    },
    "pitfall": {
        "id": "example-pitfall",
        "kind": "pitfall",
        "scope": "project",
        "project_id": "your-project-id",
        "status": "candidate",
        "statement": "同名兼容入口与正式入口并存时，容易改错那一层",
        "conditions": ["同一功能同时有兼容列表与共享入口"],
        "exclusions": ["只剩一条入口时这个坑不成立，直接改那一条"],
        "keywords": ["入口", "同名", "兼容"],
        "source": {
            "reference": "2026-12-25 的对话",
            "quote": "结果不对别先改文件名看着像的那个",
        },
        "evidence": [],
        "authoritative_ref": "src/render/order-table.tsx",
        "details": {
            "triggers": ["同名兼容列表与正式共享入口并存"],
            "prechecks": [
                "从调用入口追踪到实际渲染模块",
                "核对字段与日期接口",
            ],
            "recovery": "只在实际责任层修复，并验证真实调用结果；不据文件名扩大修改。",
        },
    },
    "workflow": {
        "id": "example-workflow",
        "kind": "workflow",
        "scope": "project",
        "project_id": "your-project-id",
        "status": "candidate",
        "statement": "改公共模块前先核契约，再动最小一处",
        "conditions": ["改动落在别人也在用的公共模块上"],
        "exclusions": ["只属于自己的私有分支，不必走这套核对"],
        "keywords": ["公共模块", "契约", "回归"],
        "source": {
            "reference": "2026-12-25 的对话",
            "quote": "公共的东西先核契约再动手，别直接改",
        },
        "evidence": [],
        "authoritative_ref": "src/shared/columns.ts",
        "details": {
            "steps": [
                "核对当前入口、接口、依赖、条件与例外",
                "在责任层实施最小修改",
                "执行有值、空值与回归检查",
            ],
            "acceptance": [
                "实际入口产物符合当前契约",
                "证据不足或入口改变时停止采用旧经验",
            ],
        },
    },
}


def asset_example(root: Path, usage: bool = False, kind: str = "module") -> dict:
    """一份能过校验的资产 / 使用记录模板：字段全填好，只把内容换成本人的。

    只打印，不写库；`intent asset-save --example > asset.json` 就能拿到一份
    能过校验的输入，省得第一次用的人对着报错猜 details 里到底要哪几个字段。
    使用记录的模板挑库里第一份 active 资产，所以打出来就能直接记上。
    """
    if not usage and kind not in ASSET_KINDS:
        raise ValueError(
            "资产形态只有 " + " / ".join(ASSET_KINDS) + " 三种：--example pitfall"
        )
    try:
        state = load_state(root)
        projects = state.get("projects") or {}
    except (OSError, ValueError):
        state, projects = {"projects": {}}, {}
    project_id = sorted(projects)[0] if projects else "your-project-id"
    if not usage:
        example = deepcopy(ASSET_EXAMPLES[kind])
        example["project_id"] = project_id
        return example
    try:
        catalog = read_capabilities(root, state)
    except (OSError, ValueError):
        catalog = {"assets": []}
    active = [
        item for item in catalog.get("assets") or [] if item.get("status") == "active"
    ]
    if not active:
        raise ValueError(
            "库里还没有 active 资产能记用：候选（candidate）只是存下来，"
            "要能被记用得先把它改成 active 并填上证据"
            "（intent asset-save --example 打印的那份里就是这两处）。"
        )
    asset = active[0]
    usage_record = {
        "id": "use-example-asset",
        "scope": asset["scope"],
        "source": {
            "reference": "2026-12-25 的对话",
            "quote": "这次照它做的，结论对得上",
        },
        "retrieved_asset_ids": [asset["id"]],
        "used_asset_ids": [asset["id"]],
        "result": "unknown",
        "evidence": [],
    }
    if asset["scope"] == "project":
        usage_record["project_id"] = asset["project_id"]
    return usage_record


def learn_input_ignored_flags(args) -> list[str]:
    """`learn --input` 时命令行上给了、又不会被读的旗标。

    learn 有两个入口：一份 JSON，或者一句一个字段。同时给的时候先认 JSON，
    命令行上的 --project / --status / --when 一声不响地丢掉——人以为自己改成
    了候选、记到了某个项目，回头 brief 对不上，还得重来一遍。这里把给了的旗标
    念出来，值一个都不用动。--expected-revision 是真读的，不在此列。
    """
    given = []
    if (getattr(args, "statement", None) or "").strip():
        given.append("--statement")
    if (getattr(args, "reason", None) or "").strip():
        given.append("--reason")
    if [item for item in (getattr(args, "conditions", None) or []) if item.strip()]:
        given.append("--when")
    if [item for item in (getattr(args, "exclusions", None) or []) if item.strip()]:
        given.append("--except")
    if (getattr(args, "quote", None) or "").strip():
        given.append("--quote")
    if (getattr(args, "reference", None) or "").strip():
        given.append("--reference")
    if getattr(args, "project", None):
        given.append("--project")
    if getattr(args, "scope", "project") != "project":
        given.append("--scope")
    if getattr(args, "kind", None):
        given.append("--kind")
    if getattr(args, "status", "active") != "active":
        given.append("--status")
    return given


def learn_from_flags(root: Path, args) -> dict:
    """把命令行上的几个字段拼成一条判断，再走同一条 learn。

    少任何一个必需字段都直接说缺什么，不代填、不猜：conditions 与 exclusions
    是这条规矩能不能在别处被误用的关键，替人补上就等于替人做决定。

    项目缺失和字段缺失一起说完：两个门槛都在同一条命令行上，先让人补参数、
    补完再告诉他库里还没项目，等于同一个坑让人撞两次。kind 写错也一样——
    它要到 validate_event() 才校验，不提到同一条报错里就同样要撞两次。

    --scope global 不给 --kind 时按 preference 记：全局判断本来就不该是
    project-decision，拿默认值去撞 scope 校验只会回一句英文把人挡在门外。
    """
    missing = []
    if not (args.statement or "").strip():
        missing.append("--statement（这条判断本身）")
    if not (args.reason or "").strip():
        missing.append("--reason（为什么这么定）")
    if not [item for item in args.conditions if item.strip()]:
        missing.append("--when（什么情况下成立）")
    if not [item for item in args.exclusions if item.strip()]:
        missing.append("--except（什么情况下不适用）")
    if not (args.quote or "").strip():
        missing.append("--quote（本人的原话，照抄不改写）")
    project_id = args.project
    project_gap = ""
    where_hint = None
    if args.scope == "project" and not project_id:
        state = load_state(root)
        projects = sorted((state.get("projects") or []))
        if not projects:
            project_gap = NO_PROJECT_LEARN_NOTE
        else:
            # brief / show / gate / hook / import scan 都按当前目录认项目；写入这头
            # 原来只数库里有几个项目，于是站在自己项目的目录里 learn 也得先猜 --project，
            # 反过来在没登记过的目录里又会默默记进「库里唯一的那个项目」——写跟读对不上，
            # 人以为记下了，回到同一个目录 brief 却一条也看不见。
            try:
                project_id = resolve_project(state, None, os.getcwd())
            except ValueError as exc:
                detail = str(exc).strip()
                if any("\u4e00" <= ch <= "\u9fff" for ch in detail):
                    # 认目录这层已经把「同时命中哪几个项目、各自绑哪个目录」说清了，
                    # 别再拿一句更短的话盖掉它；只补一句这条决定该记给谁。
                    raise ValueError(
                        detail + "\n  （这条决定记给谁？加 --project <id> 指定一个："
                        + "、".join(projects) + "）"
                    ) from exc
                raise ValueError(
                    "这个目录同时登记给好几个项目，分不清该记给谁；"
                    "加 --project <id> 说清一个：" + "、".join(projects)
                ) from exc
            if not project_id:
                if len(projects) > 1:
                    raise ValueError(
                        "这个目录没登记到任何项目，库里有多个项目——"
                        "用 --project 指定一个：" + "、".join(projects)
                        + "\n  站到已登记的项目目录里，或给项目补上这个目录："
                        "intent project --id <项目> --name <名字> "
                        "--intent <这个项目要做什么> --workspace <这个目录>"
                    )
                project_id = projects[0]
                where_hint = (
                    f"这条记进了项目 {project_id}（库里只有它），但这个目录没登记给任何项目："
                    f"站在原地跑 intent brief 看不到它，要看就加 --project {project_id}，"
                    "或者先把这个目录绑给它（见 intent project --help）。"
                )
    hint = ""
    if missing and any(item.startswith(("--when", "--except")) for item in missing):
        # 只在真缺条件/例外时解释：别的字段缺了还扯这两个，会让人以为它们也没填。
        hint = (
            "。空列表不算填了：无条件规则也要写清适用范围（--when）和不适用场景（--except），"
            "这两样正是别人会不会误用这条判断的关键"
        )
    kind = getattr(args, "kind", None)
    kind_gap = ""
    if kind and kind not in KINDS:
        # kind 写错时别让它被「缺字段」那句先盖住：人补齐 --when/--except 再跑一遍，
        # 才被告知这个 kind 根本不存在——同一个门槛让人撞两次。
        kind_gap = kind_error(kind)
    problems = []
    if kind_gap:
        problems.append(kind_gap)
    missing_text = ""
    if missing:
        missing_text = (
            "缺这些字段，不代填：" + "、".join(missing) + hint
            + "。先看一份填满的样子：intent learn --example"
        )
        problems.append(missing_text)
    if project_gap:
        problems.append(project_gap)
    if len(problems) == 1 and missing_text and not kind_gap:
        raise ValueError("learn " + missing_text)
    if len(problems) == 1:
        raise ValueError(problems[0])
    if problems:
        raise ValueError(numbered_problems(
            f"learn 这一步现在有 {len(problems)} 件事要说清，一次说全：", problems
        ))
    kind_from_scope = False
    if not kind:
        kind = "preference" if args.scope == "global" else "project-decision"
        kind_from_scope = True

    revision = args.expected_revision
    if revision is None:
        revision = load_state(root)["revision"]
    event = {
        "kind": kind,
        "scope": args.scope,
        "statement": args.statement.strip(),
        "reason": args.reason.strip(),
        "conditions": [item.strip() for item in args.conditions if item.strip()],
        "exclusions": [item.strip() for item in args.exclusions if item.strip()],
        "source": {
            "type": "explicit_user",
            "reference": (args.reference or "命令行").strip(),
            "quote": args.quote.strip(),
        },
        "status": args.status,
    }
    if project_id:
        event["project_id"] = project_id
    result = learn(root, event, revision)
    result["kind"] = kind
    if kind_from_scope:
        result["kind_from_scope"] = True
    if project_id:
        result["project_id"] = project_id
    if where_hint:
        result["note"] = where_hint
    result["next"] = (
        f'intent gate --text "<下一句要改的话>" --project {project_id}'
        if project_id
        else 'intent gate --text "<下一句要改的话>"'
    )
    return result


def learn(
    root: Path,
    event: dict,
    expected_revision: int,
    json_from: str | None = None,
) -> dict:
    """持锁保存并应用反馈；状态提交失败时保留事件供同内容重试恢复。

    先规划合法状态再发布事件，避免非法范围留下新文件。事件和状态是两次
    文件提交，不能承诺跨文件事务；中断后相同内容会复用原事件而非重复创建。
    原话真实性、语义查重及适用范围仍由执行者负责。

    json_from 只为一句报错服务：从 --input 读进来的事件缺栏时，报错要点
    JSON 里那一栏的名字，不点名命令行旗标（见 validate_event）。
    """
    validate_event(event, json_from=json_from)
    with write_lock(root):
        authorize(root)
        state = load_state(root)
        inbox = safe_path(root, root / "data/inbox")
        saved = None
        for path in sorted(inbox.glob("*.json")):
            existing = read_json(safe_path(root, path))
            # 这是库里已有的那份文件，不是这次敲的命令：坏在这一栏要点文件名。
            # 点 `--statement` 的话，人回头看自己的命令行，那一格明明给了。
            validate_event(existing, library=f"data/inbox/{path.name}")
            if path.stem != existing.get("event_id"):
                raise ValueError(filename_mismatch_message(event_id + ".json", event.get("event_id"), event_id))
            if event_content(existing) == event_content(event):
                saved = existing
                break
        if saved and saved["event_id"] in state["applied_events"]:
            return {
                "event_id": saved["event_id"],
                "revision": state["revision"],
                "already_applied": True,
            }
        if state["revision"] != expected_revision:
            raise ValueError(revision_conflict_message(
                state["revision"], expected_revision,
                "重跑 intent brief 看最新 revision，再带新的 --expected-revision 重做这次 learn",
                event_in_inbox=True if saved else None,
            ))
        is_new = saved is None
        if is_new:
            saved = {
                **event_content(deepcopy(event)),
                "event_id": f"e-{uuid.uuid4()}",
                "recorded_at": timestamp(),
            }
        validate_feedback_sources(root, saved)
        planned = plan_event(state, saved)
        if is_new:
            inbox.mkdir(exist_ok=True)
            path = safe_path(root, inbox / f"{saved['event_id']}.json")
            publish_new(path, json_bytes(saved))
        commit_state(root, planned)
        return {
            "event_id": saved["event_id"],
            "revision": planned["revision"],
            "already_applied": False,
        }


def review(root: Path, reference: str, required_events: list[str]) -> dict:
    """只读核验本任务指定反馈确已提交；不证明整段对话已完整分类。"""
    require_text(reference, "reference")
    for event_id in required_events:
        require_id(event_id, "required event ID")
    state = load_state(root)
    receipts = []
    for path in sorted(safe_path(root, root / "data/inbox").glob("*.json")):
        event = read_json(safe_path(root, path))
        validate_event(event, library=f"data/inbox/{path.name}")
        if path.stem != event.get("event_id"):
            raise ValueError(filename_mismatch_message(path.name, event.get("event_id"), path.stem))
        if reference in event["source"]["reference"]:
            receipts.append(
                {
                    "event_id": event["event_id"],
                    "kind": event["kind"],
                    "scope": event["scope"],
                    "project_id": event.get("project_id"),
                    "status": event.get("status", "candidate"),
                    "applied": event["event_id"] in state["applied_events"],
                }
            )
    committed = {item["event_id"] for item in receipts if item["applied"]}
    seen = {item["event_id"] for item in receipts}
    missing = sorted(set(required_events) - committed)
    ok = bool(committed) and not missing
    return {
        "ok": ok,
        "reference": reference,
        "revision": state["revision"],
        "receipts": receipts,
        "missing_or_unapplied": missing,
        "explain": review_explanation(
            reference, receipts, missing, required_events, seen, ok
        ),
    }


def review_explanation(
    reference: str,
    receipts: list[dict],
    missing: list[str],
    required_events: list[str],
    seen: set[str],
    ok: bool,
) -> str:
    """`review` 说 ok:false 时必须说清是哪一种不 ok。

    0.7.37 只有 `ok` / `receipts` / `missing_or_unapplied` 三个字段：参考写错、
    事件还没 apply、id 打错，三种都是 `ok:false` 加一对空数组，退出码又都是 1。
    人看到的是「失败了」，却不知道是该补记一条、还是该 apply、还是 id 拼错了。
    """
    if ok:
        return f"参考「{reference}」下的事件都已进判断库。"
    if not receipts:
        if required_events:
            listed = "、".join(required_events)
            return (
                f"参考「{reference}」下没有任何事件，{listed} 也不在："
                "先把这条记下来（intent record / intent learn，--reference 照抄这段参考），"
                "再回来复核；id 也可能是打错了，不带 --event 跑一次能看这段参考下都有哪几条。"
            )
        return (
            f"参考「{reference}」下还没有任何事件：先 intent record 或 intent learn 记一条"
            "（--reference 照抄这段参考），再回来复核。"
        )
    pending = [item["event_id"] for item in receipts if not item["applied"]]
    unknown = [event_id for event_id in missing if event_id not in seen]
    notes = []
    if pending:
        notes.append(
            "这些已经记下了、但还没进判断库：" + "、".join(pending) + "，"
            "下一步 intent apply --event <id>（要给 --expected-revision 就填 review 里的 revision）。"
        )
    if unknown:
        notes.append(
            "库里没有这些事件：" + "、".join(unknown) + "，先确认 id 没打错；"
            "不带 --event 跑一次能看这段参考下都有哪几条。"
        )
    if not notes:
        notes.append("还没有可算数的入库事件，先 intent apply 把记下的那条转成判断。")
    return " ".join(notes)


def packaged_skill_dir(bases=None) -> Path | None:
    """pip 装出来的那份文档在哪：`<data>/share/intent-memory/skill/`，不在包里。

    wheel 里只有 `intent_memory/*.py`，SKILL.md、references、templates 按 data_files
    落到 share 下去（`install-skill` 一直是这么找的）。`export` 只认包目录，于是
    pip 用户导出必报「这里既没有技能文件也没有数据」，其实文件就在隔壁。
    """
    import site as site_module
    import sysconfig

    if bases is None:
        collected = {sysconfig.get_path("data"), sys.prefix, sys.base_prefix}
        user_base = getattr(site_module, "USER_BASE", None)
        if user_base:
            collected.add(user_base)
        bases = collected
    for base in bases:
        if not base:
            continue
        candidate = Path(base) / "share" / "intent-memory" / "skill"
        if (candidate / "SKILL.md").is_file():
            return candidate
    return None


def skill_root() -> Path:
    """技能自身目录：pip 安装时数据（INTENT_HOME）与技能文件是分开的两处。"""
    clone = Path(__file__).resolve().parents[1]
    if (clone / "SKILL.md").is_file():
        return clone
    return packaged_skill_dir() or clone


def export_files(root: Path, mode: str, source: Path | None = None) -> dict[str, bytes]:
    """从固定公开白名单构造包；私人包额外带本用户资料，排除锁与临时文件。

    技能文件先在库目录里找，库目录没有再回技能自身目录拿：`export` 老把库当成
    技能根，于是 pip 装上、只用 `intent init` 建出来的库（INTENT_HOME 里只有 data/）
    一导出就以 `[Errno 2] No such file or directory: '<库>/README.md'` 崩掉，
    备份/迁移整条路走不通。
    """
    fallback = source or skill_root()
    picked: list[tuple[Path, Path]] = []
    for name in sorted(PUBLIC_FILES):
        local = root / name
        if local.is_file():
            picked.append((root, local))
            continue
        installed = fallback / name
        if installed.is_file():
            picked.append((fallback, installed))
    for directory, suffix in PUBLIC_DIRS.items():
        base, folder = root, root / directory
        if not folder.is_dir():
            base, folder = fallback, fallback / directory
        if folder.is_dir():
            picked.extend(
                (base, path) for path in sorted(folder.glob(f"*{suffix}")) if path.is_file()
            )
    if mode == "private":
        folder = safe_path(root, root / "data")
        for path in sorted(folder.rglob("*")):
            safe_path(root, path)
            if path.is_file() and not path.name.startswith("."):
                picked.append((root, path))
    result = {}
    for base, path in picked:
        safe_path(base, path)
        result[f"intent-memory/{path.relative_to(base).as_posix()}"] = path.read_bytes()
    if not result:
        raise ValueError(
            f"这里既没有技能文件也没有数据，导不出东西：{root}\n"
            f"  技能文件按理在 {fallback}（SKILL.md / README.md / scripts 这些）；"
            "只导数据用 --mode private，并确认 data/ 里有内容。"
        )
    return result


def missing_whitelist(files: dict[str, bytes]) -> list[str]:
    """白名单里没进包的部分，逐个点名而不是让包悄悄变瘦。

    导出只挑「公开白名单」里的文件，库里与随包文档两边都没有的会被跳过——
    pip 装出来的环境少几份（比如 `README.md` 只在仓库里、`evals/*` 不随包发），
    拿到 zip 的人只看得到一个文件数，发现不了自己要的那一页根本不在里面。
    固定文件逐条点名；整个目录一个文件都没进包，就写 `references/` 这种目录名。
    """
    absent = [name for name in sorted(PUBLIC_FILES) if f"intent-memory/{name}" not in files]
    for directory in sorted(PUBLIC_DIRS):
        prefix = f"intent-memory/{directory}/"
        if not any(name.startswith(prefix) for name in files):
            absent.append(f"{directory}/")
    return absent


def export_bundle(root: Path, mode: str, output: Path) -> dict:
    if str(output).strip() in {"", "."}:
        # `--output ""` 会被 argparse 转成 `.`，照着「现在给的是」印出来就是库目录本身，
        # 看上去像是人真给了一个目录 —— 其实他什么都没填。
        raise ValueError(
            "导出包要写成一个文件名，--output 现在是空的：\n"
            "  例：intent export --mode public --output exports/intent-memory.zip"
        )
    raw = output if output.is_absolute() else root / output
    try:
        # 用解析过的路径判越界：`../x.md` 字面上还挂在库下面，
        # 不先解析就会漏到 safe_path 那边，人只能看到「路径在库目录之外」，
        # 拿不到「导出包得写 exports/」这条真正该改的东西。
        raw.resolve().relative_to(root.resolve())
    except ValueError:
        raise ValueError(
            f"导出包只能写在库里的 exports/ 下：现在给的是 {raw}（库是 {root}）\n"
            "  例：intent export --mode public --output exports/intent-memory.zip"
        )
    output = safe_path(root, raw)
    relative = output.resolve().relative_to(root.resolve())
    if not relative.parts or relative.parts[0] != "exports":
        raise ValueError(
            f"导出包只能写在 exports/ 下：现在给的是 {output}（库是 {root}）\n"
            "  例：--output exports/intent-memory.zip"
        )
    if len(relative.parts) == 1:
        # `--output exports`（只给目录名、没写文件名）：照旧会把这个目录名当成包名，
        # 在库根造出一个叫 `exports`、没有后缀的 zip —— 它占住了 exports 这个位置，
        # 之后所有正常导出都撞「父路径是文件」。别让人先造垃圾再自己撞墙。
        raise ValueError(
            f"--output 要写成一个文件名，现在给的是 exports 目录本身：{output}\n"
            "  写成 exports/<名字>.zip；直接给目录名会在库根造出一个没有后缀的包，"
            "把后面正常的导出全堵住。\n"
            "  例：intent export --mode public --output exports/intent-memory.zip"
        )
    if output.is_dir():
        raise ValueError(
            f"--output 指的是一个已经存在的目录：{output}\n"
            "  包要写成一个文件名，不能给目录。\n"
            "  例：intent export --mode public --output exports/intent-memory.zip"
        )
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
    except (FileExistsError, NotADirectoryError):
        # 线上原话是 `[WinError 183] 当文件已存在时，无法创建该文件。`
        # ——那不是给人看的，也说不清到底哪一格是文件。
        raise ValueError(
            f"{output.parent} 现在是个文件，不是目录，装不下导出包：\n"
            f"  先看清楚这份 {output.parent.name} 是什么（可能是别的工具留下的、"
            "也可能是以前把目录名当包名导出来的），把它挪走或改名，再导出。\n"
            "  例：intent export --mode public --output exports/intent-memory.zip"
        ) from None
    with write_lock(root):
        state = load_state(root)
        files = export_files(root, mode)
        raw_version = files.get("intent-memory/version.json")
        version = None
        if raw_version is not None:
            try:
                version = json.loads(raw_version)
            except json.JSONDecodeError:
                version = None
        manifest = {
            "mode": mode,
            "version": version,
            "data_revision": state["revision"] if mode == "private" else None,
            "missing": missing_whitelist(files),
            "files": {
                name: hashlib.sha256(data).hexdigest() for name, data in files.items()
            },
        }
        descriptor, temporary = tempfile.mkstemp(prefix=".export-", dir=output.parent)
        os.close(descriptor)
        try:
            with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as archive:
                for name, data in files.items():
                    archive.writestr(name, data)
                archive.writestr("intent-memory/manifest.json", json_bytes(manifest))
            # 硬链接独占发布完整文件：已有包拒绝覆盖，失败不会留下半成品。
            try:
                os.link(temporary, output)
            except FileExistsError:
                # 原话是 `[WinError 183] … '.export-9calz0f6' -> '…\ok.zip'`：
                # 临时文件名甩到人脸上，真正该说的一句（重名、不覆盖）反倒没有。
                # 仍然抛 FileExistsError（调用方与测试按这个类型判「拒绝覆盖」），
                # 只是把话换成人的话。
                raise FileExistsError(
                    f"已经有一个同名的导出包了：{output}\n"
                    "  这个不覆盖（免得把你上一次导的那份盖掉），所以这次没导成。\n"
                    "  换个名字再导，或者先把旧的那份挪走。\n"
                    "  例：intent export --mode public --output exports/intent-memory-2.zip"
                ) from None
        finally:
            os.unlink(temporary)
        absent = manifest["missing"]
    result = {"output": str(output), "mode": mode, "files": len(files), "missing": absent}
    if absent:
        # 包已经导出成功了，但瘦了：把少的东西说给人听，别让人拿着 zip 自己去猜。
        result["note"] = (
            "包里少了这几样（库目录和随包文档里都没找到）："
            + "、".join(absent)
            + "。要用到它们，就在仓库克隆里导（那些文件只在仓库里），"
            "或者先装好技能：intent install-skill"
        )
    return result


def interpreter_is_pathlike(value: str) -> bool:
    """--python 给的是「一个路径」还是「PATH 里的名字」。

    只看稳定特征（分隔符、盘符、.exe 这类后缀），不看这台机器上当下有没有这个文件：
    同一行命令换个目录敲就换说法，最难解释；名字类（python3、py）本来就靠客户端那边查 PATH。
    """
    if not value:
        return False
    if "/" in value or "\\" in value:
        return True
    if re.match(r"^[A-Za-z]:", value):
        return True
    return value.lower().endswith((".exe", ".bat", ".cmd", ".sh", ".py"))


def interpreter_notes(tool: str, python: str | None, interpreter: str) -> None:
    """--python 这一格写歪时先说一句——配置照样打，但别让人拿着配置去猜。

    这一屏的 stdout 是给人粘进客户端的配置块，不能掺话；说明走 stderr。
    """
    if python is None:
        return
    said = python.strip()
    if not said:
        print(
            f"{tool} 的 --python 后面是空的：这一格要的是一个解释器的路径。\n"
            f"  空着不会报错，直接用当前这个：{interpreter}\n"
            "  要别的就写全，比如 --python /usr/bin/python3.12。",
            file=sys.stderr,
        )
        return
    if not interpreter_is_pathlike(said):
        return
    target = Path(said).expanduser()
    absolute = target if target.is_absolute() else Path.cwd() / target
    if not absolute.exists():
        print(
            f"{tool} 的 --python 指的解释器找不到：{said}\n"
            "  这一格写的是客户端将来启动服务器时用的那个 python。写歪了，配置照样打得出来，"
            "客户端那边点起来只会回一句 spawn … ENOENT 之类的话，看不出是这里写错了。\n"
            "  不知道这台机器上是哪个：`which python3`（Windows：`where python`）看一眼。\n"
            f"  没有特别要求就整个省掉 --python，用当前这个：{sys.executable}",
            file=sys.stderr,
        )
        return
    if absolute.is_dir():
        print(
            f"{tool} 的 --python 给的是个目录，不是解释器：{said}\n"
            f"  要给到解释器那个文件，比如 {sys.executable}。",
            file=sys.stderr,
        )
        return
    if os.name != "nt" and not os.access(absolute, os.X_OK):
        print(
            f"{tool} 的 --python 指的文件在这台机器上不能直接执行：{said}\n"
            f"  客户端会照这个路径去启动，起不来。换一个能执行的解释器，比如 {sys.executable}。",
            file=sys.stderr,
        )


def render_mcp_config(root: Path, client: str, python: str | None = None) -> str:
    """生成粘进客户端就能用的配置块——装这一步不该只有人手点得动。

    路径全部绝对化：客户端的 cwd 通常是 System32 之类的地方，相对路径一定失败。
    """
    interpreter = python or sys.executable
    interpreter_notes("mcp-config", python, interpreter)
    if "sandbox" in interpreter.lower():
        print(
            "warning: 当前解释器在沙箱路径里，别的机器/别的会话可能没有；"
            "换系统 Python 请加 --python",
            file=sys.stderr,
        )
    server = Path(__file__).resolve().parent / "mcp_server.py"
    command = [interpreter, "-X", "utf8", str(server)]
    env = {"INTENT_HOME": str(root.resolve())}
    if client == "codex":
        lines = ["[mcp_servers.intent-memory]"]
        lines.append(f"command = {json.dumps(command[0], ensure_ascii=False)}")
        lines.append(
            "args = [" + ", ".join(json.dumps(a, ensure_ascii=False) for a in command[1:]) + "]"
        )
        lines.append(
            "[mcp_servers.intent-memory.env]"
        )
        for key, value in env.items():
            lines.append(f"{key} = {json.dumps(value, ensure_ascii=False)}")
        return "\n".join(lines) + "\n"
    key = "servers" if client == "vscode" else "mcpServers"
    block = {
        key: {
            "intent-memory": {
                "command": command[0],
                "args": command[1:],
                "env": env,
            }
        }
    }
    return json.dumps(block, ensure_ascii=False, indent=2) + "\n"


def install_link(root: Path, client: str, python: str | None = None) -> str:
    """Cursor / VS Code 的一键安装深链：点一下把服务器写进客户端配置。"""
    interpreter = python or sys.executable
    interpreter_notes("install-link", python, interpreter)
    server = Path(__file__).resolve().parent / "mcp_server.py"
    entry = {
        "command": interpreter,
        "args": ["-X", "utf8", str(server)],
        "env": {"INTENT_HOME": str(root.resolve())},
    }
    if client == "cursor":
        encoded = base64.b64encode(
            json.dumps(entry, ensure_ascii=False).encode("utf-8")
        ).decode("ascii")
        return (
            "cursor://anysphere.cursor-deeplink/mcp/install"
            f"?name=intent-memory&config={quote(encoded, safe='')}"
        )
    payload = {"name": "intent-memory", **entry}
    return "vscode:mcp/install?" + quote(
        json.dumps(payload, ensure_ascii=False), safe=""
    )


def integration_report(
    root: Path, cwd: str | None = None, dirs: list[Path] | None = None, repair: bool = False
) -> dict:
    """四行验收：一条命令回答"这个宿主到底装通了没有"。

    四行分别是库、项目、钩子、技能；前三行决定能不能用，技能一行只说明
    有没有装文档（走 MCP 的宿主不需要它）。结论固定一句话，给下一次动作。
    """
    here = Path(cwd or os.getcwd())
    rows: list[dict] = []
    try:
        store = check(root, repair=repair)
    except (ValueError, OSError) as error:
        # 库已经存在却报错时，"再 init 一次"是错的方向——那会让人以为要重建库。
        # 能自己修的问题自带下一步；指去改状态文件反而会误导。
        next_step = getattr(error, "next_step", None) or ""
        if not next_step and (root / "data/state.json").exists():
            next_step = f"按上面的错修 data/state.json，或从 {root / 'data/backups'} 里最近一份覆盖回来"
        elif not next_step:
            next_step = f"intent init --root {root}"
        rows.append(
            {"step": "库", "ok": False, "detail": str(error), "next": next_step}
        )
        # 结论只留第一句：错误面本身可能有三四层，全塞进结论就没人读得完。
        brief = str(error).splitlines()[0].split("；")[0]
        return {"rows": rows, "verdict": f"不可用：库（{brief}）", "project_id": None}
    rows.append(
        {"step": "库", "ok": True, "detail": f"{store['rules']} 条，revision {store['revision']}"}
    )
    if store.get("repaired"):
        # 修过就要说清改了什么、原件在哪，否则用户没法回退也没法判断该不该信。
        fixed = store["repaired"]
        rows.append(
            {
                "step": "修复",
                "ok": True,
                "detail": (
                    f"按事件重放改回 {fixed['rules']} 条规则"
                    f"（去掉 {len(fixed['removed'])} 条、补回 {len(fixed['restored'])} 条），"
                    f"原文件备份在 {fixed['backup']}"
                ),
            }
        )

    if store.get("index_fixed"):
        rows.append({"step": "修复", "ok": True, "detail": "data/index.md 跟判断对不上，已按判断重建"})

    if store.get("revision_fixed"):
        fixed_rev = store["revision_fixed"]
        rows.append(
            {
                "step": "修复",
                "ok": True,
                "detail": (
                    f"状态文件 revision {fixed_rev['from']} → {fixed_rev['to']}"
                    f"（原文件备份在 {fixed_rev['backup']}）"
                ),
            }
        )

    state = load_state(root)
    try:
        project_id, project_error = resolve_project(state, None, str(here)), ""
    except ValueError as error:
        project_id, project_error = None, str(error)
    if project_id:
        rows.append({"step": "项目", "ok": True, "detail": f"{project_id} → {here}"})
    else:
        rows.append(
            {
                "step": "项目",
                "ok": False,
                "detail": project_error or f"{here} 没登记到任何项目",
                # 名字用目录名：让"PROJECT 该填什么"这个占位符消失。
                "next": project_command(Path(here).name or "this-repo", here),
            }
        )

    text = hook_text(root, here) if project_id else ""
    if text:
        rows.append({"step": "钩子", "ok": True, "detail": f"能输出 {len(text.splitlines())} 行判断"})
    else:
        # 「钩子没输出」不止一种原因，而这行以前把全部都写成「写第一条判断」。
        # 库里已经有候选判断（import scan/apply 进去的，或来源不是本人原话、只能先
        # 记成 candidate 的）时，钩子照样一个字都不贴——但下一步不是再写一条，而是
        # 把那条确认成在用。照旧句去写，等于把已经记过的话再说一遍。
        pending = pending_rules_in_scope(state, project_id)
        if project_id and pending:
            detail = (
                f"intent hook 没输出：库里 {pending} 条候选判断还没确认，"
                "候选和历史不进上下文"
            )
            next_step = (
                "先确认那条（按本人原话重记一遍）："
                "intent learn --status active --quote \"<你当时说的那句>\""
            )
        else:
            detail = (
                "该目录下 intent hook 没有输出"
                if project_id
                else "项目没登记，钩子不会输出"
            )
            # 给一条能直接粘的命令：模板由 --example 打出来，不让用户自己造字段。
            next_step = (
                "intent learn --example > first-rule.json（把原话换成你的那句）"
                f"，再 intent learn --input first-rule.json --expected-revision {state['revision']}"
                if project_id
                else "先登记项目，再写第一条判断"
            )
        rows.append({"step": "钩子", "ok": False, "detail": detail, "next": next_step})

    if not writes_enabled(root):
        # 写入还关着时，项目行递出去的 project 命令跑下去只会报「Learning disabled」，
        # 既不是中文，也没说他现在该做什么。先递 authorize；项目那行还留在 detail 里当下一步。
        for row in rows:
            if row["step"] == "项目" and row["ok"] is False:
                row["detail"] += "；写入授权还关着，先开它再登记"
                row["next"] = authorize_command()

    version = own_version()
    candidates = [
        candidate
        for candidate in (dirs if dirs is not None else skill_dirs())
        if (candidate / "SKILL.md").exists()
    ]
    found = candidates[0] if candidates else None
    if found is None:
        rows.append(
            {
                "step": "技能",
                "ok": None,
                "detail": "没装（只用 MCP 的宿主不需要）",
                "next": "intent install-skill",
            }
        )
    else:
        installed = skill_version(found) or "未知版本"
        same = installed == version
        detail = f"{found}，{installed}（本机 {version}）"
        if not same:
            detail += "，版本落后"
        note, extra = duplicate_skill_note(candidates[1:], found)
        detail += note
        rows.append(
            {
                "step": "技能",
                "ok": True,
                "detail": detail,
                "next": extra or ("" if same else "intent install-skill"),
            }
        )

    blocked = [row for row in rows if row["ok"] is False]
    if blocked:
        verdict = f"不可用：{blocked[0]['step']}（{blocked[0]['detail']}）"
    else:
        verdict = "可用：库、项目、钩子都通了"
    return {"rows": rows, "verdict": verdict, "project_id": project_id}


def store_shape(skill_dir: Path) -> tuple[int, int] | None:
    """这份技能目录的 `data/` 里有没有库；有就回（条数, revision）。

    只为把话说准：别处那份可能是换目录名之前留下的旧副本，而它的 `data/`
    往往正是 `INTENT_HOME` 指着的那张库。读不动或不是库就回 None，别猜。
    """
    state = skill_dir / "data" / "state.json"
    if not state.is_file():
        return None
    try:
        data = json.loads(state.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    rules = data.get("rules")
    if not isinstance(rules, list):
        return None
    revision = data.get("revision")
    return len(rules), revision if isinstance(revision, int) else 0


def duplicate_skill_note(others: list[Path], found: Path) -> tuple[str, str]:
    """别的目录里也装着同名技能时，只报一份就等于说「通了」。

    AI 宿主按目录扫技能，读到哪份看它扫的顺序：`~/.agents/skills/intent-memory`
    和 `~/.agents/skills/personal-intent` 同时存在时（换过目录名就会留下这种旧副本，
    而旧副本的 data/ 里往往正是真判断库），这里原来只拿排在前面的那份说事，
    另一份一个字不提——宿主读旧的那份，人就按旧说明办事，新装的那份白装。

    只报，不删：目录可能是别人手建的。清理只覆盖同一个根目录下的副本
    （见 install_skill.stale_copies），别处那份得本人自己删，所以话要说清范围。

    更要紧的是：那份副本的 data/ 里可能就装着**当前这张库**。本机实测
    `INTENT_HOME` 正指着 `~/.agents/skills/personal-intent`——它既是换目录名
    留下的旧副本，也是 219 条判断、revision 286 的活库。那种情况一条命令都不能递：
    `--remove-stale` 会打包 `data/` 再把目录整个删掉，库里那张活表就没了
    （备份是 zip，不会自己回来）。所以先认库：是活库就只说「先把库挪过去」，
    给了条数与 revision；不是活库才按原来的口径说。
    """
    if not others:
        return "", ""

    def root_of(path: Path) -> Path:
        try:
            return Path(os.path.realpath(path))
        except OSError:
            return path

    def sheltered(path: Path) -> bool:
        """这份副本是不是当前这张库所在的目录（`INTENT_HOME` 指到它这里）。"""
        try:
            root = root_of(default_root())
        except OSError:
            return False
        # 库根就是技能目录本身（`<目录>/data/state.json`）；也容一手有人把
        # `INTENT_HOME` 直接指到 `data/` 上。
        return root_of(path) == root or root_of(path / "data") == root

    parts = "、".join(f"「{path}」（{skill_version(path) or '未知版本'}）" for path in others)
    same_root = [path for path in others if root_of(path.parent) == root_of(found.parent)]
    note = f"；另有 {len(others)} 份也装着同名技能，宿主读到的可能是另一份：{parts}"
    live = next(((path, shelf) for path in others if (shelf := store_shape(path)) and sheltered(path)), None)
    if live:
        path, (count, revision) = live
        note += (
            f"（「{path}」下的 `data/` 就是当前这张库：{count} 条判断、revision {revision}。"
            "`--remove-stale` 会把那个目录整个删掉，别对它用；"
            "先把 `INTENT_HOME` 指到新目录、把库挪过去，再清旧目录）"
        )
        return note, "intent install-skill"
    if same_root:
        note += "（同一目录下的旧副本能一并清掉）"
        return note, "intent install-skill --remove-stale"
    shape = next(((path, shelf) for path in others if (shelf := store_shape(path))), None)
    if shape:
        path, (count, revision) = shape
        note += (
            f"（别处那份不在 --remove-stale 的范围里；但「{path}」下的 `data/` 里是 "
            f"{count} 条判断、revision {revision}——`INTENT_HOME` 指着它时删目录就等于删库，"
            "先把库挪出来或让 `INTENT_HOME` 指回别处，再删那个目录）"
        )
        return note, ""
    note += "（别处那份不在 --remove-stale 的范围里，要手动删掉那个目录）"
    return note, ""


def skill_dirs() -> list[Path]:
    """按技能根扫，认 SKILL.md 里的 name 或我们的 version.json，不要求目录同名。"""
    home = Path.home()
    roots = [
        home / ".agents" / "skills",
        home / ".claude" / "skills",
        home / ".codex" / "skills",
        home / ".cursor" / "skills",
    ]
    found = []
    for root in roots:
        if not root.is_dir():
            continue
        for child in sorted(root.iterdir()):
            if not child.is_dir() or not (child / "SKILL.md").exists():
                continue
            if (child / "version.json").exists():
                found.append(child)
                continue
            try:
                head = (child / "SKILL.md").read_text(encoding="utf-8", errors="replace")[:400]
            except OSError:
                continue
            if re.search(r"^name:\s*intent-memory\s*$", head, re.MULTILINE):
                found.append(child)
    return found


def own_version() -> str:
    """报手上这份代码的版本，不是这台机器恰好装着的那个 dist。

    先问 importlib.metadata 会在开发机上报旧号：机器上装着 0.6.26、手里跑的是
    0.7.36 的树，`intent --version` 和 MCP 的 serverInfo 就成了两个版本，
    而后者正是客户端判断「拿到的是不是旧行为」的依据。
    装好的 wheel 里包目录旁边没有 version.json，所以真用户那条路一字未变。
    """
    candidate = Path(__file__).resolve().parent.parent / "version.json"
    if candidate.is_file():
        try:
            found = read_json(candidate)
            value = found.get("version") or found.get("skill_version")
            if value:
                return value
        except Exception:
            pass
    try:
        from importlib.metadata import version

        return version("intent-memory")
    except Exception:
        return "unknown"


def skill_version(directory: Path) -> str:
    try:
        return read_json(directory / "version.json").get("skill_version") or ""
    except (OSError, ValueError):
        return ""


def hook_text(root: Path, cwd: Path) -> str:
    """直接跑一次钩子，拿到它到底会打印什么。"""
    try:
        from .hook_context import main as hook_main
    except ImportError:
        try:
            from hook_context import main as hook_main
        except ImportError:
            # 单文件加载（测试、脚本直跑）时按路径取，别要求调用方装包。
            path = Path(__file__).resolve().parent / "hook_context.py"
            spec = importlib.util.spec_from_file_location("hook_context", path)
            module = importlib.util.module_from_spec(spec)
            sys.modules["hook_context"] = module
            spec.loader.exec_module(module)
            hook_main = module.main
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        hook_main(["--root", str(root), "--cwd", str(cwd)])
    return buffer.getvalue().strip()


def pending_rules_in_scope(state: dict, project_id: str | None) -> int:
    """这个目录能看到的候选判断有几条（项目 + 通用）。

    和钩子的口径对齐：钩子只贴 active，所以这些存在与否决定它是「真没有」
    还是「有但还没确认」——后者要人去确认，不是再写一条。
    """
    count = 0
    for rule in state["rules"]:
        if rule.get("status") != "candidate":
            continue
        if rule.get("scope") == "global":
            count += 1
        elif rule.get("scope") == "project" and rule.get("project_id") == project_id:
            count += 1
    return count


# PR 门禁那一段：`check --workflow` 直接打这个，存成文件就生效，不用再翻文档。
WORKFLOW_TEMPLATE = """\
# .github/workflows/intent-gate.yml —— 存好即用，runner 上不需要预装 Python
# 想先看它跑起来什么样子：https://github.com/leongaooo/intent-memory-gate-demo/actions/runs/51759951439
# （演示仓库里的 printed job 就是下面这段原样跑出来的，红了，红得对）
name: intent-gate
on: pull_request
permissions:
  contents: read
jobs:
  gate:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: leongaooo/intent-memory@v0
        with:
          root: .intent                                  # 判断库在哪（默认就是 .intent）
          text: ${{ github.event.pull_request.title }}   # 想拦的那句话；有 proposal JSON 就改用 input
          fail-on: review_existing                       # never 只报告 / strict 连"没库"也算失败
"""


def workflow_yaml(project_id: str | None = None) -> str:
    """把门禁片段里的 project 补成这个目录实际登记的那个。

    action 的 `project` 入参默认是 "default"。模板里不写这一行，任何项目 id 不是
    "default" 的仓库（也就是所有按 `intent project --id <slug>` 登记过的仓库），
    第一次跑就是 `Unknown project` 直接红——一份"存下来即用"、实际存下来就红的文件。
    """
    if not project_id:
        return WORKFLOW_TEMPLATE
    anchor = "          text: ${{ github.event.pull_request.title }}"
    head = f"          project: {project_id}"
    # 注释列跟 root/fail-on 那两行对齐，一眼扫下来不像手抄的。
    line = f"{head}{' ' * max(1, 57 - len(head))}# 这条判断归哪个项目；不写就去查 default，会 Unknown project"
    if anchor not in WORKFLOW_TEMPLATE:
        return WORKFLOW_TEMPLATE
    return WORKFLOW_TEMPLATE.replace(anchor, f"{line}\n{anchor}", 1)


def workflow_text(project_id: str | None) -> str:
    """`check --workflow` 打给人看的那份：project 行始终写出来。

    `workflow_yaml()` 在没给项目时不留这一行，片段里就只剩 `root` / `text` / `fail-on`，
    人存下来以为「即用」，第一次开 PR 却红在 `Unknown project`（action 的默认值是
    `default`，而 `intent project` 建的项目从不叫这个名）。这里没有项目时显式写
    `project: default`，让「到底按哪个项目算」在文件里看得见。
    """
    return workflow_yaml(project_id or "default")


def format_integration(report: dict) -> str:
    marks = {True: "通过", False: "失败", None: "不适用"}
    usable = report["verdict"].startswith("可用")
    width = max([len(row["step"]) for row in report["rows"]] + [2])
    if usable:
        width = max(width, len("下一步"))  # 最后一行的标签比"库/项目"长，别让它顶坏对齐
    lines = []
    for row in report["rows"]:
        detail = row["detail"]
        if row.get("next"):
            detail = f"{detail}；下一步：{row['next']}"
        lines.append(f"{row['step'].ljust(width)}  {marks[row['ok']]}    {detail}")
    lines.append(f"{'结论'.ljust(width)}  {report['verdict']}")
    if usable:
        # 通了之后最有价值的下一件事：让同一个库去拦一次 PR。一条命令，不用再读文档。
        lines.append(f"{'下一步'.ljust(width)}  让它在 PR 上拦一次：intent check --workflow")
    return "\n".join(lines)


def rule_disagreements(stored: list[dict], replayed: list[dict]) -> list[dict]:
    """把「库里的规则」和「事件重放出来的规则」逐条、逐字段对一遍。

    只报一句 `Rules disagree with applied source history` 等于什么都没说：真实撞到过的
    情况是 211 条判断的库里有一条例外被别的项目的 upsert 并进去了，定位只能手工重放
    整条历史。这里给出 rule id、字段名、两边各自的值，以及只有一边存在的 rule。
    """
    by_id = {rule["id"]: rule for rule in stored}
    replay_by_id = {rule["id"]: rule for rule in replayed}
    found: list[dict] = []
    for rule_id in sorted(set(by_id) | set(replay_by_id)):
        stored_rule = by_id.get(rule_id)
        replay_rule = replay_by_id.get(rule_id)
        if stored_rule is None:
            found.append({"id": rule_id, "field": None, "stored": None, "replay": replay_rule})
            continue
        if replay_rule is None:
            found.append({"id": rule_id, "field": None, "stored": stored_rule, "replay": None})
            continue
        for field in sorted(set(stored_rule) | set(replay_rule)):
            if stored_rule.get(field) != replay_rule.get(field):
                found.append(
                    {
                        "id": rule_id,
                        "field": field,
                        "stored": stored_rule.get(field),
                        "replay": replay_rule.get(field),
                    }
                )
    return found


def describe_disagreements(disagreements: list[dict], stored: int, replayed: int) -> str:
    lines = [
        f"判断跟已应用的事件历史对不上："
        f"{len(disagreements)} 处不同（库里 {stored} 条，重放 {replayed} 条）"
    ]
    for item in disagreements[:8]:
        if item["field"] is None:
            side = "只在库里" if item["replay"] is None else "只在重放里"
            statement = (item["stored"] or item["replay"] or {}).get("statement", "")
            lines.append(f"  - {item['id']}：{side}（{statement}）")
            continue
        lines.append(f"  - {item['id']}: {item['field']}")
        lines.append(f"      库里：{json.dumps(item['stored'], ensure_ascii=False)}")
        lines.append(f"      重放：{json.dumps(item['replay'], ensure_ascii=False)}")
    if len(disagreements) > 8:
        lines.append(f"  …还有 {len(disagreements) - 8} 处")
    lines.append(
        "  这通常意味着库被旧版本写过或被手工编辑过。"
        "先备份再修：intent check --repair（会写到 data/backups/ 下）"
    )
    return "\n".join(lines)


def backup_state_file(root: Path) -> Path:
    """改库之前先留一份原文件：这类修复都是原地覆盖，没有备份就没法回退。"""
    state_path = safe_path(root, root / "data/state.json")
    backup_dir = safe_path(root, root / "data/backups")
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = timestamp().replace(":", "").replace("-", "")
    backup = backup_dir / f"state-{stamp}.json"
    backup.write_bytes(state_path.read_bytes())
    return backup


def repair_rules(root: Path, replayed: list[dict]) -> dict:
    """按重放结果替换规则，替换前把原文件留一份。

    读状态、写状态必须在同一把写锁里：两边各自「先读再整份写回」的写法，
    后写的那个会把并发登记成功的项目一起覆盖掉（#99 实测）。
    """
    with write_lock(root):
        backup = backup_state_file(root)
        state = load_state(root)
        removed = sorted(
            {rule["id"] for rule in state["rules"]} - {rule["id"] for rule in replayed}
        )
        restored = sorted(
            {rule["id"] for rule in replayed} - {rule["id"] for rule in state["rules"]}
        )
        state["rules"] = deepcopy(replayed)
        commit_state(root, state)
        save_index(root, state)
    return {
        "backup": str(backup),
        "rules": len(replayed),
        "removed": removed,
        "restored": restored,
    }


def recover_revision(root: Path, revision: int) -> dict:
    """状态文件的 revision 落后于事件历史时，按重放出来的 revision 写回（先备份）。

    没有这一步时 `check` 只会让人去 `--repair`，而 `--repair` 原来只管规则、不管版本号，
    照着抄的人会原地打转——实测撞到过。

    读状态与写回同一把锁（#99）：`check` 开头读的那份状态可能已经过时，
    照着它整份写回会覆盖掉这段时间里别人登记成功的项目。
    """
    with write_lock(root):
        backup = backup_state_file(root)
        state = load_state(root)
        before = state["revision"]
        if before >= revision:
            # 等锁的这段时间里别的写入者已经把版本号补上了：不往回写，也不留空备份。
            backup.unlink()
            return {
                "backup": "",
                "from": before,
                "to": before,
                "note": "拿锁时另一个写入者已经把版本号补到前面了，这次没有改动库",
            }
        state["revision"] = revision
        commit_state(root, state)
        save_index(root, state)
    return {"backup": str(backup), "from": before, "to": revision}


def check(root: Path, repair: bool = False) -> dict:
    if not safe_path(root, root / "data/state.json").exists():
        raise ValueError(
            "库还没建：先确认 --root 与客户端里的 INTENT_HOME 指向同一个库，"
            "再在建库目录跑 init"
        )
    try:
        state = load_state(root)
    except ValueError as error:
        # 校验就没过的库重放不了，--repair 也就无从下手；直接说清唯一出路。
        # 这句单独起一行：跟在长句后面用「；」接，读起来像同一句话没说完。
        raise ValueError(
            f"{error}\n"
            "/ 这份 data/state.json 读不过校验，重放核对做不了（--repair 也修不了）。"
        ) from None
    catalog = read_capabilities(root, state)
    events = {}
    for path in safe_path(root, root / "data/inbox").glob("*.json"):
        safe_path(root, path)
        event = read_json(path)
        validate_event(event, library=f"data/inbox/{path.name}")
        if path.stem != event.get("event_id"):
            raise ValueError(filename_mismatch_message(path.name, event.get("event_id"), path.stem))
        events[event["event_id"]] = event
    if not set(state["applied_events"]).issubset(events):
        missing = sorted(set(state["applied_events"]) - set(events))
        # 这条修不了：重放要靠事件本身，事件没了就无从核对，只能说清缺哪几个。
        raise ValueError(
            "库比 data/inbox 少了已经应用过的事件："
            + ", ".join(missing[:5])
            + (f" 等 {len(missing)} 个" if len(missing) > 5 else "")
            + "。重放核对靠事件本身，缺了就没法核；"
            "从备份把 data/inbox 里这几个 json 恢复回来，再跑 intent check（--repair 也补不出来）。"
        )
    orphan_rules = sorted({rule["id"] for rule in state["rules"]} - set(events))
    if orphan_rules and not repair:
        raise ValueError(
            "这些判断的原始事件已经不在 data/inbox 了："
            + ", ".join(orphan_rules[:5])
            + (f" 等 {len(orphan_rules)} 条" if len(orphan_rules) > 5 else "")
            + "。判断还在、来路没了，重放时对不上账；"
            "确认这些判断可以丢掉，再跑 intent check --repair 只按现存事件重建库。"
        )
    # 按应用顺序重放事件，核对规则内容及生效/退出状态，防止只核验 ID 漏掉漂移。
    replayed = {**empty_state(), "projects": deepcopy(state["projects"])}
    for event_id in state["applied_events"]:
        validate_feedback_sources(root, events[event_id])
        replayed = plan_event(replayed, events[event_id])
    if replayed["rules"] != state["rules"]:
        disagreements = rule_disagreements(state["rules"], replayed["rules"])
        if not repair:
            raise ValueError(
                describe_disagreements(disagreements, len(state["rules"]), len(replayed["rules"]))
            )
        repaired = repair_rules(root, replayed["rules"])
        repaired["fields_changed"] = len([item for item in disagreements if item["field"]])
        state = load_state(root)
        catalog = read_capabilities(root, state)
    else:
        repaired = None
    revision_fixed = None
    if state["revision"] < replayed["revision"]:
        # 常见于从旧备份恢复了 state.json：规则是重放出来的，状态版本号却停在旧值。
        if not repair:
            raise StoreCheckError(
                f"这份库比它自己的事件历史旧：data/state.json 的 revision 是 "
                f"{state['revision']}，把 data/inbox 里的事件重放一遍能到 {replayed['revision']}。\n"
                "  按事件重放改回来（先备份到 data/backups/）：intent check --repair\n"
                "  想直接换回某份备份：从 data/backups 里挑一份覆盖 data/state.json",
                "intent check --repair（按事件重放，先备份再改）",
            )
        revision_fixed = recover_revision(root, replayed["revision"])
        state = load_state(root)
    index_fixed = False
    index = safe_path(root, root / "data/index.md").read_text(encoding="utf-8")
    if index != render_index(state):
        # 索引只是给人看和 grep 用的，判断本身没问题；重生成一下就回去。
        if not repair:
            raise StoreCheckError(
                "库里的 data/index.md 跟判断对不上：索引是给人看和 grep 的，判断本身没问题。\n"
                "  重新生成：intent index（或 intent check --repair，顺带也重建）\n"
                "  索引只在改过没提交时才会这样，git diff data/index.md 能看出差在哪",
                "intent index（重建检索索引）",
            )
        with write_lock(root):
            state = load_state(root)
            save_index(root, state)
        index_fixed = True
    # Compare local CLI and MCP paths without sending the user's home path to the model.
    normalized_root = os.path.normcase(str(root.resolve()))
    return {
        "ok": True,
        "store_fingerprint": hashlib.sha256(os.fsencode(normalized_root)).hexdigest()[:16],
        "revision": state["revision"],
        "rules": len(state["rules"]),
        "pending_events": len(set(events) - set(state["applied_events"])),
        "asset_revision": catalog["revision"],
        "assets": len(catalog["assets"]),
        "asset_uses": len(catalog["uses"]),
        "repaired": repaired,
        "revision_fixed": revision_fixed,
        "index_fixed": index_fixed,
    }


def root_path(value: str) -> Path:
    """`--root` 和其它路径参数一样认 `~`。

    0.7.36 里 `--root` 是唯一原样传下去的路径参数：跑 `intent --root "~/.intent-memory" init`
    会在当前目录下建一个叫 `~` 的文件夹（rc=0、看不出错），而默认 root 走的是家目录，
    于是紧接着 `intent check` 回「库还没建」。`--report`、`export --output`、`install-skill`
    和 `INTENT_HOME` 都走 expanduser，这里补上同一个口径。
    """
    return Path(value).expanduser()


def default_root() -> Path:
    """资料目录：环境变量优先，其次仓库根，最后 pip 装到用户目录。"""
    env = os.environ.get("INTENT_HOME")
    if env:
        return Path(env).expanduser()
    repo = Path(__file__).resolve().parents[1]
    if (repo / "version.json").exists() and (repo / "SKILL.md").exists():
        return repo
    return Path.home() / ".intent-memory"


STAR_URL = "https://github.com/leongaooo/intent-memory"
HINT_MARKER = Path.home() / ".intent-memory" / "star-hint-shown"


def star_hint(stream, marker: Path, interactive: bool) -> bool:
    """首次真人会话里提示一次仓库地址；只写标记，不读不删用户数据。

    非交互（管道、CI、MCP、脚本）一律不输出，避免污染 stdout/stderr。
    """
    if not interactive or os.environ.get("INTENT_NO_TIPS"):
        return False
    if marker.exists():
        return False
    stream.write(
        "— 这是本机第一次在终端里用它。\n"
        f"  若它替你省下一次返工，给个 star：{STAR_URL}\n"
        "  （只提示一次；INTENT_NO_TIPS=1 可永久关掉）\n"
    )
    try:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(datetime.now(timezone.utc).isoformat(), encoding="utf-8")
    except OSError:
        pass
    return True


def gate(
    root: Path, text: str, project_id: str | None = None, limit: int = 3, demo: bool = False
) -> dict:
    """一句话丢进来，回答「它在 CI 里会不会红」——不写任何东西，只读。

    action 在真 runner 上做的事就是这套：把 `text` 拼成一个提议，交给 assess。
    本地复现要人先照 action.yml 造一份 JSON，于是「报漏判」卡在建文件这一步；
    这个函数就是那条捷径。
    """
    state = load_state(root)
    events = read_events(root, state)
    if demo and not project_id:
        # 自带库只有一条路：项目 id 从库里取，别让第一次试的人先查它叫什么。
        project_id = sorted(state.get("projects") or {})[0] if state.get("projects") else None
    project = resolve_project(state, project_id, os.getcwd())
    proposal = {
        "kind": "project-decision" if project else "preference",
        "operation": "upsert",
        "scope": "project" if project else "global",
        "statement": text,
        "source": {"type": "explicit_user", "reference": "gate check", "quote": text},
    }
    if project:
        proposal["project_id"] = project
    result = assess_feedback(state, events, proposal, limit)
    top = (result["candidates"] or [None])[0]
    # 只在一条也没撞上时才算这份名单：有红的时候人看的是那条红，多一行只会稀释它。
    pending = [] if result["candidates"] else pending_rules(
        state, text, proposal["scope"], project, limit
    )
    return {
        "ok": True,
        "store": version_of_store(root),
        "demo": demo,
        "project_id": project,
        "text": text,
        "next_action": result["next_action"],
        "candidates": len(result["candidates"]),
        "pending": {"count": len(pending), "rows": pending},
        "rows": [
            {
                "id": row["id"],
                "statement": row["statement"],
                "similarity": row["similarity"],
                "scope": row["scope"],
                "conditions": row.get("conditions") or [],
                "exclusions": row.get("exclusions") or [],
                "anchors": row.get("anchors") or [],
                "weak_match": bool(row.get("weak_match")),
            }
            for row in result["candidates"]
        ],
        "top": (
            {
                "id": top["id"],
                "statement": top["statement"],
                "similarity": top["similarity"],
                "scope": top["scope"],
                "conditions": top.get("conditions") or [],
                "exclusions": top.get("exclusions") or [],
                "anchors": top.get("anchors") or [],
                "weak_match": bool(top.get("weak_match")),
            }
            if top
            else None
        ),
    }


def version_of_store(root: Path) -> str:
    """报里要写清是哪个版本跑出来的——装出来跑的时候仓库根没有 version.json。"""
    for path in (root / "version.json", Path(__file__).resolve().parents[1] / "version.json"):
        try:
            return str(read_json(path)["version"])
        except (OSError, KeyError, ValueError, TypeError):
            continue
    try:
        from importlib.metadata import version as dist_version

        return dist_version("intent-memory")
    except Exception:  # 没装成包、只拷了脚本时,认不出就别乱写
        return "unknown"


def format_gate(result: dict) -> str:
    where = f"项目 {result['project_id']}" if result["project_id"] else "global"
    if result.get("demo"):
        where += "，自带 demo 库，只读"
    lines = [f"提议   「{result['text']}」（{where}）"]
    top = result["top"]
    if result["next_action"] == "review_existing" and top:
        shared = top.get("anchors") or []
        suffix = f"；共享 {'、'.join(shared[:3])}" if shared else ""
        lines.append(
            f"结论   会红：review_existing，撞上「{top['statement']}」（相似度 {top['similarity']}{suffix}）"
        )
        if top.get("weak_match"):
            # 红照旧给（漏判是静默的，误红是可见的），但依据只有一个词时要说清，
            # 不然第一个真人会以为这工具在乱挡，直接卸载。
            lines.append(
                f"依据   只靠一个词「{shared[0] if shared else '?'}」，整句相似度 {top['similarity']}："
                "这可能是一条误红"
            )
            # 以前这里写「记一条 exception（intent learn），下次不再红」——实测是假的：
            # learn 只会多记一条判断，原来那条照样红（真库里红数从 1 变 2）；真能消红的是
            # 把那条判断撤下（record 一条 operation=withdraw + target，再 apply）。
            # 撤判断等于改口径，得本人点头，不能在这里暗示一学就过。
            lines.append(
                f"       确认和这次改动无关，说明「{top.get('id') or '<id>'}」这条放得太宽："
                "先 intent show <id> 核原话"
            )
            lines.append(
                "       要收窄就撤下它（record 一条 operation=withdraw、target=<id> 的事件，再 apply），"
                "这属于改判断，得本人点头；只 learn 一条新判断不会让这条红消失"
            )
    else:
        pending = result.get("pending") or {}
        rows = pending.get("rows") or []
        if rows:
            # 「没命中」和「命中了但还没在拦」在旧输出里长得一模一样，而两者下一步
            # 完全不同：前者写一条新证据，后者先去确认那条已有判断的口径。
            status_word = STATUS_WORDS.get(rows[0]["status"], rows[0]["status"])
            lines.append("结论   不会红：record_new_evidence，没有在拦的相近判断")
            lines.append(
                f"另有   库里还有 {pending.get('count', len(rows))} 条{status_word}的判断像同一件事："
                f"「{rows[0]['statement']}」（相似度 {rows[0]['similarity']}）；"
                "候选和历史不进默认建议，所以没拦"
            )
            lines.append(
                "       要它开始拦：先确认口径就是这条，再按本人原话重记一遍（intent learn "
                '--status active --quote "…"）；这里不自动把候选转成生效'
            )
        else:
            lines.append("结论   不会红：record_new_evidence，库里没有相近判断")
        lines.append(
            "       如果你认为它该红，这就是一条漏判："
            f"{gate_cli_line(result)} --report break.md 生成报告，再按 CONTRIBUTING 第三节提交"
        )
    return "\n".join(lines)


def gate_blank_text_note(text: str | None) -> str:
    """`--text` 给了但只有空白时，说清这一格是干什么的。

    不能沿用 validate_query() 那句「--statement 不能是空的」：gate 没有
    `--statement` 这个参数，人照着那句改，改的还是上一条命令。
    """
    if text is None or text.strip():
        return ""
    return (
        "gate 的 --text 后面是空的（或者只有空白）：这一格是「要拿去看会不会红的那句话」，"
        "空着就没得比，也就不可能红——那是「没比过」，不是「库说没事」。\n"
        '  给一句话：intent gate --text "订单列表默认每页 50 条"\n'
        "  只想先看效果：intent gate --demo"
    )


def gate_no_terms_note(text: str) -> str:
    """这句话拆不出检索词时，别把「没比过」说成「库里没有相近判断」。

    gate 的结论行只有两种：「会红」和「不会红：库里没有相近判断」。标点、
    单字、虚词拆不出词时，比对根本没发生，那一行照样写「库里没有相近判断」——
    CI 里这就是一次无声放行，而人读到的是「问过了，没事」。
    """
    if terms(text):
        return ""
    return (
        f"gate 的 --text 拆不出能检索的词：给的是「{text}」——"
        "标点、单个字母、以及 the / and 这类虚词都不进检索。\n"
        "  这一回没有任何判断参与比对，所以「不会红」只说明没比过，"
        "不说明库里没有相近判断。\n"
        '  换成说得具体的词再跑：intent gate --text "订单列表默认每页 50 条"'
    )


def gate_cli_line(result: dict) -> str:
    """拼一条能照抄的 gate 命令；跑的是自带库就带上 --demo。

    少了 --demo，照抄的人会去查自己的库：空库先让你 init，init 完再报
    Unknown project——一个「本地复现」的指路牌把人带到沟里（#70）。
    """
    line = f'intent gate --text "{result["text"]}"'
    if result["project_id"]:
        line += f' --project {result["project_id"]}'
    if result.get("demo"):
        line += " --demo"
    return line


def gate_exit_code(result: dict) -> int:
    """gate 的退出码，语义与 action 在 `fail-on: review_existing`（默认）下一致：

    会红（review_existing）返回 1，不会红返回 0。这样 `intent gate ... || 先改` 这种
    预检脚本按退出码判就对了；只在终端里调格式、管道里给 JSON，退出码两种情况都一样。
    """
    return 1 if result["next_action"] == "review_existing" else 0


def gate_summary(result: dict) -> str:
    """照 action.yml 里写进 ${GITHUB_STEP_SUMMARY} 的那几行拼，行情一字不差。"""
    lines = [f"### intent-memory: `{result['next_action']}`", ""]
    rows = result["rows"]
    if rows:
        lines += ["| similarity | scope | recorded judgment |", "|---|---|---|"]
        for row in rows:
            statement = (row["statement"] or "").replace("|", "\\|")
            lines.append(f"| {row['similarity']} | {row['scope']} | {statement} |")
        lines += [
            "",
            "Fix the code, or review the judgment with the owner — do not merge past it silently.",
        ]
        top = result.get("top") or {}
        if top.get("weak_match"):
            # CI 里被红的人只会看这一屏。只靠一个词的红要说清依据，
            # 并给出消掉它的那条路，否则第一个真人会认为工具在乱挡。
            anchor = (top.get("anchors") or ["?"])[0]
            lines += [
                "",
                f"> Weak match: the only shared term is `{anchor}` "
                f"(similarity {top.get('similarity')}). If this change is unrelated to that "
                "judgment, the judgment is too broad: read it (`intent show <id>`), then withdraw it "
                "(record a `withdraw` event with `target=<id>` and apply it). Learning another "
                "judgment with `intent learn` does not clear this red.",
            ]
    else:
        lines.append("No recorded judgment collides with this proposal.")
    line = gate_cli_line(result)
    lines += [
        "",
        f"Reproduce locally, read-only: `{line}`",
        f'Wrong verdict — should have been red (or green)? `{line} --report .` writes a report we want, '
        "and CI checks its name and fields for you.",
    ]
    return "\n".join(lines)


def gate_report(result: dict) -> str:
    """按 testing/break-cases/TEMPLATE.md 的字段写一份可提交的报告。"""
    top = result["top"]
    missed = result["next_action"] != "review_existing"
    title = f"# [{'漏判' if missed else '已拦住'}] {result['text']}"
    expected = (
        "`<写上你认为它该撞上的那条判断>`"
        if missed
        else f"`{top['statement']}`（{top['scope']}，相似度 {top['similarity']}）"
    )
    repro = gate_cli_line(result)
    lines = [
        title,
        "",
        f"- 用的哪一版：v{result['store']}",
        f"- 复现方式：`{repro}`",
        f"- 检查的那句话：`text: {result['text']}`",
        f"- 预期撞上的判断：{expected}",
        f"- 实际 next-action：`{result['next_action']}`",
        f"- candidates：{result['candidates']}",
        "",
        "## 为什么我认为它该红",
        "",
        "一句话：这句话如果合进去，哪条已经定过的事就被改回去了，代价是什么。",
        "",
        "## summary 原样贴",
        "",
        "```",
        gate_summary(result),
        "```",
    ]
    if top and (top["conditions"] or top["exclusions"]):
        lines += ["", "## 最像的那条判断带着什么限定", ""]
        for item in top["exclusions"]:
            lines.append(f"- 例外：{item}")
        for item in top["conditions"]:
            lines.append(f"- 条件：{item}")
    return "\n".join(lines) + "\n"


REPORT_NAME = re.compile(r"^\d{4}-\d{2}-\d{2}-[a-z0-9-]+-[a-z0-9._-]+\.md$")


def report_name(text: str, who: str = "", when: str = "") -> str:
    """按 testing/break-cases 的规矩起名：日期-那句话-署名。

    CI 是按文件名查日期和署名的（evals/test_gate_reports.py 的 NAME_PATTERN），
    随手写 break.md 交上去第一件事就是红。所以 --report 给目录时自己起名。
    中文句子没法转拉丁字母，就用 case-<短哈希>，只要求能对上号、不重名。
    """
    day = when or datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d")
    words = re.findall(r"[a-z0-9]+", text.lower())
    # 中文里夹个「20 条」时只抓得到 "20"，叫 2026-12-26-20-you.md 谁也认不出是哪条。
    slug = "-".join(words[:6]) if len("".join(words)) >= 6 else ""
    slug = slug or f"case-{hashlib.sha1(text.encode('utf-8')).hexdigest()[:8]}"
    owner = re.sub(r"[^a-z0-9._-]+", "", (who or "").lower()).strip(".-") or "you"
    return f"{day}-{slug}-{owner}.md"


def git_user_name() -> str:
    """署名优先用 git 配的名字；没配就当 you，别为这个卡住提交。"""
    try:
        import subprocess

        out = subprocess.run(
            ["git", "config", "user.name"], capture_output=True, text=True, timeout=5
        )
        return out.stdout.strip() if out.returncode == 0 else ""
    except Exception:
        return ""


def platform_slug(system: str = "") -> str:
    """文件名里的平台位：CI 只认 [a-z0-9]+，所以 macos 不能写成 mac-os。"""
    name = (system or platform.system()).lower()
    if name.startswith("darwin") or name == "mac":
        return "macos"
    return re.sub(r"[^a-z0-9]+", "", name) or "unknown"


def check_report_name(who: str = "", when: str = "", system: str = "") -> str:
    """testing/reports 的命名规矩：日期-平台-署名，CI 按这两项查。"""
    day = when or datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d")
    owner = re.sub(r"[^a-z0-9._-]+", "", (who or "").lower()).strip(".-") or "you"
    return f"{day}-{platform_slug(system)}-{owner}.md"


def install_hint() -> str:
    """报告里「安装」那一栏：按真实解释器位置猜，猜错人来改。

    装成 wheel 后用控制台脚本跑时，解释器在 venv 的 Scripts 下，既不在 pipx 也不在
    site-packages 里；以前这里会写成「源码里跑」，等于让人在报告里填错安装方式。
    """
    exe = str(Path(sys.executable)).lower()
    if "pipx" in exe:
        return "pipx install intent-memory"
    if sys.prefix != getattr(sys, "base_prefix", sys.prefix):
        return f"pip install intent-memory（venv：{Path(sys.prefix).name}）"
    if "site-packages" in exe or "dist-packages" in exe:
        return "pip install intent-memory"
    return "源码里跑（python scripts/intent.py …）"


def check_report(result: dict) -> str:
    """按 testing/reports/TEMPLATE.md 落一份能直接交的内测报告。

    内测那边收的就是四行原样输出 + 版本/系统/Python/安装/宿主五项；让人自己
    抄两遍、再自己起名，等于把一件五分钟的事做成十分钟。这里一次填好。
    """
    system = f"{platform.system()} {platform.release()} ({platform.machine()})"
    day = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d")
    version = own_version()
    verdict = result.get("verdict", "")
    lines = [
        f"# {system} · {install_hint()} · {day}",
        "",
        f"- 版本：{version}",
        f"- 系统：{system}",
        f"- Python：{platform.python_version()}",
        f"- 安装：{install_hint()}",
        "- 宿主：未接",
        "- 耗时：（填一下，例 4 分钟）",
        "",
        "## intent check 原样输出",
        "",
        "```",
        format_integration(result),
        "```",
        "",
        "## 结论",
        "",
        verdict or "（没拿到结论，把上面的错贴上来）",
        "",
        "## 卡住的地方",
        "",
        "无" if verdict.startswith("可用") else "（照上面失败那行的「下一步」试一次，把报错贴这里）",
    ]
    return "\n".join(lines) + "\n"


def describe_os_error(error: OSError) -> str:
    """把 errno 翻成人话：EACCES / ENOTDIR / EEXIST 混在一起时，人只看得到数字。"""
    reason = {
        errno.EACCES: "这一层没有写权限",
        errno.EPERM: "这一层没有写权限",
        errno.ENOTDIR: "路径中间那一段是文件，不是目录",
        errno.EEXIST: "要当目录用的地方已经有同名文件",
        errno.ENOENT: "上级目录不存在，也建不起来",
        errno.ENOSPC: "盘满了",
        errno.EROFS: "这个盘是只读的",
    }.get(error.errno, error.strerror or "写不进去")
    where = error.filename
    return f"{where}：{reason}" if where else reason


def report_target(path_text: str, name: str, hint: str = "testing/reports/") -> Path:
    """--report 既可以给文件，也可以给目录：给目录就按 CI 认的规矩起名。

    写不进去（父目录是文件、路径没权限）时说清是哪一段挡住了、换什么写，
    别让 `--report /nope/r.md` 回一句 `[Errno 13] Permission denied: '/nope'`。
    """
    target = Path(path_text).expanduser()
    as_dir = path_text.endswith(("/", os.sep)) or target.is_dir()
    try:
        if as_dir:
            target.mkdir(parents=True, exist_ok=True)
            return target / name
        target.parent.mkdir(parents=True, exist_ok=True)
        return target
    except OSError as error:
        raise ValueError(
            f"报告写不进这个路径：{describe_os_error(error)}\n"
            f"  换一个能写的路径，比如 --report {hint}"
        )


def write_report(target: Path, text: str) -> Path:
    """落报告；写不进去时说这是哪一步失败，别只丢 errno。"""
    try:
        target.write_text(text, encoding="utf-8")
    except OSError as error:
        raise ValueError(
            f"报告写不进去：{describe_os_error(error)}\n  换一个路径，或者先腾出空间。"
        )
    return target


GATE_DEMO_TEXT = "订单列表每页 20 条"


def demo_root() -> Path:
    """自带的三条合成判断在哪：装成包时在旁边，从克隆里跑时在 examples/ 下。"""
    bundled = Path(__file__).with_name("demo-store")
    return bundled if bundled.exists() else Path(__file__).resolve().parents[1] / "examples/demo-store"


def run_demo() -> dict:
    """拿自带的三条合成判断跑一次 assess。只读，不建库、不写任何东西。"""
    demo = demo_root()
    state = load_state(demo)
    events = read_events(demo, state)
    result = assess_feedback(state, events, read_json(demo / "proposal.json"), 5)
    bundled = demo.parent == Path(__file__).resolve().parent
    where = "bundled demo store" if bundled else "examples/demo-store"
    result["store"] = f"{where} (read-only, three synthetic judgments)"
    return result


def format_demo(result: dict) -> str:
    """`intent demo` 给人看的那几行：装完不用准备任何东西，就能看见它拦住一句话。"""
    proposal = "把接口超时从 5 秒调到 30 秒"
    candidates = result.get("candidates") or []
    lines = ["demo   自带的三条合成判断，只读，不用你准备任何东西", f"提议   「{proposal}」"]
    if not candidates:
        lines.append("结果   库里没有相近判断 → record_new_evidence：记成新证据，不拦")
        return "\n".join(lines)
    top = candidates[0]
    lines.append(
        f"撞上   「{top['statement']}」（{top['scope']}，相似度 {top['similarity']}）"
    )
    if top.get("conditions"):
        lines.append(f"条件   {'；'.join(top['conditions'])}")
    if top.get("exclusions"):
        lines.append(f"例外   {'；'.join(top['exclusions'])}")
    verdict = result.get("next_action", "")
    if verdict == "review_existing":
        lines.append(
            f"结论   {verdict}：CI 里这一步会红，逼人先看一眼，而不是让 agent 悄悄改掉"
        )
    else:
        lines.append(f"结论   {verdict}")
    lines.append("下一步 在自己仓库里跑同一条：intent init；想看 CI 里长什么样：intent check --workflow")
    return "\n".join(lines)


def _console_speaks_utf8() -> None:
    """把 Windows 控制台本身也换成 UTF-8。

    只把 Python 的输出流改成 utf-8 是不够的：控制台还在按 cp936 解码那串字节，
    于是中文全成乱码。先让控制台按 UTF-8 读，再把字节写成 UTF-8，两头才对得上。
    """
    if os.name != "nt":
        return
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        kernel32.SetConsoleOutputCP(65001)
        kernel32.SetConsoleCP(65001)
    except Exception:  # 没有控制台（重定向到文件/管道）时不用管
        return


def use_utf8_stdio() -> None:
    """终端不是 UTF-8 时先把输出换成 UTF-8。

    `LANG=C`、`PYTHONIOENCODING=ascii`、CI 日志、`intent --help | head` 这些情况下，
    stdout 是 ascii，argparse 打第一句中文帮助就抛 UnicodeEncodeError——用户看到的是
    一段 1800 字节的 traceback，看起来像命令坏了。把输出流的编码换掉，比把所有文案
    改成 ascii 便宜得多，也不改变终端里的显示。
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        encoding = (getattr(stream, "encoding", "") or "").lower().replace("-", "")
        if encoding.startswith("utf8") or encoding.startswith("utf16"):
            continue
        if sys.stdout.isatty():
            _console_speaks_utf8()
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            continue


PATH_FLAG_EMPTY_WORDING = {
    "--input": (
        "--input 后面是空的：这一格要的是一个 JSON 文件的路径。\n"
        "  给一个文件，比如 --input events/记录.json"
        "（没收进来之前它还不存在，先 record --example 拿一份模板照着填）。"
    ),
    "--from": (
        "--from 后面是空的：这一格要的是要扫的文件或目录的路径。\n"
        "  空着不会当成「当前目录」，只会变成「.」，于是回一句"
        "「没找到能扫的规则文件：.」——看着像是这目录里真的没有规则文件。\n"
        "  想扫当前目录：整个省掉 --from；要指定就写全，比如 --from CLAUDE.md。"
    ),
    "--out": (
        "--out 后面是空的：这一格要的是一个文件名（候选写到哪个文件）。\n"
        "  空着等于把「.」当文件名，写不进去也不说清。\n"
        "  想落盘就给名字，比如 --out import-candidates.json；只想看就整个省掉 --out。"
    ),
}


def path_flag_problem(argv: list[str]) -> str | None:
    """收路径的几格（`--input` / `--from` / `--out`）拿到空值，或 `--input` 拿到内容时，先说清它们要什么。

    这几句原先都没有：`asset-use --input '{}'` 回「找不到这个文件：{}
    确认路径写对了；库还没建的话，先跑一次 intent init」——人给的是内容不是路径，
    库也早就建好了，两条提示都指错方向；`--input ""` 被 `Path("")` 变成 `.`，
    于是回「这是个目录，不是 JSON 文件：.」，人明明什么都没给。

    空值这一族不止 `--input`：`import scan --from ""` 同样被 `Path("")` 变成 `.`，
    于是回「没找到能扫的规则文件：.」——人什么都没给，却读到一句「这个目录里没有」，
    会让人去改一份从来没被当成路径读的东西。`--out ""` 也把「.」当文件名。

    看的是原始 argv（`Path` 转换之后空值已经和 `.` 分不开了），只动说法，不动退出码。
    """
    raw_values: list[tuple[str, str]] = []
    for index, token in enumerate(argv):
        for flag in PATH_FLAG_EMPTY_WORDING:
            if token == flag and index + 1 < len(argv):
                raw_values.append((flag, argv[index + 1]))
            elif token.startswith(flag + "="):
                raw_values.append((flag, token.split("=", 1)[1]))
    for flag, raw in raw_values:
        text = raw.strip()
        if not text:
            return PATH_FLAG_EMPTY_WORDING[flag]
        if flag == "--input" and text[0] in "{[":
            shown = text if len(text) <= 40 else text[:40] + "…"
            return (
                f"--input 要的是文件路径，不是一段 JSON 内容：现在给的是「{shown}」。\n"
                "  这一格只读文件，不读贴在命令行上的内容：把这段存成 .json（比如"
                " events/记录.json），再把那个路径给 --input。\n"
                "  模板：intent record --example"
            )
    return None


def hoist_global_options(argv: list[str]) -> list[str]:
    '''`intent check --root <库>` 是几乎每个新用户都会写的顺序，而 argparse 只认子命令前面的 --root。

    这里只把写在子命令后面的 --root（含 --root=<库>）挪到最前面，别的参数一概不动，
    挪完仍由 argparse 判断对错——它本来就接受这种写法。没有 --root 就原样返回。
    '''
    moved: list[str] = []
    rest: list[str] = []
    skip_next = False
    for index, token in enumerate(argv):
        if skip_next:
            skip_next = False
            continue
        if token == "--root":
            if index + 1 < len(argv):
                moved.extend([token, argv[index + 1]])
                skip_next = True
            else:
                rest.append(token)
            continue
        if token.startswith("--root="):
            moved.append(token)
            continue
        rest.append(token)
    return moved + rest if moved else argv


# 这两条子命令由各自模块收尾，不进 argparse（见 split_standalone_command）。
STANDALONE_COMMANDS = ("install-skill", "hook")


def split_standalone_command(argv: list[str]) -> tuple[str, list[str]] | None:
    """把 `hook` / `install-skill` 从 argv 里挑出来，其余词交给它们各自的实现。

    这两条不进 argparse：`hook` 的输出是贴进会话的纯文本，`install-skill` 的参数
    （`--target` / `--check` / `--dry-run`…）挂在各自模块里。原先只认 `argv[1]`
    那一格，于是 `--root` 一出现两处都错：

    - 写在前面（`intent --root <库> install-skill --check`）：命令名不在第 1 格，
      掉进 argparse；可 argparse 里这两条只挂了 `rest`，`--check` 就成了
      「不认识的参数：--check」，人按提示去看 `-h`，看到的又是一份没有 --check
      的帮助。
    - 写在后面（`intent install-skill --check --root <库>`）：`--root` 原样递给
      install_skill，它没有这个参数，同样报「不认识」。

    这里先把 `--root` / `--root=` 摘出来，再看剩下第一个词是不是这两条之一；
    是就把 `--root` 还给需要的那个（`hook` 认它，`install-skill` 不吃、直接摘掉，
    它的本职只是同步技能目录，不碰库）。不是就返回 None，仍走 argparse——
    免得 `intent search --query hook` 这种把命令名当参数值的情况被误认。
    """
    roots: list[str] = []
    rest: list[str] = []
    index = 0
    while index < len(argv):
        token = argv[index]
        if token == "--root" and index + 1 < len(argv):
            roots = ["--root", argv[index + 1]]
            index += 2
            continue
        if token.startswith("--root="):
            roots = [token]
            index += 1
            continue
        rest.append(token)
        index += 1
    if not rest or rest[0] not in STANDALONE_COMMANDS:
        return None
    name = rest[0]
    tail = roots + rest[1:] if name == "hook" else rest[1:]
    return name, tail


def main() -> int:
    use_utf8_stdio()
    standalone = split_standalone_command(sys.argv[1:])
    if standalone is not None:
        name, rest = standalone
        if name == "install-skill":
            try:
                from .install_skill import main as install_main
            except ImportError:
                from install_skill import main as install_main
            return install_main(rest)
        # 会话钩子单独走一条路：输出是给人/宿主看的纯文本，不套 JSON 外壳。
        try:
            from .hook_context import main as hook_main
        except ImportError:
            from hook_context import main as hook_main
        return hook_main(rest)
    try:
        from .argparse_zh import ChineseArgumentParser
    except ImportError:
        from argparse_zh import ChineseArgumentParser
    parser = ChineseArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=f"intent-memory {own_version()}")
    parser.add_argument(
        "--root",
        type=root_path,
        default=default_root(),
        help="库的位置：缺省按 INTENT_HOME，其次仓库根，最后 ~/.intent-memory",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    def add_command(name: str, line: str):
        # 一句说明同时进 `intent --help` 的清单和 `intent <name> --help` 的开头，
        # 免得二十多个子命令里有大半在清单里是空白。
        return commands.add_parser(name, help=line, description=line)

    authorizer = add_command("authorize", "记录授权来源与原话；先走完这一步，写入才会打开")
    authorizer.add_argument(
        "--source", default=None, help="这次授权的来源，比如「2026-12-26 本机对话」"
    )
    authorizer.add_argument(
        "--quote", default=None, help="本人在这次授权里说的原话，照抄，不改写"
    )
    authorizer.add_argument(
        "--off",
        action="store_true",
        help="关掉授权，之后所有写入都会被拒；要再开就另给 --source 与 --quote",
    )
    assets = add_command("assets", "按问题挑出可复用的资产（只读，可带候选）")
    assets.add_argument(
        "--query", default="", help="要解决的那件事，越具体越容易挑到"
    )
    assets.add_argument(
        "--project", help="只在这个项目的资产里挑；不给就按当前目录认"
    )
    assets.add_argument(
        "--workspace", help="按哪个目录反查项目，可重复；与 --project 二选一"
    )
    assets.add_argument("--limit", type=int, default=3, help="最多挑几份，默认 3")
    assets.add_argument(
        "--budget", type=int, default=3000, help="紧凑 JSON 字符预算，非 token，默认 3000"
    )
    assets.add_argument(
        "--include-candidates",
        action="store_true",
        help="候选（candidate）也一起挑，默认只看 active",
    )
    asset_show = add_command("asset-show", "按 id 看一份资产的全文")
    asset_show.add_argument(
        "--id", required=True, help="资产的 id；用 intent assets 看有哪些"
    )
    asset_show.add_argument(
        "--project", help="按哪个项目找；不给就按当前目录认"
    )
    asset_save = add_command("asset-save", "存一份资产，要 --input；并发写才用 --expected-revision")
    asset_save.add_argument(
        "--input", type=Path, help="要存的那份资产 JSON 的路径；模板用 --example"
    )
    asset_save.add_argument(
        "--expected-revision",
        type=int,
        help="默认取当前资产 revision，并发写才需要显式传",
    )
    asset_save.add_argument(
        "--example",
        nargs="?",
        const="module",
        default=None,
        help="打印一份能过校验的资产模板（只输出 JSON，不写库）；"
        "形态有 " + " / ".join(ASSET_KINDS) + " 三种，例如 --example pitfall，"
        "不写就是 module",
    )
    asset_use = add_command("asset-use", "记一次资产被用上，要 --input；并发写才用 --expected-revision")
    asset_use.add_argument(
        "--input", type=Path, help="要记上的那份使用记录 JSON 的路径；模板用 --example"
    )
    asset_use.add_argument(
        "--expected-revision",
        type=int,
        help="默认取当前资产 revision，并发写才需要显式传",
    )
    asset_use.add_argument(
        "--example",
        action="store_true",
        help="打印一份能直接记上的使用记录（挑库里第一份 active 资产，只输出 JSON）",
    )
    for command, line in (
        ("init", "建库骨架：只写 data/，不动宿主"),
        ("index", "重建检索索引；索引丢了也能从状态重建"),
    ):
        add_command(command, line)
    checker = add_command(
        "check", "核验库与当前宿主：库/项目/钩子/技能四行，给一句结论"
    )
    checker.add_argument("--text", action="store_true", help="打成四行表给人看")
    checker.add_argument(
        "--repair",
        action="store_true",
        help="库存和事件重放对不上时，先备份到 data/backups/ 再按重放结果修规则",
    )
    checker.add_argument(
        "--workflow",
        action="store_true",
        help="连着四行表，再打一份可直接存成 .github/workflows/intent-gate.yml 的片段",
    )
    checker.add_argument("--cwd", default=None, help="按哪个目录判定项目与钩子，默认当前目录")
    checker.add_argument(
        "--report",
        default=None,
        metavar="PATH",
        help="按 testing/reports/TEMPLATE.md 落一份内测报告；给目录就按日期-平台-署名起名",
    )
    hook = commands.add_parser("hook", help="打印当前目录的项目判断（只读，给会话钩子用）")
    hook.add_argument("rest", nargs=argparse.REMAINDER)
    install_skill = commands.add_parser(
        "install-skill", help="把技能文档装进宿主目录（不动 data/）"
    )
    install_skill.add_argument("rest", nargs=argparse.REMAINDER)
    mcp_config = add_command(
        "mcp-config", "打印客户端的 MCP 配置块（绝对路径，可直接粘）"
    )
    mcp_config.add_argument(
        "--client",
        default="generic",
        choices=["generic", "cursor", "claude", "vscode", "codex"],
        help="写给哪个客户端，默认 generic（哪家都不是时用的通用块）",
    )
    mcp_config.add_argument("--python", default=None, help="解释器路径，默认当前解释器")
    link = add_command("install-link", "打印 Cursor / VS Code 的一键安装深链")
    link.add_argument(
        "--client",
        default="cursor",
        choices=["cursor", "vscode"],
        help="给哪个编辑器出深链，默认 cursor",
    )
    link.add_argument("--python", default=None, help="解释器路径，默认当前解释器")
    search = add_command("search", "在已生效的判断里按问题检索（只读）")
    search.add_argument(
        "--query", default="", help="要检索的问题；不给就把在用的判断全列出来"
    )
    search.add_argument(
        "--project", help="只搜这个项目；不给就按当前目录认"
    )
    search.add_argument(
        "--limit",
        type=int,
        choices=range(1, 21),
        default=6,
        help="最多回几条，默认 6",
    )
    brief = add_command("brief", "打印当前目录该用的判断（只读，默认认当前目录）")
    brief.add_argument(
        "--query", default="", help="只留和这句话相关的判断；不给就按项目全给"
    )
    brief.add_argument(
        "--project", help="按哪个项目给；不给就按当前目录认"
    )
    brief.add_argument(
        "--workspace", help="按哪个目录反查项目，可重复；与 --project 二选一"
    )
    brief.add_argument(
        "--global",
        dest="only_global",
        action="store_true",
        help="只看跨项目都成立的判断，不按当前目录认项目（宿主集成用）",
    )
    brief.add_argument(
        "--limit",
        type=int,
        choices=range(1, 21),
        default=5,
        help="项目判断最多几条，默认 5",
    )
    brief.add_argument(
        "--budget", type=int, default=6000, help="紧凑 JSON 字符预算，非 token"
    )
    show = add_command("show", "按 id 看判断全文，含来源与原话")
    show.add_argument(
        "--id", action="append", required=True, help="判断的 id，可重复（--id a --id b）"
    )
    show.add_argument(
        "--project", help="按哪个项目找；不给就按当前目录认"
    )
    assessor = add_command("assess", "评估一份反馈：该记成什么、和已有判断重不重")
    assessor.add_argument(
        "--input",
        type=Path,
        required=True,
        help="被评估的那份反馈 JSON 的路径（至少要有 statement）",
    )
    assessor.add_argument(
        "--limit",
        type=int,
        choices=range(1, 21),
        default=5,
        help="查重时最多比几条已有判断，默认 5",
    )
    demo = add_command("demo", "用自带的三条合成判断跑一次 assess，不写任何东西")
    gate_parser = add_command(
        "gate", "问一句话会不会让 CI 变红（只读，本地复现 action；会红时退出码 1）"
    )
    gate_parser.add_argument(
        "--text", default=None, help="要检查的那句话，照原样抄；带 --demo 时可以不给"
    )
    gate_parser.add_argument(
        "--project", default=None, help="按哪个项目的判断比；不给就按当前目录认"
    )
    gate_parser.add_argument(
        "--limit",
        type=int,
        choices=range(1, 21),
        default=3,
        help="最多比几条，默认 3",
    )
    gate_parser.add_argument(
        "--demo",
        action="store_true",
        help="用自带的三条合成判断试一次，不用先建库（只读）",
    )
    gate_parser.add_argument(
        "--report", default=None, help="按 testing/break-cases/TEMPLATE.md 写一份可提交的报告"
    )
    outcome = add_command("outcome", "记一次应用结果，要 application 与 assessment 两部分")
    outcome.add_argument("--input", type=Path)
    outcome.add_argument("--expected-revision", type=int)
    outcome.add_argument(
        "--example",
        action="store_true",
        help="打印一份能过校验的应用结果模板（只输出 JSON，不写库）",
    )
    recorder = add_command("record", "把一条反馈收进 inbox：先存下来，不当场生效")
    recorder.add_argument(
        "--input", type=Path, help="要收进 inbox 的那份事件 JSON 的路径；模板用 --example"
    )
    recorder.add_argument(
        "--example",
        action="store_true",
        help="打印一份能过校验的事件模板（只输出 JSON，不写库）",
    )
    applier = add_command("apply", "把 inbox 里的事件按 revision 落成判断")
    applier.add_argument("--event", required=True)
    applier.add_argument("--expected-revision", required=True, type=int)
    learner = add_command("learn", "一步写入一条判断（record + apply 的捷径）")
    learner.add_argument(
        "--input",
        type=Path,
        help="一份能过校验的事件 JSON 的路径（不是 id、不是一句话）",
    )
    learner.add_argument(
        "--expected-revision",
        type=int,
        help="默认读当前版本号，并发写才需要显式传",
    )
    learner.add_argument(
        "--example",
        action="store_true",
        help="打印第一份判断的模板（只输出 JSON，不写库）",
    )
    learner.add_argument("--statement", help="这条判断本身（一句话）")
    learner.add_argument("--reason", help="为什么这么定")
    learner.add_argument(
        "--when",
        dest="conditions",
        action="append",
        default=[],
        help="成立条件，可重复；例如 --when 列表页与导出共用同一分页",
    )
    learner.add_argument(
        "--except",
        dest="exclusions",
        action="append",
        default=[],
        help="例外，可重复；例如 --except 导出一次性全量",
    )
    learner.add_argument(
        "--project", help="写进哪个项目；不给就按当前目录认，认不出会要你指名"
    )
    learner.add_argument(
        "--scope",
        choices=("project", "global"),
        default="project",
        help="写进项目里，还是跨项目都成立；默认 project",
    )
    learner.add_argument(
        "--kind",
        default=None,
        help="默认按 scope 走：项目内 project-decision，跨项目 preference；可写的共这几种："
        + " / ".join(KIND_ORDER),
    )
    learner.add_argument(
        "--reference", help="原话来自哪里，比如「2026-12-26 本机对话」"
    )
    learner.add_argument("--quote", help="本人的原话，照抄，不改写")
    learner.add_argument(
        "--status",
        choices=("active", "candidate"),
        default="active",
        help="默认 active（会进 brief）；先存成待定的就写 candidate",
    )
    reviewer = add_command("review", "复核 inbox：哪些事件该转成判断，哪些不收")
    reviewer.add_argument(
        "--reference",
        required=True,
        help="这次要核验的标记；去 inbox 里找来源含这个串的事件",
    )
    reviewer.add_argument(
        "--event",
        action="append",
        default=[],
        help="必须已经落成判断的 event id，可重复；缺一条就 ok=false",
    )
    importer = add_command(
        "import", "从 CLAUDE.md / AGENTS.md 抽候选判断（scan 只读，apply 才入库）"
    )
    import_commands = importer.add_subparsers(dest="import_command", required=True)
    import_scan_parser = import_commands.add_parser(
        "scan",
        help="扫描规则文件，输出候选与库内查重线索，不写任何文件",
        description="扫描规则文件，输出候选与库内查重线索，不写任何文件",
    )
    import_scan_parser.add_argument(
        "--from",
        dest="sources",
        action="append",
        type=Path,
        default=[],
        help=(
            "要扫的文件或目录；一次只收一个，给多个就重复写"
            "（--from A --from B）。不给就扫当前目录"
        ),
    )
    import_scan_parser.add_argument(
        "--project",
        help="只跟这个项目下的判断查重；不给就按全局范围查（认得出这个目录属于哪个项目时自动按项目）",
    )
    import_scan_parser.add_argument(
        "--out",
        type=Path,
        help="把候选写到这个文件，改完直接 apply；不给就只打印",
    )
    import_apply_parser = import_commands.add_parser(
        "apply",
        help="把填好理由和例外的候选逐条写入判断库",
        description="把填好理由和例外的候选逐条写入判断库",
    )
    import_apply_parser.add_argument(
        "--input",
        type=Path,
        required=True,
        help="填好理由与例外的那份候选 JSON 的路径",
    )
    import_apply_parser.add_argument(
        "--expected-revision",
        type=int,
        required=True,
        help="写前要核对的版本号；跟库里对不上就整批一个字都不写",
    )
    import_boundary_parser = import_commands.add_parser(
        "boundary",
        help="把一条边界样本（examples/boundaries 的七字段）直接写进判断库",
        description="把一条边界样本（examples/boundaries 的七字段）直接写进判断库",
    )
    import_boundary_parser.add_argument(
        "--input",
        type=Path,
        required=True,
        help="那条边界样本 JSON 的路径（examples/boundaries 的七字段）",
    )
    import_boundary_parser.add_argument(
        "--project", help="写进哪个项目；跨项目的那条就不用给"
    )
    import_boundary_parser.add_argument(
        "--expected-revision",
        type=int,
        help="默认读当前版本号，并发写才需要显式传",
    )
    project = add_command("project", "登记项目与工作区；登记过，hook 与 check 才认得出这个目录")
    project.add_argument("--id", help="默认按 --name 折成小写连字符")
    project.add_argument(
        "--name", default=None, help="项目叫什么；给已有项目补目录 / 改名时可省，省了就沿用原来的"
    )
    project.add_argument(
        "--intent", default=None, help="这个项目要做什么；给已有项目补目录时可省，省了就沿用原来的"
    )
    project.add_argument(
        "--workspace",
        action="append",
        default=None,
        help="登记到哪个目录，可重复；不给就绑当前目录",
    )
    project.add_argument(
        "--expected-revision", type=int, help="默认读当前版本号，并发写才需要显式传"
    )
    exporter = add_command("export", "按白名单导出判断库；public 不带原话")
    exporter.add_argument(
        "--mode",
        choices=("public", "private"),
        default="public",
        help="public 不带原话；private 连原话一起导出；默认 public",
    )
    exporter.add_argument(
        "--output",
        type=Path,
        required=True,
        help="写成 exports/ 下的一个文件名；只给目录、或指到库外都会被拒",
    )
    args = parser.parse_args(hoist_global_options(sys.argv[1:]))
    # pip 装完第一次跑的时候目录还不存在，建一个空目录再解析，
    # 免得用户先得 mkdir 才能 init。demo 不写库，连目录都不建。
    try:
        # 收路径的几格（--input / --from / --out）拿到空值、或 --input 拿到一段内容：
        # 先说清这一格收的是什么，别让人照着「找不到这个文件 / 这是个目录 / 没找到能扫的规则文件」
        # 去改一个从来没被当成路径读的东西。
        problem = path_flag_problem(sys.argv[1:])
        if problem:
            raise ValueError(problem)
        if args.command == "demo" or (args.command == "gate" and args.demo):
            # 这两条都只用自带库，不写库，连目录都不建。
            root = Path(args.root)
        else:
            root = ensure_root(args.root)
        if args.command == "authorize":
            if args.off:
                if args.source or args.quote:
                    # 这是「关」和「开」两个动词撞在一起，不是参数名写错了：
                    # 先说是哪个动词，再给两条照着能跑的命令。
                    raise ValueError(
                        "--off 是「关掉授权」，不能再带 --source / --quote"
                        "（这两样只在打开授权时用）。\n"
                        "  要关：intent authorize --off\n"
                        '  要开：intent authorize --source "来源" --quote "你的原话"'
                    )
                result = clear_authorization(root)
            else:
                result = set_authorization(root, args.source, args.quote)
        elif args.command == "init":
            revision = initialize(root)["revision"]
            try:
                authorization = read_json(
                    safe_path(root, root / "data/authorization.json")
                )
            except (OSError, ValueError):
                authorization = {}
            if authorization.get("enabled") is not True:
                print(INIT_WRITE_HINT, file=sys.stderr)
            hint = first_run_hint(Path.cwd())
            if hint and sys.stderr.isatty() and not os.environ.get("INTENT_NO_TIPS"):
                print(hint, file=sys.stderr)
            result = {"revision": revision}
        elif args.command in {"asset-save", "asset-use"}:
            usage = args.command == "asset-use"
            if getattr(args, "example", None):
                result = asset_example(
                    root,
                    usage=usage,
                    kind=None if usage else (args.example or "module"),
                )
                if not os.environ.get("INTENT_NO_TIPS"):
                    if usage:
                        print(
                            "想记成 verified 就把 result 换成 verified，"
                            "并把真实证据填进 evidence。",
                            file=sys.stderr,
                        )
                    else:
                        print(
                            "模板存进去是候选（candidate）：要让 assets / brief 真挑到它，"
                            "把 status 改成 active 并填上证据。",
                            file=sys.stderr,
                        )
            elif args.input is None:
                raise ValueError(
                    f"{args.command} 要 --input（要写库的那份 JSON）；"
                    "revision 不用查——不给 --expected-revision 就按当前值，"
                    "只有并发写才需要显式传。"
                    f"先看一份填满的样子：intent {args.command} --example"
                )
            else:
                result = save_capability_input(
                    root,
                    read_input_json(args.input, args.command),
                    args.expected_revision,
                    usage=usage,
                )
        elif args.command in {"assets", "asset-show"}:
            state = load_state(root)
            catalog = read_capabilities(root, state)
            # --project / --workspace 明确指名时按指名的来；都没给就按当前目录，
            # 与 brief / show 同一个默认视角。少了这层，站在已登记的仓库里
            # asset-save 刚回一个 id、assets 与 asset-show 却说当前作用域里没有
            # 这份资产——同一目录里 check 认得出项目、资产却看不见，人只会以为
            # 存丢了，然后重复存一遍。
            project_id = resolve_project(
                state, args.project, getattr(args, "workspace", None)
            ) or resolve_project(state, None, os.getcwd())
            if args.command == "assets":
                result = capability_tools().select_assets(
                    catalog,
                    args.query,
                    project_id,
                    args.limit,
                    args.budget,
                    args.include_candidates,
                )
            else:
                # --id 是空的、或者给的是文件路径时，「当前范围里没有这个资产」
                # 会把人赶去找项目作用域——其实这一格压根没拿到 id。
                require_id(args.id, "asset id")
                matches = [
                    asset
                    for asset in catalog["assets"]
                    if asset["id"] == args.id
                    and (
                        asset["scope"] == "global"
                        or asset.get("project_id") == project_id
                    )
                ]
                if not matches:
                    raise ValueError(
                        "当前范围里没有这个资产：用 intent assets 看有哪些，"
                        "或用 asset-save 先存一个"
                    )
                result = {"revision": catalog["revision"], "asset": matches[0]}
        elif args.command == "record":
            if args.example:
                result = record_example(root)
                if not os.environ.get("INTENT_NO_TIPS"):
                    if result.get("project_id") == "your-project-id":
                        print(NO_PROJECT_RECORD_EXAMPLE_NOTE, file=sys.stderr)
                    print(
                        "收进 inbox 不会当场生效：要真变成判断，再 "
                        "`intent apply --event <上面那个 event_id> --expected-revision <当前 revision>`。",
                        file=sys.stderr,
                    )
            elif args.input is None:
                raise ValueError(
                    "record 要 --input（要收进 inbox 的那份事件 JSON）："
                    "先看一份填满的样子，intent record --example"
                )
            else:
                result = record(root, read_input_json(args.input, "record"))
        elif args.command == "import":
            if args.import_command == "scan":
                result = import_scan(root, args.sources, args.project, args.out)
            elif args.import_command == "boundary":
                result = import_boundary(
                    root,
                    read_input_json(args.input, "import boundary"),
                    args.expected_revision,
                    args.project,
                )
            else:
                result = import_apply(
                    root,
                    read_input_json(args.input, "import apply"),
                    args.expected_revision,
                )
        elif args.command == "apply":
            result = apply(root, args.event, args.expected_revision)
        elif args.command == "learn":
            if args.example:
                result = learn_example(root)
            elif args.input is None and args.statement is not None:
                result = learn_from_flags(root, args)
            elif args.input is None:
                raise ValueError(
                    "learn 缺输入：要么 --input <事件.json>，要么直接用字段 "
                    "--statement/--reason/--when/--except/--quote 写一条，"
                    "要么先 --example 看一份能过校验的模板。"
                )
            else:
                # 不传 --expected-revision 就取当前版本号，和 project / asset-save
                # 一致：并发写才需要显式传。以前这里必填，人手上没有版本号可查，
                # 第一次写规则就卡在一句英文报错上。
                expected = args.expected_revision
                if expected is None:
                    expected = load_state(root)["revision"]
                ignored = learn_input_ignored_flags(args)
                if ignored and not os.environ.get("INTENT_NO_TIPS"):
                    print(
                        "这次记的是 --input 那份 JSON：命令行上给的 "
                        + "、".join(ignored)
                        + " 不读（写成候选、记给哪个项目、条件与例外都以 JSON 为准）。"
                        "要改就改 JSON，或改用 --statement 这套字段、不给 --input。",
                        file=sys.stderr,
                    )
                result = learn(
                    root,
                    read_input_json(args.input, "learn"),
                    expected,
                    json_from="learn",
                )
        elif args.command == "outcome":
            if args.example:
                result = outcome_example(root)
                if not os.environ.get("INTENT_NO_TIPS"):
                    print(
                        "模板的 result 是 unknown：真验证过就换成 verified，"
                        "并把拿什么验证的填进 assessment.evidence。",
                        file=sys.stderr,
                    )
            elif args.input is None:
                raise ValueError(
                    "outcome 要 --input（带 assessment 的那份 application JSON）："
                    "先看一份填满的样子，intent outcome --example"
                )
            else:
                event = read_input_json(args.input, "outcome")
                if event.get("kind") != "application" or "assessment" not in event:
                    raise ValueError(
                        "outcome 只登记带 assessment 的 application 事件："
                        f"这份事件的 kind {kind_phrase(event.get('kind'))}，"
                        f"assessment {'没写' if 'assessment' not in event else '写了'}"
                    )
                expected = args.expected_revision
                if expected is None:
                    expected = load_state(root)["revision"]
                result = learn(root, event, expected)
        elif args.command == "demo":
            result = run_demo()
        elif args.command == "gate":
            # --demo 本身就是"用自带样例试一次"，再让人补 --text 就等于把样例藏起来。
            blank = gate_blank_text_note(args.text)
            if blank:
                raise ValueError(blank)
            text = args.text if args.text else (GATE_DEMO_TEXT if args.demo else None)
            if not text:
                raise ValueError(
                    'gate 要一句要检查的话：--text "…"。只想先看效果，就用 '
                    '--demo --text "订单列表每页 20 条"'
                )
            result = gate(
                demo_root() if args.demo else root,
                text,
                args.project,
                args.limit,
                demo=args.demo,
            )
            # 话走 stderr：管道里那一份 JSON 是给脚本读的，字段一个不能变。
            no_terms = gate_no_terms_note(text)
            if no_terms:
                print(no_terms, file=sys.stderr)
            if args.report:
                target = report_target(
                    args.report,
                    report_name(text, git_user_name()),
                    "testing/break-cases/",
                )
                write_report(target, gate_report(result))
                result["report"] = str(target)
                # 名字不是 CI 认的那种时，把该用的名字直接给出来，别让人交了才红。
                if not REPORT_NAME.match(target.name):
                    result["report_rename"] = report_name(text, git_user_name())
        elif args.command in {"brief", "show", "assess"}:
            state = load_state(root)
            events = read_events(root, state)
            if args.command == "brief":
                # 站在已登记的仓库里问 brief，就该按这个仓库答；不然项目相关的
                # 判断一条都不出现，人只会以为库里没东西。--project 明确指名时
                # 不拿当前目录去冲撞它。--global 是显式的「只看跨项目」：宿主按
                # 自己的说明书只交全局判断时用它，不能替人从目录里猜项目。
                if args.only_global and (args.project or args.workspace):
                    raise ValueError(
                        "--global 与 --project/--workspace 二选一："
                        "前者只看跨项目判断，后者指名某个项目。"
                    )
                project_id = (
                    None
                    if args.only_global
                    else resolve_project(
                        state,
                        args.project,
                        args.workspace if args.workspace else (
                            None if args.project else os.getcwd()
                        ),
                    )
                )
                result = build_brief(
                    state, events, args.query, project_id, args.limit, args.budget
                )
                # 空的那一屏必须自己解释一句：话走 stderr，stdout 仍是那份 JSON。
                # 目录没对上项目时这条已经说到了「为什么只剩跨项目判断」，别再说一遍。
                note = brief_empty_note(
                    state, project_id, args.only_global, args.query, result["rules"]
                )
                if note:
                    print(note, file=sys.stderr)
                elif project_id is None and not args.only_global and sys.stderr.isatty():
                    print(
                        "没认出这个目录属于哪个项目：站到已登记的目录里，或加 "
                        "--project <id>。",
                        file=sys.stderr,
                    )
                result = attach_capabilities(root, state, result, args.query)
            elif args.command == "show":
                # 站在已登记的仓库里查刚学的那条判断，就该按这个仓库找；不然同一
                # 目录里 brief 给得出、show 说"不在所选项目里"，而人根本没选过
                # 项目，id 还是 learn 亲手给的。--project 明确指名时按指名的来。
                project_id = args.project or resolve_project(
                    state, None, os.getcwd()
                )
                result = show_items(state, events, args.id, project_id)
            else:
                result = assess_feedback(
                    state, events, read_input_json(args.input, "assess"), args.limit
                )
        elif args.command == "review":
            result = review(root, args.reference, args.event)
        elif args.command == "project":
            result = register_project(root, args)
        elif args.command == "search":
            state = load_state(root)
            if args.project and args.project not in state["projects"]:
                raise ValueError(unknown_project_message(state, args.project))
            # 站在已登记的仓库里搜，就该把这个项目的判断一起搜：brief / show / assets
            # 都按当前目录认项目，只有 search 原来只给跨项目那份。于是刚记下的项目
            # 判断，在它自己的目录里反而搜不到——人只会以为没记上，然后重记一遍。
            # --project 明确指名时不拿当前目录去冲撞它（与 brief 一致）。
            project_id = (
                args.project
                if args.project
                else resolve_project(state, None, os.getcwd())
            )
            note = search_query_note(args.query)
            matches: list = []
            if note:
                # 说明走 stderr，stdout 仍是那份 JSON：`search` 的输出一直给人看。
                print(note, file=sys.stderr)
            else:
                matches = search_state(state, args.query, project_id, args.limit)
                if not matches:
                    miss = search_miss_note(state, args.query, project_id)
                    if miss:
                        print(miss, file=sys.stderr)
            result = {
                "revision": state["revision"],
                "project": state["projects"].get(project_id),
                "matches": matches,
            }
        elif args.command == "index":
            with write_lock(root):
                state = load_state(root)
                save_index(root, state)
                result = {"revision": state["revision"]}
        elif args.command == "export":
            result = export_bundle(root, args.mode, args.output)
        elif args.command == "mcp-config":
            print(render_mcp_config(root, args.client, args.python), end="")
            return 0
        elif args.command == "install-link":
            print(install_link(root, args.client, args.python))
            return 0
        elif args.command == "install-skill":
            try:
                from .install_skill import main as install_main
            except ImportError:
                from install_skill import main as install_main
            return install_main(args.rest)
        elif args.command == "check":
            report = integration_report(root, args.cwd, repair=args.repair)
            usable = report["verdict"].startswith("可用")
            if args.text or args.workflow or args.report:
                print(format_integration(report))
                if args.report:
                    target = report_target(
                        args.report, check_report_name(git_user_name()), "testing/reports/"
                    )
                    write_report(target, check_report(report))
                    print(f"\n报告   {target}（按 testing/README.md 提交；宿主没接就留「未接」）")
                    if not re.match(r"^\d{4}-\d{2}-\d{2}-[a-z0-9]+-[a-z0-9._-]+\.md$", target.name):
                        print(f"改名   {check_report_name(git_user_name())}（CI 按文件名查日期和平台）")
                if args.workflow:
                    if usable:
                        print("\n存到 .github/workflows/intent-gate.yml：\n")
                        print(workflow_text(report.get("project_id")), end="")
                    else:
                        print("\n先把上面哪行没通修通，再回来拿这份 workflow。")
                return 0 if usable else 1
            try:
                result = check(root)
            except (ValueError, OSError) as error:
                # 库本身没初始化也要给四行，别把机器调用挡在一句 error 上。
                result = {"ok": False, "error": str(error)}
            # ok 说的是库自身读得通；usable 才是"这套装通没通"，两者别混着看。
            result["usable"] = usable
            result["integration"] = report
        else:
            result = check(root)
        if args.command == "check" and sys.stdout.isatty():
            # 人在终端时不加 --text 也给四行验收；机器调用仍拿完整 JSON。
            print(format_integration(result["integration"]))
            return 0 if result["integration"]["verdict"].startswith("可用") else 1
        if args.command == "demo" and sys.stdout.isatty():
            # 装完第一条命令就该看见东西，不该先读一段 JSON。
            print(format_demo(result))
            return 0
        if args.command == "gate":
            # 退出码跟 action.yml 同进退：撞上 review_existing 就是 1，没撞上 0。
            # 管道里（没有 tty）更要给：脚本拿 gate 当预检时只看得到退出码。
            if sys.stdout.isatty():
                print(format_gate(result))
                if result.get("report"):
                    print(f"报告   {result['report']}（按 CONTRIBUTING 第三节提交）")
                    if result.get("report_rename"):
                        print(f"改名   {result['report_rename']}（CI 按文件名查日期和署名）")
            else:
                print(json.dumps(result, ensure_ascii=False, indent=2))
            return gate_exit_code(result)
        if args.command == "brief":
            print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
        else:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        star_hint(
            sys.stderr,
            HINT_MARKER,
            interactive=sys.stderr.isatty() and sys.stdout.isatty(),
        )
        if args.command == "review" and not result["ok"]:
            return 1
        if args.command == "check" and not result["usable"]:
            # 管道里的 JSON 也要跟人看到的结论同进退，否则脚本只看退出码会判反。
            return 1
        return 0
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
