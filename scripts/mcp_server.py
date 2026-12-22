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


def server_version() -> str:
    """报给客户端的版本号必须等于发出去的那个版本。

    这里曾写死 `0.6.23`，而包已经发到 0.6.26 —— 客户端界面上显示的版本号会
    连着三个版本都对不上，而它恰恰是用户报 issue 时唯一会顺手贴的东西。
    优先读安装元数据（pip 装的那份），其次读仓库根的 version.json（直接跑脚本
    的那份）；两边都读不到才退回 "unknown"，绝不猜。
    """
    try:
        from importlib.metadata import version

        return version("intent-memory")
    except Exception:  # 未安装、或元数据损坏：往下走仓库内那份
        pass
    for candidate in (
        Path(__file__).resolve().parent.parent / "version.json",
        Path(__file__).resolve().parent.parent.parent / "version.json",
    ):
        if candidate.exists():
            try:
                return json.loads(candidate.read_text(encoding="utf-8"))["version"]
            except (OSError, ValueError, KeyError):
                continue
    return "unknown"


SERVER_VERSION = server_version()
PROTOCOL_VERSION = "2025-06-18"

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
    if not out:
        raise RuntimeError((proc.stderr or "empty CLI output").strip())
    return json.loads(out)


def handle_call(root: Path, name: str, args: dict) -> str:
    if name == "memory_brief":
        argv = ["brief", "--query", str(args.get("query", ""))]
        if args.get("project"):
            argv += ["--project", str(args["project"])]
        if args.get("limit"):
            argv += ["--limit", str(int(args["limit"]))]
        if args.get("budget"):
            argv += ["--budget", str(int(args["budget"]))]
        return json.dumps(run_cli(root, argv), ensure_ascii=False)

    if name == "memory_show":
        ids = args.get("id")
        ids = [ids] if isinstance(ids, str) else list(ids or [])
        if not ids:
            raise ValueError("memory_show needs at least one id")
        argv = ["show"]
        for event_id in ids:
            argv += ["--id", str(event_id)]
        if args.get("project"):
            argv += ["--project", str(args["project"])]
        return json.dumps(run_cli(root, argv), ensure_ascii=False)

    if name == "memory_check":
        return json.dumps(run_cli(root, ["check"]), ensure_ascii=False)

    if name == "memory_learn":
        return json.dumps(learn_call(root, args), ensure_ascii=False)

    if name == "memory_withdraw":
        return json.dumps(withdraw_call(root, args), ensure_ascii=False)

    raise KeyError(name)


def current_revision(root: Path) -> int:
    path = root / "data" / "state.json"
    if not path.exists():
        raise ValueError("Store is not initialized. Check --root and INTENT_HOME before running init.")
    return json.loads(path.read_text(encoding="utf-8-sig"))["revision"]


def learn_call(root: Path, args: dict) -> dict:
    """把一次 learn 的参数写成临时事件文件，再交给 CLI 的同一条写入路径。"""
    statement = str(args.get("statement") or "").strip()
    reason = str(args.get("reason") or "").strip()
    quote = str(args.get("quote") or "").strip()
    if not (statement and reason and quote):
        raise ValueError("memory_learn needs statement, reason and quote")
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


def find_rule(root: Path, event_id: str) -> dict:
    """从 state.json 取一条判断，撤它的时候要把它的范围原样带上。"""
    path = root / "data" / "state.json"
    if not path.exists():
        raise ValueError("Store is not initialized. Check --root and INTENT_HOME before running init.")
    state = json.loads(path.read_text(encoding="utf-8-sig"))
    for rule in state.get("rules", []):
        if rule.get("id") == event_id:
            return rule
    raise ValueError(f"No judgment with id {event_id}; run memory_brief to list ids")


def withdraw_call(root: Path, args: dict) -> dict:
    target = str(args.get("target") or "").strip()
    reason = str(args.get("reason") or "").strip()
    quote = str(args.get("quote") or "").strip()
    if not (target and reason and quote):
        raise ValueError("memory_withdraw needs target, reason and quote")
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
            try:
                text = handle_call(root, name, params.get("arguments") or {})
                result = {"content": [{"type": "text", "text": text}], "isError": False}
            except Exception as exc:  # surface store errors to the client, not the log
                result = {
                    "content": [{"type": "text", "text": f"{type(exc).__name__}: {exc}"}],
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
