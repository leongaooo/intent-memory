# Installing intent-memory for an agent

This file is for an agent (Cline, Claude Code, Cursor, Codex) setting this server up on a user's machine. Follow it in order. Every command below was run on Python 3.10–3.14 and needs no packages beyond the standard library.

## 1. Check Python

```bash
python3 --version
```

Needs 3.10 or newer. If `python3` is 3.9 or older, stop and ask the user which interpreter to use; there is no fallback for older versions.

## 2. Pick how to run it

**Option A — install the skill, skip MCP (preferred for hosts that read a skills directory)**

```bash
pip install intent-memory
intent install-skill
```

`install-skill` writes `SKILL.md`, `references/` and `templates/` to `~/.agents/skills/intent-memory`, or into `~/.claude/skills`, `~/.codex/skills` or `~/.cursor/skills` when those exist. Pass `--target <dir>` to choose. Never touches `data/`. If the host has no skills directory and no config file (for example clients that only accept a form in their settings UI), say so instead of pasting paths into a form.

**Option B — uv, MCP on stdio, nothing installed**

```bash
uvx intent-memory
```

This starts the MCP server on stdio. It is the whole server: five tools, no network calls, no API key.

**Option C — pip, when `uv` is unavailable**

```bash
pip install intent-memory
intent-memory
```

All server options expose the same server. `intent-mcp` is an alias.

## 3. Register it with the client

Only for clients that read a config file. Cline, in `cline_mcp_settings.json`:

```json
{
  "mcpServers": {
    "intent-memory": {
      "command": "uvx",
      "args": ["intent-memory"],
      "disabled": false,
      "autoApprove": ["memory_brief", "memory_show", "memory_check"]
    }
  }
}
```

With pip installed, replace `command`/`args` with `"command": "intent-memory"` and `"args": []`.

Register only the three read tools in `autoApprove`. `memory_learn` and `memory_withdraw` write to the store and need the user's words first, so they should stay manual.

## 4. Decide where the data lives

Default is `~/.intent-memory`. To use another directory, set `INTENT_HOME` in the server's environment, or pass `--root <dir>` in `args`.

One rule matters here: the data directory never selects which code runs. If the user points `INTENT_HOME` at a source checkout, the server still uses the CLI that came with the installed package. Don't try to "fix" that by copying files around.

## 5. Initialize and check

```bash
uvx --from intent-memory intent init
uvx --from intent-memory intent check
```

`check` prints the revision, the rule count and a `store_fingerprint`. Run the MCP tool `memory_check` and compare its fingerprint: same 16 hex characters means the CLI and the server read the same directory. Different means one of them points somewhere else — check `INTENT_HOME` and `--root` before initializing anything.

## 6. Turn writing on only with the user's consent

Writes are refused until the user agrees in their own words:

```bash
uvx --from intent-memory intent authorize --source "chat 2026-12-21" --quote "记下来，以后这个项目的对账任务不要超过 8 秒"
```

`--quote` must be something the user actually said. Do not invent it, do not paraphrase it. Turn writes off again with `intent authorize --off`.

## 7. What the agent should do at the start of work

Call `memory_brief` once before substantive work on a project that may have prior decisions. Pass the registered project id verbatim. If a rule looks relevant but you need the reason or the exception, call `memory_show` with the rule id and the same project. Don't guess ids from directory names.

## 8. Register the repo, then let the hook carry it

`memory_brief` only returns project rules for a project the store knows. Register the working copy once — `intent project` also needs writes turned on, so do it after step 6:

```bash
uvx --from intent-memory intent project --id my-repo --name "My repo" \
  --intent "what this checkout is for" --workspace /path/to/my-repo \
  --expected-revision <revision printed by check>
```

Then the session hook, which is the only piece that does not depend on the model remembering to call anything:

```bash
uvx --from intent-memory intent hook --cwd /path/to/my-repo
```

Read-only. It prints the project's judgments plus a few global ones, or nothing at all when the directory is unregistered, the store is missing, or the workspace mapping is ambiguous — and it always exits 0. Any host that runs a command at session start and injects stdout can run it. Skip the hook and the skill is advisory again; say so instead of promising it runs every session.

## Verifying the install worked

Run this first — it prints four rows (store / project / hook / skill) and one verdict, and the failing row carries the next command:

```bash
intent check --text
```

Exit code 0 means the store, the project for this directory, and the hook all pass. Exit code 1 means one of them does not; read that row instead of guessing.

Then, per tool:

- `memory_check` returns `ok: true` and a revision.
- `memory_brief` with no `project` returns global rules only, and an empty store returns an empty list rather than an error.
- `memory_learn` before authorization returns an error naming the `authorize` command. That error is the expected behavior, not a broken install.
- `intent hook --cwd <registered repo>` prints at least one line; `intent hook --cwd /tmp` prints nothing and exits 0.

## Uninstalling

The server keeps nothing outside the data directory. Delete that directory and the package; there is no service, no daemon, no database.

`uv tool uninstall intent-memory` or `pip uninstall intent-memory` removes the code. `rm -rf ~/.intent-memory` removes the judgments — ask first, this cannot be undone.
