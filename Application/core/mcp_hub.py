"""
core/mcp_hub.py — connect IRA to any MCP server (Notion, GitHub, Todoist, your own…).

MCP servers are listed in Application/Data/mcp.json, in the same shape Claude
Desktop and other apps use, so a block can be pasted straight in:

    {"mcpServers": {
        "todoist": {"command": "npx", "args": ["-y", "@abhiz123/todoist-mcp-server"],
                    "env": {"TODOIST_API_TOKEN": "…"}},
        "notion":  {"url": "https://mcp.notion.com/mcp",
                    "headers": {"Authorization": "Bearer …"}}
    }}

One voice tool, `mcp`, lists servers and their tools and calls a tool.
Servers start on first use and stay up for the session. The client below
speaks MCP's JSON-RPC over stdio (one JSON message per line) and over
"streamable HTTP" (POST, JSON or SSE answers) with no extra packages.

Safety (core/safety.py):
  * adding a server runs a program, so it waits for the HUD's CONFIRM, and
    servers whose command is a shell, curl/wget, sudo or inline code are
    refused outright;
  * a tool whose name sounds like it acts on the world (send, delete, create,
    pay, post…) asks on the HUD before it runs; read-only tools run at once.

Idea credit: Claude-compatible mcp.json connections with ask-before-acting
tools follow Jarvis by Eric Tech (github.com/EricTechPro/jarvis), based on
Roamies by Ken Kai. Independent Python implementation; no code was copied.
"""

from __future__ import annotations

import itertools
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Optional

APP_DIR = Path(__file__).resolve().parents[1]
CONFIG = APP_DIR / "Data" / "mcp.json"
CACHE = APP_DIR / "Data" / "mcp_tools_cache.json"
PROTOCOL = "2025-06-18"
TIMEOUT = 45.0

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$", re.I)
_NO_RUN = {"powershell", "pwsh", "cmd", "sh", "bash", "zsh", "wsl", "curl", "wget", "sudo", "runas", "su",
           "eval", "exec", "start", "explorer", "mshta", "rundll32", "regsvr32", "certutil", "bitsadmin",
           "cscript", "wscript", "osascript"}
_INLINE = {"-c", "-e", "--eval", "-p", "--print", "-command", "-encodedcommand", "/c", "/k"}
_ACTS = re.compile(r"(^|[_\-.\s])(send|delete|remove|create|add|write|update|edit|post|publish|pay|purchase|buy|"
                   r"transfer|move|rename|archive|close|merge|push|commit|invite|share|upload|book|cancel|"
                   r"set|run|exec|execute|deploy|reply|comment|complete|assign)([_\-.\s]|$)", re.I)


# ── config ───────────────────────────────────────────────────────────────
def load_config(path: Optional[Path] = None) -> dict:
    path = path or CONFIG
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    servers = data.get("mcpServers") if isinstance(data, dict) else None
    return servers if isinstance(servers, dict) else {}


def save_config(servers: dict, path: Optional[Path] = None) -> None:
    path = path or CONFIG
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"mcpServers": servers}, indent=2), encoding="utf-8")


def check_server(name: str, spec: dict) -> Optional[str]:
    """Why this server can't be added, or None."""
    if not NAME_RE.match(str(name or "")):
        return "Server names are letters, numbers, - and _ (up to 32)."
    if not isinstance(spec, dict):
        return "The server entry must be an object."
    url, command = spec.get("url"), spec.get("command")
    if bool(url) == bool(command):
        return "Give either a command or a url."
    if url:
        from core.safety import check_url
        u = str(url)
        if u.startswith("http://") and not re.match(r"^http://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?/", u):
            return "Remote servers must use https."
        if check_url(u).blocked:
            return "That address isn't allowed."
        return None
    prog = re.split(r"[\\/]", str(command))[-1].lower().removesuffix(".exe").removesuffix(".cmd").removesuffix(".bat")
    if prog in _NO_RUN:
        return f"I won't start a server through {prog}: it could run anything."
    args = [str(a).lower() for a in spec.get("args") or []]
    if any(a in _INLINE for a in args):
        return "That server runs inline code, which I won't start."
    return None


def tool_acts(name: str, annotations: Optional[dict] = None) -> bool:
    """Does calling this tool change something? Names win over the server's own hints."""
    if _ACTS.search(str(name or "")):
        return True
    ann = annotations or {}
    if ann.get("readOnlyHint") is True and not ann.get("destructiveHint"):
        return False
    return bool(ann.get("destructiveHint")) or ann.get("readOnlyHint") is False


# ── transports ───────────────────────────────────────────────────────────
class _Stdio:
    def __init__(self, spec: dict):
        cmd = [str(spec["command"])] + [str(a) for a in spec.get("args") or []]
        exe = shutil.which(cmd[0]) or cmd[0]
        env = {**os.environ, **{str(k): str(v) for k, v in (spec.get("env") or {}).items()}}
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        self.proc = subprocess.Popen([exe] + cmd[1:], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, env=env, cwd=spec.get("cwd") or None,
                                     creationflags=flags, text=True, encoding="utf-8", bufsize=1)
        self._q: "queue.Queue[dict]" = queue.Queue()
        threading.Thread(target=self._read, daemon=True, name="mcp-stdio").start()

    def _read(self):
        for line in self.proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                self._q.put(json.loads(line))
            except ValueError:
                continue

    def send(self, msg: dict) -> None:
        self.proc.stdin.write(json.dumps(msg) + "\n")
        self.proc.stdin.flush()

    def request(self, msg: dict, timeout: float) -> dict:
        self.send(msg)
        end = time.monotonic() + timeout
        while True:
            left = end - time.monotonic()
            if left <= 0:
                raise TimeoutError("the server didn't answer in time")
            if self.proc.poll() is not None and self._q.empty():
                raise RuntimeError("the server stopped")
            try:
                reply = self._q.get(timeout=min(left, 0.5))
            except queue.Empty:
                continue
            if reply.get("id") == msg["id"]:
                return reply

    def close(self):
        try:
            self.proc.terminate()
        except Exception:
            pass


def parse_sse(text: str, want_id) -> Optional[dict]:
    for block in re.split(r"\r?\n\r?\n", text):
        data = "\n".join(l[5:].lstrip() for l in block.splitlines() if l.startswith("data:"))
        if not data:
            continue
        try:
            msg = json.loads(data)
        except ValueError:
            continue
        if isinstance(msg, dict) and msg.get("id") == want_id:
            return msg
    return None


class _Http:
    def __init__(self, spec: dict):
        self.url = str(spec["url"])
        self.headers = {str(k): str(v) for k, v in (spec.get("headers") or {}).items()}
        self.session_id = ""

    def _post(self, msg: dict, timeout: float):
        import requests
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                   "MCP-Protocol-Version": PROTOCOL, **self.headers}
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        r = requests.post(self.url, json=msg, headers=headers, timeout=timeout)
        sid = r.headers.get("Mcp-Session-Id")
        if sid:
            self.session_id = sid
        if r.status_code >= 400:
            raise RuntimeError(f"HTTP {r.status_code}: {r.text[:160]}")
        return r

    def send(self, msg: dict) -> None:
        self._post(msg, 15)

    def request(self, msg: dict, timeout: float) -> dict:
        r = self._post(msg, timeout)
        if "text/event-stream" in r.headers.get("Content-Type", ""):
            reply = parse_sse(r.text, msg["id"])
            if reply is None:
                raise RuntimeError("no answer in the event stream")
            return reply
        return r.json()

    def close(self):
        pass


class Connection:
    _ids = itertools.count(1)

    def __init__(self, name: str, spec: dict):
        self.name = name
        self.t = _Http(spec) if spec.get("url") else _Stdio(spec)
        self.tools: list[dict] = []
        self._lock = threading.Lock()
        init = self._rpc("initialize", {"protocolVersion": PROTOCOL, "capabilities": {},
                                        "clientInfo": {"name": "IRA", "version": "1.0"}})
        self.info = (init or {}).get("serverInfo", {})
        self.t.send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def _rpc(self, method: str, params: dict, timeout: float = TIMEOUT) -> Any:
        with self._lock:
            reply = self.t.request({"jsonrpc": "2.0", "id": next(self._ids), "method": method, "params": params},
                                   timeout)
        if "error" in reply:
            err = reply["error"]
            raise RuntimeError(err.get("message", str(err)) if isinstance(err, dict) else str(err))
        return reply.get("result")

    def list_tools(self) -> list[dict]:
        tools, cursor = [], None
        for _ in range(10):
            res = self._rpc("tools/list", {"cursor": cursor} if cursor else {}) or {}
            tools += res.get("tools") or []
            cursor = res.get("nextCursor")
            if not cursor:
                break
        self.tools = tools
        return tools

    def call(self, tool: str, arguments: dict) -> str:
        res = self._rpc("tools/call", {"name": tool, "arguments": arguments or {}}, timeout=90) or {}
        return render_result(res)

    def close(self):
        self.t.close()


def render_result(res: dict, cap: int = 4000) -> str:
    parts = []
    for item in res.get("content") or []:
        kind = item.get("type")
        if kind == "text":
            parts.append(str(item.get("text", "")))
        elif kind == "resource":
            r = item.get("resource") or {}
            parts.append(str(r.get("text") or r.get("uri") or ""))
        elif kind in ("image", "audio"):
            parts.append(f"[{kind} returned]")
    if not parts and res.get("structuredContent") is not None:
        parts.append(json.dumps(res["structuredContent"], ensure_ascii=False))
    text = "\n".join(p for p in parts if p).strip() or "(no content)"
    if res.get("isError"):
        text = "The tool reported an error: " + text
    return text[:cap] + ("…" if len(text) > cap else "")


# ── hub ──────────────────────────────────────────────────────────────────
_conns: dict[str, Connection] = {}
_hub_lock = threading.Lock()


def connect(name: str) -> Connection:
    with _hub_lock:
        if name in _conns:
            return _conns[name]
    servers = load_config()
    if name not in servers:
        raise LookupError(f"There's no MCP server called {name}.")
    why = check_server(name, servers[name])
    if why:
        raise PermissionError(why)
    conn = Connection(name, servers[name])
    with _hub_lock:
        _conns[name] = conn
    return conn


def _cache_tools(name: str, tools: list[dict]) -> None:
    try:
        cache = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {}
    except Exception:
        cache = {}
    cache[name] = [{"name": t.get("name"), "description": (t.get("description") or "")[:140]} for t in tools]
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(cache, indent=1), encoding="utf-8")


def prompt_block() -> str:
    servers = load_config()
    if not servers:
        return ""
    try:
        cache = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {}
    except Exception:
        cache = {}
    lines = ["=== MCP CONNECTIONS ===",
             "Apps connected through MCP. Use the mcp tool: action=call with server, tool and arguments "
             "(JSON). If you don't know a server's tools yet, call action=tools first."]
    for name in servers:
        tools = [t["name"] for t in cache.get(name, [])][:20]
        lines.append(f"- {name}: " + (", ".join(tools) if tools else "(tools not listed yet)"))
    return "\n".join(lines)


def shutdown() -> None:
    with _hub_lock:
        conns = list(_conns.values())
        _conns.clear()
    for c in conns:
        c.close()


def _confirm(title: str, detail: str, run) -> str:
    from core import confirm
    if confirm.pending_title():
        return "A confirmation is already waiting on screen; answer that one first."
    return confirm.request(key="mcp", title=title, detail=detail[:3000], run=run)


def mcp_tool(parameters: dict | None = None, player=None, **_) -> str:
    params = parameters or {}
    action = str(params.get("action") or "servers").strip().lower()
    server = str(params.get("server") or "").strip()
    try:
        if action == "servers":
            servers = load_config()
            if not servers:
                return f"No MCP servers yet. Add them to {CONFIG} (Claude-style mcpServers) or ask me to add one."
            return "MCP servers: " + ", ".join(servers)
        if action == "tools":
            conn = connect(server)
            tools = conn.list_tools()
            _cache_tools(server, tools)
            if not tools:
                return f"{server} has no tools."
            return f"{server} tools:\n" + "\n".join(
                f"- {t.get('name')}: {(t.get('description') or '')[:120]}" for t in tools[:40])
        if action == "call":
            tool = str(params.get("tool") or "").strip()
            raw = params.get("arguments") or "{}"
            try:
                args = raw if isinstance(raw, dict) else json.loads(str(raw))
            except ValueError:
                return "The arguments must be a JSON object."
            conn = connect(server)
            if not conn.tools:
                _cache_tools(server, conn.list_tools())
            meta = next((t for t in conn.tools if t.get("name") == tool), None)
            if meta is None:
                return f"{server} has no tool called {tool}. Its tools: " + ", ".join(
                    str(t.get("name")) for t in conn.tools[:30])
            if tool_acts(tool, meta.get("annotations")):
                return _confirm(f"Let {server} {tool.replace('_', ' ')}?",
                                f"Arguments:\n{json.dumps(args, indent=2, ensure_ascii=False)}",
                                run=lambda: conn.call(tool, args))
            return conn.call(tool, args)
        if action == "add":
            spec = params.get("config")
            if isinstance(spec, str):
                spec = json.loads(spec)
            why = check_server(server, spec)
            if why:
                return f"I didn't add it. {why}"

            def _add():
                servers = load_config()
                servers[server] = spec
                save_config(servers)
                return f"Added the MCP server {server}."
            what = spec.get("url") or " ".join([str(spec.get("command"))] + [str(a) for a in spec.get("args") or []])
            return _confirm(f"Connect the MCP server '{server}'?", f"It will run:\n{what}", run=_add)
        if action == "remove":
            servers = load_config()
            if server not in servers:
                return f"There's no MCP server called {server}."
            servers.pop(server)
            save_config(servers)
            with _hub_lock:
                c = _conns.pop(server, None)
            if c:
                c.close()
            return f"Removed {server}."
        return "Unknown mcp action. Use servers, tools, call, add or remove."
    except (LookupError, PermissionError) as e:
        return str(e)
    except Exception as e:
        with _hub_lock:
            c = _conns.pop(server, None)
        if c:
            c.close()
        return f"MCP {server or ''} failed: {str(e)[:200]}"


TOOL = {
    "name": "mcp",
    "description": (
        "Use apps connected through MCP servers (listed in the system prompt under MCP CONNECTIONS). "
        "action=servers lists them; action=tools (server) lists a server's tools; action=call (server, "
        "tool, arguments as a JSON object string) runs one; tools that change things ask the user on "
        "screen first. action=add (server, config as JSON with command+args+env or url+headers) and "
        "action=remove (server) manage the list."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "servers | tools | call | add | remove"},
            "server": {"type": "STRING", "description": "Server name from mcp.json"},
            "tool": {"type": "STRING", "description": "call: the tool's name"},
            "arguments": {"type": "STRING", "description": "call: JSON object with the tool's arguments"},
            "config": {"type": "STRING", "description": "add: JSON {command, args, env} or {url, headers}"},
        },
        "required": ["action"],
    },
    "handler": mcp_tool,
}
