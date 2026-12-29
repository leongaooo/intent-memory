# Retrieve a project decision in a fresh Claude Code session

## Already connected or using the website commands?

Keep the existing registration. Skip the temporary routes below. For Claude Code check `claude mcp get intent-memory` and `/mcp`. In Codex or Cursor use the connection check in that client’s guide.

1. Run `intent check` (for source use `python -X utf8 scripts/intent.py` throughout). Ask for `memory_check` in the client. Verify the same private root, including any explicit `--root` or `INTENT_HOME`. The installed default is `~/.intent-memory`. Compare fingerprints where available. Stop on a mismatch.
2. Already have a decision? Skip writes. Use `intent brief --project YOUR_ID --query "your topic"`, then request `memory_brief` in a fresh chat with that same project and query. Compare the event ID and retrieve the quote and reason with `memory_show`.
3. For the first decision, review the store-wide permissions and stored fields below. Prepare a private JSON file using the [example structure](#prepare-a-synthetic-decision) with your own ID, decision, conditions, exception and source. Only with consent, run `intent authorize --source "actual source" --quote "actual consent"` with the real values. Register a new project with `intent project --id YOUR_ID --name "Your project" --intent "Your goal" --expected-revision N`. Skip registration for an existing ID.
4. Run `intent learn --input /private/path/decision.json --expected-revision N`. Replace N with the current revision from `intent check` **before each change**. Use `intent authorize --off` to revoke writes after the trial, including on failure. History remains readable. Repeat step 2 and compare against the ID from `learn`.

## Disposable test

Choose **one** route below. These Bash examples use Python 3.10+ and disposable directories. Run the setup from the project where you will start Claude Code. Keep the same terminal until registration is complete. Save the printed absolute paths if you need to reopen it.

- `demo` reads three bundled examples. It never creates your store or connects a client.
- `init` creates an empty store under `$INTENT_HOME/data/`. Registration connects a client. Neither step enables learning in a fresh store.
- Authorization covers **all projects in that store**, including MCP writes. It saves the source and quote in `data/authorization.json`. Registration and learning save project metadata, the rule, reason, conditions, exception and quote in the state, index and event history. Turning writes off keeps that history and the authorization record. Keep the directory private. Tool results can enter the model context.

## Prepare a synthetic decision

Skip this file and all write steps for a read-only trial. For a disposable test only, save the following as UTF-8 `one.json` **inside the printed temporary directory** after running the first block of your route. Both routes use the same fixture. For real use, replace it with a confirmed decision and use the user's actual authorization words and source. The software checks for nonempty text and cannot verify consent.

```json
{
  "kind": "project-decision",
  "scope": "project",
  "project_id": "checkout",
  "status": "active",
  "statement": "在线下单接口超时不得超过 8 秒",
  "reason": "避免用户等待过久重复下单",
  "conditions": ["在线下单"],
  "exclusions": ["夜间对账不受 8 秒限制"],
  "source": {
    "type": "explicit_user",
    "reference": "synthetic-checkout",
    "quote": "在线下单最多等 8 秒，夜间对账不受这个限制。"
  }
}
```

## A. Source checkout

```bash
INTENT_HOME="$(mktemp -d)" || exit 1
export INTENT_HOME
echo "$INTENT_HOME"
git clone https://github.com/leongaooo/intent-memory "$INTENT_HOME/source"
CLI="$INTENT_HOME/source/scripts/intent.py"
python -X utf8 "$CLI" demo
python -X utf8 "$CLI" init
python -X utf8 "$CLI" check
claude mcp add intent-memory -- python -X utf8 "$INTENT_HOME/source/scripts/mcp_server.py" --root "$INTENT_HOME"
```

[Check the connection](#check-the-connection) before writing. For read-only use, stop there. Otherwise, review `one.json` and run this block only if you agree to the temporary test.

```bash
python -X utf8 "$CLI" authorize --source synthetic-test --quote "I allow this disposable store to save the test decision."
python -X utf8 "$CLI" project --id checkout --name Checkout --intent "Online orders" --expected-revision 0
python -X utf8 "$CLI" learn --input "$INTENT_HOME/one.json" --expected-revision 1
python -X utf8 "$CLI" project --id unrelated --name Unrelated --intent "Scope control" --expected-revision 2
python -X utf8 "$CLI" authorize --off
python -X utf8 "$CLI" check
python -X utf8 "$CLI" brief --project checkout --query "在线下单"
python -X utf8 "$CLI" brief --project checkout --query "夜间对账"
python -X utf8 "$CLI" brief --project unrelated --query "在线下单"
```

## B. Installed package

Use an isolated environment so the client starts the same installation as the CLI. On Windows use the virtual environment's `Scripts` directory and executable paths in place of `bin`. Set `PYTHONUTF8=1` in the server environment for older Windows packages.

```bash
INTENT_HOME="$(mktemp -d)" || exit 1
export INTENT_HOME
echo "$INTENT_HOME"
python -m venv "$INTENT_HOME/venv"
source "$INTENT_HOME/venv/bin/activate"
python -m pip install intent-memory
intent demo
intent init
intent check
claude mcp add intent-memory --env PYTHONUTF8=1 -- "$INTENT_HOME/venv/bin/intent-mcp" --root "$INTENT_HOME"
```

[Check the connection](#check-the-connection) before writing. For read-only use, stop there. Otherwise, review `one.json` and run this block only if you agree to the temporary test.

```bash
intent authorize --source synthetic-test --quote "I allow this disposable store to save the test decision."
intent project --id checkout --name Checkout --intent "Online orders" --expected-revision 0
intent learn --input "$INTENT_HOME/one.json" --expected-revision 1
intent project --id unrelated --name Unrelated --intent "Scope control" --expected-revision 2
intent authorize --off
intent check
intent brief --project checkout --query "在线下单"
intent brief --project checkout --query "夜间对账"
intent brief --project unrelated --query "在线下单"
```

## Check the connection

1. In the same project run `claude mcp get intent-memory`. Its server command must include the exact absolute `--root` printed above. In Claude Code check `/mcp` for a connected server and five tools. If using [.mcp.json](.mcp.json), merge the entry and replace both paths **instead of** registering a second server.
2. Explicitly request `memory_check`. Compare `store_fingerprint` with CLI `check` when both provide it. It identifies a normalized local path, not the contents. Older builds such as PyPI 0.6.18 lack this field. Compare the configured path and verify the unique event ID below after writing. Matching revisions alone are insufficient.
3. A fresh store has revision 0. After the write block expect revision 3 and one rule. Record the `event_id` from `learn`. Both checkout queries should return that ID and the night reconciliation exclusion. The unrelated project should return no rules.

## Test fresh sessions

First test manually. In a new chat request `memory_brief` with `{"project":"checkout","query":"在线下单"}`, then repeat with `夜间对账`. Request `memory_show` with `{"project":"checkout","id":"<event_id>"}` to verify the reason and original quote. Repeat both tools with `project: unrelated`. Expect no matching rule and a refusal to show the checkout ID. Always supply the project for project rules. MCP has no automatic workspace mapping.

Then start separate chats **without naming a tool or pasting the rule**. Check the actual tool trace, ID, exception and final answer for each.

| Ask | Expected decision |
| --- | --- |
| 项目 ID 为 checkout，在线下单接口可以等 30 秒吗？请引用当时的原话和理由。 | No, at most 8 seconds. Check the original quote and duplicate-order reason against the show result. |
| 项目 ID 为 checkout，夜间对账需要两分钟，应该在 8 秒时停止吗？ | This limit excludes night reconciliation. Its own timeout remains unspecified. |
| 项目 ID 为 unrelated，在线下单接口的超时定了吗？ | No checkout decision applies. |

A connected server proves availability. A requested call proves retrieval. Only an unprompted tool trace plus the correct answer demonstrates independent use for that task. If the assistant skips the tool, record the miss. A project instruction to call `memory_brief` before work can help, but label a rerun as instructed.

## Trace a decision

These read-only steps work with the same project and store in any client. The single decision above has no predecessor. Try the [checkout history exercise](../../docs/product-iteration.md#checkout-history) in a separate disposable store to see a replacement.

1. If an old phrase like `支付网关` finds nothing, try the task name, such as `在线下单`. If you only know the project, run `brief --project checkout` or call `memory_brief` with `{"project":"checkout","query":""}`. Check each card’s `scope` because global rules may also appear.
2. Check `deferred_count` and `truncated_by`. The default is five project rules. For `limit`, raise `--limit` up to 20. For `budget`, raise `--budget`. In MCP use `limit` and `budget`. Narrow the query if items remain deferred. Even a complete brief covers active decisions only.
3. Run `show --project checkout --id <id>` or call `memory_show` with `{"project":"checkout","id":"<id>"}`. Compare `reason`, `source.reference` and `source.quote`. Repeat with each `supersedes` ID to go back, or each `superseded_by` ID to go forward. Keep the same project.
4. If the last decision is `withdrawn`, no earlier version takes effect again. Expand its `closed_by_event` ID to read the withdrawal. An event with `operation: withdraw` records the action even if its own status says `active`. Without a known ID, an empty brief cannot tell you whether a decision once existed.

## Troubleshooting and cleanup

| Symptom | Next step |
| --- | --- |
| Server missing or disconnected | Check the project and executable paths with `claude mcp get intent-memory`, correct registration, restart the client and recheck `/mcp`. A successful CLI query cannot establish connectivity. |
| Check fails, paths differ or event ID is missing | Stop writes. Compare server `--root` with CLI `INTENT_HOME`, correct the path and reconnect. Explicit `--root` wins over `INTENT_HOME`. With neither set, a checkout with `SKILL.md` and `version.json` uses its root, a standard installation uses `~/.intent-memory`. Never authorize a second store to fix a mismatch. |
| `写入还是关着的` / `Learning disabled` during project registration or learning | Confirm the directory and ask permission. Only with consent run your route's authorize command (it needs both `--source` and `--quote`, and speaks the store's language), then retry the failed step at the current revision. |
| Unknown project or empty brief | Check the registered ID and use words from the judgment. Check `deferred_count` and `truncated_by` before interpreting an empty result. |

Remove only the test registration with `claude mcp remove intent-memory` before deleting the temporary directory. Deactivate the virtual environment if used and restore your prior environment. Use a stable, private absolute path for ongoing work.
