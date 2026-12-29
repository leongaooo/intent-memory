#!/usr/bin/env python3
"""MCP server for intent-memory.

Exposes the skill over the Model Context Protocol: three read tools so any
MCP-capable client can ask "what have we already decided about this?" before it
starts work, and two write tools so a correction, or a judgment the user has
since dropped, lands where the next task will find it. The write path is the same guarded
CLI path: it stays refused until data/authorization.json enables it.

Usage:
    claude mcp add intent-memory -- python -X utf8 <path>/scripts/mcp_server.py
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

SERVER_NAME = "intent-memory"
PROTOCOL_VERSION = "2025-06-18"


def server_version() -> str:
    """装在包里问元数据，跑在仓库里读 version.json；都没有就报 unknown。

    手写常量会在每次发版后对不上——0.6.24 到 0.6.26 一直报 0.6.23。
    """
    try:
        from importlib.metadata import version

        return version("intent-memory")
    except Exception:
        pass
    for candidate in (
        Path(__file__).resolve().parent.parent / "version.json",
        Path(__file__).resolve().parent / "version.json",
    ):
        if candidate.is_file():
            try:
                return json.loads(candidate.read_text(encoding="utf-8"))["version"]
            except Exception:
                continue
    return "unknown"


SERVER_VERSION = server_version()

TOOLS = [
    {
        "name": "memory_brief",
        "description": (
            "Return the judgments, conditions and exceptions that already apply "
            "to a task, within a character budget. Call this once before starting "
            "substantive work on a project that may have prior decisions. "
            "Pass the user's registered project ID verbatim in project. Never guess "
            "it from a directory or put it only in query. Omitting project reads "
            "global rules only. For reasons or original quotes, call memory_show "
            "with the returned rule ID and the same project. Brief omits both."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Object, action and goal, e.g. '审批 列表 状态'.",
                },
                "project": {
                    "type": "string",
                    "description": "Registered project id. Omit for global rules only.",
                },
                "limit": {"type": "integer", "minimum": 1, "maximum": 20, "default": 5},
                "budget": {
                    "type": "integer",
                    "default": 6000,
                    "description": "Compact JSON character budget, not tokens.",
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "memory_show",
        "description": (
            "Expand one or more judgments by id: full reason, original quote, "
            "scope, exceptions, and supersede history."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {
                    "oneOf": [
                        {"type": "string"},
                        {"type": "array", "items": {"type": "string"}},
                    ],
                    "description": "Event id, or a list of event ids.",
                },
                "project": {"type": "string"},
            },
            "required": ["id"],
        },
    },
    {
        "name": "memory_check",
        "description": "Verify store consistency and compare store_fingerprint with CLI check.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "memory_learn",
        "description": (
            "Record one judgment and apply it, so a later task sees it. Use this "
            "right after the user corrects you or states a rule, not for facts "
            "you inferred. quote must be the user's own words, unchanged. "
            "Refused until the store's authorization file enables writes."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "statement": {
                    "type": "string",
                    "description": "The rule in one sentence, e.g. '接口超时不能超过 8 秒'.",
                },
                "reason": {
                    "type": "string",
                    "description": "Why it holds, in the user's terms. Not a restatement.",
                },
                "quote": {
                    "type": "string",
                    "description": "The user's sentence that produced this judgment.",
                },
                "conditions": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Where it applies. At least one entry.",
                },
                "exclusions": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Where it does not apply. At least one entry; the half that keeps it from overreaching.",
                },
                "project": {
                    "type": "string",
                    "description": "Registered project id. Omit for a global preference.",
                },
                "kind": {
                    "type": "string",
                    "enum": ["preference", "project-decision", "goal-change"],
                    "description": "Defaults to project-decision with a project, preference without.",
                },
                "reference": {
                    "type": "string",
                    "description": "Where the quote came from, e.g. 'Claude Code session 2026-12-20'.",
                },
                "supersedes": {
                    "type": "string",
                    "description": "Event id of the rule this replaces.",
                },
                "expected_revision": {
                    "type": "integer",
                    "description": "Omit to use the current revision; pass it when you read the store earlier.",
                },
            },
            "required": ["statement", "reason", "quote"],
        },
    },
    {
        "name": "memory_withdraw",
        "description": (
            "Retire a judgment the user has changed their mind about. The rule stops "
            "appearing in brief; its history stays readable. Needs the user's sentence."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "target": {
                    "type": "string",
                    "description": "Event id of the judgment being withdrawn, as returned by memory_brief.",
                },
                "reason": {
                    "type": "string",
                    "description": "Why it stops applying, in the user's terms.",
                },
                "quote": {
                    "type": "string",
                    "description": "The user's sentence that retracts it. Withdrawal without one is refused.",
                },
                "reference": {
                    "type": "string",
                    "description": "Where the quote came from.",
                },
                "expected_revision": {
                    "type": "integer",
                    "description": "Omit to use the current revision.",
                },
            },
            "required": ["target", "reason", "quote"],
        },
    },
]


def _default_root() -> Path:
    """和 intent.py 保持一致：环境变量 > 仓库根 > 用户目录。"""
    env = os.environ.get("INTENT_HOME")
    if env:
        return Path(env).expanduser()
    repo = Path(__file__).resolve().parents[1]
    if (repo / "version.json").exists() and (repo / "SKILL.md").exists():
        return repo
    return Path.home() / ".intent-memory"


import re

_PROJECT_FLAG = re.compile(r"加 --project (\S+) 再看")


def run_error_text(exc: Exception) -> str:
    """把 CLI 的报错原话交给客户端，别附带 Python 异常类名。

    `run_cli` 把 CLI 的 stderr 原样收进 `RuntimeError`，那通常是一段 JSON
    （`{"error": "Unknown project; …"}`）。要读的是那句话本身：`RuntimeError:` 前缀
    只会让客户端以为服务坏了，而不是「这个项目没登记」。
    """
    message = str(exc).strip()
    try:
        payload = json.loads(message)
    except ValueError:
        payload = None
    if isinstance(payload, dict):
        for key in ("error", "message", "detail"):
            value = payload.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    if message:
        return message
    return type(exc).__name__


def mcp_style_text(text: str) -> str:
    """CLI 的原话里常带 CLI 的语法（`intent brief`、`--project x`）。客户端照抄会调不动。

    只换这一层说法，不改判断本身；CLI 侧仍由 `intent.py` 说 CLI 的话。
    """
    text = text.replace(
        '先 intent brief 看全部判断，或用 intent search "<关键词>" 找到它的 id',
        "先 memory_brief 看全部判断（也可以带 query 找关键词）",
    )
    text = text.replace("先 intent brief", "先 memory_brief")
    # 写入授权只能在终端里由本人做：照抄 `intent authorize` 到 MCP 这边是调不动的。
    text = text.replace(
        "要打开，得你本人给出两样东西",
        "要打开，得你在终端里给出两样东西（MCP 这边替不了你授权）",
    )
    return _PROJECT_FLAG.sub(lambda m: f"传 project={m.group(1)} 再调", text)


def store_missing_message(root: Path) -> str:
    """库还没建的时候，和 CLI 说同一句话：说出找的是哪个文件、下一步做什么。

    原来这里回 `Store is not initialized. Check --root and INTENT_HOME before
    running init.`——英文，而且把「检查两个环境变量」当成下一步，客户端照着做仍然不会
    建库。CLI 的 `require_state_path()` 已经有一句说人话的，两边对齐。
    """
    path = root / "data" / "state.json"
    return (
        f"这个库还没建：{root}（找的是 {path}）。\n"
        "  先跑一次 intent init，再回来。"
    )


def missing_fields_message(tool: str, args: dict, required: list[str], hint: str) -> str:
    """缺参时说出缺的是哪几样，而不是把要求的全部参数再念一遍。

    客户端只看一句 `memory_learn needs statement, reason and quote`，不知道自己已经给了
    statement，也不知道三样里哪样是关键。逐项点名，再补一句各自怎么补。
    """
    missing = [key for key in required if not str(args.get(key) or "").strip()]
    names = "、".join(missing)
    count = {1: "一", 2: "两", 3: "三", 4: "四"}.get(len(required), str(len(required)))
    return (
        f"{tool} 要 {'、'.join(required)} 这{count}样；现在缺 {names}。{hint}"
    )


def registered_projects(root: Path) -> dict[str, str]:
    """登记过的项目：id → 名字。库还没建或读坏了当作空，提示就落到「先登记」。"""
    path = root / "data" / "state.json"
    try:
        state = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    projects = state.get("projects") or {}
    return {
        str(pid): str((project or {}).get("name") or pid)
        for pid, project in projects.items()
    }


def project_hint(root: Path, wanted: str) -> str:
    """客户端把中文项目名当 id 传进来时，告诉它真 id，别只说一句 Unknown project。

    工具说明里写了「把用户登记过的项目 id 原样传进来」，可模型很容易把用户嘴里的
    项目名（「订单后台」）当 id 发过来。只回一句英文，客户端没处知道 id 是什么。
    """
    known = registered_projects(root)
    if not known:
        return (
            "库里还没有登记项目：先 intent project --id <id> --name <项目名> "
            "--intent <一句话用途> 登记，再用 id 来查"
        )
    for pid, name in known.items():
        if wanted == name:
            return f"「{name}」是项目名，id 是 {pid}；改用 project={pid}"
    listed = "、".join(f"{pid}（{name}）" for pid, name in sorted(known.items()))
    return f"库里没有这个项目：{wanted}；登记过的是：{listed}"


def with_project_hint(exc: Exception, root: Path, project: str) -> Exception:
    """CLI 的原话照旧放前面，后面补一句「该用哪个 id」。

    `run_cli` 的原话是契约（客户端按它判断「项目没登记」），所以只加不改。
    """
    if not project:
        return exc
    text = run_error_text(exc)
    if "Unknown project" in text or "Register the project" in text:
        return RuntimeError(f"{text}\n{project_hint(root, project)}")
    return exc


def run_cli(root: Path, argv: list[str]) -> dict:
    """Call the skill CLI and return its parsed JSON result."""
    # The store selects data only. Use the CLI shipped with this server even
    # when the store happens to be a different source checkout.
    script = Path(__file__).resolve().with_name("intent.py")
    cmd = [sys.executable, "-X", "utf8", str(script), "--root", str(root), *argv]
    # PYTHONIOENCODING overrides -X utf8 for redirected CLI streams.
    proc = subprocess.run(
        cmd,
        capture_output=True,
        encoding="utf-8",
        env=dict(os.environ, PYTHONIOENCODING="utf-8"),
    )
    out = (proc.stdout or "").strip()
    # CLI 的约定：成功打结果 JSON，失败打 `{"error": …}`（退出码非 0）。报错也走 stdout，
    # 所以不能只看"有没有输出"：把它当成一次成功的调用，客户端读到的是一份带 error 的"结果"。
    # `check` 在"不可用"时也退 1，但打的是报告本体（没有 error 键），那份要照常交出去。
    payload = None
    if out:
        try:
            payload = json.loads(out)
        except ValueError:
            payload = None
    if isinstance(payload, dict) and "error" not in payload:
        return payload
    raise RuntimeError(out or (proc.stderr or "empty CLI output").strip())


def handle_call(root: Path, name: str, args: dict) -> str:
    if name == "memory_brief":
        argv = ["brief", "--query", str(args.get("query", ""))]
        project = str(args["project"]) if args.get("project") else ""
        if project:
            argv += ["--project", project]
        else:
            # 上面说明书承诺过：不给 project 就只读跨项目判断，绝不按服务器
            # 所在目录猜项目。这条承诺得由 --global 兑现，不能靠碰巧站的目录。
            argv += ["--global"]
        if args.get("limit"):
            argv += ["--limit", str(int(args["limit"]))]
        if args.get("budget"):
            argv += ["--budget", str(int(args["budget"]))]
        try:
            return json.dumps(run_cli(root, argv), ensure_ascii=False)
        except RuntimeError as exc:
            raise with_project_hint(exc, root, project) from None

    if name == "memory_show":
        ids = args.get("id")
        ids = [ids] if isinstance(ids, str) else list(ids or [])
        if not ids:
            raise ValueError(
                'memory_show 至少要一个 id，比如 id: ["e-…"]。'
                "想先看有哪些 id？调 memory_brief。"
            )
        argv = ["show"]
        for event_id in ids:
            argv += ["--id", str(event_id)]
        project = str(args["project"]) if args.get("project") else ""
        if project:
            argv += ["--project", project]
        try:
            return json.dumps(run_cli(root, argv), ensure_ascii=False)
        except RuntimeError as exc:
            text = run_error_text(exc)
            missed = "Item missing or outside the selected project" in text or "没有这个 ID" in text
            if missed:
                text = mcp_style_text(text)
                if "memory_brief" not in text:
                    text = f"{text}\n没有这个判断：{'、'.join(ids)}。先 memory_brief 看有哪些 id"
                raise RuntimeError(text) from None
            styled = mcp_style_text(text)
            if styled != text:
                raise RuntimeError(styled) from None
            raise with_project_hint(exc, root, project) from None

    if name == "memory_check":
        return json.dumps(run_cli(root, ["check"]), ensure_ascii=False)

    if name == "memory_learn":
        project = str(args["project"]) if args.get("project") else ""
        try:
            return json.dumps(learn_call(root, args), ensure_ascii=False)
        except RuntimeError as exc:
            raise with_project_hint(exc, root, project) from None

    if name == "memory_withdraw":
        return json.dumps(withdraw_call(root, args), ensure_ascii=False)

    raise KeyError(name)


def current_revision(root: Path) -> int:
    path = root / "data" / "state.json"
    if not path.exists():
        raise ValueError(store_missing_message(root))
    return json.loads(path.read_text(encoding="utf-8-sig"))["revision"]


def learn_call(root: Path, args: dict) -> dict:
    """把一次 learn 的参数写成临时事件文件，再交给 CLI 的同一条写入路径。"""
    statement = str(args.get("statement") or "").strip()
    reason = str(args.get("reason") or "").strip()
    quote = str(args.get("quote") or "").strip()
    if not (statement and reason and quote):
        raise ValueError(
            missing_fields_message(
                "memory_learn",
                args,
                ["statement", "reason", "quote"],
                "缺 reason 就写清为什么这么定，缺 quote 就贴用户那句原话。",
            )
        )
    project = args.get("project")
    event = {
        "kind": args.get("kind") or ("project-decision" if project else "preference"),
        "operation": "upsert",
        "scope": "project" if project else "global",
        "statement": statement,
        "reason": reason,
        "conditions": [str(x) for x in (args.get("conditions") or ["用户明说过的场景"])],
        "exclusions": [str(x) for x in (args.get("exclusions") or ["用户没有说明的例外"])],
        "source": {
            "type": "explicit_user",
            "reference": str(args.get("reference") or "MCP client"),
            "quote": quote,
        },
        "status": "active",
        "supersedes": args.get("supersedes"),
        "target": None,
    }
    if project:
        event["project_id"] = str(project)
    revision = args.get("expected_revision")
    if revision is None:
        revision = current_revision(root)
    handle = tempfile.NamedTemporaryFile(
        "w", suffix=".json", prefix="intent-learn-", delete=False, encoding="utf-8"
    )
    try:
        json.dump(event, handle, ensure_ascii=False)
        handle.close()
        try:
            return run_cli(
                root,
                ["learn", "--input", handle.name, "--expected-revision", str(int(revision))],
            )
        except RuntimeError as exc:
            # 「写入关着」是 CLI 的说法：客户端要的是「去终端授权，这里替不了你」。
            text = run_error_text(exc)
            styled = mcp_style_text(text)
            if styled != text:
                raise RuntimeError(styled) from None
            raise
    finally:
        if not handle.closed:
            handle.close()
        try:
            os.unlink(handle.name)
        except OSError:
            pass


def find_rule(root: Path, event_id: str) -> dict:
    """从 state.json 取一条判断，撤它的时候要把它的范围原样带上。"""
    path = root / "data" / "state.json"
    if not path.exists():
        raise ValueError(store_missing_message(root))
    state = json.loads(path.read_text(encoding="utf-8-sig"))
    for rule in state.get("rules", []):
        if rule.get("id") == event_id:
            return rule
    raise ValueError(f"没有这个判断：{event_id}。先 memory_brief 看有哪些 id。")


def withdraw_call(root: Path, args: dict) -> dict:
    target = str(args.get("target") or "").strip()
    reason = str(args.get("reason") or "").strip()
    quote = str(args.get("quote") or "").strip()
    if not (target and reason and quote):
        raise ValueError(
            missing_fields_message(
                "memory_withdraw",
                args,
                ["target", "reason", "quote"],
                "target 是判断 id（memory_brief 能看到），reason 写为什么撤，quote 贴用户那句原话。",
            )
        )
    rule = find_rule(root, target)
    event = {
        "kind": rule["kind"],
        "operation": "withdraw",
        "scope": rule["scope"],
        "statement": rule["statement"],
        "reason": reason,
        "conditions": list(rule["conditions"]),
        "exclusions": list(rule["exclusions"]),
        "source": {
            "type": "explicit_user",
            "reference": str(args.get("reference") or "MCP client"),
            "quote": quote,
        },
        "status": "active",
        "target": target,
        "supersedes": None,
    }
    if rule.get("project_id"):
        event["project_id"] = rule["project_id"]
    revision = args.get("expected_revision")
    if revision is None:
        revision = current_revision(root)
    handle = tempfile.NamedTemporaryFile(
        "w", suffix=".json", prefix="intent-withdraw-", delete=False, encoding="utf-8"
    )
    try:
        json.dump(event, handle, ensure_ascii=False)
        handle.close()
        return run_cli(
            root, ["learn", "--input", handle.name, "--expected-revision", str(int(revision))]
        )
    finally:
        if not handle.closed:
            handle.close()
        try:
            os.unlink(handle.name)
        except OSError:
            pass


def reply(message_id, result=None, error=None) -> dict:
    body = {"jsonrpc": "2.0", "id": message_id}
    if error is not None:
        body["error"] = error
    else:
        body["result"] = result
    return body


def serve(root: Path) -> int:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            error = {"code": -32700, "message": "parse error"}
            print(json.dumps(reply(None, error=error)), flush=True)
            continue

        method = request.get("method")
        message_id = request.get("id")

        if method == "initialize":
            result = {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            }
        elif method in {"notifications/initialized", "notifications/cancelled"}:
            continue
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            params = request.get("params") or {}
            name = params.get("name")
            if name not in {tool["name"] for tool in TOOLS}:
                # 写错工具名时别让客户端看到 `KeyError`：按协议回 -32602，并列出真的有哪些。
                error = {
                    "code": -32602,
                    "message": (
                        f"unknown tool: {name}; available: "
                        + ", ".join(tool["name"] for tool in TOOLS)
                    ),
                }
                print(json.dumps(reply(message_id, error=error)), flush=True)
                continue
            try:
                text = handle_call(root, name, params.get("arguments") or {})
                result = {"content": [{"type": "text", "text": text}], "isError": False}
            except Exception as exc:  # surface store errors to the client, not the log
                result = {
                    "content": [{"type": "text", "text": run_error_text(exc)}],
                    "isError": True,
                }
        else:
            error = {"code": -32601, "message": f"unknown method: {method}"}
            print(json.dumps(reply(message_id, error=error)), flush=True)
            continue

        if message_id is not None:
            print(json.dumps(reply(message_id, result=result), ensure_ascii=False), flush=True)

    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root", type=Path, default=_default_root(),
        help="Store containing data/. Defaults to INTENT_HOME, checkout root or ~/.intent-memory.",
    )
    args = parser.parse_args()
    # Installed entry points may inherit a legacy Windows code page on pipes.
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    return serve(args.root.resolve())


if __name__ == "__main__":
    raise SystemExit(main())
