# intent-memory

<!-- mcp-name: io.github.leongaooo/intent-memory -->

[![Indexed on TensorBlock MCP Index](https://mcp-index.tensorblock.co/v1/servers/github-leongaooo-intent-memory-61577ed2/badge.svg)](https://www.tensorblock.co/mcp/servers/github-leongaooo-intent-memory-61577ed2)

[![ci](https://github.com/leongaooo/intent-memory/actions/workflows/ci.yml/badge.svg)](https://github.com/leongaooo/intent-memory/actions/workflows/ci.yml) [![GitHub Marketplace](https://img.shields.io/badge/marketplace-judgment%20gate-8957e5)](https://github.com/marketplace/actions/intent-memory-judgment-gate) [![PyPI](https://img.shields.io/pypi/v/intent-memory.svg)](https://pypi.org/project/intent-memory/) [![PyPI downloads](https://img.shields.io/pypi/dm/intent-memory.svg)](https://pypi.org/project/intent-memory/) [![intent-memory MCP server](https://glama.ai/mcp/servers/leongaooo/intent-memory/badges/score.svg)](https://glama.ai/mcp/servers/leongaooo/intent-memory) [![Intent Memory on mcp.tc](https://mcp.tc/i/intent-memory/badge.svg)](https://mcp.tc/i/intent-memory) [![Python](https://img.shields.io/pypi/pyversions/intent-memory.svg)](https://pypi.org/project/intent-memory/)

**Your agent remembers your code. It forgets why you decided it.**

intent-memory keeps the reason, the exception and the words the person used, in a local store the agent queries before it acts. The store and CLI are 2,100 lines of Python, standard library only, no network. [简体中文](README.zh-CN.md)

**In one line:** any memory layer can hand the agent a rule. This one hands it the rule, the reason, and the case where the rule must not apply — or nothing at all, instead of a confident wrong answer.

If that is the failure you keep hitting: [star the repo](https://github.com/leongaooo/intent-memory). A star is how the next person choosing between another retrieval layer and "why did we set it to 50" finds this page.

The same store can fail a pull request. Below is a real run in a repo of its own ([actions/runs/51740775137](https://github.com/leongaooo/intent-memory-gate-demo/actions/runs/51740775137)): one job hits a recorded judgment and goes red, the other has nothing to collide with and passes. No install, no service, no token.

<img src="https://leongaooo.github.io/intent-memory/gate-red-run.png" alt="GitHub Actions run summary: collision summary shows intent-memory review_existing with similarity 0.333 against the recorded judgment 订单列表默认每页 50 条; fresh summary shows record_new_evidence" width="696">

`pipx run --spec intent-memory intent demo` runs four commands, read-only. The recording above is 12 seconds.

![Four commands in a terminal: a fresh store refuses to write, one command authorizes writing with the person's own words, one stores the 8-second limit with its offline exception, and the last question returns that exception](https://leongaooo.github.io/intent-memory/demo-after-install.gif)

Online checkout has an eight-second limit. What happens to a nightly reconciliation job that takes two minutes?

| What the agent remembers | Outcome in this example |
| --- | --- |
| No memory | It asks whether the limit applies. |
| Rule only | It stops reconciliation at eight seconds, leaving payments unchecked. |
| Full context | It finds the offline exception. This run finishes in two minutes. |

The demo above is that exception arriving: the store refuses to write, the person consents in their own words, one judgment goes in, and the next question comes back with it attached.

![The intent-memory site: a deep-space star-map, and a three-way toggle between no memory, rule only and full context](https://leongaooo.github.io/intent-memory/hero-en.png)

**[Run the read-only example](https://leongaooo.github.io/intent-memory/en.html)** · **[Set up my project](https://leongaooo.github.io/intent-memory/en.html#install)** · [Six QA tasks (English)](https://leongaooo.github.io/intent-memory/en/playground.html) · [Nine roles (中文)](https://leongaooo.github.io/intent-memory/playground.html)

With Python 3.10+ and pipx, try the bundled examples without connecting a client or writing to your store.

```bash
pipx run --spec intent-memory intent demo
```

Choose a guide for a disposable test or your own project. [Codex](examples/codex/) · [Claude Code](examples/claude-code/) · [Cursor](examples/cursor/)

The first time you run a command in a terminal, it prints one line pointing at this repository; `INTENT_NO_TIPS=1` turns that off permanently. Piped, scripted, CI and MCP runs never print it.

The package defaults to `~/.intent-memory` and source to the repository root. Use the same absolute `INTENT_HOME` for CLI and MCP. An explicit `--root` takes priority. Cloning only downloads files. Run `init` to create the store and check the client connection separately. A fresh store blocks learning until you consent with `authorize --source … --quote …`. This enables writes across the store. Use `authorize --off` to stop writes and keep the history.

The [20 checks across five seeds](https://leongaooo.github.io/intent-memory/evidence.en.html) use synthetic data. Demo minutes are estimates. [Client checks (中文)](docs/product-iteration.md#client-checks) cover unprompted retrieval in Claude Code and Codex CLI on synthetic projects. Cursor CLI connected and listed five tools. Cursor desktop and model retrieval remain untested.

[Watch the three outcomes](https://leongaooo.github.io/intent-memory/watch.html) · [Smithery configuration](smithery.yaml) · [Glama listing](https://glama.ai/mcp/servers/leongaooo/intent-memory) · For agents: [llms.txt](https://leongaooo.github.io/intent-memory/llms.txt) · [facts.json](https://leongaooo.github.io/intent-memory/facts.json)

**Want the why first?** [The essay](https://leongaooo.github.io/intent-memory/note-memory-of-judgement.en.html): the day a page size got reverted to 20, and three things I wrote wrong before this page made sense. [中文版](https://leongaooo.github.io/intent-memory/note-memory-of-judgement.html). [Also on dev.to](https://dev.to/leongaooo/it-isnt-short-on-brains-its-short-on-memory-4a20) if you'd rather read it there with the canonical back to the page. The third state has its own short piece: [when following the rule is the mistake](https://dev.to/leongaooo/the-third-ending-when-following-the-rule-is-the-mistake-3d26).

**Verify a hit without writing anything.** Two commands, no store to build:

```bash
git clone --depth 1 https://github.com/leongaooo/intent-memory && cd intent-memory
python3 -X utf8 scripts/intent.py --root examples/demo-store assess --input examples/demo-store/proposal.json
```

The reply names one stored line — `接口超时不能超过 8 秒` — at `similarity: 0.267`, with the offline-batch exclusion attached. That is the same `assess` call the playground makes; the store in `examples/demo-store/` is three synthetic judgments and ships read-only.

`assess` takes one sentence and a source; `reason`, `conditions` and `exclusions` are not required on the question side.

Every candidate now carries `matched_in`: `statement`, `reason`, `condition` or `exception`. A sentence that shares no word with the rule itself can still reach it through the exception that rule recorded — `run the nightly payment reconciliation now, it takes about two minutes` lands on the 8-second rule at `matched_in: exception`. One shared whole word is still required, so unrelated tasks keep coming back as `candidates: []`.

The [Chinese playground](https://leongaooo.github.io/intent-memory/playground.html) uses precomputed `assess` results for synthetic tasks. The [English QA walkthrough](https://leongaooo.github.io/intent-memory/en/playground.html) is scripted.

**Adding your own job takes one file.** Three of the nine presets came from other people (testing, legal, AI product intern, each merged with the author's name on the commit). Start from the skeleton, fill it in, run the check — it runs a real `assess` per task and names the ones that miss:

```bash
python -X utf8 evals/new_preset.py --key nurse --role 护士 --sub 排班
python -X utf8 evals/new_preset.py --check nurse
```

**Against Mem0, Zep and Cognee, on one axis only.** Those projects answer "which memory is relevant?" — retrieval over facts and preferences, at scale, often with a graph or a service behind it. This one answers a narrower question: "does the thing we decided still apply here, and what did we replace it with?" It does not compete on recall. If you want a benchmark number, run ours and theirs on the same corpus; we will lose most of them, because we store a few hundred judgments, not millions of facts.

The one experiment worth comparing is the moment a condition gets forgotten. Give any memory layer the statement "cap the timeout at 8s", then ask it about an offline batch job three weeks later. A retrieval system returns the rule. This one is built to return the rule *and* its exclusion, or to stay silent — and the `claims` block in every report states which of those it actually did.

**Where it does not belong:** semantic recall over large corpora (use [Mem0](https://github.com/mem0ai/mem0) or [Zep](https://github.com/getzep/zep)), auto-extracting memories from chat (this tool refuses to store guesses as authority), and anything multi-tenant. If your problem is "find the right document", this is the wrong tool — and the comparison figure says so in its own caption.

---


## The shape of a record

```json
{
  "kind": "preference",
  "scope": "project",
  "project_id": "demo-product",
  "statement": "审批进度要在列表里直接可见，不点进详情",
  "reason": "用户明确说日常要快速识别待处理项；原始原因未表达，标为 unknown",
  "conditions": ["日常审批处理场景"],
  "exclusions": ["不推广到其他项目"],
  "source": {
    "type": "explicit_user",
    "reference": "2026-12-18 会话",
    "quote": "这个列表上要直接看见审批到哪一步了。"
  },
  "supersedes": null,
  "status": "active"
}
```

`reason` and `source.quote` are mandatory. A conclusion without a reason is not a judgment, it is a guess — and this tool refuses to store guesses as authority. Unknown reasons are stored as `unknown` rather than invented.

## Retrieve your first decision in a new session

The shared [test fixture and CLI walkthrough](examples/claude-code/README.md#prepare-a-synthetic-decision) keeps source (`python -X utf8 scripts/intent.py`) and package (`intent`) commands separate. Initialize a disposable store and compare the client's `--root` with the CLI's `INTENT_HOME`. Stop here for read-only use.

Review the location, quote, reason and exception before registering a project or saving a decision. Use your route's `authorize --source … --quote …` only with consent. Authorization covers the entire store. `authorize --off` disables writes and preserves history. Check the ID and exception with `brief --project checkout --query "夜间对账"`, then expand the reason and quote with `show --project checkout --id <event_id>`.

**Only remember an old reason?** Run `brief --project checkout` without keywords to browse active decisions. Use `show` and follow `supersedes` to read the previous quote and reason. If you have an old ID, follow `superseded_by` forward. Withdrawing the last version does not restore earlier ones. [See the steps and limits](examples/claude-code/README.md#trace-a-decision).

When something is left out, `brief` says why and never silently shortens: `truncated_by` is `"budget"` (the budget stopped it), `"limit"` (the `--limit` ceiling did), or `null` (nothing omitted). `deferred_count` counts the omitted rules, and `budget_exceeded` is reserved for the narrower case where even the global rules alone do not fit — read it together with `truncated_by`, never alone.

## Three ways in, in this order

1. **CLI session hook** (`intent hook`) — does not depend on the model thinking of it; wire it wherever the host allows. Main path.
2. **The skill** — keep it even with the hook: the hook carries the judgments, the skill carries how to use them.
3. **MCP** — keeps the tools in the client's tool list. Convenient, optional. Where the host only takes a GUI form (Doubao's custom connector, for one), do not make it the entry point; run `intent mcp-config` first and paste what it prints.

Get 1 working before 3. If installing means typing two absolute paths into a form, the order got reversed. A host that offers only a settings form, with no config file and no skills directory, is not something a correct form entry can fix — that path is unsupported.

## Wire it into the agent you use

Install once: `pip install intent-memory`. Then follow your row; verify all of them the same way.

| You use | Install | Every session |
|---|---|---|
| VS Code / Copilot | `intent install-link --client vscode`, open the printed link, confirm | paste the same entry into `.vscode/mcp.json`, or wire a pre-task prompt |
| Cursor | `intent install-link --client cursor`, open the link, confirm | same |
| Claude Code | `intent install-skill`, then wire `intent hook --cwd .` into `SessionStart` | the hook, a hard guarantee |
| Codex | `intent install-skill` (goes to `~/.agents/skills`); first line of `AGENTS.md`: `intent hook --cwd .` | via AGENTS.md, not guaranteed |
| Cline | paste `intent mcp-config --client generic` into `cline_mcp_settings.json` | ask it to run `intent brief` at the start |
| Claude Desktop | paste `intent mcp-config --client claude` into `claude_desktop_config.json`, restart | same |
| Doubao | skills directory only: add this repo as a skill (or `intent install-skill --target <its skills dir>`) | no hook slot; the four actions in SKILL.md carry it |

If the interpreter is not your system Python, add `--python <absolute path>`: clients run from something like `System32`, where the word `python` may not exist.

## Did the install work? One command

```bash
intent check
```

```
库   通过    214 条，revision 281
项目  通过    checkout → /path/to/repo
钩子  通过    能输出 10 行判断
技能  通过    ~/.agents/skills/intent-memory，0.7.7（本机 0.7.7）
结论  可用：库、项目、钩子都通了
下一步  让它在 PR 上拦一次：uses: leongaooo/intent-memory@v0
```

(The row labels print in Chinese; each line reads: store / project / hook / skill / verdict / next step. The last line only appears once the first three pass — while something is broken, that row already carries the command that fixes it.)

Four rows: is the store there, which project owns this directory, does the hook actually print judgments, is the skill installed. Any failure in the first three means unusable, and the row carries the next command; exit code 1. Piped output keeps the same judgment in JSON: `usable` is the boolean and the exit code is still 1, while `ok` only says the store file itself reads cleanly — a store can be fine and the wiring still broken. MCP-only hosts do not need the fourth row, so "n/a" there is fine.

So far this is verified on my machine only. If you run it on yours, paste the four lines in [#40](https://github.com/leongaooo/intent-memory/issues/40) (Windows / macOS / Linux / host hook / MCP client / docs slots), or open a PR adding a file under [`testing/reports/`](testing/README.md) — merged with your name on it. Failures are the useful ones.

## Install as a skill your host can read

```bash
pip install intent-memory
intent install-skill          # goes to ~/.agents/skills/intent-memory, or .claude/.codex/.cursor if present
```

Two commands, no clone. The skill docs ship inside the wheel; `install-skill` syncs only `SKILL.md`, `references/` and `templates/`, and never touches `data/` in the target. `--check` returns 1 on drift, `--dry-run` lists what would change.

Set the skill CLI's `INTENT_HOME` to the same store as MCP and verify actual calls in a fresh session.

## Use it from your agent (MCP)

Follow the [Codex](examples/codex/), [Claude Code](examples/claude-code/) or [Cursor](examples/cursor/) guide to connect the server and verify the online checkout rule and its night reconciliation exception in fresh sessions.

It is listed in the official registry as `io.github.leongaooo/intent-memory`, so clients that read `registry.modelcontextprotocol.io` can find it without a URL. If an agent is doing the setup, give it [llms-install.md](llms-install.md) instead of this README — it has the interpreter check, the config block, the store location and what to verify.

Three read tools — `memory_brief`, `memory_show`, `memory_check` — and two write tools. `memory_learn` records a judgment with the user's own words, its reason, and the exceptions that keep it from overreaching; `memory_withdraw` retires one the user has dropped, and needs their sentence too.

Both write tools follow the same authorization gate as the CLI. Check the tool trace for the correct project ID and the answer for the exception, even when the client lists all five tools.

## Make it fire every time (session hook)

Neither the skill nor the MCP server can guarantee it gets called at kickoff — that depends on whether the model thinks of it. To make it a hard entry point, hang it on the host:

```bash
intent hook --cwd .
```

From a clone or a skill directory, `python -X utf8 scripts/intent.py hook --cwd .` is the same command.

Read-only: it matches the current directory against registered workspaces and prints the project's judgments plus a few global ones as plain text. Unregistered directory, missing store, ambiguous workspace mapping — it prints nothing and exits 0, so it can never break a session. Any host that runs a command at session start and injects stdout works, e.g. Claude Code's `SessionStart`:

```json
{"hooks":{"SessionStart":[{"hooks":[{"type":"command","command":"intent hook --cwd ."}]}]}}
```

No hooks in your host? Put one line in `AGENTS.md`: run that command at kickoff. The hook only carries a summary; reasons, quotes and exceptions still come from `brief` and `show`.

## Bring your existing rules in

Most repos already carry a pile of rules in `CLAUDE.md`, `AGENTS.md` or `.cursor/rules`: conclusions written the day something broke, with the reason long gone. `import` reads those files, keeps the lines that actually state a rule, and hands them back for the part nobody wrote down.

```bash
intent import scan --from CLAUDE.md --project checkout   # read-only: candidates + duplicates
# edit the JSON: set "accept": true, then fill reason / conditions / exclusions
intent import apply --input import.json --expected-revision 12
```

`scan` writes nothing and flags candidates that already match an active judgment. `apply` rejects the whole batch if one accepted candidate has no reason or no exception — a bare conclusion is exactly what this store refuses to keep. Running the same file twice is idempotent.

**`intent init` says this for you.** Run it in a directory that already holds `AGENTS.md`, `CLAUDE.md`, `.cursorrules` or `.cursor/rules` and it prints the one command that scans them — a fresh store is useless on its own, and what you already have written down is the first thing worth reading.

Do not skip the reason because it is obvious today. In six months it will not be, and the rule will get applied where it never held.

## In CI: stop the PR that quietly reverts a settled call

The same store can gate a pull request. One step, no service, and it fails the job when the proposed line collides with a judgment you already recorded:

```yaml
- uses: leongaooo/intent-memory@v0
  with:
    root: .intent            # the store, committed; or "demo" to try it against the bundled one
    text: 订单列表每页 20 条  # or input: .github/proposal.json
    project: demo-orders
```

The step summary always shows a table — similarity, scope, the recorded judgment it hit. `fail-on: never` reports without failing; `next-action` and `candidates` are exposed as outputs so later steps can act. It reads the store and never writes it.

A repo that has not committed a store yet is not a failure: the step reports `no_store` and passes, so adding the gate to a fresh repo costs nothing. Use `fail-on: strict` if a missing store should fail instead.

`v0` is a moving pointer, moved by the release workflow on every tag. Pin `@v0.7.7` or a commit SHA where the check guards something you cannot re-review.

A deliberate collision is the fastest demo: `root: demo` plus `text: 订单列表每页 20 条，和系统默认保持一致` goes red against the demo's “50 per page” rule. Details and the honest limits: [docs/action.md](docs/action.md).

**Thirty seconds, no files to write:** [use the demo template](https://github.com/leongaooo/intent-memory-gate-demo) — your copy runs four jobs on its first commit: one red on a real collision, one green on a fresh line, one on the `@v0` pointer, and one on a repo with no store yet, which passes and says what is missing. [A run you can read](https://github.com/leongaooo/intent-memory-gate-demo/actions/runs/51747225627).

## Commands

| Command | What it answers |
|---|---|
| `brief` | What already applies to this task, within budget? |
| `show` | Why was this decided, by whom, with what evidence? |
| `assess` | Is this new input a duplicate, a variant, or a conflict? |
| `learn` | Commit a new judgment, atomically, under revision control |
| `import` | Which of my old `CLAUDE.md` rules can become judgments — and what is still missing? |
| `review` | Did this specific event actually get applied? |
| `outcome` | Did the reused judgment hold up in practice? |
| `assets` | Which verified modules / pitfalls / workflows are reusable? |

## Why not just use an existing memory layer

| | intent-memory | Mem0 | Zep | Letta | agent-decision-memory |
|---|---|---|---|---|---|
| Unit stored | judgment + reason + scope + exceptions | facts, preferences | temporal facts | agent-edited memory files | ADR records |
| Answers "why not X" | yes | no | partial | depends on what the agent wrote | yes |
| Explicit supersede chain | yes | partial (Dream, background) | yes (bi-temporal) | yes (git history) | yes |
| Acceptance evidence attached | yes | no | no | no | linked to tests |
| Runtime | local files, stdlib | service / vector store | graph DB | its own runtime | repo-local markdown |
| Network calls | none | yes | yes | yes | none |
| Ships A/B evaluation harness | yes | vendor benchmarks | vendor benchmarks | no | no |

This is a narrower tool than a memory platform, and deliberately so. If you need multi-tenant semantic recall over millions of documents, use Mem0 or Zep. If what keeps costing you is re-deciding settled questions, this is the layer those tools do not cover.

## Reproducible comparison

![intent-memory compared on reproducible dimensions](assets/comparison.svg)

Every number on the left of that figure is measured on this repository and regenerated by one command. The columns on the right are marked from each project's public documentation, not from a benchmark we ran against them.

**We compare coverage, not ranking.** Mem0, Zep, Letta and agent-decision-memory are more mature projects that solve adjacent problems better than this one does; the table exists to show where this tool does not belong, not to claim it wins. If anything there is wrong, open an issue and it gets fixed the same day.

We would rather learn from these projects than compete on a scoreboard — several of their design decisions are the reason this one is so narrow.

**[The three-arm test](BENCHMARK.md)** is the narrower question: with no memory, with a rules file, and with this tool, is the line that makes the right action possible actually in front of the agent? 18 synthetic cases, 6 of them controls, [one command](evals/memory_bench.py) rebuilds the table. A rules file that keeps every exception current matches the recall; it shows all 12 judgments per task, this tool shows 1.3.

## Evidence, not claims

The repository ships the harness, not a leaderboard number:

- `evals/paired_lab.py` — two fresh executors, one on an empty store and one on a synthetic learned store, same task inventory. Differences in task matching are recorded; they are **not** claimed as business value.
- `evals/independent_lab.py` — tasks revealed round by round, answers sealed, a separate executor handles the held-out work.
- `evals/simulation_lab.py` — 20 contract checks per seed: multi-round learning, correction, project isolation, budget, crash recovery, concurrent writers, negative controls for the judge, and an equal-length distractor control so a "0 → 5" recall delta cannot be a prompt-length effect.

The lab's own report carries a `claims` block listing what it can and cannot support (`improvement_over_cold: existence_only`, `agent_behavior: false`). Read that before reading the numbers: it is the boundary of the result, not a disclaimer.

Run them yourself:

```bash
python -X utf8 -m unittest discover -s evals -p "test_*.py" -v
```

The unit tests use no network or model calls.

## Add six tasks from your job

Most of the nine presets come from one person, which covers very few trades. Adding one for your job is a single file and two commands — format and the one sharp edge are in [CONTRIBUTING.md](CONTRIBUTING.md). [#2](https://github.com/leongaooo/intent-memory/issues/2) has a skeleton you can copy; three of them came in from outside: legal as PR #5, QA as PR #8, AI product intern as PR #10, all now cards on the picker, so #4 is where that thread was tracked.

Arguments about the shape belong in [Discussions](https://github.com/leongaooo/intent-memory/discussions) — the first thread is [the third state](https://github.com/leongaooo/intent-memory/discussions/6): a rule stored correctly, looked up correctly, and still wrong.

## Design commitments

- **Writes require explicit authorization.** Silence is not consent; a public clone starts read-only.
- **Append-only inbox.** Raw events are never overwritten; state is derived and revisioned.
- **Single writer.** Lock + revision check on every commit; a crashed lock must be cleared by a human who has verified no writer is alive.
- **No silent self-modification.** The tool never rewrites its own rules, the host's rules, or platform memory.
- **Portable by construction.** One directory, `data/` holds everything; delete `data/` and nothing is left behind.

## Limits

- Retrieval is keyword matching, not embeddings. Deterministic and free, but literal — a paraphrase that swaps the words on both sides still misses, and there is no synonym table to fix that.
- Single user, file-based. Not multi-tenant, not a service, not eventually consistent across machines.
- Nothing is captured automatically. The agent has to call `learn`; forgetting to call it means the judgment is lost.
- Documentation is Chinese-first; the English docs are a translation in progress.

**If this saves you one repeated explanation**, a star is how the next person searching for agent memory finds it.

## Ways in

Six steps, from three minutes to a patch — table in [CONTRIBUTING.md](CONTRIBUTING.md#六级台阶从零门槛到改代码):

1. **Paste one judgment** — the rule, why, and when it does not apply. No install, no code: [form](https://github.com/leongaooo/intent-memory/issues/new?template=judgment.yml).
2. **Run `intent check` on your machine** and paste the four lines: [#40](https://github.com/leongaooo/intent-memory/issues/40), reports merge into [`testing/reports/`](testing/README.md).
3. **Put the [judgment gate](docs/action.md) on your own repo** and show me one red run and one green one. `root: demo` works before you have a store.
4. **Write your trade's scenario** — 3 judgments, 5 tasks.
5. **Take a [good first issue](https://github.com/leongaooo/intent-memory/labels/good%20first%20issue)**.
6. **Patch the code or add a host.**

What actually happened each week, numbers included, is in [WEEKLY.md](WEEKLY.md). Outside reports merged so far: 2 (Ubuntu 24.04, Windows 11) — the Ubuntu one found a real exit-code bug, fixed in 0.7.3.

## People who sent patches

- **wilsonccccc** — the TensorBlock index badge (#9).
- **exitliqllm** — the QA preset (#8), including the reason its sixth task has to stay unpassed instead of being counted as passed.
- **chenxiaokeng666-prog** — the legal preset (#5), including a scope question about the same build number that changed how `exclusions` is written.

Both preset PRs had to be fixed up on merge. The fixes are in [CONTRIBUTING.md](CONTRIBUTING.md) so the next one lands cleaner.

## License

MIT. See [LICENSE](LICENSE).

Internal design notes and the full operating handbook: [docs/handbook.md](docs/handbook.md).


