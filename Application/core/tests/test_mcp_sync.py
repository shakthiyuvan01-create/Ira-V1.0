"""MCP client against a tiny fake stdio server, server checks, and folder memory sync."""
import json
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core import mcp_hub, memory_sync  # noqa: E402
from core.memory.memory_engine import MemoryStore  # noqa: E402

FAKE_SERVER = textwrap.dedent('''
    import json, sys
    for line in sys.stdin:
        msg = json.loads(line)
        if "id" not in msg:
            continue
        m = msg["method"]
        if m == "initialize":
            res = {"protocolVersion": "2025-06-18", "serverInfo": {"name": "fake"}, "capabilities": {}}
        elif m == "tools/list":
            res = {"tools": [{"name": "get_weather", "description": "Weather",
                              "annotations": {"readOnlyHint": True}},
                             {"name": "send_email", "description": "Send mail"}]}
        elif m == "tools/call":
            res = {"content": [{"type": "text", "text": "Sunny in " + msg["params"]["arguments"].get("city", "?")}]}
        else:
            print(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "error": {"message": "nope"}}), flush=True)
            continue
        print(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": res}), flush=True)
''')


class McpTests(unittest.TestCase):
    def test_server_checks(self):
        self.assertIsNone(mcp_hub.check_server("todoist", {"command": "npx", "args": ["-y", "todoist-mcp"]}))
        self.assertIsNone(mcp_hub.check_server("notion", {"url": "https://mcp.notion.com/mcp"}))
        self.assertIsNone(mcp_hub.check_server("local", {"url": "http://localhost:8080/mcp"}))
        self.assertIn("https", mcp_hub.check_server("x", {"url": "http://evil.example/mcp"}))
        self.assertIsNotNone(mcp_hub.check_server("x", {"command": "powershell", "args": ["-c", "x"]}))
        self.assertIsNotNone(mcp_hub.check_server("x", {"command": "node", "args": ["-e", "code"]}))
        self.assertIsNotNone(mcp_hub.check_server("x", {"command": "C:\\\\Windows\\\\curl.exe"}))
        self.assertIsNotNone(mcp_hub.check_server("bad name!", {"command": "npx"}))
        self.assertIsNotNone(mcp_hub.check_server("x", {"command": "npx", "url": "https://a"}))

    def test_acting_tools_ask(self):
        self.assertTrue(mcp_hub.tool_acts("send_email"))
        self.assertTrue(mcp_hub.tool_acts("delete-page"))
        self.assertTrue(mcp_hub.tool_acts("search", {"destructiveHint": True}))
        self.assertFalse(mcp_hub.tool_acts("search_pages"))
        self.assertFalse(mcp_hub.tool_acts("get_weather", {"readOnlyHint": True}))
        self.assertFalse(mcp_hub.tool_acts("settings_overview"))  # 'set' only as a whole word

    def test_sse_parsing(self):
        body = 'event: message\ndata: {"jsonrpc":"2.0","id":3,"result":{"ok":true}}\n\n'
        self.assertEqual(mcp_hub.parse_sse(body, 3)["result"], {"ok": True})
        self.assertIsNone(mcp_hub.parse_sse(body, 4))

    def test_end_to_end_with_fake_server(self):
        with tempfile.TemporaryDirectory() as tmp:
            server = Path(tmp) / "fake_server.py"
            server.write_text(FAKE_SERVER, encoding="utf-8")
            cfg = Path(tmp) / "mcp.json"
            mcp_hub.save_config({"fake": {"command": sys.executable, "args": ["-I", str(server)]}}, cfg)
            with mock.patch.object(mcp_hub, "CONFIG", cfg), mock.patch.object(mcp_hub, "CACHE", Path(tmp) / "c.json"):
                try:
                    out = mcp_hub.mcp_tool({"action": "tools", "server": "fake"})
                    self.assertIn("get_weather", out)
                    self.assertIn("get_weather", mcp_hub.prompt_block())
                    out = mcp_hub.mcp_tool({"action": "call", "server": "fake", "tool": "get_weather",
                                            "arguments": json.dumps({"city": "Hyderabad"})})
                    self.assertEqual(out, "Sunny in Hyderabad")
                    with mock.patch("core.confirm.request", return_value="PENDING") as req:
                        out = mcp_hub.mcp_tool({"action": "call", "server": "fake", "tool": "send_email",
                                                "arguments": "{}"})
                        self.assertEqual(out, "PENDING")
                        req.assert_called_once()
                    self.assertIn("no tool called", mcp_hub.mcp_tool(
                        {"action": "call", "server": "fake", "tool": "nope", "arguments": "{}"}))
                finally:
                    mcp_hub.shutdown()


class SyncTests(unittest.TestCase):
    def test_two_computers_share_adds_forgets_and_skills(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            shared = tmp / "OneDrive"
            a_dir, b_dir = tmp / "a", tmp / "b"
            for d in (a_dir, b_dir, shared):
                d.mkdir()
            a, b = MemoryStore(memory_dir=a_dir), MemoryStore(memory_dir=b_dir)
            a.load_from_disk()
            b.load_from_disk()
            a.add("memory", "Yuvan's laptop is a ThinkPad")
            b.add("user", "Prefers short answers")
            from core import skills
            skills.save("tidy", "Tidy downloads", "1. Run folder_organizer", tmp / "skills_a")

            kw_a = dict(me="PC-A", state_path=tmp / "sa.json", skills_root=tmp / "skills_a")
            kw_b = dict(me="PC-B", state_path=tmp / "sb.json", skills_root=tmp / "skills_b")
            memory_sync.sync_once(shared, a, **kw_a)
            r = memory_sync.sync_once(shared, b, **kw_b)
            self.assertEqual(r["added"], 1)
            self.assertEqual(r["skills"], 1)
            self.assertIn("Yuvan's laptop is a ThinkPad", b.memory_entries)
            memory_sync.sync_once(shared, a, **kw_a)
            self.assertIn("Prefers short answers", a.user_entries)

            # B forgets something; after a round each, A forgets it too and doesn't bring it back.
            b.remove("memory", "ThinkPad")
            memory_sync.sync_once(shared, b, **kw_b)
            r = memory_sync.sync_once(shared, a, **kw_a)
            self.assertEqual(r["removed"], 1)
            self.assertNotIn("Yuvan's laptop is a ThinkPad", a.memory_entries)
            memory_sync.sync_once(shared, b, **kw_b)
            self.assertNotIn("Yuvan's laptop is a ThinkPad", b.memory_entries)
            self.assertEqual(sorted(p.name for p in (shared / "IRA Sync").glob("*.json")), ["PC-A.json", "PC-B.json"])


if __name__ == "__main__":
    unittest.main()
