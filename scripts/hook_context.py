"""宿主会话注入：开工前把当前项目的判断贴进上下文。

    python -X utf8 scripts/hook_context.py --cwd .

宿主把 stdout 当上下文塞进会话。读不到库、项目没登记、工作区映射有歧义时
一律不输出、退出 0——hook 不能把会话弄挂。只读：不建库、不加锁、不写入。

    --root       判断库根目录；默认 $INTENT_HOME，其次 ~/.intent-memory，再次本仓库
    --cwd        会话所在目录，默认当前目录
    --limit      项目判断最多几条，默认 6
    --global     通用判断最多几条，默认 3；0 表示不贴
    --max-chars  总字符预算，默认 1200；0 表示不限
    --json       机器可读
    --debug      失败原因打到 stderr

钩子只在会话真正加载了技能时才有用；不装钩子就还是靠模型自觉，见 README
「让它每次生效」。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import intent  # noqa: E402


def resolve_root(explicit: str | None) -> Path | None:
    candidates = []
    if explicit:
        candidates.append(Path(explicit).expanduser())
    if os.environ.get("INTENT_HOME"):
        candidates.append(Path(os.environ["INTENT_HOME"]).expanduser())
    candidates.append(Path.home() / ".intent-memory")
    candidates.append(Path.home() / ".agents" / "skills" / "intent-memory")
    candidates.append(Path(__file__).resolve().parent.parent)
    for candidate in candidates:
        if (candidate / "data" / "state.json").is_file():
            return candidate
    return None


def active_rules(state: dict, project_id: str | None) -> tuple[list[dict], list[dict]]:
    rules = [r for r in state["rules"] if r.get("status") == "active"]
    ordered = sorted(rules, key=lambda r: r.get("recorded_at") or "")
    project = [r for r in ordered if r.get("scope") == "project" and r.get("project_id") == project_id]
    # 最新的先看：同类任务复核过的判断通常更贴近当前口径。
    return list(reversed(project)), list(reversed([r for r in ordered if r.get("scope") == "global"]))


def line_of(rule: dict, max_line: int = 200) -> str:
    text = rule["statement"].strip()
    exceptions = [
        e.strip() for e in rule.get("exclusions") or [] if e and e.strip()
    ]
    if exceptions and len(text) + len("；".join(exceptions)) < max_line:
        text += "（例外：" + "；".join(exceptions) + "）"
    elif len(text) > max_line:
        text = text[: max_line - 12].rstrip() + "…（用 show 展开）"
    return "- " + text


def render(project_id: str | None, revision: int, project: list[dict], globals_: list[dict], budget: int) -> str:
    head = f"[intent-memory] rev {revision}"
    if project_id:
        head += f" · 项目 {project_id}"
    lines = [head]
    used = len(head)
    shown = 0
    for rule in project:
        body = line_of(rule)
        if budget and used + len(body) + 1 > budget and shown:
            break
        lines.append(body)
        used += len(body) + 1
        shown += 1
    hidden = len(project) - shown
    if globals_:
        lines.append("通用：")
        for rule in globals_:
            body = line_of(rule)
            if budget and used + len(body) + 1 > budget:
                break
            lines.append(body)
            used += len(body) + 1
    if hidden:
        lines.append(f"- 另有 {hidden} 条项目判断，用 intent.py brief 展开")
    if len(lines) == 1:
        return ""
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", help="库目录；默认同 `intent --root` 的规则")
    parser.add_argument("--cwd", default=os.getcwd(), help="按哪个目录找项目，默认当前目录")
    parser.add_argument("--limit", type=int, default=6, help="项目判断最多几条")
    parser.add_argument(
        "--global",
        dest="global_limit",
        type=int,
        default=3,
        help="全局判断最多几条",
    )
    parser.add_argument("--max-chars", type=int, default=1200, help="输出的字符上限")
    parser.add_argument("--json", action="store_true", help="输出 JSON 而不是给人看的纯文本")
    parser.add_argument("--debug", action="store_true", help="出错时把细节一起打出来")
    args = parser.parse_args(argv)

    try:
        root = resolve_root(args.root)
        if root is None:
            return 0
        state = intent.load_state(root)
        project_id = intent.resolve_project(state, None, args.cwd)
        if not project_id:
            return 0
        project, globals_ = active_rules(state, project_id)
        project = project[: max(args.limit, 0)]
        globals_ = globals_[: max(args.global_limit, 0)] if args.global_limit else []
    except Exception as error:  # hook 不能把会话弄挂
        if args.debug:
            print(f"hook_context: {error}", file=sys.stderr)
        return 0

    if args.json:
        payload = {
            "project_id": project_id,
            "revision": state["revision"],
            "project_rules": [intent.rule_card(r) for r in project],
            "global_rules": [intent.rule_card(r) for r in globals_],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    text = render(project_id, state["revision"], project, globals_, args.max_chars)
    if text:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
