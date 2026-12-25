"""拿已定的判断去读一段 diff，只读，不改任何东西。

这不是代码检查。它只回答一个问题：这段改动里有没有哪一行，撞上了你和这台
机器之间已经定过的规矩——原文、为什么定、什么情况除外，一起贴出来。

    git diff origin/main...HEAD | python -X utf8 scripts/review_pr.py --diff -
    python -X utf8 scripts/review_pr.py --diff pr.diff --min-similarity 0.3
    python -X utf8 scripts/review_pr.py --diff pr.diff --json > findings.json

退出码：默认 0，怎么用由人定；加 `--fail-on-hit` 才在命中时返回 1。

定位与实测上限（拿真 diff 跑过四笔提交后的结论）：

- 本地自查，不是 PR 机器人。公开仓的 runner 上没有判断库，不挂 CI、不自动评论；
  只对内容型 diff 有价值，适合 pre-commit 或本地跑。
- 库里判断记的是文案和产品取舍。纯代码实现（如 Python 源码）diff 词面不重合，
  会整段零命中——这是数据覆盖问题，不是检索坏了；要命中代码改动，先得有代码类
  判断入库。
- 检索是词面重合，没有同义词表也没有 embedding。重合度（similarity）和覆盖率
  （coverage）单独卡都和噪声重叠，别只信一个阈值；两边换了说法的 paraphrase 会漏。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import intent  # noqa: E402

HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def home_of(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit).expanduser()
    return Path(os.environ.get("INTENT_HOME") or Path.home() / ".intent-memory").expanduser()


def added_lines(diff_path: str) -> list[dict]:
    text = sys.stdin.read() if diff_path == "-" else Path(diff_path).read_text(encoding="utf-8")
    findings = []
    path = ""
    line_number = 0
    for raw in text.splitlines():
        if raw.startswith("+++ b/"):
            path = raw[6:]
            continue
        if raw.startswith("+++ ") or raw.startswith("--- "):
            continue
        hunk = HUNK.match(raw)
        if hunk:
            line_number = int(hunk.group(1))
            continue
        if raw.startswith("+"):
            body = raw[1:].strip()
            if len(body) >= 6 and not body.startswith(("#", "//")):
                findings.append({"file": path, "line": line_number, "text": body})
            line_number += 1
        elif raw.startswith("-"):
            continue
        else:
            line_number += 1
    return findings


def assess(state: dict, text: str, scope: str, project_id: str | None) -> list[dict]:
    event = {
        "kind": "preference",
        "operation": "upsert",
        "scope": scope,
        "project_id": project_id,
        "statement": text,
        "source": {"type": "explicit_user", "reference": "review_pr", "quote": text},
    }
    return intent.assess_feedback(state, [], event)["candidates"]


def collect(state: dict, lines: list[dict], scope: str, project_id: str | None, floor: float) -> list[dict]:
    hits = []
    for line in lines:
        for candidate in assess(state, line["text"], scope, project_id):
            if candidate["similarity"] < floor:
                continue
            hits.append({"place": f"{line['file']}:{line['line']}", "text": line["text"], **candidate})
            break
    hits.sort(key=lambda item: -item["similarity"])
    return hits


def render(hits: list[dict], lines: int, rules: int) -> str:
    if not hits:
        return f"比了 {lines} 行新增，手上 {rules} 条判断，没撞上。"
    out = [f"比了 {lines} 行新增，手上 {rules} 条判断，撞上 {len(hits)} 条。", ""]
    for hit in hits:
        out.append(f"**可能违反**：{hit['statement']}")
        out.append(f"> {hit['place']} `+{hit['text']}`")
        if hit.get("reason"):
            out.append(f"理由：{hit['reason']}")
        for exclusion in hit.get("exclusions") or []:
            out.append(f"例外：{exclusion}")
        source = hit.get("source") or {}
        if source.get("reference"):
            quote = source.get("quote")
            out.append(f"原文：{source['reference']}" + (f" —— “{quote}”" if quote else ""))
        out.append(
            f"重合 {hit['similarity']}，命中在 {hit['matched_in']}（判断 {hit.get('id', '?')}）"
        )
        out.append("")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--diff", required=True, help="unified diff 文件，或 - 读 stdin")
    parser.add_argument("--state", default=None, help="判断库目录，默认 $INTENT_HOME 或 ~/.intent-memory")
    parser.add_argument("--scope", default="global", choices=["global", "project"])
    parser.add_argument("--project", default=None, help="scope 是 project 时给项目 id")
    parser.add_argument("--min-similarity", type=float, default=0.0, help="再严一道：低于这个重合就不报")
    parser.add_argument("--limit", type=int, default=5, help="最多贴几条")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--fail-on-hit", action="store_true")
    args = parser.parse_args(argv)

    home = home_of(args.state)
    if not (home / "data" / "state.json").exists() and not (home / "state.json").exists():
        print(f"{home} 里没有判断库，先跑 init", file=sys.stderr)
        return 2
    state = intent.load_state(home)
    lines = added_lines(args.diff)
    hits = collect(state, lines, args.scope, args.project, args.min_similarity)[: args.limit]

    if args.json:
        print(json.dumps({"lines": len(lines), "rules": len(state["rules"]), "hits": hits}, ensure_ascii=False, indent=2))
    else:
        print(render(hits, len(lines), len(state["rules"])))
    return 1 if (args.fail_on_hit and hits) else 0


if __name__ == "__main__":
    raise SystemExit(main())
