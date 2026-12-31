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

sys.path.insert(0, str(Path(__file__).resolve().parent))

SERVER_NAME = "intent-memory"
PROTOCOL_VERSION = "2025-06-18"


def server_version() -> str:
    """跑在仓库里读 version.json，装在包里问元数据；都没有就报 unknown。

    手写常量会在每次发版后对不上——0.6.24 到 0.6.26 一直报 0.6.23。
    顺序反过来（先问元数据）会在开发机上报到旧 dist 的版本：机器上装着 0.6.26、
    手里跑的是 0.7.36 的树，serverInfo 就报 0.6.26，客户端以为拿到的是旧行为。
    """
    for candidate in (
        Path(__file__).resolve().parent.parent / "version.json",
        Path(__file__).resolve().parent / "version.json",
    ):
        if candidate.is_file():
            try:
                return json.loads(candidate.read_text(encoding="utf-8"))["version"]
            except Exception:
                continue
    try:
        from importlib.metadata import version

        return version("intent-memory")
    except Exception:
        pass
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
            "required": ["statement", "reason", "quote", "conditions", "exclusions"],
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


def error_sentence(text: str) -> str:
    """从 CLI 的一段输出里取出那句话：JSON 错误对象优先，否则原样返回。"""
    message = (text or "").strip()
    try:
        payload = json.loads(message)
    except ValueError:
        payload = None
    if isinstance(payload, dict):
        for key in ("error", "message", "detail"):
            value = payload.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return message


def run_error_text(exc: Exception) -> str:
    """把 CLI 的报错原话交给客户端，别附带 Python 异常类名。

    `run_cli` 把 CLI 的 stderr 原样收进 `RuntimeError`，那通常是一段 JSON
    （`{"error": "Unknown project; …"}`）。要读的是那句话本身：`RuntimeError:` 前缀
    只会让客户端以为服务坏了，而不是「这个项目没登记」。
    """
    message = str(exc).strip()
    sentence = error_sentence(message)
    if sentence != message:
        return sentence
    if message:
        return message
    return type(exc).__name__


ISSUE_URL = "https://github.com/leongaooo/intent-memory/issues"


def cli_failure_text(
    proc: subprocess.CompletedProcess, out: str, argv: list[str]
) -> str:
    """内置命令没给出结果时，翻成一句能照着做的中文。

    这条兜底以前是英文 `empty CLI output`；更常撞上的是 CLI 半路崩了，stderr 里
    一整段 traceback 被原样丢给客户端——读的人只看到 `FileNotFoundError`，分不清
    该重试、该改参数，还是这是程序自己的错（第三种，就得报 issue）。
    """
    command = "intent " + " ".join(str(part) for part in argv)
    if len(command) > 120:
        command = command[:117] + "…"
    code = proc.returncode
    stderr_text = (proc.stderr or "").strip()
    lines = [line.strip() for line in stderr_text.splitlines() if line.strip()]
    step = (
        f"下一步：在终端跑一遍 `{command}` 复现，"
        f"崩出来的最后几行进 issue：{ISSUE_URL}"
    )
    if any(line.startswith("Traceback (most recent call last)") for line in lines):
        return (
            f"内置命令 `{command}` 半路崩了（退出码 {code}），没给出结果：{lines[-1]}\n"
            f"这是程序自己的错，不是你填的参数不对，重试也一样。\n{step}"
        )
    # CLI 有时把 `{"error": …}` 打到 stderr：读的是那句话本身，别把花括号和转义一起端出去；
    # 那句话自己就是能照着做的（哪一列、常见原因），不用再挂一段「去报 issue」。
    if stderr_text:
        sentence = error_sentence(stderr_text)
        if sentence != stderr_text:
            return f"内置命令 `{command}` 失败（退出码 {code}），它报的是：{sentence}"
        return f"内置命令 `{command}` 失败（退出码 {code}），它报的是：{lines[-1]}\n{step}"
    if out:
        sentence = error_sentence(out)
        if sentence == out:
            sentence = out[:200].replace(chr(10), " ")
        return (
            f"内置命令 `{command}` 打出来的不是结果 JSON（退出码 {code}）：{sentence}\n{step}"
        )
    return f"内置命令 `{command}` 没给结果也没报错（退出码 {code}）。\n{step}"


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
    if isinstance(payload, dict):
        # 带 error 键的结果：run_error_text 会从里面取出那句中文报错，别在这儿改写。
        raise RuntimeError(out)
    raise RuntimeError(cli_failure_text(proc, out, argv))


def handle_call(root: Path, name: str, args: dict) -> str:
    if name == "memory_brief":
        argv = ["brief", "--query", str(args.get("query", ""))]
        if args.get("project"):
            argv += ["--project", str(args["project"])]
        else:
            # 上面说明书承诺过：不给 project 就只读跨项目判断，绝不按服务器
            # 所在目录猜项目。这条承诺得由 --global 兑现，不能靠碰巧站的目录。
            argv += ["--global"]
        if args.get("limit"):
            argv += ["--limit", str(int(args["limit"]))]
        if args.get("budget"):
            argv += ["--budget", str(int(args["budget"]))]
        return json.dumps(run_cli(root, argv), ensure_ascii=False)

    if name == "memory_show":
        ids = args.get("id")
        ids = [ids] if isinstance(ids, str) else list(ids or [])
        if not ids:
            raise ValueError(
                "memory_show 缺 id：要看哪条判断得说清楚。\n"
                "  填法：id 是 e- 开头那串，也可以给一串。\n"
                "  不知道 id：先 memory_brief 看清单，或 intent brief --query <关键词>。"
            )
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


# 库没建时的一句话：三个工具都会撞到，措辞只能有一份，不然客户端看到三种说法。
STORE_NOT_READY = (
    "库还没建：这里没有 data/state.json。\n"
    "  先建库：intent init（建在哪个库，MCP 就得在同一个库上跑）。\n"
    "  已经有库：查 MCP 配置里的 INTENT_HOME 指到了哪——指错目录就是这么报的。"
)

# 缺字段时每个参数的说明只写一份，learn 和 withdraw 共用。
FIELD_MEANINGS = {
    "target": "要撤的判断 id（e- 开头那串）",
    "reason": "为什么这么定（用人的说法，不是复述判断本身）",
    "quote": "本人的原话，照抄不改写",
    "statement": "这条判断本身，一句话",
}

# 撤一条判断时 reason 问的是「为什么撤」，跟 learn 的「为什么这么定」不是一回事。
WITHDRAW_FIELD_MEANINGS = {
    **FIELD_MEANINGS,
    "reason": "为什么撤（改主意了、记错了、当时就没定）",
}


def missing_fields_text(tool: str, missing: list[str], next_step: str) -> str:
    """缺字段时报「缺哪几样 + 各是啥 + 下一步」，不丢一句英文 needs 就停。"""
    lines = [f"{tool} 缺这几样：" + "、".join(missing)]
    lines += [f"  {name}：{FIELD_MEANINGS[name]}" for name in missing]
    lines.append(f"  {next_step}")
    return "\n".join(lines)


def current_revision(root: Path) -> int:
    path = root / "data" / "state.json"
    if not path.exists():
        raise ValueError(STORE_NOT_READY)
    return json.loads(path.read_text(encoding="utf-8-sig"))["revision"]


def split_texts(value: object) -> list[str]:
    """把 MCP 那边传进来的列表收成去空白的文本项；单个字符串也收。"""
    if value is None:
        return []
    items = [value] if isinstance(value, str) else list(value)
    return [str(item).strip() for item in items if str(item).strip()]


def learn_call(root: Path, args: dict) -> dict:
    """把一次 learn 的参数写成临时事件文件，再交给 CLI 的同一条写入路径。"""
    statement = str(args.get("statement") or "").strip()
    reason = str(args.get("reason") or "").strip()
    quote = str(args.get("quote") or "").strip()
    if not (statement and reason and quote):
        missing = [
            name
            for name, value in (
                ("statement", statement),
                ("reason", reason),
                ("quote", quote),
            )
            if not value
        ]
        raise ValueError(
            missing_fields_text(
                "memory_learn",
                missing,
                "缺一样都不写：这几样代填等于替你拍板。看完样例：intent learn --example",
            )
        )
    # 边界只能由人说：缺了就拒，不替用户编一句"明说过的场景"，那等于把假边界写进库。
    conditions = split_texts(args.get("conditions"))
    exclusions = split_texts(args.get("exclusions"))
    if not conditions:
        raise ValueError(
            "memory_learn 缺 conditions：这条判断在什么情况下成立，至少一条。\n"
            "  边界只能由人说：没给就不写，不替你编一句「明说过的场景」。\n"
            "  例：调外部接口的同步请求 / 列表页。"
        )
    if not exclusions:
        raise ValueError(
            "memory_learn 缺 exclusions：什么情况下不适用，至少一条。\n"
            "  例外也得由人说：代填等于把假例外写进库。\n"
            "  确实没有例外，就写清范围，比如「只在本项目内」。"
        )
    project = args.get("project")
    event = {
        "kind": args.get("kind") or ("project-decision" if project else "preference"),
        "operation": "upsert",
        "scope": "project" if project else "global",
        "statement": statement,
        "reason": reason,
        "conditions": conditions,
        "exclusions": exclusions,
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
        raise ValueError(STORE_NOT_READY)
    state = json.loads(path.read_text(encoding="utf-8-sig"))
    for rule in state.get("rules", []):
        if rule.get("id") == event_id:
            return rule
    raise ValueError(
        f"没有 id 是「{event_id}」的判断。\n"
        "  先看清单：memory_brief（或 intent brief --query <关键词>），id 是 e- 开头那串。\n"
        "  撤过的判断不再出现在清单里：历史用 intent show --id 查。"
    )


def withdraw_call(root: Path, args: dict) -> dict:
    target = str(args.get("target") or "").strip()
    reason = str(args.get("reason") or "").strip()
    quote = str(args.get("quote") or "").strip()
    if not (target and reason and quote):
        missing = [
            name
            for name, value in (
                ("target", target),
                ("reason", reason),
                ("quote", quote),
            )
            if not value
        ]
        lines = ["memory_withdraw 缺这几样：" + "、".join(missing)]
        lines += [f"  {name}：{WITHDRAW_FIELD_MEANINGS[name]}" for name in missing]
        lines.append("  不知道 id：先 memory_brief 看清单；撤一条要连理由和原话一起给。")
        raise ValueError("\n".join(lines))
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
    try:
        from .argparse_zh import ChineseArgumentParser
    except ImportError:
        from argparse_zh import ChineseArgumentParser
    parser = ChineseArgumentParser(description=__doc__)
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
