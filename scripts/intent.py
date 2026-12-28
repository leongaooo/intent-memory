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
STATUSES = {"active", "candidate", "superseded", "withdrawn"}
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
    root: Path, payload: dict, expected_revision: int, usage: bool = False
) -> dict:
    """复用学习授权及全技能锁，独立资产 revision 不改个人判断历史。"""
    with write_lock(root):
        authorize(root)
        state = load_state(root)
        catalog = read_capabilities(root, state)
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


def read_json(path: Path) -> dict:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(json_object_message(path, value))
    return value


def input_json(value: object, hint: str) -> dict:
    """读 --input 指的那份 JSON；读不到就说清是哪一类问题、下一步在哪。

    直接抛 `[Errno 2] No such file or directory: '/nope.json'` 时，人只知道
    "文件没找到"，不知道命令要的是一个 JSON 文件、更不知道怎么写一份。
    """
    if isinstance(value, Path):
        path = value.expanduser()
    elif isinstance(value, str) and value.strip():
        path = Path(value).expanduser()
    else:
        raise ValueError(f"--input 后面要给一个 JSON 文件路径。\n  {hint}")
    if path.is_dir():
        raise ValueError(f"--input 给的是一个目录：{path}\n  要的是文件。{hint}")
    if not path.exists():
        raise ValueError(f"这个输入文件不存在：{path}\n  {hint}")
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as error:
        raise ValueError(
            f"这个输入文件读不出来：{path}（{error.strerror or error}）\n"
            "  检查权限，或换一份文件再试。"
        )
    if not text.strip():
        raise ValueError(f"这个输入文件是空的：{path}\n  {hint}")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as error:
        raise ValueError(
            f"这个输入文件不是合法 JSON：{path}"
            f"（第 {error.lineno} 行第 {error.colno} 列：{error.msg}）\n"
            "  常见原因：末尾多了逗号、字符串少了引号、用了中文引号。"
        )
    if not isinstance(data, dict):
        raise ValueError(
            f"这个输入文件顶层不是 JSON 对象：{path}"
            f"（读到的是 {type(data).__name__}）\n  命令要的是一个花括号包起来的对象。"
        )
    return data


def json_bytes(value: dict) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


# 手写 JSON 或命令行少给一格时，报错只说 `Missing non-empty text: project_id` /
# `Invalid event ID` 等于让人去翻源码：既不知道这是哪一格，也不知道要写成什么样。
# 这张表把内部字段名换成「人怎么称呼它 + 这一格该写什么」，报错才有下一步。
TEXT_WORDS = {
    "authorization.source": ("--source（这句话是哪来的）", "写清是哪次对话、哪个文件、哪天的会"),
    "authorization.quote": ("--quote（本人原话）", "照抄原话，别改写、别替他总结"),
    "statement": ("statement（这条判断怎么说）", "一句能照着做的话，别只写「优化一下」"),
    "reference": ("--reference（这批反馈来自哪里）", "写这批反馈的来源，比如「2026-12-28 本机对话」"),
    "project name": ("--name（项目名）", "写给人看的名字"),
    "project intent": ("--intent（项目要做成什么）", "一句话说清这个项目要解决什么"),
    "project.name": ("库里的项目名", "填 state.json 里登记的项目名"),
    "project.intent": ("库里的项目用途", "填 state.json 里登记的用途"),
}

ID_WORDS = {
    "event ID": ("--event（判断 id）", "e-3f2a91b0-6c4d-4e0f-9a1b-2c3d4e5f6a7b"),
    "event_id": ("事件 JSON 里的 event_id", "e-3f2a91b0-6c4d-4e0f-9a1b-2c3d4e5f6a7b"),
    "item ID": ("--id（库里那条的 id）", "e-3f2a91b0-6c4d-4e0f-9a1b-2c3d4e5f6a7b"),
    "project_id": ("事件 JSON 里的 project_id", "orders"),
    "project ID": ("--id（项目 id）", "orders"),
    "rule.id": ("库里的判断 id", "e-3f2a91b0-6c4d-4e0f-9a1b-2c3d4e5f6a7b"),
    "target": ("事件 JSON 里的 target", "e-3f2a91b0-6c4d-4e0f-9a1b-2c3d4e5f6a7b"),
    "applied event ID": ("已入库的那条事件 id", "e-3f2a91b0-6c4d-4e0f-9a1b-2c3d4e5f6a7b"),
    "required event ID": ("--event（这条反馈指的是哪条事件）", "e-3f2a91b0-6c4d-4e0f-9a1b-2c3d4e5f6a7b"),
}

ID_PATTERN = r"[a-z0-9][a-z0-9-]{0,95}"


def text_words(name: str) -> tuple[str, str]:
    return TEXT_WORDS.get(name, (name, ""))


def id_words(name: str) -> tuple[str, str]:
    return ID_WORDS.get(name, (name, ""))


def require_text(value: object, name: str) -> None:
    """缺、类型不对、只剩空格是三件事：改法不同（补一格 / 改成字符串 / 填点字）。"""
    label, meaning = text_words(name)
    tail = f"\n  这一格要{meaning}。" if meaning else ""
    if value is None:
        raise ValueError(f"缺「{label}」（字段名 {name}）{tail}")
    if not isinstance(value, str):
        raise ValueError(
            f"「{label}」（字段名 {name}）要的是一段文字，读到的是 {type(value).__name__}。{tail}"
        )
    if not value.strip():
        raise ValueError(
            f"「{label}」（字段名 {name}）是空的（只有空格也算空）。{tail}"
        )


def require_id(value: object, name: str) -> None:
    label, example = id_words(name)
    if value is None:
        raise ValueError(f"缺「{label}」（字段名 {name}）。要写成 {example} 这种。")
    if not isinstance(value, str):
        raise ValueError(
            f"「{label}」（字段名 {name}）要的是一段 id 文字，读到的是 {type(value).__name__}。"
            f"要写成 {example} 这种。"
        )
    if not re.fullmatch(ID_PATTERN, value):
        raise ValueError(
            f"「{label}」写错了：{value!r}（字段名 {name}）。"
            "只能用 0-9、a-z 和连字符，且以字母或数字开头；"
            f"像 {example} 这种。"
        )


def kind_message(value: object) -> str:
    """kind 写错时点名能用哪些；没写 kind 时别让人以为是拼错了词。"""
    choices = "、".join(sorted(KINDS))
    if value is None:
        return (
            f"这条事件没写 kind（要写明是哪一类：{choices}）。\n"
            "  看一份带 kind 的样子：intent learn --example"
        )
    return (
        f"kind 不认识：{value}。能用的是 {choices}。\n"
        "  看一份带 kind 的样子：intent learn --example"
    )



SOURCE_TYPES = {
    "explicit_user": "你本人说的",
    "observed": "你观察到的",
    "inferred": "我推断的",
}


def scope_message(value: object) -> str:
    """scope 没写和写错是两回事：前者要告诉他写哪个键，后者要列出两个取值。"""
    if value is None:
        return (
            "这条事件没写 scope（它管到哪一层）：跨项目都成立写 \"scope\": \"global\"；"
            "只在一个项目里成立写 \"scope\": \"project\"，并配上 \"project_id\"。"
        )
    return (
        f"scope 不认识：{value}。只能是 global（跨项目都成立）或 project（配 project_id）。"
    )


OPERATIONS = {
    "upsert": "登记或覆盖一条判断，不写 operation 时就是这个",
    "withdraw": "撤回一条旧判断，要同时写 \"target\" 指出撤哪条",
}


def operation_message(value: object) -> str:
    """operation 写错时点名两种写法各自的下一步，而不是只回 Unknown operation。"""
    options = "；".join(f"{key}（{text}）" for key, text in OPERATIONS.items())
    return f"operation 不认识：{value}。只有两种：{options}。"


def project_decision_message() -> str:
    """项目决策必须落在项目里；跨项目说法另有 kind，别让人以为只能删 scope。"""
    return (
        "项目决策（kind=project-decision）只能管一个项目：写 \"scope\": \"project\"，"
        "并配上 \"project_id\": \"orders\"。\n"
        "  跨项目都成立的话，改用 kind=business-fact 或 preference。"
    )


STATUS_WORDS = {
    "candidate": "先记着，还没真按它做过",
    "active": "已经确认要照着做（要本人原话才定得了）",
}


def status_message(value: object) -> str:
    options = "；".join(f"{key}（{text}）" for key, text in STATUS_WORDS.items())
    return f"status 不认识：{value}。只有两种：{options}。"


def evidence_status_message(source_type: object) -> str:
    """不是本人原话却硬要 active：告诉他先记 candidate，别只说 cannot。"""
    return (
        f"这条写了 status=active，但 source.type 是 {source_type}（不是本人原话）："
        "只有 explicit_user 才能直接定成 active。先记成 candidate，等本人确认再改。"
    )


def withdraw_evidence_message() -> str:
    return (
        "撤回要有本人原话：source.type 写 explicit_user，"
        "reference/quote 填他说「撤掉」的那次对话。"
    )


def withdraw_supersede_message() -> str:
    return (
        "一条里别既撤又替：撤回只写 operation=withdraw + target；"
        "要换成新说法，另发一条带 \"supersedes\": \"e-…\" 的。"
    )


def target_only_message() -> str:
    return (
        "target 只在 operation=withdraw（撤回）时用，这条没写 withdraw。\n"
        "  要替换旧判断：写 \"supersedes\": \"e-…\" 并给新说法；要新登记一条：别带 target。"
    )


def candidate_supersede_message() -> str:
    return (
        "要替换旧判断，这条得是 status=active（并且 source.type=explicit_user）；"
        "candidate 只能先记着，替换不了别人。"
    )


def retire_kind_message(kind: object) -> str:
    allowed = "、".join(sorted(RULE_KINDS))
    return (
        f"撤回/替换只对判断类事件有效（kind 只能是 {allowed}）；这条是 {kind}，"
        "它不产生可撤的判断。"
    )


def scope_switch_message() -> str:
    return (
        "旧判断和这条的范围不一样（一个 global、一个 project）：替换不能顺带换范围。\n"
        "  先按原范围撤掉旧的（operation=withdraw + target），再单独记一条新范围的判断。"
    )


def state_revision_message(value: object) -> str:
    return (
        f"state.json 里的 revision 不对：要是 0 或更大的整数，读到的是 {value!r}。\n"
        "  这个数由工具自己加；手改坏了会被拒写——按备份恢复，或改回上一次的数再重试。"
    )


def json_object_message(path: object, value: object) -> str:
    return (
        f"{path} 的顶层要是一个 JSON 对象（花括号那层），读到的是 {type(value).__name__}。\n"
        "  像 {\"kind\": \"business-fact\", \"statement\": \"…\"} 这样；数组或一句话都不行。\n"
        "  现成的样子：intent learn --example"
    )


def budget_message(value: object) -> str:
    return (
        f"--budget 至少要是 1（这次给的是 {value}）。它是这次摘要的字符预算，"
        "6000 大约够放十条判断。"
    )


RESULT_WORDS = {
    "verified": "照这条判断做了，结果和它说的一样",
    "corrected": "照它做了但结果不对，得纠正",
    "unknown": "做了但还说不准对没对",
}

STAGE_WORDS = {
    "entry": "根本没想到要查这条判断",
    "retrieval": "想查了，但没检索出来",
    "understanding": "检索出来了，但理解偏了",
    "scope": "理解没问题，但用错了场景",
    "execution": "该怎么做清楚了，执行那一步做错",
    "verification": "做完了，但没验证出来",
    "unknown": "知道不对，但定位不到哪一环",
    "none": "没有失败：结果是对的",
}

ASSESSMENT_FIELDS = {
    "retrieved_rule_ids": "这次检索到的判断 id，没有就写 []",
    "used_rule_ids": "这次真照着做的判断 id，没有就写 []",
    "feedback_event_ids": "这次纠正对应的反馈事件 id，先用 intent record 存过才有",
    "evidence": "结果对没对的证据：一次复跑、一段输出、一个文件名都行",
    "affected_rule_ids": "被这次结果牵连、可能得改的判断 id，可以不带",
    "context_chars": "这次带进上下文的字数，估算即可",
    "rework_minutes": "因为这条判断多花的分钟数",
}


def result_message(value: object) -> str:
    """result 没写和写错分开说：一个是漏了键，一个是把词拼错。"""
    options = "；".join(f"{key}（{text}）" for key, text in RESULT_WORDS.items())
    if value is None:
        return f"assessment 里没写 result（这次结果算哪一种）：{options}。"
    return f"result 不认识：{value}。只能是 {options}。"


def stage_message(value: object) -> str:
    """failure_stage 的八个取值都带一句中文，省得对着英文猜自己撞的是哪一环。"""
    options = "；".join(f"{key}（{text}）" for key, text in STAGE_WORDS.items())
    if value is None:
        return f"assessment 里没写 failure_stage（坏了的话坏在哪一环）：{options}。"
    return f"failure_stage 不认识：{value}。能用的是 {options}。"


def stage_rule_message(result: str, stage: str) -> str:
    """两条交叉规矩各自的下一步不一样：对结果写多了，和对失败写少了。"""
    if result != "corrected":
        return (
            "failure_stage 只在 result 是 corrected（结果不对）时才写："
            f"现在 result 是 {result}，failure_stage 要写 none（结果对了就是没错）。"
        )
    stages = "、".join(key for key in STAGE_WORDS if key != "none")
    return (
        "result 是 corrected（结果不对），failure_stage 却写了 none（等于说没错）："
        f"把坏在哪一环写清楚（{stages}）；定位不到就写 unknown。"
    )


def assessment_list_message(name: str, value: object) -> str:
    """必填的列表缺了，别只说「要是个列表」——先说这个键必须有，可以空。"""
    why = ASSESSMENT_FIELDS[name]
    if value is None:
        return (
            f"assessment 缺 {name}：{why}。没有内容也要把这个键写上，写成空数组 "
            f"\"{name}\": []。"
        )
    return f"assessment.{name} 要写成数组：{why}。\"{name}\": [\"…\"]。"


def event_list_message(
    event: dict, name: str, alias: str, example: str, why: str
) -> str:
    """JSON 里 conditions / exclusions 是数组，而 learn 的 --when / --except 是字符串。

    照着 CLI 写 JSON 的人会把键名一起搬过来，这里认出别名并给出换名的写法，
    而不是甩一句 `conditions must be a non-empty list`（那是他从没见过的词）。
    """
    value = event.get(name)
    if value is None and alias in event:
        return (
            f"JSON 里「{why}」这一步叫 {name}，是个数组；把 \"{alias}\" 换名成 \"{name}\" 并写成列表，"
            f"例如 \"{name}\": [\"{example}\"]。\n"
            f"  `intent learn --{alias}` 给的那串文字，到这里就是列表里的一项。"
        )
    if isinstance(value, str):
        return (
            f"{name} 要写成数组，不能是一个字符串：\"{name}\": [\"{example}\"]。"
        )
    if value is None:
        return f"这条事件缺 {name}：{why}，至少写一项，例如 \"{name}\": [\"{example}\"]。"
    return f"{name} 是空数组：{why}，至少写一项。"


def require_event_text(event: dict, name: str, why: str) -> str:
    value = event.get(name)
    if value is None:
        raise ValueError(f"这条事件缺 {name}：{why}。")
    if not isinstance(value, str):
        raise ValueError(f"{name} 要写成一整句文字：{why}。")
    if not value.strip():
        raise ValueError(f"{name} 是空的：{why}。")
    return value


def require_event_list(event: dict, name: str, alias: str, example: str, why: str) -> None:
    value = event.get(name)
    if value is None or isinstance(value, str) or not value:
        raise ValueError(event_list_message(event, name, alias, example, why))
    if not isinstance(value, list):
        raise ValueError(f"{name} 要写成数组：\"{name}\": [\"{example}\"]。")
    blanks = [
        index + 1
        for index, item in enumerate(value)
        if not isinstance(item, str) or not item.strip()
    ]
    if blanks:
        where = "、".join(str(index) for index in blanks)
        raise ValueError(
            f"{name} 里第 {where} 项是空的：每一项都要是一句完整的话，例如 \"{example}\"。"
        )


def require_source(event: dict, strict: bool = True) -> dict:
    """出处那三样在 CLI 里是三个 flag，在 JSON 里要包一层 source。

    `strict=False` 是给查重用的：`assess` 这类先问「这句话定过没有」的调用只要
    来源类型，reference / quote 可以还没有（原口径没要求，这里不收紧）。
    """
    source = event.get("source")
    if not isinstance(source, dict):
        loosed = [key for key in ("reference", "quote") if key in event]
        if loosed:
            raise ValueError(
                "出处要包一层 source：把顶层的 "
                + " / ".join(loosed)
                + " 收进去，例如 \"source\": {\"type\": \"explicit_user\", "
                "\"reference\": \"2026-12-25 的对话\", \"quote\": \"以后订单列表就按 50 条\"}。\n"
                "  type 只能是 explicit_user（你本人说的）、observed（你观察到的）、inferred（我推断的）。"
            )
        raise ValueError(
            "这条事件缺 source（这句话是从哪来的）：例如 \"source\": {\"type\": "
            "\"explicit_user\", \"reference\": \"2026-12-25 的对话\", \"quote\": "
            "\"以后订单列表就按 50 条\"}。"
        )
    style = source.get("type")
    if style not in SOURCE_TYPES:
        choices = "、".join(
            f"{name}（{why}）" for name, why in SOURCE_TYPES.items()
        )
        if style is None:
            raise ValueError(f"source 里缺 type：只能是 {choices}。")
        raise ValueError(f"source.type 不认识：{style}。只能是 {choices}。")
    if not strict:
        return source
    for name, why in (
        ("reference", "这句话是从哪来的，比如「2026-12-25 的对话」"),
        ("quote", "你当时的原话，要原样抄，别改写"),
    ):
        value = source.get(name)
        if value is None:
            raise ValueError(f"source 里缺 {name}：{why}。")
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"source.{name} 是空的：{why}。")
    return source


def validate_event(event: dict) -> None:
    """校验可记录事件；语义真实性与使用范围由调用方根据原始对话负责。"""
    if event.get("kind") not in KINDS:
        raise ValueError(kind_message(event.get("kind")))
    if event.get("operation", "upsert") not in {"upsert", "withdraw"}:
        raise ValueError(operation_message(event.get("operation")))
    if event.get("scope") not in {"global", "project"}:
        raise ValueError(scope_message(event.get("scope")))
    if event["scope"] == "project":
        require_id(event.get("project_id"), "project_id")
    elif event.get("project_id") is not None:
        raise ValueError(
            "全局判断（scope=global）不能带 project_id：去掉 --project；"
            "要绑到某个项目，就写 --scope project"
        )
    if event["kind"] == "project-decision" and event["scope"] != "project":
        raise ValueError(project_decision_message())
    require_event_text(
        event, "statement", "就是这条判断本身的一句话，例如「订单列表默认每页 50 条」"
    )
    require_event_text(event, "reason", "为什么这么定，一句就够")
    require_event_list(
        event, "conditions", "when", "改接口前", "这条判断在什么前提下才成立"
    )
    require_event_list(
        event, "exclusions", "except", "导出一次性全量", "什么情况下这条不适用"
    )
    source = require_source(event)
    if event.get("status", "candidate") not in {"active", "candidate"}:
        raise ValueError(status_message(event.get("status")))
    if event.get("status") == "active" and source["type"] != "explicit_user":
        raise ValueError(evidence_status_message(source["type"]))
    for name in ("target", "supersedes"):
        if event.get(name) is not None:
            require_id(event[name], name)
    if event.get("operation") == "withdraw":
        require_id(event.get("target"), "target")
        if source["type"] != "explicit_user":
            raise ValueError(withdraw_evidence_message())
        if event.get("supersedes"):
            raise ValueError(withdraw_supersede_message())
    elif event.get("target"):
        raise ValueError(target_only_message())
    if "assessment" in event:
        validate_assessment(event)
    if event.get("supersedes") and event.get("status") != "active":
        raise ValueError(candidate_supersede_message())
    if (event.get("operation") == "withdraw" or event.get("supersedes")) and (
        event["kind"] not in RULE_KINDS
    ):
        raise ValueError(retire_kind_message(event["kind"]))


def validate_query(event: dict) -> None:
    """查重请求只需要一句原话：理由、条件、例外和状态都可以不带。"""
    if event.get("kind") not in KINDS:
        raise ValueError(kind_message(event.get("kind")))
    if event.get("scope") not in {"global", "project"}:
        raise ValueError(scope_message(event.get("scope")))
    if event["scope"] == "project":
        require_id(event.get("project_id"), "project_id")
    elif event.get("project_id") is not None:
        raise ValueError(
            "全局判断（scope=global）不能带 project_id：去掉 --project；"
            "要绑到某个项目，就写 --scope project"
        )
    if event["kind"] == "project-decision" and event["scope"] != "project":
        raise ValueError(project_decision_message())
    require_event_text(
        event, "statement", "就是这条判断本身的一句话，例如「订单列表默认每页 50 条」"
    )
    require_source(event, strict=False)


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
        raise ValueError(
            "Unsupported data schema; preserve data and migrate explicitly"
        )
    if type(state.get("revision")) is not int or state["revision"] < 0:
        raise ValueError(state_revision_message(state.get("revision")))
    if not isinstance(state.get("projects"), dict):
        raise ValueError("projects must be an object")
    for project_id, project in state["projects"].items():
        require_id(project_id, "project_id")
        for name in ("name", "intent"):
            require_text(project.get(name), f"project.{name}")
        if not isinstance(project.get("workspaces"), list):
            raise ValueError("project.workspaces must be a list")
    if not isinstance(state.get("rules"), list):
        raise ValueError("rules must be a list")
    ids = []
    for rule in state["rules"]:
        require_id(rule.get("id"), "rule.id")
        ids.append(rule["id"])
        if rule.get("status") not in STATUSES:
            # 报错必须带 id：库里几百条判断时，「Invalid rule status」等于让人从头翻。
            raise ValueError(
                f"Invalid rule status: {rule['id']} 的 status 是 {rule.get('status')!r}，"
                f"只认 {', '.join(sorted(STATUSES))}"
            )
        event = {**rule, "status": "candidate"}
        event["supersedes"] = None
        validate_event(event)
        if rule["kind"] not in RULE_KINDS:
            raise ValueError(f"Non-decision event cannot become a rule: {rule['id']}")
        if rule["status"] == "active" and rule["source"]["type"] != "explicit_user":
            raise ValueError(f"Active rule lacks explicit user evidence: {rule['id']}")
        if rule["scope"] == "project" and rule["project_id"] not in state["projects"]:
            raise ValueError(
                f"Rule refers to unknown project: {rule['id']} → {rule['project_id']}"
            )
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate rule ID")
    for rule in state["rules"]:
        if rule.get("superseded_by") and rule["superseded_by"] not in ids:
            raise ValueError(
                f"Broken superseded_by reference: {rule['id']} → {rule['superseded_by']}"
            )
    applied = state.get("applied_events")
    if not isinstance(applied, list) or len(applied) != len(set(applied)):
        raise ValueError("Invalid applied_events")
    for event_id in applied:
        require_id(event_id, "applied event ID")


def plan_event(state: dict, event: dict) -> dict:
    """纯函数：规划一次提交，旧规则替代和新规则生效位于同一状态中。"""
    validate_state(state)
    validate_event(event)
    if "assessment" in event:
        validate_application_links(state, event)
    require_id(event.get("event_id"), "event_id")
    if event["event_id"] in state["applied_events"]:
        return deepcopy(state)
    if event["scope"] == "project" and event["project_id"] not in state["projects"]:
        raise ValueError("Register the project before applying this event")
    result = deepcopy(state)
    operation = event.get("operation", "upsert")
    if operation == "withdraw" or event.get("supersedes"):
        target = event.get("target") if operation == "withdraw" else event["supersedes"]
        old = next((rule for rule in result["rules"] if rule["id"] == target), None)
        if not old or old["status"] not in {"active", "candidate"}:
            raise ValueError("Target rule is missing or no longer usable")
        if (old["scope"], old.get("project_id")) != (
            event["scope"],
            event.get("project_id"),
        ):
            raise ValueError(scope_switch_message())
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
                raise ValueError("Derived rule refers to an unknown parent")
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


def stem(word: str) -> str:
    """英文只做去复数：requests / request 视为同一个词，不猜时态与复合词。"""
    if len(word) >= 4 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


# 中文双字是滑窗切出来的，「的报」「个月」这种跨词碎块也会被当成专指词：
# 「把这个月的报销单按部门汇总」跟「单笔超过 5000 的报销必须附合同」共享
# 「的报」，看着像撞车，其实是两个词各切了一半。带虚字的双字不算专指词。
FUNCTION_CHARS = "的了是在把被给对就都也还很之其而个这那和与及或按从向为以等"


def anchor_is_noise(term: str) -> bool:
    """滑窗切出来、又夹着虚字的双字：它是分词的下脚料，不是专指词。"""
    return not term.isascii() and len(term) == 2 and any(
        ch in FUNCTION_CHARS for ch in term
    )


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
    distinctive = [
        term
        for term in shared
        if frequency.get(term, 0) <= rare and not anchor_is_noise(term)
    ]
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


def validate_assessment(event: dict) -> None:
    """新结果契约只约束带 assessment 的 application，兼容既有历史事件。

    报错守三条：缺键/写错/是空的各说各的；取值带一句中文意思；下一步给到命令或模板。
    """
    assessment = event["assessment"]
    if event["kind"] != "application" or not isinstance(assessment, dict):
        raise ValueError(
            "assessment 只能挂在 kind=application 的事件上，而且得是一段对象："
            "\"assessment\": {\"result\": \"unknown\", …}。照 templates/outcome.json 抄一份最省事。"
        )
    result = assessment.get("result")
    if result not in {"verified", "corrected", "unknown"}:
        raise ValueError(result_message(result))
    stage = assessment.get("failure_stage")
    if stage not in FAILURE_STAGES:
        raise ValueError(stage_message(stage))
    if (result != "corrected" and stage != "none") or (
        result == "corrected" and stage == "none"
    ):
        raise ValueError(stage_rule_message(result, stage))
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
            raise ValueError(assessment_list_message(field, values))
        blanks = [
            index + 1
            for index, value in enumerate(values)
            if not isinstance(value, str) or not value.strip()
        ]
        if blanks:
            where = "、".join(str(index) for index in blanks)
            raise ValueError(
                f"{field} 里第 {where} 项是空的：{ASSESSMENT_FIELDS[field]}。"
                "每一项都要是一句有内容的文字。"
            )
        if field != "evidence":
            bad = [
                value
                for value in values
                if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,95}", value)
            ]
            if bad:
                raise ValueError(
                    f"{field} 里这些不是合法 id：{'、'.join(bad)}。"
                    "id 只能用小写字母、数字和连字符，照 intent brief 里给的那串原样抄。"
                )
        repeated = sorted({value for value in values if values.count(value) > 1})
        if repeated:
            raise ValueError(
                f"{field} 里有重复的项：{'、'.join(repeated)}。同一项只写一次。"
            )
    if result == "verified" and not assessment["evidence"]:
        raise ValueError(
            "result 是 verified（结果对），就得给证据：assessment.evidence 至少写一条——"
            "一次复跑、一段输出、一个文件名都行；拿不出证据就把 result 改成 unknown。"
        )
    if result == "corrected" and not assessment["feedback_event_ids"]:
        raise ValueError(
            "result 是 corrected（结果不对），就得给 feedback_event_ids："
            "先把这次纠正用 intent record 存成一条反馈，再把它的 event id 写进来。"
        )
    for field in ("context_chars", "rework_minutes"):
        value = assessment.get(field)
        if value is not None and (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not 0 <= value < float("inf")
        ):
            raise ValueError(
                f"assessment.{field} 要写 0 或正数，{ASSESSMENT_FIELDS[field]}；"
                f"现在是 {value!r}，不知道就写 null。"
            )
    if assessment.get("context_chars") is not None and not isinstance(
        assessment["context_chars"], int
    ):
        raise ValueError(
            "assessment.context_chars 要写整数（估算的字数），不能写小数；"
            "不知道就写 null。"
        )


def validate_application_links(state: dict, event: dict) -> None:
    """提交时检查引用存在及项目边界；引用不等于证据内容已经通过审查。

    引用对不上时点名是哪几个 id、库里现有哪些，别让人从头比对一遍 JSON。
    """
    assessment = event["assessment"]
    rules = {rule["id"]: rule for rule in state["rules"]}
    unknown = []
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
            unknown.append(rule_id)
    if unknown:
        known = "、".join(sorted(rules)) or "（库里还没有判断）"
        raise ValueError(
            f"assessment 里这几个判断 id 库里没有，或者属于别的项目："
            f"{'、'.join(sorted(unknown))}。\n"
            f"  库里现在有：{known}。先 intent brief 看一眼，项目对不上就加 --project。"
        )
    pending = sorted(
        set(assessment["feedback_event_ids"]) - set(state["applied_events"])
    )
    if pending:
        raise ValueError(
            f"这些反馈事件还没进库：{'、'.join(pending)}。"
            "先 intent record --input 存下来，再 intent apply --event <id> 落成判断，"
            "最后记这次结果。"
        )


def validate_feedback_sources(root: Path, event: dict) -> None:
    """缺陷不在规则表中，故在 I/O 边界另查纠正事件的项目归属。"""
    for event_id in event.get("assessment", {}).get("feedback_event_ids", []):
        path = safe_path(root, root / "data/inbox" / f"{event_id}.json")
        if not path.exists():
            raise ValueError(
                f"没有这个反馈事件：{event_id}（data/inbox 里没这份文件）。"
                "先用 intent record 把它存下来，再记这次结果。"
            )
        feedback = read_json(path)
        if feedback.get("event_id") != event_id or (
            feedback["scope"],
            feedback.get("project_id"),
        ) != (event["scope"], event.get("project_id")):
            raise ValueError(
                f"这个反馈事件属于别的范围：{event_id}。结果事件和它要在同一个 scope 里，"
                "project 的还得是同一个 project_id。"
            )


def read_events(root: Path, state: dict) -> list[dict]:
    """只读取已提交历史，不把中断待提交事件计入效果或排序依据。"""
    events = []
    for event_id in state["applied_events"]:
        event = read_json(safe_path(root, root / "data/inbox" / f"{event_id}.json"))
        validate_event(event)
        if event.get("event_id") != event_id:
            raise ValueError("Event filename and ID disagree")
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
        if event.get("project_id") == project_id
        and event.get("assessment", {}).get("result") == "corrected"
    }
    for event in corrections.values():
        assessment = event["assessment"]
        stage = assessment["failure_stage"]
        stages[stage] = stages.get(stage, 0) + 1
        # 采用过不等于导致这次纠正；只调整已明确关联的判断。
        for rule_id in assessment.get("affected_rule_ids", []):
            corrected_rules[rule_id] = corrected_rules.get(rule_id, 0) + 1
    return {
        "measured_applications": len(latest),
        "failure_stages": stages,
        "corrected_rules": corrected_rules,
    }


class ProjectAmbiguity(ValueError):
    """目录被多个项目登记，或指的项目不拥有它；check 据此给出对的下一步。"""


def resolve_project(
    state: dict, project_id: str | None, workspace: str | None
) -> str | None:
    """只按明确映射识别工作区；重叠映射歧义或显式项目冲突时拒绝猜测。"""
    if project_id and project_id not in state["projects"]:
        raise ValueError("Unknown project; confirm identity before consulting")
    if not workspace:
        return project_id
    current = os.path.normcase(os.path.abspath(workspace))
    matches = set()
    for candidate_id, project in state["projects"].items():
        for registered in project["workspaces"]:
            # 老库里可能有登记时没落成绝对路径的条目（如 `.`）：它在匹配时才解析，
            # 会把任何当前目录都算命中。还原不了原意就跳过，宁可不说也不贴错项目。
            if not os.path.isabs(os.path.expanduser(str(registered))):
                continue
            registered = os.path.normcase(os.path.abspath(registered))
            try:
                if os.path.commonpath([current, registered]) == registered:
                    matches.add(candidate_id)
            except ValueError:
                continue
    if len(matches) > 1:
        chosen = "、".join(sorted(matches))
        # 这一步原来只给一句英文。真跑里它还会让 check 建议"把同目录再登记成一个新项目"，
        # 越修越乱；所以消息自己带上候选与两条出路。
        raise ProjectAmbiguity(
            f"{workspace} 同时登记在 {chosen} 这 {len(matches)} 个项目下；"
            f"用 --project {' / '.join(sorted(matches))} 指明是哪个，"
            f"或把其中一个项目改登记到别的工作区"
        )
    if project_id and matches and project_id not in matches:
        owned = "、".join(sorted(matches))
        raise ProjectAmbiguity(
            f"{workspace} 登记在 {owned} 下，不是你指的 {project_id}；"
            f"把 --project 换成 {' / '.join(sorted(matches))}，"
            f"或把这个目录登记到 {project_id}"
        )
    return project_id or next(iter(matches), None)


def normalize_workspace(path: str | Path) -> str:
    """登记时就把工作区落成绝对路径。

    存下来的相对路径（最常见的就是 `--workspace .`）要等到匹配时才按当时的进程目录解析，
    等于把「任何目录」都登记成了这个项目：在别的仓库里跑 hook，照样把这个项目的判断贴出来。
    """
    return os.path.abspath(os.path.expanduser(str(path)))


def rule_card(rule: dict) -> dict:
    """摘要保留完整判断、条件和例外；原因及原话通过 show 按需展开。"""
    return {
        "id": rule["id"],
        "kind": rule.get("kind") or "unknown",
        "scope": rule.get("project_id") or "global",
        "statement": rule["statement"],
        "conditions": rule["conditions"],
        "exclusions": rule["exclusions"],
    }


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
            "看内容：intent show <id>"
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
        raise ValueError("Unknown project")
    if limit < 1 or budget < 1:
        raise ValueError(budget_message(budget) if budget < 1 else f"limit 至少要是 1（这次给的是 {limit}）。")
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
    result = {
        "revision": state["revision"],
        "project_id": project_id,
        "rules": [rule_card(r) for r in globals_],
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
        candidate["rules"].append(rule_card(match["rule"]))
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
        validate_event(event)
    else:
        validate_query(event)
    project_id = event.get("project_id")
    if project_id and project_id not in state["projects"]:
        raise ValueError("Unknown project")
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
        candidates.append(
            {
                "similarity": round(scores["similarity"], 3),
                "query_coverage": round(scores["coverage"], 3),
                "matched_in": "anchors",
                "anchors": hits,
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


def show_items(
    state: dict, events: list[dict], ids: list[str], project_id: str | None
) -> dict:
    """按 ID 展开来源；历史规则返回当前状态，避免误将旧原文视为有效判断。"""
    if project_id and project_id not in state["projects"]:
        raise ValueError(
            f"库里没有这个项目：{project_id}；登记过的是："
            f"{'、'.join(sorted(state['projects'])) or '（还没有登记任何项目）'}"
        )
    items = {event["event_id"]: event for event in events}
    items.update({rule["id"]: rule for rule in state["rules"]})
    selected = []
    for item_id in ids:
        require_id(item_id, "item ID")
        item = items.get(item_id)
        if item is None:
            raise ValueError(
                f"没有这个 ID：{item_id}。先 intent brief 看全部判断，"
                f'或用 intent search "<关键词>" 找到它的 id'
            )
        owner = item.get("project_id") if item["scope"] == "project" else None
        if item["scope"] == "project" and owner != project_id:
            if project_id is None:
                raise ValueError(
                    f"这条判断属于项目「{owner}」，加 --project {owner} 再看；"
                    f"库里登记的项目：{'、'.join(sorted(state['projects']))}"
                )
            raise ValueError(
                f"这条判断属于项目「{owner}」，不是「{project_id}」；"
                f"按 --project {owner} 再看"
            )
        selected.append(deepcopy(item))
    return {"revision": state["revision"], "items": selected}


def safe_path(root: Path, path: Path) -> Path:
    """限制内部访问于技能根目录，并拒绝符号链接/Windows 重解析路径。"""
    relative = path.absolute().relative_to(root)
    current = root
    for part in relative.parts:
        current = current / part
        if current.exists() or current.is_symlink():
            attributes = current.lstat()
            if current.is_symlink() or (
                getattr(attributes, "st_file_attributes", 0)
                & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
            ):
                raise ValueError(f"Linked path is not allowed: {current}")
    # macOS 的 /var 是指向 /private/var 的符号链接：根与目标都解析后再比，
    # 否则临时目录里建的库一律被判成「越界」。
    path.resolve().relative_to(root.resolve())
    return path


@contextmanager
def write_lock(root: Path):
    """快速失败的本机写锁；崩溃锁不自动删除，以免误破坏活动写入。"""
    data = safe_path(root, root / "data")
    data.mkdir(exist_ok=True)
    lock = safe_path(root, data / ".write.lock")
    try:
        descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as error:
        raise ValueError(
            "Data is locked; check the writer before removing a stale lock"
        ) from error
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(f"pid={os.getpid()}\ntime={timestamp()}\n")
        yield
    finally:
        lock.unlink()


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


def load_state(root: Path) -> dict:
    state = read_json(require_state_path(root))
    validate_state(state)
    return state


WRITE_HINT = (
    "写入还是关着的（writes disabled，这是产品设计，不是装坏了）。\n"
    "  要打开，得你本人给出两样东西：来源和你的原话。例如：\n"
    '  intent authorize --source "2026-12-25 的对话" --quote "以后订单列表就按 50 条"'
)

# 人在终端里第一次 init 时看到的那句：库建好了但写入是关着的，这一步不该靠猜。
INIT_WRITE_HINT = (
    "写入默认是关的（这是产品设计，不是装坏了）。\n"
    "  要打开，得你本人给出两样东西：来源和你的原话。例如：\n"
    '  intent authorize --source "2026-12-25 的对话" --quote "以后订单列表就按 50 条"'
)


def authorize(root: Path) -> None:
    """库还没建、或授权文件丢了时，别把 Errno 2 和转义过的路径丢给人。

    `record` / `apply` / `asset-save` 都在这里读授权；在没 init 过的目录里跑，
    原来回 `[Errno 2] No such file or directory: '…/data/authorization.json'`——
    既看不出「先 init 一下」，也分不清「没授权」和「装坏了」。
    """
    require_state_path(root)
    try:
        authorization = read_json(safe_path(root, root / "data/authorization.json"))
    except FileNotFoundError:
        # 授权文件丢了等于没授权：走下面的 WRITE_HINT，别报 errno。
        authorization = {}
    if authorization.get("enabled") is not True:
        raise ValueError(WRITE_HINT)
    require_text(authorization.get("source"), "authorization.source")
    require_text(authorization.get("quote"), "authorization.quote")


AUTHORIZE_HINTS = {
    "source": "--source（这句话是哪来的：哪个对话、哪个文件、哪天的会）",
    "quote": "--quote（你的原话，照抄，不改写）",
}


def authorize_flags_message(source: str | None, quote: str | None) -> str:
    """缺哪个 flag 就点哪个名，再说清两样各是什么。

    原来只有一句英文 `authorize needs both --source and --quote`：中文用户读不出
    「哪一样我还没给」，也不知道 --quote 要的是原话而不是我的转述。
    """
    missing = [
        name
        for name, value in (("source", source), ("quote", quote))
        if not (value or "").strip()
    ]
    lines = ["、".join(AUTHORIZE_HINTS[name] for name in missing) + " 还没给，两样缺一不可。"]
    if "quote" in missing:
        lines.append("  --quote 要的是本人的原话（照抄），不是我替他总结的那句。")
    lines.append('  照这个样子跑：intent authorize --source "2026-12-25 的对话" '
                 '--quote "以后订单列表就按 50 条"')
    return "\n".join(lines)


def set_authorization(root: Path, source: str | None, quote: str | None) -> dict:
    """打开写入授权：来源和原话缺一不可，其余字段原样保留。"""
    # 缺参数时报出的是两个 flag，不是内部字段名——第一次用的人只看得懂前者。
    if not (source or "").strip() or not (quote or "").strip():
        raise ValueError(authorize_flags_message(source, quote))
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
        print(
            f"State committed; rebuild index with index command: {error}",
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


def current_directory() -> Path | None:
    """取当前目录；shell 停在已删目录里时 `os.getcwd()` 会抛 FileNotFoundError。

    `hook --cwd` 的默认值在**建 parser 的时候**就求值了，所以原来在已删目录里连
    `intent --version` 都活不下来：先抛一段 Python traceback，argparse 还没轮到。
    能拿到就返回，拿不到就返回 None，由调用它的那条命令自己决定是「不需要目录」还是
    「这条命令确实要目录，说一句人话」。
    """
    try:
        return Path(os.getcwd())
    except OSError:
        return None


def directory_or_explain() -> Path:
    """要目录的命令（import scan、hook）在已删目录里说清是什么事，别甩 traceback。"""
    directory = current_directory()
    if directory is None:
        raise ValueError(
            "当前目录已经不存在了（shell 还停在删掉的目录里）。\n"
            "  先 cd 到一个存在的目录，再跑 intent。"
        )
    return directory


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
    validate_event(event)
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
        if state["revision"] != expected_revision:
            raise ValueError(
                f"Revision conflict：库里现在是 revision {state['revision']}，你按 {expected_revision} 写的。"
                "先 intent check 抄当前号，再重跑这条"
            )
        event = read_json(safe_path(root, root / "data/inbox" / f"{event_id}.json"))
        if event.get("event_id") != event_id:
            raise ValueError("Event filename and ID disagree")
        validate_feedback_sources(root, event)
        planned = plan_event(state, event)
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
    # 空库时那句英文曾是全仓唯一一处英文提示，和 brief / export 的中文说法对不上；
    # 统一走 require_state_path，库在但读坏了仍由 load_state 自己说清坏在哪。
    require_state_path(root)
    state = load_state(root)
    project_id = resolve_project(state, project, None)
    scope = "project" if project_id else "global"
    base = directory_or_explain()
    result = tools.scan_paths(sources or [base], base)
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
    ignored = result.get("ignored_lines") or 0
    if ignored:
        # 只报「这项颗」会让人以为工具不认中文规矩：把被筛掉的行数明说，
        # 并给一条手写入口，别让一页 40 行只出 3 条变成一个谜。
        advice += (
            f"另有 {ignored} 行不像规矩（没有「必须 / 不要 / 一律」这类语气，"
            "或一行太长），没算进来；要收那些就照 intent learn --example "
            "手写一条，用 intent learn --input 写进去。"
        )
    if not result["candidates"]:
        # 一条都没认出来时说清是「文件里没有」而不是「工具坏了」：能认的是
        # 明确的规则表述，散文和清单本来就不算。
        advice = (
            "这次没认出可沉淀的句子：扫描只认明确的规则表述"
            "（如「以后…」「一律…」「不要…」），说明文和清单不算。"
            "换一份文件用 --from 重扫，或直接 intent record --input 手写一条。"
        )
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


def import_apply(root: Path, payload: dict, expected_revision: int) -> dict:
    """把已确认的候选逐条走 learn；缺理由或缺例外就整批拒绝，不猜、不代填。"""
    if not isinstance(payload.get("candidates"), list):
        raise ValueError("Import file needs a candidates list")
    scope = payload.get("scope", "global")
    if scope not in {"global", "project"}:
        raise ValueError("scope must be global or project")
    project_id = payload.get("project_id")
    accepted = [item for item in payload["candidates"] if item.get("accept") is True]
    incomplete = [
        item.get("index")
        for item in accepted
        if not str(item.get("reason") or "").strip()
        or not item.get("conditions")
        or not item.get("exclusions")
    ]
    if incomplete:
        raise ValueError(
            "重复拒绝：这些候选缺 reason / conditions / exclusions → "
            + ", ".join(str(index) for index in incomplete)
            + "。只有结论的规矩正是本工具拒绝入库的东西。"
        )
    imported: list[dict] = []
    applied: list[dict] = []
    revision = expected_revision
    for item in accepted:
        statement = item.get("statement")
        require_text(statement, "statement")
        event = {
            "kind": "project-decision" if scope == "project" else "preference",
            "operation": "upsert",
            "scope": scope,
            "statement": statement,
            "reason": item["reason"],
            "conditions": item["conditions"],
            "exclusions": item["exclusions"],
            "source": {
                "type": "explicit_user",
                "reference": f"import:{item.get('source') or 'unknown'}",
                "quote": item.get("quote") or statement,
            },
            "status": item.get("status", "active"),
        }
        if scope == "project":
            event["project_id"] = project_id
        outcome = learn(root, event, revision)
        revision = outcome["revision"]
        row = {"event_id": outcome["event_id"], "statement": statement}
        (applied if outcome["already_applied"] else imported).append(row)
    return {
        "revision": revision,
        "imported": imported,
        "already_applied": applied,
        "skipped": len(payload["candidates"]) - len(accepted),
    }


def register_project(root: Path, args: argparse.Namespace) -> dict:
    project_id = args.id or slugify(args.name)
    require_id(project_id, "project ID")
    require_text(args.name, "project name")
    require_text(args.intent, "project intent")
    with write_lock(root):
        require_state_path(root)  # 没建就先说「跑一次 intent init」，别抛 authorization.json 的 Errno
        authorize(root)
        state = load_state(root)
        expected = args.expected_revision
        if expected is None:
            expected = state["revision"]
        if state["revision"] != expected:
            raise ValueError("Revision conflict; reload before updating project")
        workspaces = [normalize_workspace(path) for path in args.workspace]
        for path in workspaces:
            if not os.path.isdir(path):
                raise ValueError(
                    f"这个目录不存在：{path}\n"
                    "  --workspace 要指一个真实存在的目录；想指当前目录就写 --workspace ."
                )
        state["projects"][project_id] = {
            "name": args.name,
            "intent": args.intent,
            "workspaces": workspaces,
            "updated_at": timestamp(),
        }
        state["revision"] += 1
        commit_state(root, state)
        return {"revision": state["revision"], "project_id": project_id}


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


def learn_from_flags(root: Path, args) -> dict:
    """把命令行上的几个字段拼成一条判断，再走同一条 learn。

    少任何一个必需字段都直接说缺什么，不代填、不猜：conditions 与 exclusions
    是这条规矩能不能在别处被误用的关键，替人补上就等于替人做决定。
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
    if missing:
        raise ValueError(
            "learn 缺这些字段，不代填：" + "、".join(missing)
            + "。先看一份填满的样子：intent learn --example"
        )
    project_id = args.project
    if args.scope == "project" and not project_id:
        projects = sorted((load_state(root).get("projects") or {}))
        if not projects:
            raise ValueError(
                "库里还没有项目，先登记一句："
                "intent project --name <名字> --intent <这个项目要做什么>"
            )
        if len(projects) > 1:
            raise ValueError("库里有多个项目，用 --project 指定一个：" + "、".join(projects))
        project_id = projects[0]
    revision = args.expected_revision
    if revision is None:
        revision = load_state(root)["revision"]
    event = {
        "kind": args.kind,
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
    result["next"] = (
        f'intent gate --text "<下一句要改的话>" --project {project_id}'
        if project_id
        else 'intent gate --text "<下一句要改的话>"'
    )
    return result


def learn(root: Path, event: dict, expected_revision: int) -> dict:
    """持锁保存并应用反馈；状态提交失败时保留事件供同内容重试恢复。

    先规划合法状态再发布事件，避免非法范围留下新文件。事件和状态是两次
    文件提交，不能承诺跨文件事务；中断后相同内容会复用原事件而非重复创建。
    原话真实性、语义查重及适用范围仍由执行者负责。
    """
    validate_event(event)
    with write_lock(root):
        authorize(root)
        state = load_state(root)
        inbox = safe_path(root, root / "data/inbox")
        saved = None
        for path in sorted(inbox.glob("*.json")):
            existing = read_json(safe_path(root, path))
            validate_event(existing)
            if path.stem != existing.get("event_id"):
                raise ValueError("Event filename and ID disagree")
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
            raise ValueError(
                f"Revision conflict：库里现在是 revision {state['revision']}，你按 {expected_revision} 写的。"
                "先 intent check 抄当前号，再重跑这条（init 是 0、登记项目是 1、每学一条加 1）"
            )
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
        validate_event(event)
        if path.stem != event.get("event_id"):
            raise ValueError("Event filename and ID disagree")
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
    missing = sorted(set(required_events) - committed)
    return {
        "ok": bool(committed) and not missing,
        "reference": reference,
        "revision": state["revision"],
        "receipts": receipts,
        "missing_or_unapplied": missing,
    }


def bundled_docs_root():
    """pip 装出来的那份文档目录（share/intent-memory/skill）；仓库克隆里没有，回 None。"""
    try:
        from .install_skill import packaged_root
    except ImportError:
        try:
            from install_skill import packaged_root
        except ImportError:
            return None
    return packaged_root()


def export_roots(root: Path) -> list[Path]:
    """公开白名单从哪儿取：先库目录，再随包发的那份文档。

    pip 装的库只有 data/：SKILL.md、version.json、references/、templates/ 都随包
    发在 share/intent-memory/skill 下，README.md 与 evals/ 根本不落地。只看库目录
    的话，pip 用户导出来的是一个空壳（二十八修起不再报错，但包里一个文件都没有）。
    """
    roots = [root]
    found = bundled_docs_root()
    if found is not None and found.resolve() != root.resolve():
        roots.append(found)
    return roots


def missing_public_files(root: Path) -> list[str]:
    """白名单里两处都找不到的文件：pip 装的没有 README.md 与 evals/。"""
    return [
        name
        for name in sorted(PUBLIC_FILES)
        if not any((base / name).is_file() for base in export_roots(root))
    ]


def export_version(root: Path):
    """版本号先认库里的，再认随包的；都没有回 None。"""
    for base in export_roots(root):
        candidate = base / "version.json"
        if candidate.is_file():
            return read_json(candidate)
    return None


def export_files(
    root: Path, mode: str, skipped: list[str] | None = None
) -> dict[str, bytes]:
    """从固定公开白名单构造包；私人包额外带本用户资料，排除锁与临时文件。

    `init` 建出来的用户库只有 version.json 和 data/，白名单里的说明与测试文件
    通常不在；缺的就记进 skipped，不能因为缺一个 README 整包导不出来。
    pip 装的库连 README.md 与 evals/ 都没有，但 SKILL.md 与 references/templates
    随包发在 share/intent-memory/skill 下——所以白名单按「库目录 → 随包文档」
    两级找，同名的以库目录为准。
    """
    roots = export_roots(root)
    paths = []
    for name in sorted(PUBLIC_FILES):
        for base in roots:
            candidate = base / name
            if candidate.is_file():
                paths.append((base, candidate))
                break
    for directory, suffix in PUBLIC_DIRS.items():
        for base in roots:
            folder = safe_path(base, base / directory)
            paths.extend((base, path) for path in sorted(folder.glob(f"*{suffix}")))
    if mode == "private":
        folder = safe_path(root, root / "data")
        for path in sorted(folder.rglob("*")):
            safe_path(root, path)
            if path.is_file() and not path.name.startswith("."):
                paths.append((root, path))
    result = {}
    for base, path in paths:
        safe_path(base, path)
        name = path.relative_to(base).as_posix()
        if not path.is_file():
            continue
        # 两级目录里同名文件只放一份：库目录排在前，先到先得。
        result.setdefault(f"intent-memory/{name}", path.read_bytes())
    if skipped is not None:
        skipped.extend(missing_public_files(root))
    return result


def zip_member(name: str) -> zipfile.ZipInfo:
    """导出包的成员时间戳固定住，同一个库导两次字节一致。

    原来 `writestr(name, data)` 把「打包这一刻」写进 ZIP 的时间字段：库一个字没改，
    隔一秒再导一次字节就变了，二十修那条「内容一样就不用重导」的判断于是会看走眼
    （3.10 的慢机器上实测偶发）。固定成 1980-01-01（ZIP 能表示的最早时间）之后，
    同一份库导出就是同一串字节，能直接比哈希。
    """
    info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    return info


def export_bundle(root: Path, mode: str, output: Path) -> dict:
    asked = output if output.is_absolute() else root / output
    try:
        output = safe_path(root, asked)
    except ValueError as error:
        if "subpath" not in str(error):
            raise
        # 裸 relative_to 的英文原始报错看不出该往哪写，这里直接给出能抄的路径。
        raise ValueError(
            f"导出只能写进库目录里的 exports/：{asked} 不在 {root} 里。"
            f"换成 --output exports/{asked.name}，导完再把文件复制到别处"
        ) from None
    relative = output.relative_to(root)
    if not relative.parts or relative.parts[0] != "exports":
        raise ValueError(
            f"导出只能写进库目录里的 exports/：{asked} 落在库里的 {relative.as_posix()}。"
            f"换成 --output exports/{asked.name}"
        )
    output.parent.mkdir(parents=True, exist_ok=True)
    with write_lock(root):
        state = load_state(root)
        skipped: list[str] = []
        files = export_files(root, mode, skipped)
        manifest = {
            "mode": mode,
            "version": export_version(root) or version_record(root),
            "data_revision": state["revision"] if mode == "private" else None,
            "missing": skipped,
            "files": {
                name: hashlib.sha256(data).hexdigest() for name, data in files.items()
            },
        }
        descriptor, temporary = tempfile.mkstemp(prefix=".export-", dir=output.parent)
        os.close(descriptor)
        try:
            with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as archive:
                for name, data in files.items():
                    archive.writestr(zip_member(name), data)
                archive.writestr(
                    zip_member("intent-memory/manifest.json"), json_bytes(manifest)
                )
            # 硬链接独占发布完整文件：已有包拒绝覆盖，失败不会留下半成品。
            try:
                os.link(temporary, output)
            except FileExistsError:
                # 已有包照旧拒绝覆盖（失败不留半成品这条不变），但别把
                # `[Errno 17] File exists` 摊给人——说清换哪个名字、或删旧的。
                rename = f"--output exports/{output.stem}-2{output.suffix}"
                try:
                    same = output.read_bytes() == Path(temporary).read_bytes()
                except OSError:
                    same = False
                if same:
                    raise FileExistsError(
                        f"这个导出已经在了：{output}\n"
                        f"  内容和这次要导的一样（库里没新东西），不用重导——"
                        f"直接用这份就好；要另存就换一个名字（{rename}）。"
                    ) from None
                raise FileExistsError(
                    f"这个导出已经在了：{output}\n"
                    f"  库里又有新东西，旧的包不会自动覆盖——换一个名字（{rename}），"
                    "或先把它删掉再导。"
                ) from None
        finally:
            os.unlink(temporary)
    return {
        "output": str(output),
        "mode": mode,
        "files": len(files),
        # 计数保持二十八修定的形状；缺哪几个另给一份名单，别让调用方自己拆。
        "missing": len(skipped),
        "missing_files": skipped,
    }


def render_mcp_config(root: Path, client: str, python: str | None = None) -> str:
    """生成粘进客户端就能用的配置块——装这一步不该只有人手点得动。

    路径全部绝对化：客户端的 cwd 通常是 System32 之类的地方，相对路径一定失败。
    """
    interpreter = python or sys.executable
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
    here = Path(cwd) if cwd else current_directory()
    rows: list[dict] = []
    try:
        store = check(root, repair=repair)
    except (ValueError, OSError) as error:
        # 库已经存在却报错时，"再 init 一次"是错的方向——那会让人以为要重建库。
        if (root / "data/state.json").exists():
            next_step = f"按上面的错修 data/state.json，或从 {root / 'data/backups'} 里最近一份覆盖回来"
        else:
            next_step = f"intent init --root {root}"
        rows.append(
            {"step": "库", "ok": False, "detail": str(error), "next": next_step}
        )
        # 结论只留第一句：错误面本身可能有三四层，全塞进结论就没人读得完。
        brief = str(error).splitlines()[0].split("；")[0]
        return {"rows": rows, "verdict": f"不可用：库（{brief}）"}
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

    state = load_state(root)
    ambiguous = False
    if here is None:
        # 站在已经删掉的目录里：四行表里「项目」那行没法判，先说哪件事卡住了，
        # 别让人对着一个假 ok 去猜钩子为什么不输出。
        rows.append(
            {
                "step": "项目",
                "ok": False,
                "detail": "当前目录已经不存在了（shell 还停在删掉的目录里）",
                "next": "先 cd 到一个存在的目录，再 intent check（或用 --cwd 指一个目录）",
            }
        )
        rows.append(
            {
                "step": "钩子",
                "ok": False,
                "detail": "当前目录不存在，钩子没有可认的项目",
                "next": "先 cd 到一个存在的目录，再 intent check",
            }
        )
        brief = "当前目录不存在"
        return {
            "rows": rows + [skill_row(dirs)],
            "verdict": f"不可用：项目（{brief}）",
        }
    try:
        project_id, project_error = resolve_project(state, None, str(here)), ""
    except ProjectAmbiguity as error:
        # 歧义时"再登记一个项目"是错方向：那会让同一个目录多一个抢占者。
        project_id, project_error, ambiguous = None, str(error), True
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
                # 但歧义不是"缺一个登记"，给 project_command 会让人再抢一次同一个目录。
                "next": (
                    "先决定这个目录归哪个项目（上面的 detail 已经把候选都列了），"
                    "再把别的项目用 intent project --workspace 指到它们各自的位置"
                    if ambiguous
                    else project_command(Path(here).name or "this-repo", here)
                ),
            }
        )

    text = hook_text(root, here) if project_id else ""
    if text:
        rows.append({"step": "钩子", "ok": True, "detail": f"能输出 {len(text.splitlines())} 行判断"})
    else:
        rows.append(
            {
                "step": "钩子",
                "ok": False,
                "detail": "该目录下 intent hook 没有输出"
                if project_id
                else "项目没登记，钩子不会输出",
                # 给一条能直接粘的命令：模板由 --example 打出来，不让用户自己造字段。
                "next": (
                    "intent learn --example > first-rule.json（把原话换成你的那句）"
                    f"，再 intent learn --input first-rule.json --expected-revision {state['revision']}"
                    if project_id
                    else "先登记项目，再写第一条判断"
                ),
            }
        )

    rows.append(skill_row(dirs))

    blocked = [row for row in rows if row["ok"] is False]
    if blocked:
        verdict = f"不可用：{blocked[0]['step']}（{blocked[0]['detail']}）"
    else:
        verdict = "可用：库、项目、钩子都通了"
    return {"rows": rows, "verdict": verdict}


def skill_row(dirs: list[Path] | None = None) -> dict:
    """「技能」那一行：装了哪份、版本跟不跟得上；只说明文档，不影响能不能用。"""
    version = own_version()
    found = next(
        (
            candidate
            for candidate in (dirs if dirs is not None else skill_dirs())
            if (candidate / "SKILL.md").exists()
        ),
        None,
    )
    if found is None:
        return {
            "step": "技能",
            "ok": None,
            "detail": "没装（只用 MCP 的宿主不需要）",
            "next": "intent install-skill",
        }
    installed = skill_version(found) or "未知版本"
    same = installed == version
    detail = f"{found}，{installed}（本机 {version}）"
    if not same:
        detail += "，版本落后"
    return {
        "step": "技能",
        "ok": True,
        "detail": detail,
        "next": "" if same else "intent install-skill",
    }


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
    try:
        from importlib.metadata import version

        return version("intent-memory")
    except Exception:
        path = Path(__file__).resolve().parent.parent / "version.json"
        try:
            return read_json(path).get("skill_version") or "unknown"
        except (OSError, ValueError):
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
        f"Rules disagree with applied source history: "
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


def repair_rules(root: Path, replayed: list[dict]) -> dict:
    """按重放结果替换规则，替换前把原文件留一份。"""
    state_path = safe_path(root, root / "data/state.json")
    backup_dir = safe_path(root, root / "data/backups")
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = timestamp().replace(":", "").replace("-", "")
    backup = backup_dir / f"state-{stamp}.json"
    backup.write_bytes(state_path.read_bytes())
    state = load_state(root)
    removed = sorted({rule["id"] for rule in state["rules"]} - {rule["id"] for rule in replayed})
    restored = sorted({rule["id"] for rule in replayed} - {rule["id"] for rule in state["rules"]})
    state["rules"] = deepcopy(replayed)
    commit_state(root, state)
    save_index(root, state)
    return {
        "backup": str(backup),
        "rules": len(replayed),
        "removed": removed,
        "restored": restored,
    }


def check(root: Path, repair: bool = False) -> dict:
    # 库没建时别的只读命令都说中文（require_state_path），这里原来是一句英文，
    # 同一个人连着敲 `intent brief` 和 `intent check` 会以为撞了两个工具。
    # 上游 0.7.36 也在同一处补了一句中文；两边意思一样，这里留带路径的这一版，
    # 和 brief / search / assets / index 走同一个出口。
    require_state_path(root)
    try:
        state = load_state(root)
    except ValueError as error:
        # 校验就没过的库重放不了，--repair 也就无从下手；直接说清唯一出路。
        raise ValueError(
            f"{error}；data/state.json 读不过校验，重放核对做不了（--repair 也修不了）"
        ) from None
    catalog = read_capabilities(root, state)
    events = {}
    for path in safe_path(root, root / "data/inbox").glob("*.json"):
        safe_path(root, path)
        event = read_json(path)
        validate_event(event)
        if path.stem != event.get("event_id"):
            raise ValueError("Event filename and ID disagree")
        events[event["event_id"]] = event
    if not set(state["applied_events"]).issubset(events):
        missing = sorted(set(state["applied_events"]) - set(events))
        # 这条修不了：重放要靠事件本身，事件没了就无从核对，只能说清缺哪几个。
        raise ValueError(
            f"Applied event history is missing: {', '.join(missing[:5])}"
            + (f" 等 {len(missing)} 个" if len(missing) > 5 else "")
            + "（data/inbox 里找不到这些事件，无法重放核对；从备份恢复 inbox 再试）"
        )
    orphan_rules = sorted({rule["id"] for rule in state["rules"]} - set(events))
    if orphan_rules and not repair:
        raise ValueError(
            f"Rule source event is missing: {', '.join(orphan_rules[:5])}"
            + (f" 等 {len(orphan_rules)} 条" if len(orphan_rules) > 5 else "")
            + "（这些判断引用的原始事件已不在 data/inbox；确认可以丢掉再：intent check --repair）"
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
    if state["revision"] < replayed["revision"]:
        raise ValueError("Revision predates applied source history")
    index = safe_path(root, root / "data/index.md").read_text(encoding="utf-8")
    if index != render_index(state):
        raise ValueError("Index stale; run index to rebuild")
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
    }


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


def describe_projects(state: dict) -> str:
    """列库里登记过的项目：id 在前、名字在后，够人直接抄 --project。"""
    projects = state.get("projects") or {}
    return "、".join(
        f"{candidate_id}（{project.get('name')}）" if project.get("name") else candidate_id
        for candidate_id, project in sorted(projects.items())
    )


def project_lookup_hint(state: dict, project_id: str) -> str:
    """gate 认不出的项目名,要当场说清是「敲错 id」还是「拿项目名当 id」。"""
    projects = state.get("projects") or {}
    for candidate_id, project in projects.items():
        if project.get("name") == project_id and candidate_id != project_id:
            return f"「{project_id}」是项目名，id 是 {candidate_id}；改用 --project {candidate_id}"
    registered = describe_projects(state)
    if not registered:
        return (
            f"库里没有这个项目：{project_id}，也还没有登记过任何项目。"
            "先 intent project --name <项目名> --intent <一句话用途> 登记，再用 id 来 gate"
        )
    return f"库里没有这个项目：{project_id}；登记过的是：{registered}"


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
    if project_id and project_id not in state["projects"]:
        raise ValueError(project_lookup_hint(state, project_id))
    here = current_directory()
    if here is None and not project_id:
        raise ValueError(
            "当前目录已经不存在了（shell 还停在删掉的目录里）。\n"
            "  先 cd 到一个存在的目录，或加 --project <id>。"
        )
    project = resolve_project(state, project_id, str(here) if here else None)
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
    note = None
    if not project and not demo:
        registered = describe_projects(state)
        note = (
            f"这次是按全局判断比的；库里有项目：{registered}，项目规矩要 --project <id> 带上"
            if registered
            else "这次是按全局判断比的；库里还没有项目，先 intent project --name <项目名> --intent <一句话用途>"
        )
    return {
        "ok": True,
        "store": version_of_store(root),
        "demo": demo,
        "project_id": project,
        "note": note,
        "text": text,
        "next_action": result["next_action"],
        "candidates": len(result["candidates"]),
        "rows": [
            {
                "id": row["id"],
                "statement": row["statement"],
                "similarity": row["similarity"],
                "scope": row["scope"],
                "conditions": row.get("conditions") or [],
                "exclusions": row.get("exclusions") or [],
                "anchors": row.get("anchors") or [],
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
            }
            if top
            else None
        ),
    }


def version_record(root: Path) -> dict:
    """导出清单里的版本块：用户库由 init 建，通常没有 version.json，退回包内那份。"""
    path = root / "version.json"
    if path.is_file():
        return read_json(path)
    return {"skill_version": version_of_store(root)}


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
    if result.get("note"):
        lines.append(f"范围   {result['note']}")
    top = result["top"]
    if result["next_action"] == "review_existing" and top:
        shared = top.get("anchors") or []
        suffix = f"；共享 {'、'.join(shared[:3])}" if shared else ""
        lines.append(
            f"结论   会红：review_existing，撞上「{top['statement']}」（相似度 {top['similarity']}{suffix}）"
        )
    else:
        lines.append("结论   不会红：record_new_evidence，库里没有相近判断")
        lines.append(
            "       如果你认为它该红，这就是一条漏判："
            f"{gate_cli_line(result)} --report break.md 生成报告，再按 CONTRIBUTING 第三节提交"
        )
    return "\n".join(lines)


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


def write_reason(error: OSError) -> str:
    """OSError 换一句话说清是哪一类问题——Errno 13 出现在 /nope 上没人知道是什么意思。"""
    name = getattr(error, "errno", None)
    if name in {errno.EACCES, errno.EPERM}:
        return "这个位置没有写权限"
    if name in {errno.ENOENT, errno.ENOTDIR}:
        return "这个路径的上级目录不在"
    if name in {errno.EISDIR}:
        return "这个名字已经是个目录，得给一个文件名"
    if name in {errno.EEXIST}:
        return "这个位置已经有个同名的东西，且不是目录"
    if name in {errno.ENOSPC}:
        return "盘满了，写不进去"
    if name in {errno.EROFS}:
        return "这个位置是只读的"
    return "系统没让写"


REPORT_HINT = (
    "  --report 可以给一个目录，也可以给一个文件；给目录会自己按"
    "「日期-平台-署名」起名。换一个能写的位置再试。"
)


def blocked_parent(target: Path) -> Path | None:
    """路径里已经存在的某一级要是文件，就返回那一级；否则 None。

    Windows 上 `mkdir(parents=True, exist_ok=True)` 撞到「某一级是文件」时给的是
    EEXIST（「当文件已存在时，无法创建该文件」），不是 Linux 上的 ENOTDIR——
    同一件事两个平台两句话，所以先自己走一遍上级，不交给平台决定怎么说人话。
    """
    parent = target.parent
    if parent == target:  # 目标就在根上，没有上级可查
        return None
    for candidate in [parent, *parent.parents]:
        if candidate.exists() and not candidate.is_dir():
            return candidate
    return None


def write_report(path_text: str, content: str, built: Path | None = None) -> Path:
    """把报告落盘；落不下去就说清是哪一类问题、往哪写才对。

    `gate --report /nope/dir/r.json` 原来抛 `[Errno 13] Permission denied: '/nope'`——
    报的是建目录时撞的那一级，跟人给的那个文件不是同一个名字，读起来像工具坏了。
    """
    target = built if built is not None else Path(path_text).expanduser()
    blocked = blocked_parent(target)
    if blocked is not None:
        raise ValueError(
            f"报告没写进去：{target}\n"
            f"  这个路径的上级目录不在：{blocked} 是个文件，不是目录（那一截本该是目录）。\n"
            f"{REPORT_HINT}"
        )
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    except OSError as error:
        raise ValueError(
            f"报告没写进去：{target}\n"
            f"  {write_reason(error)}（{error.strerror or error}）。\n"
            f"{REPORT_HINT}"
        ) from error
    return target


def report_target(path_text: str, text: str) -> Path:
    """--report 既可以给文件，也可以给目录：给目录就按规矩起名。"""
    target = Path(path_text).expanduser()
    as_dir = path_text.endswith(("/", os.sep)) or target.is_dir()
    if as_dir:
        blocked = blocked_parent(target)
        if blocked is not None:
            raise ValueError(
                f"报告没写进去：{target}\n"
                f"  这个路径的上级目录不在：{blocked} 是个文件，不是目录（那一截本该是目录）。\n"
                f"{REPORT_HINT}"
            )
        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            if getattr(error, "errno", None) == errno.EEXIST:
                raise ValueError(
                    f"报告没写进去：{target}\n"
                    "  这个名字已经是个文件，不是目录（结尾带分隔符就等于说它是目录）。\n"
                    f"{REPORT_HINT}"
                ) from error
            raise ValueError(
                f"报告没写进去：{target}\n"
                f"  {write_reason(error)}（{error.strerror or error}）。\n"
                f"{REPORT_HINT}"
            ) from error
        return target / report_name(text, git_user_name())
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


COMMAND_TIPS = {
    "record": "先写一份事件 JSON，再用 --input 指过去；字段照 `intent learn --example` 那份抄。",
    "apply": "拿 `intent record` 回给你的 revision 与 event id 来落库。",
    "import apply": "把 `import scan --out` 写出来的候选文件用 --input 指过来，--expected-revision 是库当前那条。",
    "import scan": "--from 指要扫的规则文件或目录（不给就扫当前目录里的 AGENTS.md / CLAUDE.md）。",
    "outcome": "--input 是这次结果的 JSON，--expected-revision 是库当前那条 revision（`intent check` 里能看到）。",
    "review": "--reference 写这批反馈来自哪里，比如「2026-12-26 本机对话」。",
    "project": "--name 是给人看的名字，--intent 写这个项目要做成什么；确认无误再加 --workspace。",
    "show": "--id 是 `intent brief` / `intent search` 里那个 e-… 或 r-…。",
    "gate": "--text 后面跟一整句要被闸门检查的话，要用引号包住。",
    "learn": "写库要三样：--kind、--statement、--reason（再加 --when 说明什么时候适用）。",
    "asset-show": "--id 是 `intent assets` 列出来的 a-…。",
    "assets": "不给 --query 就按最近的读；想按问题挑就写一句 --query「…」。",
}


def count_word(count: int) -> str:
    return {0: "零样", 1: "一样", 2: "两样", 3: "三样", 4: "四样"}.get(
        count, f"{count} 样"
    )


def display_prog(prog: str) -> str:
    """源码树里跑时 prog 是 `intent.py record`，装成命令后是 `intent record`。统一按后者说。"""
    return prog.replace("intent.py", "intent")


def usage_error_message(message: str, about: str = "", command: str = "") -> str:
    """argparse 的英文原句翻成人话。

    只翻三类最常撞到的：少给必填、给了 flag 没给值、值不在可选里。认不出的原句原样交回去，
    不硬猜——猜错比英文更糟。
    """
    required = re.match(r"the following arguments are required: (.+)$", message)
    if required:
        names = [name.strip() for name in required.group(1).split(",") if name.strip()]
        if names == ["command"]:
            return "还没说要做什么：`intent record`、`intent learn`、`intent check` 这类子命令名要写一个。"
        line = f"还缺{count_word(len(names))}：{'、'.join(names)}。"
        tip = COMMAND_TIPS.get(command) or about
        if tip:
            line += f"\n  {tip}"
        return line
    one_value = re.match(r"argument (\S+): expected one argument$", message)
    if one_value:
        flag = one_value.group(1)
        tip = COMMAND_TIPS.get(command)
        line = f"{flag} 后面要跟一个值，这次没给。"
        if tip:
            line += f"\n  {tip}"
        return line
    # 3.10 的原句给的值不带引号（`invalid choice: 99 (choose from 1, 2, …)`），3.12 带，
    # 所以两条都认，取值时再去一层引号。
    bad_choice = re.match(
        r"argument (\S+): invalid choice: ['\"]?(.+?)['\"]? \(choose from (.+)\)$", message
    )
    if bad_choice:
        flag, given, options = bad_choice.group(1), bad_choice.group(2), bad_choice.group(3)
        picked = re.findall(r"'([^']*)'", options) or [
            item.strip() for item in options.split(",") if item.strip()
        ]
        line = f"{flag} 只有这些可选：{'、'.join(picked)}；给的是「{given}」。"
        return line
    bad_int = re.match(r"argument (\S+): invalid int value: ['\"]?(.+?)['\"]?$", message)
    if bad_int:
        flag, given = bad_int.group(1), bad_int.group(2)
        line = f"{flag} 要一个整数，这次给的是「{given}」。"
        tip = COMMAND_TIPS.get(command)
        if tip:
            line += f"\n  {tip}"
        return line
    return message


class IntentParser(argparse.ArgumentParser):
    """把 argparse 的英文报错换成中文；结构（用法行、退出码 2）保持 argparse 原样。"""

    def error(self, message: str) -> None:
        words = [word for word in self.prog.split() if word]
        if words and words[0].endswith(".py"):
            words = words[1:]
        # `import apply` 与顶层的 `apply` 不是同一件事：键要按完整路径查，
        # 否则 import apply 会拿到「拿 record 回的 revision 来落库」这句串台的话。
        command = " ".join(words)
        line = usage_error_message(message, self.description or "", command)
        # 用法行留着（它是结构，不是散文），但 `intent.py record` 要写成装好后的 `intent record`。
        self.prog = display_prog(self.prog)
        self.print_usage(sys.stderr)
        self.exit(2, f"{self.prog}: {line}\n")


def main() -> int:
    use_utf8_stdio()
    if len(sys.argv) > 1 and sys.argv[1] == "install-skill":
        try:
            from .install_skill import main as install_main
        except ImportError:
            from install_skill import main as install_main
        return install_main(sys.argv[2:])
    if len(sys.argv) > 1 and sys.argv[1] == "hook":
        # 会话钩子单独走一条路：输出是给人/宿主看的纯文本，不套 JSON 外壳。
        try:
            from .hook_context import main as hook_main
        except ImportError:
            from hook_context import main as hook_main
        return hook_main(sys.argv[2:])
    parser = IntentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=f"intent-memory {own_version()}")
    parser.add_argument("--root", type=Path, default=default_root())
    commands = parser.add_subparsers(dest="command", required=True)
    def add_command(name: str, line: str):
        # 一句说明同时进 `intent --help` 的清单和 `intent <name> --help` 的开头，
        # 免得二十多个子命令里有大半在清单里是空白。
        return commands.add_parser(name, help=line, description=line)

    authorizer = add_command("authorize", "记录授权来源与原话；先走完这一步，写入才会打开")
    authorizer.add_argument("--source", default=None)
    authorizer.add_argument("--quote", default=None)
    authorizer.add_argument("--off", action="store_true")
    assets = add_command("assets", "按问题挑出可复用的资产（只读，可带候选）")
    assets.add_argument("--query", default="")
    assets.add_argument("--project")
    assets.add_argument("--workspace")
    assets.add_argument("--limit", type=int, default=3)
    assets.add_argument("--budget", type=int, default=3000)
    assets.add_argument("--include-candidates", action="store_true")
    asset_show = add_command("asset-show", "按 id 看一份资产的全文")
    asset_show.add_argument("--id", required=True)
    asset_show.add_argument("--project")
    for command, line in (
        ("asset-save", "存一份资产，要 --input 与资产的 revision"),
        ("asset-use", "记一次资产被用上，要 --input 与资产的 revision"),
    ):
        asset_writer = add_command(command, line)
        asset_writer.add_argument("--input", type=Path, required=True)
        asset_writer.add_argument("--expected-revision", type=int, required=True)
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
    hook = add_command("hook", "打印当前目录的项目判断（只读，给会话钩子用）")
    # 参数得逐个认下来：写成 REMAINDER 时 `intent --root <库> hook --json`
    # 会被 argparse 判成 unrecognized arguments（宿主配置里 --root 在前很常见）。
    hook.add_argument("--cwd", default=None, help="会话所在目录，默认当前目录")
    hook.add_argument("--json", action="store_true")
    hook.add_argument("--debug", action="store_true")
    hook.add_argument("--limit", type=int, default=6)
    hook.add_argument("--global", dest="global_limit", type=int, default=3)
    hook.add_argument("--max-chars", type=int, default=1200)
    install_skill = commands.add_parser(
        "install-skill", help="把技能文档装进宿主目录（不动 data/）"
    )
    install_skill.add_argument("rest", nargs=argparse.REMAINDER)
    mcp_config = add_command(
        "mcp-config", "打印客户端的 MCP 配置块（绝对路径，可直接粘）"
    )
    mcp_config.add_argument(
        "--client", default="generic", choices=["generic", "cursor", "claude", "vscode", "codex"]
    )
    mcp_config.add_argument("--python", default=None, help="解释器路径，默认当前解释器")
    link = add_command("install-link", "打印 Cursor / VS Code 的一键安装深链")
    link.add_argument("--client", default="cursor", choices=["cursor", "vscode"])
    link.add_argument("--python", default=None, help="解释器路径，默认当前解释器")
    search = add_command("search", "在已生效的判断里按问题检索（只读）")
    search.add_argument("words", nargs="?", default=None, help="要找的词，与 --query 等价")
    search.add_argument("--query", default="")
    search.add_argument("--project")
    search.add_argument("--limit", type=int, choices=range(1, 21), default=6)
    brief = add_command("brief", "打印当前目录该用的判断（只读，默认认当前目录）")
    brief.add_argument("--query", default="")
    brief.add_argument("--project")
    brief.add_argument("--workspace")
    brief.add_argument("--limit", type=int, choices=range(1, 21), default=5)
    brief.add_argument(
        "--budget", type=int, default=6000, help="紧凑 JSON 字符预算，非 token"
    )
    show = add_command("show", "按 id 看判断全文，含来源与原话")
    show.add_argument("--id", action="append", required=True)
    show.add_argument("--project")
    assessor = add_command("assess", "评估一份反馈：该记成什么、和已有判断重不重")
    assessor.add_argument("--input", type=Path, required=True)
    assessor.add_argument("--limit", type=int, choices=range(1, 21), default=5)
    demo = add_command("demo", "用自带的三条合成判断跑一次 assess，不写任何东西")
    gate_parser = add_command("gate", "问一句话会不会让 CI 变红（只读，本地复现 action）")
    gate_parser.add_argument(
        "--text", default=None, help="要检查的那句话，照原样抄；带 --demo 时可以不给"
    )
    gate_parser.add_argument("--project", default=None)
    gate_parser.add_argument("--limit", type=int, choices=range(1, 21), default=3)
    gate_parser.add_argument(
        "--demo",
        action="store_true",
        help="用自带的三条合成判断试一次，不用先建库（只读）",
    )
    gate_parser.add_argument(
        "--report", default=None, help="按 testing/break-cases/TEMPLATE.md 写一份可提交的报告"
    )
    outcome = add_command("outcome", "记一次应用结果，要 application 与 assessment 两部分")
    outcome.add_argument("--input", type=Path, required=True)
    outcome.add_argument("--expected-revision", required=True, type=int)
    recorder = add_command("record", "把一条反馈收进 inbox：先存下来，不当场生效")
    recorder.add_argument("--input", type=Path, required=True)
    applier = add_command("apply", "把 inbox 里的事件按 revision 落成判断")
    applier.add_argument("--event", required=True)
    applier.add_argument("--expected-revision", required=True, type=int)
    learner = add_command("learn", "一步写入一条判断（record + apply 的捷径）")
    learner.add_argument("--input", type=Path)
    learner.add_argument("--expected-revision", type=int)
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
        help="成立条件，可重复：--when 列表页与导出共用同一分页",
    )
    learner.add_argument(
        "--except",
        dest="exclusions",
        action="append",
        default=[],
        help="例外，可重复：--except 导出一次性全量",
    )
    learner.add_argument("--project")
    learner.add_argument("--scope", choices=("project", "global"), default="project")
    learner.add_argument("--kind", default="project-decision")
    learner.add_argument(
        "--reference", help="原话来自哪里，比如「2026-12-26 本机对话」"
    )
    learner.add_argument("--quote", help="本人的原话，照抄，不改写")
    learner.add_argument(
        "--status", choices=("active", "candidate"), default="active"
    )
    reviewer = add_command("review", "复核 inbox：哪些事件该转成判断，哪些不收")
    reviewer.add_argument("--reference", required=True)
    reviewer.add_argument("--event", action="append", default=[])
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
        "--from", dest="sources", action="append", type=Path, default=[]
    )
    import_scan_parser.add_argument("--project")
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
    import_apply_parser.add_argument("--input", type=Path, required=True)
    import_apply_parser.add_argument("--expected-revision", type=int, required=True)
    project = add_command("project", "登记项目与工作区；登记过，hook 与 check 才认得出这个目录")
    project.add_argument("--id", help="默认按 --name 折成小写连字符")
    project.add_argument("--name", required=True)
    project.add_argument("--intent", required=True)
    project.add_argument("--workspace", action="append", default=[])
    project.add_argument(
        "--expected-revision", type=int, help="默认读当前版本号，并发写才需要显式传"
    )
    exporter = add_command("export", "按白名单导出判断库；public 不带原话")
    exporter.add_argument("--mode", choices=("public", "private"), default="public")
    exporter.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    # pip 装完第一次跑的时候目录还不存在，建一个空目录再解析，
    # 免得用户先得 mkdir 才能 init。demo 不写库，连目录都不建。
    if args.command == "demo" or (args.command == "gate" and args.demo):
        # 这两条都只用自带库，不写库，连目录都不建。
        root = Path(args.root)
    else:
        args.root.mkdir(parents=True, exist_ok=True)
        root = args.root.resolve(strict=True)
    try:
        if args.command == "authorize":
            if args.off:
                if args.source or args.quote:
                    raise ValueError("--off takes no --source or --quote")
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
            here = current_directory()
            hint = first_run_hint(here) if here else ""
            if hint and sys.stderr.isatty() and not os.environ.get("INTENT_NO_TIPS"):
                print(hint, file=sys.stderr)
            result = {"revision": revision}
        elif args.command in {"asset-save", "asset-use"}:
            result = save_capability_input(
                root,
                input_json(
                    args.input,
                    "先写一个资产 JSON 放进去（字段见 docs/references/capabilities.md）。",
                ),
                args.expected_revision,
                usage=args.command == "asset-use",
            )
        elif args.command in {"assets", "asset-show"}:
            state = load_state(root)
            catalog = read_capabilities(root, state)
            project_id = resolve_project(
                state, args.project, getattr(args, "workspace", None)
            )
            if args.command == "assets":
                selection = capability_tools().select_assets(
                    catalog,
                    args.query,
                    project_id,
                    args.limit,
                    args.budget,
                    args.include_candidates,
                )
                if selection["hidden_candidates"]:
                    selection["note"] = (
                        f"另有 {selection['hidden_candidates']} 条候选资产"
                        "（还没有证据、不能直接用），加 --include-candidates 看"
                    )
                result = {"revision": state["revision"], **selection}
            else:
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
                    elsewhere = [
                        asset for asset in catalog["assets"] if asset["id"] == args.id
                    ]
                    if elsewhere:
                        owner = elsewhere[0].get("project_id")
                        raise ValueError(
                            f"这个资产属于项目「{owner}」，加 --project {owner} 再看；"
                            f"库里登记的项目：{'、'.join(sorted(state['projects']))}"
                        )
                    raise ValueError(
                        f"没有这个资产：{args.id}。先 intent assets --query \"<关键词>\" 看有哪些，"
                        f"不带词就看全部（候选资产要加 --include-candidates）"
                    )
                result = {
                    "revision": state["revision"],
                    "asset_revision": catalog["revision"],
                    "asset": matches[0],
                }
        elif args.command == "record":
            result = record(
                root,
                input_json(
                    args.input,
                    "先写一个事件 JSON 放进去：intent learn --example 打出来的那份就能改。",
                ),
            )
        elif args.command == "import":
            if args.import_command == "scan":
                result = import_scan(root, args.sources, args.project, args.out)
            else:
                result = import_apply(
                    root,
                    input_json(
                        args.input,
                        "先在别处 intent import scan --from <目录> --out <文件> 生成一份，再来 apply。",
                    ),
                    args.expected_revision,
                )
        elif args.command == "apply":
            result = apply(root, args.event, args.expected_revision)
        elif args.command == "learn":
            if args.example:
                result = learn_example(root)
            elif args.input is None and args.statement is not None:
                result = learn_from_flags(root, args)
            elif args.input is None or args.expected_revision is None:
                raise ValueError(
                    "learn needs --input and --expected-revision, or the field "
                    "flags (--statement --reason --when --except --quote), or --example"
                )
            else:
                result = learn(
                    root,
                    input_json(
                        args.input,
                        "先写一份事件 JSON：intent learn --example 打出来的那份；"
                        "或者不用文件，直接用 --statement/--reason/--when/--except/--quote。",
                    ),
                    args.expected_revision,
                )
        elif args.command == "outcome":
            event = input_json(
                args.input,
                "先写一个 application 事件（带 assessment）：intent learn --example 能看出字段写法。",
            )
            if event.get("kind") != "application":
                raise ValueError(
                    "outcome 记的是「一条判断被用上以后结果怎样」，事件 kind 要写 application；"
                    f"这份写的是 {event.get('kind')!r}。要记判断本身，用 intent learn"
                    "（或 record + apply）。"
                )
            if not isinstance(event.get("assessment"), dict):
                raise ValueError(
                    "outcome 要带 assessment 这一段，写清结果："
                    "必填 result（verified / corrected / unknown）、failure_stage、"
                    "retrieved_rule_ids、used_rule_ids、feedback_event_ids、evidence。\n"
                    "  照 templates/outcome.json 抄一份，把 id 换掉就能用。"
                )
            result = learn(root, event, args.expected_revision)
        elif args.command == "demo":
            result = run_demo()
        elif args.command == "gate":
            # --demo 本身就是"用自带样例试一次"，再让人补 --text 就等于把样例藏起来。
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
            if args.report:
                target = write_report(
                    args.report, gate_report(result), report_target(args.report, args.text)
                )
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
                # 不拿当前目录去冲撞它。
                here = current_directory()
                project_id = resolve_project(
                    state,
                    args.project,
                    args.workspace
                    if args.workspace
                    else (None if args.project else (str(here) if here else None)),
                )
                if project_id is None and sys.stderr.isatty():
                    print(
                        "没认出这个目录属于哪个项目：站到已登记的目录里，或加 "
                        "--project <id>。",
                        file=sys.stderr,
                    )
                result = build_brief(
                    state, events, args.query, project_id, args.limit, args.budget
                )
                result = attach_capabilities(root, state, result, args.query)
            elif args.command == "show":
                result = show_items(state, events, args.id, args.project)
            else:
                result = assess_feedback(
                    state,
                    events,
                    input_json(
                        args.input,
                        "先写一条用来查重的判断（至少 statement 和 source）："
                        "intent learn --example 能看出字段写法。",
                    ),
                    args.limit,
                )
        elif args.command == "review":
            result = review(root, args.reference, args.event)
        elif args.command == "project":
            result = register_project(root, args)
        elif args.command == "search":
            query = args.query or args.words or ""
            state = load_state(root)
            if not query.strip():
                raise ValueError(
                    "search 要说找什么：intent search <关键词>，或 intent search --query <关键词>"
                )
            if args.project and args.project not in state["projects"]:
                raise ValueError("Unknown project; confirm identity before consulting")
            matches = search_state(state, query, args.project, args.limit)
            result = {
                "revision": state["revision"],
                "project": state["projects"].get(args.project),
                "matches": matches,
            }
            if not args.project and not matches:
                # 项目内的判断不进全局检索；空手而归时说清它在哪个项目里，
                # 否则人会以为没存进去。
                held = [
                    {
                        "project": project_id,
                        "name": state["projects"][project_id]["name"],
                        "count": len(found),
                    }
                    for project_id in sorted(state["projects"])
                    if (found := search_state(state, query, project_id, args.limit))
                ]
                if held:
                    result["note"] = "全局没有，项目里有：" + "；".join(
                        f"{item['project']}（{item['name']}）{item['count']} 条，加 --project {item['project']} 看"
                        for item in held
                    )
        elif args.command == "index":
            with write_lock(root):
                state = load_state(root)
                save_index(root, state)
                result = {"revision": state["revision"]}
        elif args.command == "export":
            result = export_bundle(root, args.mode, args.output)
            if result["missing_files"]:
                print(
                    "包里少了 " + "、".join(result["missing_files"]) + "（两处都没有；"
                    f"pip 装的库只带文档，不带 README.md 与 evals/）。已放了 {result['files']} 个文件。",
                    file=sys.stderr,
                )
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
        elif args.command == "hook":
            # 原来只有「hook 是 argv[1]」那条捷径会真跑钩子；写成
            # `intent --root <库> hook`（宿主配置里很常见）就会掉到最后的
            # else 分支跑一次 check，钩子什么都不输出。这里接回 hook_context。
            try:
                from .hook_context import main as hook_main
            except ImportError:
                from hook_context import main as hook_main
            forwarded = [
                "--root",
                str(root),
                "--cwd",
                args.cwd or str(directory_or_explain()),
            ]
            if args.json:
                forwarded.append("--json")
            if args.debug:
                forwarded.append("--debug")
            forwarded += [
                "--limit",
                str(args.limit),
                "--global",
                str(args.global_limit),
                "--max-chars",
                str(args.max_chars),
            ]
            return hook_main(forwarded)
        elif args.command == "check":
            report = integration_report(root, args.cwd, repair=args.repair)
            usable = report["verdict"].startswith("可用")
            if args.text or args.workflow or args.report:
                print(format_integration(report))
                if args.report:
                    target = Path(args.report).expanduser()
                    as_dir = args.report.endswith(("/", os.sep)) or target.is_dir()
                    if as_dir:
                        target = target / check_report_name(git_user_name())
                    target = write_report(args.report, check_report(report), target)
                    print(f"\n报告   {target}（按 testing/README.md 提交；宿主没接就留「未接」）")
                    if not re.match(r"^\d{4}-\d{2}-\d{2}-[a-z0-9]+-[a-z0-9._-]+\.md$", target.name):
                        print(f"改名   {check_report_name(git_user_name())}（CI 按文件名查日期和平台）")
                if args.workflow:
                    if usable:
                        print("\n存到 .github/workflows/intent-gate.yml：\n")
                        print(WORKFLOW_TEMPLATE, end="")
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
        if args.command == "gate" and sys.stdout.isatty():
            print(format_gate(result))
            if result.get("report"):
                print(f"报告   {result['report']}（按 CONTRIBUTING 第三节提交）")
                if result.get("report_rename"):
                    print(f"改名   {result['report_rename']}（CI 按文件名查日期和署名）")
            # 会红返回 0、不会红返回 1：和 CI 里的语义一致，脚本里也能直接用。
            return 0 if result["next_action"] == "review_existing" else 1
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
