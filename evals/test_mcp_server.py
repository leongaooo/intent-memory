"""MCP 面：五个工具、写入走同一条授权路径、写进去的下一问能查到。"""

from __future__ import annotations

import base64
import importlib.util
import json
import os
from pathlib import Path
from urllib.parse import unquote
import subprocess
import sys
import tempfile
import unittest


SKILL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_ROOT / "scripts"))

import intent  # noqa: E402


def load_mcp():
    spec = importlib.util.spec_from_file_location(
        "mcp_server", SKILL_ROOT / "scripts/mcp_server.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


mcp = load_mcp()


class McpConfigTest(unittest.TestCase):
    def setUp(self):
        self.root = SKILL_ROOT

    def test_cursor_block_is_pasteable(self):
        text = intent.render_mcp_config(self.root, "cursor", python=r"C:\Python313\python.exe")
        block = json.loads(text)
        entry = block["mcpServers"]["intent-memory"]
        self.assertEqual(entry["command"], r"C:\Python313\python.exe")
        self.assertTrue(entry["args"][-1].endswith("mcp_server.py"))
        self.assertTrue(Path(entry["args"][-1]).is_absolute())
        self.assertEqual(entry["env"]["INTENT_HOME"], str(self.root.resolve()))

    def test_vscode_uses_servers_key_and_codex_is_toml(self):
        self.assertIn("servers", json.loads(intent.render_mcp_config(self.root, "vscode", "python")))
        codex = intent.render_mcp_config(self.root, "codex", "python")
        self.assertIn("[mcp_servers.intent-memory]", codex)
        self.assertIn("args = [", codex)

    def test_install_links_carry_the_same_entry(self):
        """深链要带上和配置块同一个入口，点一下就能装，不用人手填路径。"""
        link = intent.install_link(self.root, "cursor", python=r"C:\Python313\python.exe")
        prefix = "cursor://anysphere.cursor-deeplink/mcp/install?name=intent-memory&config="
        self.assertTrue(link.startswith(prefix), link)
        config = json.loads(
            base64.b64decode(unquote(link[len(prefix):])).decode("utf-8")
        )
        self.assertEqual(config["command"], r"C:\Python313\python.exe")
        self.assertEqual(config["env"]["INTENT_HOME"], str(self.root.resolve()))
        self.assertTrue(Path(config["args"][-1]).is_absolute())

        vscode = intent.install_link(self.root, "vscode", python="python")
        payload = json.loads(unquote(vscode[len("vscode:mcp/install?"):]))
        self.assertEqual(payload["name"], "intent-memory")
        self.assertTrue(payload["args"][-1].endswith("mcp_server.py"))


class McpLearnTest(unittest.TestCase):
    def test_server_version_tracks_version_json(self):
        """serverInfo 里的版本号不能是手写常量——它曾经落后三个版本。"""
        expected = json.loads((SKILL_ROOT / "version.json").read_text(encoding="utf-8"))["version"]
        self.assertEqual(mcp.server_version(), expected)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        subprocess.run(
            [sys.executable, "-X", "utf8", str(SKILL_ROOT / "scripts/intent.py"),
             "--root", str(self.root), "init"],
            check=True, capture_output=True, text=True, encoding="utf-8",
        )

    def tearDown(self):
        self.tmp.cleanup()

    def authorize(self):
        (self.root / "data/authorization.json").write_text(
            json.dumps({"enabled": True, "source": "test", "quote": "自己写"}, ensure_ascii=False),
            encoding="utf-8",
        )

    def learn(self, **overrides):
        args = {
            "statement": "接口超时不能超过 8 秒",
            "reason": "超过 8 秒的请求会被网关先掐断，用户只看到报错。",
            "quote": "这个接口不许超过八秒。",
            "conditions": ["对外接口"],
            "exclusions": ["导出和批量任务"],
            "reference": "synthetic-fixture",
        }
        args.update(overrides)
        return mcp.learn_call(self.root, args)

    def test_check_identifies_store_even_when_revisions_match(self):
        other = self.root / "other"
        mcp.run_cli(other, ["init"])
        local = mcp.run_cli(self.root, ["check"])
        remote = json.loads(mcp.handle_call(self.root, "memory_check", {}))
        alternate = json.loads(mcp.handle_call(other, "memory_check", {}))
        self.assertEqual(local, remote)
        self.assertEqual(local["revision"], alternate["revision"])
        self.assertNotEqual(local["store_fingerprint"], alternate["store_fingerprint"])
        self.assertRegex(remote["store_fingerprint"], r"^[0-9a-f]{16}$")

    def register_project(self, project, intent, revision):
        mcp.run_cli(
            self.root,
            [
                "project",
                "--id",
                project,
                "--name",
                project.title(),
                "--intent",
                intent,
                "--expected-revision",
                str(revision),
            ],
        )

    def test_new_stdio_sessions_read_project_exceptions_over_utf8(self):
        self.authorize()
        self.register_project("checkout", "Online orders", 0)
        learned = self.learn(
            project="checkout",
            statement="在线下单接口超时不得超过 8 秒",
            exclusions=["夜间对账不受 8 秒限制"],
        )
        mcp.run_cli(self.root, ["authorize", "--off"])
        # A legacy pipe encoding must not corrupt non-ASCII MCP queries or replies.
        env = dict(os.environ, INTENT_HOME=str(self.root), PYTHONIOENCODING="ascii")
        for query in ("在线下单", "夜间对账"):
            with self.subTest(query=query):
                request = {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {
                        "name": "memory_brief",
                        "arguments": {"project": "checkout", "query": query},
                    },
                }
                process = subprocess.run(
                    [sys.executable, str(SKILL_ROOT / "scripts/mcp_server.py")],
                    input=json.dumps(request, ensure_ascii=False) + "\n",
                    env=env,
                    encoding="utf-8",
                    capture_output=True,
                    check=True,
                    timeout=15,
                )
                result = json.loads(process.stdout)["result"]
                self.assertFalse(result["isError"], result)
                (rule,) = json.loads(result["content"][0]["text"])["rules"]
                self.assertEqual(rule["id"], learned["event_id"])
                self.assertEqual(rule["exclusions"], ["夜间对账不受 8 秒限制"])

    def test_store_error_is_an_error_and_carries_the_cli_sentence_only(self):
        """CLI 的报错也走 stdout。别把它当成一次成功、也别把 `RuntimeError:` 带出去。"""
        with self.assertRaises(RuntimeError) as caught:
            mcp.run_cli(self.root, ["brief", "--query", "订单", "--project", "not-registered"])
        text = mcp.run_error_text(caught.exception)
        self.assertEqual(text, "Unknown project; confirm identity before consulting")
        self.assertNotIn("RuntimeError", text)

    def test_an_unusable_store_still_returns_its_report(self):
        """`check` 在"不可用"时也退 1，但打的是报告本体——那份要照常交给客户端。"""
        report = mcp.run_cli(self.root, ["check"])
        self.assertIn("integration", report)
        self.assertIn("verdict", report["integration"])

    def test_unknown_tool_name_gets_a_protocol_error_not_a_key_error(self):
        request = {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {"name": "intent_brief", "arguments": {"query": "订单"}},
        }
        process = subprocess.run(
            [sys.executable, str(SKILL_ROOT / "scripts/mcp_server.py")],
            input=json.dumps(request, ensure_ascii=False) + "\n",
            env=dict(os.environ, INTENT_HOME=str(self.root), PYTHONIOENCODING="utf-8"),
            encoding="utf-8",
            capture_output=True,
            check=True,
            timeout=15,
        )
        reply_doc = json.loads(process.stdout)
        self.assertEqual(reply_doc["error"]["code"], -32602)
        self.assertIn("unknown tool: intent_brief", reply_doc["error"]["message"])
        self.assertIn("memory_brief", reply_doc["error"]["message"], "得把真的工具名列出来")
        self.assertNotIn("KeyError", process.stdout)

    def test_a_store_error_reaches_the_client_as_iserror(self):
        request = {
            "jsonrpc": "2.0",
            "id": 8,
            "method": "tools/call",
            "params": {
                "name": "memory_brief",
                "arguments": {"query": "订单", "project": "not-registered"},
            },
        }
        process = subprocess.run(
            [sys.executable, str(SKILL_ROOT / "scripts/mcp_server.py")],
            input=json.dumps(request, ensure_ascii=False) + "\n",
            env=dict(os.environ, INTENT_HOME=str(self.root), PYTHONIOENCODING="utf-8"),
            encoding="utf-8",
            capture_output=True,
            check=True,
            timeout=15,
        )
        result = json.loads(process.stdout)["result"]
        self.assertTrue(result["isError"], "error 载荷不能报成一次成功")
        text = result["content"][0]["text"]
        # CLI 的原话仍是第一行（客户端按它判断「项目没登记」），后面才补「该用哪个 id」。
        self.assertTrue(
            text.startswith("Unknown project; confirm identity before consulting"), text
        )
        self.assertIn("库里还没有登记项目", text)

    def test_tools_list_carries_a_write_tool(self):
        names = [tool["name"] for tool in mcp.TOOLS]
        self.assertEqual(
            names,
            ["memory_brief", "memory_show", "memory_check", "memory_learn", "memory_withdraw"],
        )

    def test_learn_is_refused_until_writes_are_enabled(self):
        """CLI 侧已改说中文；MCP 这边要额外说清「授权只能在终端做」。"""
        with self.assertRaises(RuntimeError) as caught:
            self.learn()
        text = str(caught.exception)
        self.assertIn("写入还是关着的", text)
        self.assertIn("终端", text)
        self.assertIn("--quote", text)

    def test_learn_then_brief_finds_the_rule_it_just_wrote(self):
        self.authorize()
        result = self.learn()
        self.assertFalse(result["already_applied"])
        brief = mcp.run_cli(
            self.root, ["brief", "--query", "接口 超时 时间"]
        )
        statements = [rule["statement"] for rule in brief["rules"]]
        self.assertIn("接口超时不能超过 8 秒", statements)
        rule = next(r for r in brief["rules"] if r["statement"] == "接口超时不能超过 8 秒")
        self.assertEqual(rule["exclusions"], ["导出和批量任务"])

    def test_same_words_twice_reuses_the_event(self):
        self.authorize()
        first = self.learn()
        second = self.learn()
        self.assertTrue(second["already_applied"])
        self.assertEqual(first["event_id"], second["event_id"])

    def withdraw(self, **overrides):
        args = {
            "target": "",
            "reason": "换成异步重试，超时不再在这条链路上判断。",
            "quote": "超时那套规则废了，改成异步重试。",
            "reference": "synthetic-fixture",
        }
        args.update(overrides)
        return mcp.withdraw_call(self.root, args)

    def test_withdraw_retires_the_rule_and_keeps_the_history(self):
        self.authorize()
        learned = self.learn()
        target = learned["event_id"]
        result = self.withdraw(target=target)
        self.assertFalse(result["already_applied"])
        brief = mcp.run_cli(self.root, ["brief", "--query", "接口 超时 时间"])
        self.assertEqual(brief["rules"], [])
        shown = mcp.run_cli(self.root, ["show", "--id", target])
        (retired,) = shown["items"]
        self.assertEqual(retired["status"], "withdrawn")
        self.assertEqual(retired["closed_by_event"], result["event_id"])

    def test_project_history_survives_replacements_and_final_withdrawal(self):
        self.authorize()
        self.register_project("checkout", "Online orders", 0)
        self.register_project("unrelated", "Scope control", 1)

        def save_version(seconds, reason, previous=None):
            statement = f"在线下单最多等 {seconds} 秒"
            return self.learn(
                project="checkout",
                statement=statement,
                reason=reason,
                quote=f"{statement}，夜间对账另算。",
                reference=f"synthetic-checkout-{seconds}",
                conditions=["在线下单"],
                exclusions=["夜间对账"],
                supersedes=previous,
            )["event_id"]

        def show(event_id, project="checkout"):
            arguments = {"project": project, "id": event_id}
            response = mcp.handle_call(self.root, "memory_show", arguments)
            (item,) = json.loads(response)["items"]
            return item

        original_id = save_version(15, "为支付网关的慢响应留出时间")
        middle_id = save_version(10, "缩短等待时间", original_id)
        current_id = save_version(8, "避免重复下单", middle_id)

        # A phrase unique to a retired version cannot locate it via active rules.
        project_brief = ["brief", "--project", "checkout"]
        missed = mcp.run_cli(self.root, [*project_brief, "--query", "支付网关"])
        self.assertEqual(missed["rules"], [])
        broad = mcp.run_cli(self.root, project_brief)
        arguments = {"project": "checkout", "query": ""}
        self.assertEqual(
            json.loads(mcp.handle_call(self.root, "memory_brief", arguments)), broad
        )
        (card,) = broad["rules"]
        self.assertEqual(card["id"], current_id)
        self.assertEqual(card["exclusions"], ["夜间对账"])

        current = show(card["id"])
        middle = show(current["supersedes"])
        original = show(middle["supersedes"])
        self.assertEqual(current["status"], "active")
        self.assertEqual(current["reason"], "避免重复下单")
        self.assertEqual(original["source"]["reference"], "synthetic-checkout-15")
        self.assertEqual(original["reason"], "为支付网关的慢响应留出时间")
        self.assertEqual(
            original["source"]["quote"], "在线下单最多等 15 秒，夜间对账另算。"
        )
        for record, successor in ((original, middle_id), (middle, current_id)):
            self.assertEqual(record["status"], "superseded")
            self.assertEqual(record["superseded_by"], successor)

        # Withdrawing the last version must not reactivate either predecessor.
        quote = "改为异步重试，取消在线下单的等待上限。"
        withdrawal = self.withdraw(target=current_id, quote=quote)
        mcp.run_cli(self.root, ["authorize", "--off"])
        self.assertEqual(mcp.run_cli(self.root, project_brief)["rules"], [])
        retired = show(current_id)
        self.assertEqual(retired["status"], "withdrawn")
        self.assertNotIn("superseded_by", retired)
        event = show(retired["closed_by_event"])
        self.assertEqual(event["operation"], "withdraw")
        self.assertEqual(event["target"], current_id)
        self.assertEqual(event["source"]["quote"], quote)
        for event_id in (original_id, middle_id, current_id, withdrawal["event_id"]):
            with self.subTest(event_id=event_id):
                with self.assertRaisesRegex(RuntimeError, "属于项目「checkout」"):
                    show(event_id, project="unrelated")

    def test_withdraw_refuses_unknown_target_and_missing_quote(self):
        self.authorize()
        with self.assertRaises(ValueError) as caught:
            self.withdraw(target="e-does-not-exist")
        text = str(caught.exception)
        self.assertIn("没有这个判断：e-does-not-exist", text)
        self.assertNotIn("No judgment with id", text)
        learned = self.learn()
        with self.assertRaises(ValueError) as caught:
            mcp.withdraw_call(
                self.root,
                {"target": learned["event_id"], "reason": "改主意了", "quote": "  "},
            )
        text = str(caught.exception)
        self.assertIn("memory_withdraw 要 target、reason、quote", text)
        self.assertIn("现在缺 quote", text)

    def test_the_mcp_errors_name_which_field_is_missing(self):
        """缺参时说缺哪一样：原话把三样一起念，客户端不知道自己已经给了 target。"""
        self.authorize()
        with self.assertRaises(ValueError) as caught:
            mcp.learn_call(self.root, {"statement": "金额用分"})
        text = str(caught.exception)
        self.assertIn("memory_learn 要 statement、reason、quote 这三样", text)
        self.assertIn("现在缺 reason、quote", text)
        self.assertNotIn("needs statement", text)

        with self.assertRaises(ValueError) as caught:
            mcp.withdraw_call(self.root, {"reason": "改主意了", "quote": "算了"})
        text = str(caught.exception)
        self.assertIn("现在缺 target", text)
        self.assertNotIn("needs target", text)

        with self.assertRaises(ValueError) as caught:
            mcp.current_revision(self.root / "no-such-store")
        text = str(caught.exception)
        self.assertIn("这个库还没建", text)
        self.assertIn("intent init", text)
        self.assertNotIn("Store is not initialized", text)

    def test_show_without_an_id_says_what_to_pass(self):
        self.authorize()
        with self.assertRaises(ValueError) as caught:
            mcp.handle_call(self.root, "memory_show", {})
        text = str(caught.exception)
        self.assertIn("memory_show 至少要一个 id", text)
        self.assertIn("memory_brief", text)
        self.assertNotIn("needs at least one id", text)

    def test_the_project_name_gets_the_real_id_in_the_same_error(self):
        """模型常把用户嘴里的项目名当 id 发过来：那句英文之后得给出真 id。"""
        self.authorize()
        mcp.run_cli(
            self.root,
            ["project", "--id", "orders", "--name", "订单后台", "--intent", "订单后台的规矩"],
        )
        with self.assertRaises(RuntimeError) as caught:
            mcp.handle_call(
                self.root, "memory_brief", {"query": "列表 条数", "project": "订单后台"}
            )
        text = mcp.run_error_text(caught.exception)
        self.assertTrue(text.startswith("Unknown project"), text)
        self.assertIn("「订单后台」是项目名，id 是 orders；改用 project=orders", text)

        with self.assertRaises(RuntimeError) as caught:
            mcp.handle_call(
                self.root,
                "memory_learn",
                {"statement": "金额用分", "reason": "避免浮点", "quote": "用分", "project": "nope"},
            )
        text = mcp.run_error_text(caught.exception)
        self.assertIn("登记过的是：orders（订单后台）", text)

    def test_show_that_misses_an_id_says_where_to_find_one(self):
        self.authorize()
        with self.assertRaises(RuntimeError) as caught:
            mcp.handle_call(self.root, "memory_show", {"id": "e-nope"})
        text = mcp.run_error_text(caught.exception)
        self.assertIn("e-nope", text)
        self.assertIn("先 memory_brief", text)
        self.assertEqual(text.count("memory_brief"), 1, text)
        self.assertNotIn("intent brief", text, "MCP 客户端照抄 CLI 命令调不动")
        self.assertNotIn("--project", text)

    def test_show_that_needs_a_project_speaks_the_mcp_argument(self):
        self.authorize()
        self.register_project("orders", "Order desk", 0)
        rule_id = self.learn(project="orders")["event_id"]
        with self.assertRaises(RuntimeError) as caught:
            mcp.handle_call(self.root, "memory_show", {"id": rule_id})
        text = mcp.run_error_text(caught.exception)
        self.assertIn("project=orders", text)
        self.assertNotIn("--project", text, "参数名要按 MCP 的写法说")

    def test_project_scope_needs_a_registered_project(self):
        self.authorize()
        with self.assertRaises(RuntimeError) as caught:
            self.learn(project="nowhere")
        self.assertIn("Register the project", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
