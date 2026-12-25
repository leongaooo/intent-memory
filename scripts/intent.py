"""个人意图资料 CLI：纯规划与检索，集中处理文件读写和互斥边界。

只校验资料结构和声明的证据类型，不判断用户原话是否真实、范围是否合理。
状态以单文件原子替换提交；索引可重建。公共导出使用固定白名单。
"""

from __future__ import annotations

import argparse
import base64
from contextlib import contextmanager, redirect_stdout
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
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


def explained_error(error: BaseException) -> str:
    """把操作系统原始 errno 换成能照做的句子。

    原来撞到同名导出包时打的是 `[Errno 17] File exists: '...'`，只在说
    「坏了」，不说「怎么办」；文件不在时也一样只给 errno 和路径。
    """
    phrases = {
        FileNotFoundError: "No such file: {name}",
        FileExistsError: "{name} already exists; remove it or choose another name",
        IsADirectoryError: "Expected a file, got a directory: {name}",
        NotADirectoryError: "Expected a directory, got a file: {name}",
        PermissionError: "Permission denied: {name}",
    }
    for kind, phrase in phrases.items():
        if isinstance(error, kind):
            # 抛出时没带文件名的（自己造的错），原话往往已经写好了。
            return phrase.format(name=error.filename) if error.filename else str(error)
    return str(error)


def read_json(path: Path) -> dict:
    """读一个 JSON 对象；文件不在、不是 JSON、顶层不是对象都点名是哪个文件。

    原来的报错是 `[Errno 2]` 和 `Expecting value: line 1 column 1`——前者
    不说这是「一个文件路径」，后者连文件名都不带，用的人只看见自己刚敲的
    命令和一句 Python 内部措辞。
    """
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise ValueError(f"No such file: {path}") from None
    except IsADirectoryError:
        raise ValueError(f"Expected a file, got a directory: {path}") from None
    except OSError as error:
        raise ValueError(f"Cannot read {path}: {error}") from None
    try:
        value = json.loads(text)
    except json.JSONDecodeError as error:
        raise ValueError(
            f"Not valid JSON in {path}: line {error.lineno} column {error.colno}, {error.msg}"
        ) from None
    if not isinstance(value, dict):
        raise ValueError(
            f"Expected a JSON object at the top level of {path}, got {type(value).__name__}"
        )
    return value


def parse_json_object(text: str, where: str) -> dict:
    try:
        value = json.loads(text)
    except json.JSONDecodeError as error:
        raise ValueError(
            f"Not valid JSON in {where}: line {error.lineno} column {error.colno}, {error.msg}"
        ) from None
    if not isinstance(value, dict):
        raise ValueError(
            f"Expected a JSON object at the top level of {where}, got {type(value).__name__}"
        )
    return value


def read_payload(path: Path, flag: str = "--input") -> dict:
    """`--input` 的取值：一条本地 JSON 文件路径，或 `-` 表示从标准输入读。"""
    if str(path) == "-":
        return parse_json_object(sys.stdin.read(), "standard input")
    if not path.exists():
        raise ValueError(
            f"No such file for {flag}: {path} — {flag} takes a path to a local JSON "
            "file, not an event id or a URL; `intent learn --example` prints one to copy"
        )
    return read_json(path)


def json_bytes(value: dict) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def require_text(value: object, name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Missing non-empty text: {name}")


def require_id(value: object, name: str) -> None:
    if not isinstance(value, str) or not re.fullmatch(
        r"[a-z0-9][a-z0-9-]{0,95}", value
    ):
        raise ValueError(f"Invalid {name}; use lowercase letters, numbers and hyphens")


def validate_event(event: dict) -> None:
    """校验可记录事件；语义真实性与使用范围由调用方根据原始对话负责。"""
    if event.get("kind") not in KINDS:
        raise ValueError(
            f"Unknown event kind {event.get('kind')!r}; use one of: "
            + ", ".join(sorted(KINDS))
        )
    if event.get("operation", "upsert") not in {"upsert", "withdraw"}:
        raise ValueError(
            f"Unknown operation {event.get('operation')!r}; use upsert or withdraw"
        )
    if event.get("scope") not in {"global", "project"}:
        raise ValueError(
            f"Unknown scope {event.get('scope')!r}; use global, or project with a project_id"
        )
    if event["scope"] == "project":
        require_id(event.get("project_id"), "project_id")
    elif event.get("project_id") is not None:
        raise ValueError("Global event cannot carry project_id")
    if event["kind"] == "project-decision" and event["scope"] != "project":
        raise ValueError("Project decision must stay project-scoped")
    for name in ("statement", "reason"):
        require_text(event.get(name), name)
    for name in ("conditions", "exclusions"):
        if not isinstance(event.get(name), list) or not event[name]:
            raise ValueError(
                f"{name} must be a non-empty list of strings, e.g. [\"条件一\", \"条件二\"]"
            )
        for item in event[name]:
            require_text(item, name)
    source = event.get("source")
    if not isinstance(source, dict) or source.get("type") not in {
        "explicit_user",
        "observed",
        "inferred",
    }:
        raise ValueError(
            "Missing or unknown source.type; use explicit_user (their own words), "
            "observed (something they did) or inferred (your guess)"
        )
    require_text(source.get("reference"), "source.reference")
    require_text(source.get("quote"), "source.quote")
    if event.get("status", "candidate") not in {"active", "candidate"}:
        raise ValueError("Event status must be active or candidate")
    if event.get("status") == "active" and source["type"] != "explicit_user":
        raise ValueError("Observed or inferred evidence cannot become active")
    for name in ("target", "supersedes"):
        if event.get(name) is not None:
            require_id(event[name], name)
    if event.get("operation") == "withdraw":
        require_id(event.get("target"), "target")
        if source["type"] != "explicit_user":
            raise ValueError("Withdrawal requires explicit user evidence")
        if event.get("supersedes"):
            raise ValueError("Withdrawal cannot also supersede a rule")
    elif event.get("target"):
        raise ValueError("target is only for withdrawal")
    if "assessment" in event:
        validate_assessment(event)
    if event.get("supersedes") and event.get("status") != "active":
        raise ValueError("A candidate cannot supersede an existing rule")
    if (event.get("operation") == "withdraw" or event.get("supersedes")) and (
        event["kind"] not in RULE_KINDS
    ):
        raise ValueError("Only decision events can retire a rule")


def validate_query(event: dict) -> None:
    """查重请求只需要一句原话：理由、条件、例外和状态都可以不带。

    kind 与 scope 仍是必填，但缺了要说清缺的是哪个字段。README 写「一句原话
    加一个出处」，照这句手写 JSON 的人常常只放 statement + source，旧报错把
    这种情况说成 `Unknown event kind None`，等于让他猜。
    """
    kind = event.get("kind")
    if kind is None:
        raise ValueError(
            "assess needs a `kind` and a `scope`; smallest working input: "
            '{"kind": "preference", "scope": "global", "statement": "一句话", '
            '"source": {"type": "explicit_user", "reference": "chat", "quote": "原话"}}'
        )
    if kind not in KINDS:
        raise ValueError(
            f"Unknown event kind {kind!r}; use one of: " + ", ".join(sorted(KINDS))
        )
    if event.get("scope") is None:
        raise ValueError(
            'assess needs a `scope`: "global", or "project" together with a project_id'
        )
    if event.get("scope") not in {"global", "project"}:
        raise ValueError(
            f"Unknown scope {event.get('scope')!r}; use global, or project with a project_id"
        )
    if event["scope"] == "project":
        require_id(event.get("project_id"), "project_id")
    elif event.get("project_id") is not None:
        raise ValueError("Global event cannot carry project_id")
    if event["kind"] == "project-decision" and event["scope"] != "project":
        raise ValueError("Project decision must stay project-scoped")
    require_text(event.get("statement"), "statement")
    source = event.get("source")
    if not isinstance(source, dict) or source.get("type") not in {
        "explicit_user",
        "observed",
        "inferred",
    }:
        raise ValueError(
            "Missing or unknown source.type; use explicit_user (their own words), "
            "observed (something they did) or inferred (your guess)"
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
        raise ValueError(
            "Unsupported data schema; preserve data and migrate explicitly"
        )
    if type(state.get("revision")) is not int or state["revision"] < 0:
        raise ValueError("Invalid state revision")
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
            raise ValueError("Invalid rule status")
        event = {**rule, "status": "candidate"}
        event["supersedes"] = None
        validate_event(event)
        if rule["kind"] not in RULE_KINDS:
            raise ValueError("Non-decision event cannot become a rule")
        if rule["status"] == "active" and rule["source"]["type"] != "explicit_user":
            raise ValueError("Active rule lacks explicit user evidence")
        if rule["scope"] == "project" and rule["project_id"] not in state["projects"]:
            raise ValueError("Rule refers to unknown project")
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate rule ID")
    for rule in state["rules"]:
        if rule.get("superseded_by") and rule["superseded_by"] not in ids:
            raise ValueError("Broken superseded_by reference")
    applied = state.get("applied_events")
    if not isinstance(applied, list) or len(applied) != len(set(applied)):
        raise ValueError("Invalid applied_events")
    for event_id in applied:
        require_id(event_id, "applied event ID")


def confirms_candidate(rule: dict, event: dict) -> bool:
    """同一个判断从 candidate 升级为 active：只有状态变了，内容逐项相同。"""
    return rule.get("status") == "candidate" and all(
        rule.get(key) == event.get(key)
        for key in ("kind", "scope", "project_id", "statement", "conditions")
    )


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
            raise ValueError("Scope change requires a separate explicit decision")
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
        # 同一个判断从 candidate 走到 active 是一次确认，不是第二条判断：
        # 文档让用户「再用 status active 学一次」，那条旧候选如果不关掉，就会
        # 永远留在库里当死候选（check 说 rules:2，brief 只说 1 条）。
        for old in result["rules"]:
            if confirms_candidate(old, event):
                old["status"] = "superseded"
                old["closed_by_event"] = event["event_id"]
                old["superseded_by"] = event["event_id"]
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
    still fine also just only same""".split()
)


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
    # 0.25 这条线来自查重场景，对「这次该看哪条判断」偏紧：基准里它漏掉的两件
    # （面试评价压两周、8 万采购不走招标）词面重合度都在 0.20-0.25 之间。降到 0.20
    # 只把这两件捞回来，误拦一件没多；再往下到 0.10 没有任何变化，所以停在这里。
    floor_similarity = 0.2
    floor_coverage = 0.2
    if scores["similarity"] >= floor_similarity:
        return True
    if scores["overlap"] >= 2 and scores["coverage"] >= floor_coverage:
        return True
    return scores["spelling"] >= 0.45 and scores["overlap"] >= 1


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
    """新结果契约只约束带 assessment 的 application，兼容既有历史事件。"""
    assessment = event["assessment"]
    if event["kind"] != "application" or not isinstance(assessment, dict):
        raise ValueError("assessment requires an application object")
    result = assessment.get("result")
    if result not in {"verified", "corrected", "unknown"}:
        raise ValueError("assessment.result must be verified, corrected or unknown")
    stage = assessment.get("failure_stage")
    if stage not in FAILURE_STAGES:
        raise ValueError("Unknown failure_stage")
    if result != "corrected" and stage != "none":
        raise ValueError("Only corrected results carry a failure stage")
    if result == "corrected" and stage == "none":
        raise ValueError("Correction requires a stage; use unknown if unconfirmed")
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
            raise ValueError(f"assessment.{field} must be a unique list")
        for value in values:
            require_text(value, field)
            if field != "evidence":
                require_id(value, field)
        if len(values) != len(set(values)):
            raise ValueError(f"assessment.{field} must be a unique list")
    if result == "verified" and not assessment["evidence"]:
        raise ValueError("Verified results require evidence references")
    if result == "corrected" and not assessment["feedback_event_ids"]:
        raise ValueError("Corrected results require saved feedback event IDs")
    for field in ("context_chars", "rework_minutes"):
        value = assessment.get(field)
        if value is not None and (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not 0 <= value < float("inf")
        ):
            raise ValueError(f"assessment.{field} must be a finite non-negative number")
    if assessment.get("context_chars") is not None and not isinstance(
        assessment["context_chars"], int
    ):
        raise ValueError("context_chars must be an integer")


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
                "Application rule is missing or belongs to another project"
            )
    if not set(assessment["feedback_event_ids"]).issubset(state["applied_events"]):
        raise ValueError("Save correction feedback before recording its outcome")


def validate_feedback_sources(root: Path, event: dict) -> None:
    """缺陷不在规则表中，故在 I/O 边界另查纠正事件的项目归属。"""
    for event_id in event.get("assessment", {}).get("feedback_event_ids", []):
        feedback = read_json(safe_path(root, root / "data/inbox" / f"{event_id}.json"))
        if feedback.get("event_id") != event_id or (
            feedback["scope"],
            feedback.get("project_id"),
        ) != (event["scope"], event.get("project_id")):
            raise ValueError("Correction feedback belongs to another scope/project")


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
            registered = os.path.normcase(os.path.abspath(registered))
            try:
                if os.path.commonpath([current, registered]) == registered:
                    matches.add(candidate_id)
            except ValueError:
                continue
    if len(matches) > 1 or (project_id and matches and project_id not in matches):
        raise ValueError("Ambiguous workspace/project mapping; confirm identity")
    return project_id or next(iter(matches), None)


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


def global_scope_hint(state: dict, project_id: str | None, shown: list) -> str | None:
    """全局一个都没有、项目里却有：点明少的是哪个参数，别让人以为库是空的。"""
    if project_id is not None or shown:
        return None
    projects = sorted(
        {
            rule.get("project_id")
            for rule in state["rules"]
            if rule["scope"] == "project"
            and rule["status"] == "active"
            and rule.get("project_id")
        }
    )
    if not projects:
        return None
    listed = ", ".join(projects[:3])
    more = "" if len(projects) <= 3 else f" and {len(projects) - 3} more"
    return (
        f"No global rules yet; {len(projects)} project(s) hold some ({listed}{more}). "
        "Pass --project <id> to see them."
    )


def candidate_hint(state: dict, project_id: str | None) -> str | None:
    """库里有判断、brief 却是空的：说清那些还在 candidate，别让人以为刚学的丢了。

    `learn` 写进去的默认是 candidate，不进 brief；不点名这一条时，用户看到
    `check` 说 rules:1 而 `brief` 返回 rules:[]，只会以为工具坏了。
    """
    pending = [
        rule
        for rule in state["rules"]
        if rule["status"] == "candidate"
        and (rule["scope"], rule.get("project_id"))
        == (("project", project_id) if project_id else ("global", None))
    ]
    if not pending:
        # 反过来的情形：正在看某个项目，候选却学在全局。配方第 4 步的模板默认
        # scope=global，照着抄再 `brief --project demo`，只会看到 rules:[]，
        # 与上面那处一样像是学丢了。两个方向都要点名，否则换了方向又静默。
        others = [
            rule
            for rule in state["rules"]
            if rule["status"] == "candidate"
            and (rule["scope"], rule.get("project_id")) == ("global", None)
        ]
        if project_id is None or not others:
            return None
        count = f"{len(others)} candidate rule"
        count += "" if len(others) == 1 else "s"
        return (
            f"{count} {'is' if len(others) == 1 else 'are'} global, not in project "
            f'"{project_id}": candidates stay out of the brief until learn finishes; '
            f'if {"it belongs" if len(others) == 1 else "they belong"} here, learn again '
            f'with "scope": "project", "project_id": "{project_id}" and status active.'
        )
    count = f"{len(pending)} candidate rule"
    count += "" if len(pending) == 1 else "s"
    noun = "it" if len(pending) == 1 else "them"
    return (
        f"{count} of this scope {'is' if len(pending) == 1 else 'are'} not in the "
        f"brief yet: status=candidate stays out until learn finishes. Once "
        f"{noun} really holds, learn again with status active."
    )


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
        raise ValueError("limit and budget must be positive")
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
    hint = global_scope_hint(state, project_id, result["rules"]) or candidate_hint(
        state, project_id
    )
    if hint:
        result["hint"] = hint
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
        if looks_duplicate(scores):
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
    candidates.sort(key=lambda item: (-item["similarity"], item["id"]))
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
        raise ValueError("Unknown project")
    items = {event["event_id"]: event for event in events}
    items.update({rule["id"]: rule for rule in state["rules"]})
    selected = []
    for item_id in ids:
        require_id(item_id, "item ID")
        item = items.get(item_id)
        if item is None:
            raise ValueError(
                f"No item {item_id!r} in this store; `intent brief` lists active rules "
                "and `intent search --query <text>` finds them by words"
            )
        if item["scope"] == "project" and item.get("project_id") != project_id:
            raise ValueError(
                f"Item {item_id!r} is outside the selected project: it belongs to "
                f"{item.get('project_id')!r}, not {project_id!r}; add "
                f"`--project {item.get('project_id')}`"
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


UNINITIALIZED = (
    "Store is not initialized at {root}. Run `intent init` there first, and if that "
    "is not the store you meant, compare --root and INTENT_HOME with the client "
    "configuration."
)


def require_state_path(root: Path) -> Path:
    """缺库时说人话：这条错会被三十条命令共用，报的是「该跑哪一条」而不是 Errno 2。"""
    path = safe_path(root, root / "data/state.json")
    if not path.exists():
        raise ValueError(UNINITIALIZED.format(root=root))
    return path


def load_state(root: Path) -> dict:
    state = read_json(require_state_path(root))
    validate_state(state)
    return state


FIRST_RULE_EXAMPLE = {
    "kind": "preference",
    "scope": "global",
    "operation": "upsert",
    "status": "candidate",
    "statement": "示例：对外发的数字先跑一遍基准，对不上就不发",
    "reason": "示例：发一次带错数字的版本，比晚一天发贵得多",
    "conditions": ["示例：这条数字要对外"],
    "exclusions": ["示例：只是本地看看"],
    "source": {
        "type": "explicit_user",
        "reference": "示例：会话名或文件名",
        "quote": "示例：把这里换成对方的原话",
    },
}

EXAMPLE_NOTE = (
    "这是一份模板，不是一条能留的判断：把 statement / reason / conditions / "
    "exclusions / source.reference / source.quote 换成真实发生的原话再 "
    "`intent learn --input <文件>`。status 是 candidate，不进 brief；确认它确实"
    "成立，再把 status 改成 active 学一次。"
)

RECORD_EXAMPLE = {
    "kind": "technical-defect",
    "scope": "global",
    "operation": "upsert",
    "statement": "示例：安装后第一次 export 报 Errno 2",
    "reason": "示例：新用户第一步就撞错，直接放弃",
    "conditions": ["示例：在 intent init 建的库上导出"],
    "exclusions": ["示例：在技能目录里导出"],
    "source": {
        "type": "observed",
        "reference": "示例：会话名或文件名",
        "quote": "示例：对方的原话，或你看到的那句输出",
    },
}
RECORD_NOTE = (
    "`record` 只把事件放进 inbox（`check` 的 pending_events 会 +1），不改判断、也不涨 "
    "revision；要它影响判断，用 `intent apply --event <id> --expected-revision <rev>`。"
    "把 示例： 换成真实发生的事再喂回来。"
)

OUTCOME_EXAMPLE = {
    "kind": "application",
    "scope": "global",
    "operation": "upsert",
    "statement": "示例：把这条判断用在一次真实任务上",
    "reason": "示例：用过才知道它是否成立",
    "conditions": ["示例：这次任务正落在它的适用范围里"],
    "exclusions": ["示例：任务与它无关"],
    "source": {
        "type": "observed",
        "reference": "示例：会话名或文件名",
        "quote": "示例：只写你看到的，别替用户编原话",
    },
    "assessment": {
        "result": "unknown",
        "failure_stage": "none",
        "retrieved_rule_ids": [],
        "used_rule_ids": [],
        "feedback_event_ids": [],
        "evidence": [],
        "context_chars": 0,
        "rework_minutes": 0,
    },
}
OUTCOME_NOTE = (
    "assessment.result 只能 verified / corrected / unknown；"
    "verified 要 evidence，corrected 要 failure_stage（非 none）与 feedback_event_ids，"
    "unknown 用 failure_stage nosing。把 示例： 换成真实结果再喂回来。"
).replace("nosing", "none")

EPILOG = """\
第一次用（路径换成你自己的）：

  intent init
  intent authorize --source "会话名或文件名" --quote "用户原话"
  intent project --id demo --name "示例项目" --intent "一句话目标" --expected-revision 0
  intent learn --example > 我的第一条判断.json
  # 打开这个文件，把「示例：」开头的值换成真实原话；原样交回会被拒绝
  intent learn --input 我的第一条判断.json --expected-revision 1
  intent brief --project demo

`learn --input` 要的是一份 JSON 的形状，`intent learn --example` 会打印一份最小
可用的出来（也能 `| intent learn --input -` 直接从标准输入喂）。
写入默认是关的，`init` 之后先 `authorize` 带上用户原话才写得进去。
项目范围的判断只在自己项目里出现：`brief` 不带 `--project` 时只看全局，
所以刚学完一条项目判断、`brief` 却是空的，多半是少了个 `--project`。"""

WRITE_HINT = (
    "Use the same CLI and store as init. Only with the user's consent, run "
    'the authorize subcommand with --source <file-or-chat> --quote "their words".'
)


def authorize(root: Path) -> None:
    authorization = read_json(safe_path(root, root / "data/authorization.json"))
    if authorization.get("enabled") is not True:
        raise ValueError(f"Learning disabled. {WRITE_HINT}")
    require_text(authorization.get("source"), "authorization.source")
    require_text(authorization.get("quote"), "authorization.quote")


def set_authorization(root: Path, source: str | None, quote: str | None) -> dict:
    """打开写入授权：来源和原话缺一不可，其余字段原样保留。"""
    # 这是 `init` 之后新手第二个命令。旧报错说 "Missing non-empty text:
    # authorization.source"——既没点名参数，也没给能照抄的写法。
    if not (isinstance(source, str) and source.strip()) or not (
        isinstance(quote, str) and quote.strip()
    ):
        raise ValueError(
            "authorize needs both --source and --quote: "
            'intent authorize --source "chat or file name" '
            '--quote "their exact words". The quote is the user\'s own words; '
            "it is kept as the evidence for every later write."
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


def record(root: Path, event: dict) -> dict:
    if str(event.get("statement", "")).startswith("示例："):
        raise ValueError(
            "This is the `intent record --example` template, not something that happened; "
            "replace the 示例： text with the real words before recording it"
        )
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
                f"Revision conflict: expected {expected_revision}, store is at "
                f"{state['revision']}; reload and reconsider before applying"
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


def import_scan(root: Path, sources: list[Path], project: str | None) -> dict:
    """只读扫描旧规则文件：给候选判断和库内查重线索，不写任何文件。

    先读库再扫描，是为了不把“库里没有”说成“没有重复”；库没建好就直接报错。
    """
    tools = importer_tools()
    state = load_state(root)
    project_id = resolve_project(state, project, None)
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
            "next": (
                "逐条决定 accept，并补 reason / conditions / exclusions；"
                "原文只有结论时这三项只能由人给，编出来的理由比没有理由更危险。"
                "改完跑：intent import apply --input <本文件> --expected-revision <上面的 revision>"
            ),
        }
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
    gaps: list[str] = []
    for item in accepted:
        empty = [
            name
            for name, filled in (
                ("reason", str(item.get("reason") or "").strip()),
                ("conditions", item.get("conditions")),
                ("exclusions", item.get("exclusions")),
            )
            if not filled
        ]
        if empty:
            gaps.append(f"#{item.get('index')}: {', '.join(empty)}")
    if gaps:
        raise ValueError(
            "入库被整批拒绝，一个字都没写："
            + "; ".join(gaps)
            + "。这三项工具不代填——scan 的候选 exclusions 默认为空，得逐条写清"
            "「什么条件成立」「什么情况不成立」，再拿同一个 --input 重跑。"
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
    require_id(args.id, "project ID")
    require_text(args.name, "project name")
    require_text(args.intent, "project intent")
    with write_lock(root):
        authorize(root)
        state = load_state(root)
        if state["revision"] != args.expected_revision:
            raise ValueError(
                f"Revision conflict: expected {args.expected_revision}, store is at "
                f"{state['revision']}; reload before updating project"
            )
        state["projects"][args.id] = {
            "name": args.name,
            "intent": args.intent,
            "workspaces": args.workspace,
            "updated_at": timestamp(),
        }
        state["revision"] += 1
        commit_state(root, state)
        return {"revision": state["revision"], "project_id": args.id}


def event_content(event: dict) -> dict:
    """去掉工具生成字段，按完整反馈内容识别同一请求的重试。"""
    return {
        key: value
        for key, value in event.items()
        if key not in {"event_id", "recorded_at"}
    }


def learn(root: Path, event: dict, expected_revision: int) -> dict:
    """持锁保存并应用反馈；状态提交失败时保留事件供同内容重试恢复。

    先规划合法状态再发布事件，避免非法范围留下新文件。事件和状态是两次
    文件提交，不能承诺跨文件事务；中断后相同内容会复用原事件而非重复创建。
    原话真实性、语义查重及适用范围仍由执行者负责。
    """
    if str(event.get("statement", "")).startswith("示例："):
        raise ValueError(
            "This is the `intent learn --example` template, not something that happened; "
            "replace the 示例： text with the real words before learning it"
        )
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
                f"Revision conflict: expected {expected_revision}, store is at "
                f"{state['revision']}; reload and reconsider before learning"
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


def missing_skill_skeleton(root: Path) -> list[str]:
    """`export` 只打包技能本体；判断库（`intent init` 建的 data/）里没有这些文件。"""
    return [name for name in ("SKILL.md", "version.json") if not (root / name).is_file()]


def export_files(root: Path, mode: str) -> dict[str, bytes]:
    """从固定公开白名单构造包；私人包额外带本用户资料，排除锁与临时文件。"""
    paths = [root / name for name in sorted(PUBLIC_FILES)]
    for directory, suffix in PUBLIC_DIRS.items():
        folder = safe_path(root, root / directory)
        paths.extend(sorted(folder.glob(f"*{suffix}")))
    if mode == "private":
        folder = safe_path(root, root / "data")
        for path in sorted(folder.rglob("*")):
            safe_path(root, path)
            if path.is_file() and not path.name.startswith("."):
                paths.append(path)
    result = {}
    for path in paths:
        safe_path(root, path)
        result[f"intent-memory/{path.relative_to(root).as_posix()}"] = (
            path.read_bytes()
        )
    return result


def export_bundle(root: Path, mode: str, output: Path) -> dict:
    exports = root / "exports"
    candidate = output if output.is_absolute() else root / output
    if not candidate.resolve().is_relative_to(root.resolve()):
        raise ValueError(
            "Write exports beneath this skill's exports/ directory, "
            f"for example {exports / candidate.name}; {candidate} is outside it"
        )
    output = safe_path(root, candidate)
    if not output.is_relative_to(exports) or output == exports:
        raise ValueError(
            "Write exports beneath this skill's exports/ directory, "
            f"for example {exports / output.name}; {output} is outside it"
        )
    missing = missing_skill_skeleton(root)
    if missing:
        raise ValueError(
            "`export` packs the whole skill, but "
            f"{root} has no {' or '.join(missing)}: this is a judgment store, not a "
            "skill directory. Run it from the intent-memory skill folder (the one with "
            "SKILL.md), or pass `--root` pointing there."
        )
    output.parent.mkdir(parents=True, exist_ok=True)
    with write_lock(root):
        state = load_state(root)
        files = export_files(root, mode)
        manifest = {
            "mode": mode,
            "version": read_json(root / "version.json"),
            "data_revision": state["revision"] if mode == "private" else None,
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
                raise FileExistsError(
                    f"{output} already exists; remove it or choose another name"
                ) from None
        finally:
            os.unlink(temporary)
    return {"output": str(output), "mode": mode, "files": len(files)}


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
    root: Path, cwd: str | None = None, dirs: list[Path] | None = None
) -> dict:
    """四行验收：一条命令回答"这个宿主到底装通了没有"。

    四行分别是库、项目、钩子、技能；前三行决定能不能用，技能一行只说明
    有没有装文档（走 MCP 的宿主不需要它）。结论固定一句话，给下一次动作。
    """
    here = Path(cwd or os.getcwd())
    rows: list[dict] = []
    try:
        store = check(root)
    except (ValueError, OSError) as error:
        # 一行结论只放第一行：`check` 会把多行差异写在同一个错误里，塞进表里会碎掉。
        first = str(error).splitlines()[0]
        hint = "intent init" if "not initialized" in first else "intent check"
        rows.append(
            {
                "step": "库",
                "ok": False,
                "detail": first,
                "next": f"{hint} --root {root}" if hint == "intent init" else hint,
            }
        )
        return {"rows": rows, "verdict": f"不可用：库（{first}）"}
    rows.append(
        {"step": "库", "ok": True, "detail": f"{store['rules']} 条，revision {store['revision']}"}
    )

    state = load_state(root)
    try:
        project_id, project_error = resolve_project(state, None, str(here)), ""
    except ValueError as error:
        project_id, project_error = None, str(error)
    if project_id:
        rows.append({"step": "项目", "ok": True, "detail": f"{project_id} → {here}"})
    else:
        slug = re.sub(r"[^a-z0-9]+", "-", here.name.lower()).strip("-") or "project"
        name = here.name or "project"
        # 新库默认写入是关的：这时候把 `project` 命令贴出去，跑起来只会回
        # 「Learning disabled」，等于把首跑又推回原点。先看他有没有开写入。
        try:
            authorize(root)
            writes_off = False
        except ValueError:
            writes_off = True
        detail = project_error or f"{here} 没登记到任何项目"
        if writes_off:
            detail = f"{detail}；写入授权还没开"
            project_next = 'intent authorize --source <file-or-chat> --quote "你同意写入的那句原话"'
        else:
            project_next = (
                f'intent project --id {slug} --name "{name}" '
                f'--intent "这个目录要解决什么（改这一句）" '
                f'--workspace "{here}" --expected-revision {state.get("revision", 0)}'
            )
        rows.append(
            {
                "step": "项目",
                "ok": False,
                "detail": detail,
                "next": project_next,
            }
        )

    text = hook_text(root, here) if project_id else ""
    if text:
        rows.append({"step": "钩子", "ok": True, "detail": f"能输出 {len(text.splitlines())} 行判断"})
    else:
        project_rules = [
            rule
            for rule in state.get("rules", [])
            if rule.get("scope") == "project" and rule.get("project_id") == project_id
        ]
        waiting = sorted({rule.get("status") or "candidate" for rule in project_rules})
        revision = state.get("revision", 0)
        # 钩子只贴 active 的判断，而 `record --example` 只打印一份模板、不写库，
        # 让人「照模板写第一条判断」再回头跑 check 是原地打转。这里给出真能落地的一步：
        # learn 收下判断，source.type 写 explicit_user、status 写 active 才会生效。
        learn_next = (
            "intent learn --example  # 模板里 source.type 写 explicit_user、"
            f"status 写 active（否则只是 candidate，钩子不贴）；改完 intent learn --input 文件 "
            f"--expected-revision {revision}，再跑 intent check --text"
        )
        if not project_id:
            detail = "项目没登记，钩子不会输出"
            next_step = "先登记项目，再写第一条判断，最后跑 intent check --text"
        elif project_rules:
            detail = f"有 {len(project_rules)} 条判断，但钩子只贴 active（现在是 {'/'.join(waiting)}）"
            next_step = learn_next
        else:
            detail = "该目录下 intent hook 没有输出"
            next_step = learn_next
        rows.append({"step": "钩子", "ok": False, "detail": detail, "next": next_step})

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
        rows.append(
            {
                "step": "技能",
                "ok": True,
                "detail": detail,
                "next": "" if same else "intent install-skill",
            }
        )

    blocked = [row for row in rows if row["ok"] is False]
    if blocked:
        verdict = f"不可用：{blocked[0]['step']}（{blocked[0]['detail']}）"
    else:
        verdict = "可用：库、项目、钩子都通了"
    return {"rows": rows, "verdict": verdict}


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


def format_integration(report: dict) -> str:
    marks = {True: "通过", False: "失败", None: "不适用"}
    width = max([len(row["step"]) for row in report["rows"]] + [2])
    lines = []
    for row in report["rows"]:
        detail = row["detail"]
        if row.get("next"):
            detail = f"{detail}；下一步：{row['next']}"
        lines.append(f"{row['step'].ljust(width)}  {marks[row['ok']]}    {detail}")
    lines.append(f"{'结论'.ljust(width)}  {report['verdict']}")
    return "\n".join(lines)


VALUE_PREVIEW = 90


def _field_preview(value) -> str:
    text = json.dumps(value, ensure_ascii=False)
    return text if len(text) <= VALUE_PREVIEW else text[:VALUE_PREVIEW] + "…"


def rule_disagreements(stored: list, replayed_rules: list) -> dict:
    """把「规则对不上」拆成能看懂的一条条：哪条、哪个字段、两边的值。"""
    stored_by_id = {rule["id"]: rule for rule in stored}
    replay_by_id = {rule["id"]: rule for rule in replayed_rules}
    differing = []
    for rule_id in sorted(set(stored_by_id) & set(replay_by_id)):
        kept, replayed = stored_by_id[rule_id], replay_by_id[rule_id]
        fields = {}
        for field in sorted(set(kept) | set(replayed)):
            if kept.get(field) != replayed.get(field):
                fields[field] = {"stored": kept.get(field), "replay": replayed.get(field)}
        if fields:
            differing.append({"id": rule_id, "fields": fields})
    return {
        "stored": len(stored),
        "replay": len(replayed_rules),
        "differing": differing,
        "only_stored": sorted(set(stored_by_id) - set(replay_by_id)),
        "only_replayed": sorted(set(replay_by_id) - set(stored_by_id)),
    }


def describe_rule_disagreement(diff: dict, limit: int = 3) -> str:
    """带 rule id、字段名和两边取值——只报「对不上」等于让人自己重放一遍历史。"""
    lines = [
        "Rules disagree with applied source history: "
        f"{len(diff['differing'])} of {diff['stored']} stored rule(s) differ from a "
        f"replay of {diff['replay']} rule(s)."
    ]
    for entry in diff["differing"][:limit]:
        lines.append(f"- {entry['id']}: {', '.join(entry['fields'])}")
        for field, pair in list(entry["fields"].items())[:2]:
            lines.append(f"    stored {field}: {_field_preview(pair['stored'])}")
            lines.append(f"    replay {field}: {_field_preview(pair['replay'])}")
    remaining = len(diff["differing"]) - limit
    if remaining > 0:
        lines.append(f"- …{remaining} more differing rule(s)")
    if diff["only_stored"]:
        lines.append(
            "- stored but no event produced it: " + ", ".join(diff["only_stored"][:limit])
        )
    if diff["only_replayed"]:
        lines.append(
            "- in history but missing from the store: "
            + ", ".join(diff["only_replayed"][:limit])
        )
    lines.append(
        "No event in data/inbox produces the stored value, so the store was written by an "
        f"older version or edited by hand. `intent check --repair` puts the {diff['replay']} "
        "rule(s) from the replay back, after copying data/state.json into data/backups/."
    )
    return "\n".join(lines)


def repair_rules(root: Path, replayed: dict, diff: dict) -> dict:
    """按历史真相重写 rules；先备份 state.json，报告改了哪几条。"""
    with write_lock(root):
        current = load_state(root)
        backups = safe_path(root, root / "data/backups")
        backups.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup = safe_path(root, backups / f"state-{stamp}.json")
        atomic_write(backup, json_bytes(current))
        repaired = deepcopy(current)
        repaired["rules"] = deepcopy(replayed["rules"])
        commit_state(root, repaired)
    return {
        "backup": str(backup.relative_to(root)),
        "rules_before": len(current["rules"]),
        "rules_after": len(replayed["rules"]),
        "fields_changed": [
            {"id": entry["id"], "fields": sorted(entry["fields"])}
            for entry in diff["differing"]
        ],
        "removed": diff["only_stored"],
        "restored": diff["only_replayed"],
    }


def check(root: Path, repair: bool = False) -> dict:
    require_state_path(root)
    state = load_state(root)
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
        raise ValueError("Applied event history is missing")
    if not {rule["id"] for rule in state["rules"]}.issubset(events):
        raise ValueError("Rule source event is missing")
    # 按应用顺序重放事件，核对规则内容及生效/退出状态，防止只核验 ID 漏掉漂移。
    replayed = {**empty_state(), "projects": deepcopy(state["projects"])}
    for event_id in state["applied_events"]:
        validate_feedback_sources(root, events[event_id])
        replayed = plan_event(replayed, events[event_id])
    repair_report = None
    if replayed["rules"] != state["rules"]:
        diff = rule_disagreements(state["rules"], replayed["rules"])
        if not repair:
            raise ValueError(describe_rule_disagreement(diff))
        repair_report = repair_rules(root, replayed, diff)
        state = load_state(root)
        if replayed["rules"] != state["rules"]:
            raise ValueError("Repair did not converge; run `intent check` again")
    if state["revision"] < replayed["revision"]:
        raise ValueError("Revision predates applied source history")
    index = safe_path(root, root / "data/index.md").read_text(encoding="utf-8")
    if index != render_index(state):
        raise ValueError("Index stale; run index to rebuild")
    # Compare local CLI and MCP paths without sending the user's home path to the model.
    normalized_root = os.path.normcase(str(root.resolve()))
    result = {
        "ok": True,
        "store_fingerprint": hashlib.sha256(os.fsencode(normalized_root)).hexdigest()[:16],
        "revision": state["revision"],
        "rules": len(state["rules"]),
        "pending_events": len(set(events) - set(state["applied_events"])),
        "asset_revision": catalog["revision"],
        "assets": len(catalog["assets"]),
        "asset_uses": len(catalog["uses"]),
    }
    if repair_report:
        result["repair"] = repair_report
    return result


def default_root() -> Path:
    """资料目录：环境变量优先，其次仓库根，最后 pip 装到用户目录。"""
    env = os.environ.get("INTENT_HOME")
    if env:
        return Path(env).expanduser()
    repo = Path(__file__).resolve().parents[1]
    if (repo / "version.json").exists() and (repo / "SKILL.md").exists():
        return repo
    return Path.home() / ".intent-memory"


def use_utf8_stdio() -> None:
    """Write UTF-8 whatever the locale says.

    A container, a systemd unit or a CI runner often reaches us with LC_ALL=C
    or no LANG at all, and Python then encodes stdout with ASCII: the first
    Chinese decision statement turns into a UnicodeEncodeError, which the
    generic handler reports as a bare codec error. The MCP entry already
    reconfigures both streams; the CLI did not, so `intent --help` died with a
    traceback on a stock python image.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8")
        except (OSError, ValueError):
            continue


def describe_subcommands(subparsers: argparse._SubParsersAction) -> None:
    """让每个子命令自己的 --help 首段写清它做什么。

    `add_parser(..., help=...)` 只把这句话喂给父级列表；子解析器自己的
    description 仍是空的，于是 `intent brief --help` 只有一堆选项、没有一句
    「这是干嘛的」。argparse 没有公开读取入口，这里从 `_choices_actions` 取。
    """
    for action in getattr(subparsers, "_choices_actions", ()):
        sub = subparsers.choices.get(action.dest)
        if sub is not None and not sub.description:
            sub.description = action.help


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
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
)
    parser.add_argument(
        "--version", action="version", version=f"intent-memory {own_version()}"
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=default_root(),
        help="库目录；默认 INTENT_HOME，其次仓库根，最后 ~/.intent-memory",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    authorizer = commands.add_parser(
        "authorize", help="打开写入开关；要留用户原话当证据"
    )
    authorizer.add_argument("--source", default=None, help="原话出处：会话名、文件名或链接")
    authorizer.add_argument("--quote", default=None, help="用户原话本身，写入的唯一凭据")
    authorizer.add_argument(
        "--off", action="store_true", help="关上写入开关（不能再带 --source/--quote）"
    )
    assets = commands.add_parser("assets", help="检索可复用的能力素材")
    assets.add_argument("--query", default="", help="查询词，留空表示全部")
    assets.add_argument("--project", help="只看这个项目")
    assets.add_argument("--workspace", help="按当前路径解析项目")
    assets.add_argument("--limit", type=int, default=3, help="最多几条")
    assets.add_argument("--budget", type=int, default=3000, help="返回内容的字符预算")
    assets.add_argument(
        "--include-candidates", action="store_true", help="连候选素材一起返回"
    )
    asset_show = commands.add_parser("asset-show", help="按 id 看一条素材")
    asset_show.add_argument("--id", required=True, help="素材 id")
    asset_show.add_argument("--project", help="只看这个项目")
    for command, purpose in (
        ("asset-save", "写入一条素材（JSON 用 templates/capability*.json 的形状）"),
        ("asset-use", "记一次素材使用（JSON 同样）：写它比写印象可靠"),
    ):
        asset_writer = commands.add_parser(command, help=purpose)
        asset_writer.add_argument("--input", type=Path, required=True, help="JSON 文件")
        asset_writer.add_argument(
            "--expected-revision", type=int, required=True, help="当前的 asset_revision"
        )
    for command, purpose in (
        ("init", "建一个空库；已存在则不改"),
        ("index", "重建检索索引"),
    ):
        commands.add_parser(command, help=purpose)
    checker = commands.add_parser("check", help="体检：结构、索引、指纹都对不对")
    checker.add_argument("--text", action="store_true", help="打成四行表给人看")
    checker.add_argument("--cwd", default=None, help="按哪个目录判定项目与钩子，默认当前目录")
    checker.add_argument(
        "--repair",
        action="store_true",
        help="规则和历史对不上时，按历史重写 rules（先备份 data/state.json）",
    )
    hook = commands.add_parser("hook", help="打印当前目录的项目判断（只读，给会话钩子用）")
    hook.add_argument("rest", nargs=argparse.REMAINDER)
    install_skill = commands.add_parser(
        "install-skill", help="把技能文档装进宿主目录（不动 data/）"
    )
    install_skill.add_argument("rest", nargs=argparse.REMAINDER)
    mcp_config = commands.add_parser(
        "mcp-config", help="打印客户端的 MCP 配置块（绝对路径，可直接粘）"
    )
    mcp_config.add_argument(
        "--client", default="generic", choices=["generic", "cursor", "claude", "vscode", "codex"]
    )
    mcp_config.add_argument("--python", default=None, help="解释器路径，默认当前解释器")
    link = commands.add_parser(
        "install-link", help="打印 Cursor / VS Code 的一键安装深链"
    )
    link.add_argument("--client", default="cursor", choices=["cursor", "vscode"])
    link.add_argument("--python", default=None, help="解释器路径，默认当前解释器")
    search = commands.add_parser("search", help="按关键词检索判断，返回命中的原文")
    search.add_argument("--query", default="", help="查询词，留空表示全部")
    search.add_argument("--project", help="只看这个项目；项目内判断只有带它才出现")
    search.add_argument("--limit", type=int, choices=range(1, 21), default=6, help="最多几条")
    brief = commands.add_parser(
        "brief", help="输出当前该记住的判断（紧凑 JSON，给上下文用）"
    )
    brief.add_argument("--query", default="", help="按这轮任务筛一遍")
    brief.add_argument("--project", help="只看这个项目；不带就只看全局判断")
    brief.add_argument("--workspace", help="按当前路径解析项目")
    brief.add_argument("--limit", type=int, choices=range(1, 21), default=5, help="最多几条")
    brief.add_argument(
        "--budget", type=int, default=6000, help="紧凑 JSON 字符预算，非 token"
    )
    show = commands.add_parser("show", help="按 id 看判断原文（可重复 --id）")
    show.add_argument("--id", action="append", required=True, help="判断 id，可重复")
    show.add_argument("--project", help="只看这个项目")
    assessor = commands.add_parser(
        "assess", help="拿一段动作描述，对现有判断做一次适用性评估"
    )
    assessor.add_argument("--input", type=Path, required=True, help="JSON 文件")
    assessor.add_argument(
        "--limit", type=int, choices=range(1, 21), default=5, help="最多拿几条判断来评估"
    )
    commands.add_parser(
        "demo", help="用自带的三条合成判断跑一次 assess，不写任何东西"
    )
    outcome = commands.add_parser("outcome", help="记一次实际结果（判断用了之后对不对）")
    outcome_group = outcome.add_mutually_exclusive_group(required=True)
    outcome_group.add_argument(
        "--input",
        type=Path,
        help="本地 JSON 文件路径，或 - 从标准输入读；必填 kind=application 与 assessment",
    )
    outcome_group.add_argument(
        "--example",
        action="store_true",
        help="打印一份最小可用的 outcome JSON（不写任何东西），改完再 --input 喂回来",
    )
    outcome.add_argument(
        "--expected-revision", type=int, help="当前的 revision（--example 时不需要）"
    )
    recorder = commands.add_parser("record", help="只记录事件，不改判断")
    recorder_group = recorder.add_mutually_exclusive_group(required=True)
    recorder_group.add_argument(
        "--input",
        type=Path,
        help="本地 JSON 文件路径，或 - 从标准输入读；形状同 learn，可先 record --example",
    )
    recorder_group.add_argument(
        "--example",
        action="store_true",
        help="打印一份最小可用的 record JSON（不写任何东西），改完再 --input 喂回来",
    )
    applier = commands.add_parser("apply", help="把一条已记录事件应用到判断上")
    applier.add_argument("--event", required=True, help="事件 id")
    applier.add_argument(
        "--expected-revision", required=True, type=int, help="当前的 revision"
    )
    learner = commands.add_parser(
        "learn", help="从一份反馈 JSON 学一条判断（形状用 --example 打印）"
    )
    source_group = learner.add_mutually_exclusive_group(required=True)
    source_group.add_argument(
        "--input",
        type=Path,
        help="本地 JSON 文件路径，或 - 从标准输入读；必填 kind/scope/statement/"
        "reason/conditions/exclusions/source，可选 project_id/status/operation",
    )
    source_group.add_argument(
        "--example",
        action="store_true",
        help="打印一份最小可用的 JSON 模板（不写任何东西），改完再 --input 喂回来",
    )
    learner.add_argument(
        "--expected-revision",
        type=int,
        help="当前的 revision；对不上就拒绝，先重读再决定（--example 时不需要）",
    )
    reviewer = commands.add_parser(
        "review", help="拿一份参考文档，逐条复核判断是否仍然成立"
    )
    reviewer.add_argument("--reference", required=True, help="参考文档路径或标识")
    reviewer.add_argument("--event", action="append", default=[], help="一并应用的事件 id")
    importer = commands.add_parser(
        "import", help="从 CLAUDE.md / AGENTS.md 抽候选判断（scan 只读，apply 才入库）"
    )
    import_commands = importer.add_subparsers(dest="import_command", required=True)
    import_scan_parser = import_commands.add_parser(
        "scan", help="扫描规则文件，输出候选与库内查重线索，不写任何文件"
    )
    import_scan_parser.add_argument(
        "--from", dest="sources", action="append", type=Path, default=[]
    )
    import_scan_parser.add_argument("--project")
    import_apply_parser = import_commands.add_parser(
        "apply", help="把填好理由和例外的候选逐条写入判断库"
    )
    import_apply_parser.add_argument("--input", type=Path, required=True)
    import_apply_parser.add_argument("--expected-revision", type=int, required=True)
    project = commands.add_parser("project", help="注册或更新一个项目")
    project.add_argument("--id", required=True, help="项目 id，判断里引用的就是这个")
    project.add_argument("--name", required=True, help="项目名")
    project.add_argument("--intent", required=True, help="一句话目标")
    project.add_argument(
        "--workspace", action="append", default=[], help="关联目录，可重复"
    )
    project.add_argument(
        "--expected-revision", required=True, type=int, help="当前的 revision"
    )
    exporter = commands.add_parser("export", help="导出：public 走白名单，private 是全量")
    exporter.add_argument(
        "--mode", choices=("public", "private"), default="public", help="导出范围"
    )
    exporter.add_argument("--output", type=Path, required=True, help="写到哪个文件")
    describe_subcommands(commands)
    describe_subcommands(import_commands)
    args = parser.parse_args()
    # pip 装完第一次跑的时候目录还不存在，建一个空目录再解析，
    # 免得用户先得 mkdir 才能 init。demo 不写库，连目录都不建。
    if args.command == "demo":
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
                print(f"Writes are still off. {WRITE_HINT}", file=sys.stderr)
            result = {"revision": revision}
        elif args.command in {"asset-save", "asset-use"}:
            result = save_capability_input(
                root,
                read_payload(args.input),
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
                result = capability_tools().select_assets(
                    catalog,
                    args.query,
                    project_id,
                    args.limit,
                    args.budget,
                    args.include_candidates,
                )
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
                    raise ValueError(
                        f"Unknown asset {args.id!r} in current scope; "
                        "`intent assets --query <text>` lists what is in scope"
                    )
                result = {"revision": catalog["revision"], "asset": matches[0]}
        elif args.command == "record":
            if args.example:
                print(json.dumps(RECORD_EXAMPLE, ensure_ascii=False, indent=2))
                print(RECORD_NOTE, file=sys.stderr)
                return 0
            result = record(root, read_payload(args.input))
        elif args.command == "import":
            if args.import_command == "scan":
                result = import_scan(root, args.sources, args.project)
            else:
                result = import_apply(
                    root, read_json(args.input), args.expected_revision
                )
        elif args.command == "apply":
            result = apply(root, args.event, args.expected_revision)
        elif args.command == "learn":
            if args.example:
                print(json.dumps(FIRST_RULE_EXAMPLE, ensure_ascii=False, indent=2))
                print(EXAMPLE_NOTE, file=sys.stderr)
                return 0
            if args.expected_revision is None:
                raise ValueError(
                    "learn needs --expected-revision (the revision `check` prints); "
                    "only --example works without it"
                )
            result = learn(root, read_payload(args.input), args.expected_revision)
        elif args.command == "outcome":
            if args.example:
                print(json.dumps(OUTCOME_EXAMPLE, ensure_ascii=False, indent=2))
                print(OUTCOME_NOTE, file=sys.stderr)
                return 0
            if args.expected_revision is None:
                raise ValueError(
                    "outcome needs --expected-revision (the revision `check` prints); "
                    "only --example works without it"
                )
            event = read_payload(args.input)
            if event.get("kind") != "application" or not isinstance(
                event.get("assessment"), dict
            ):
                raise ValueError(
                    'outcome needs an object with "kind": "application" and an '
                    '"assessment" object; `intent outcome --example` prints a minimal one'
                )
            result = learn(root, event, args.expected_revision)
        elif args.command == "demo":
            bundled = Path(__file__).with_name("demo-store")
            demo = bundled if bundled.exists() else Path(__file__).resolve().parents[1] / "examples/demo-store"
            state = load_state(demo)
            events = read_events(demo, state)
            result = assess_feedback(
                state, events, read_json(demo / "proposal.json"), 5
            )
            where = "bundled demo store" if bundled.exists() else "examples/demo-store"
            result["store"] = f"{where} (read-only, three synthetic judgments)"
        elif args.command in {"brief", "show", "assess"}:
            state = load_state(root)
            events = read_events(root, state)
            if args.command == "brief":
                project_id = resolve_project(state, args.project, args.workspace)
                result = build_brief(
                    state, events, args.query, project_id, args.limit, args.budget
                )
                result = attach_capabilities(root, state, result, args.query)
            elif args.command == "show":
                result = show_items(state, events, args.id, args.project)
            else:
                result = assess_feedback(
                    state, events, read_payload(args.input), args.limit
                )
        elif args.command == "review":
            result = review(root, args.reference, args.event)
        elif args.command == "project":
            result = register_project(root, args)
        elif args.command == "search":
            state = load_state(root)
            if args.project and args.project not in state["projects"]:
                raise ValueError("Unknown project; confirm identity before consulting")
            result = {
                "revision": state["revision"],
                "project": state["projects"].get(args.project),
                "matches": search_state(state, args.query, args.project, args.limit),
            }
            hint = global_scope_hint(
                state, args.project, result["matches"]
            ) or candidate_hint(state, args.project)
            if hint:
                result["hint"] = hint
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
            if getattr(args, "repair", False):
                # 修的时候先别跑四行验收：那一行本身就会因为同一条不一致而失败。
                result = check(root, repair=True)
                # ok 说的是库自身读得通；usable 才是"这套装通没通"，两者别混着看。
                result["usable"] = bool(result.get("ok"))
            else:
                report = integration_report(root, args.cwd)
                usable = report["verdict"].startswith("可用")
                if args.text:
                    print(format_integration(report))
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
            result = check(root, repair=getattr(args, "repair", False))
        if args.command == "check" and "integration" in result and sys.stdout.isatty():
            # 人在终端时先给四行验收，机器调用仍拿完整 JSON。
            print(format_integration(result["integration"]))
            return 0 if result["integration"]["verdict"].startswith("可用") else 1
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
        message = explained_error(error)
        print(json.dumps({"error": message}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
