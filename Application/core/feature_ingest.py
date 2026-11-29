"""Feature intake: give IRA a folder and let it adopt the useful features inside.

"I'm giving you a folder" / "see the folder and add its features":
  1. scan   - read-only. Parses every Python file with the AST (nothing from the
              folder is imported or run), finds tool-like features, and sorts
              them into: new, already in IRA, needs review (risky calls), and
              blocked (missing packages). Also reads the folder's license.
  2. add    - after the user confirms on screen, copies the chosen features into
              actions/ingested/ with a small adapter so IRA can call them as
              tools. Packages are never installed automatically.

Every scan and add is logged under Runtime/logs/feature_ingest (ignored by Git).
"""
from __future__ import annotations

import ast
import difflib
import importlib.util
import json
import re

import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Iterable

APP_DIR = Path(__file__).resolve().parents[1]
INGEST_DIR = APP_DIR / "actions" / "ingested"
LOG_DIR = APP_DIR.parent / "Runtime" / "logs" / "feature_ingest"
LAST_SCAN = LOG_DIR / "last_scan.json"

_MAX_FILE_BYTES = 400_000
_MAX_FILES = 600
_SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv", "env", "build",
              "dist", "site-packages", ".idea", ".vscode", "tests", "test"}
_SKIP_FILES = {"setup.py", "conftest.py", "__init__.py", "__main__.py"}
_RISKY_CALLS = {
    "os.system": "runs shell commands", "subprocess.run": "runs programs",
    "subprocess.Popen": "runs programs", "subprocess.call": "runs programs",
    "subprocess.check_output": "runs programs", "eval": "evaluates code",
    "exec": "executes code", "shutil.rmtree": "deletes folders",
    "os.remove": "deletes files", "os.unlink": "deletes files",
    "ctypes.windll": "calls Windows APIs directly", "winreg.SetValueEx": "edits the registry",
}
_STDLIB = set(getattr(sys, "stdlib_module_names", ()))


@dataclass
class Candidate:
    name: str
    file: str
    description: str
    entry: str                      # how to call it: "tool:<var>", "feature", or "functions"
    functions: list[str] = field(default_factory=list)
    status: str = "new"             # new | exists | review | blocked
    reason: str = ""
    risks: list[str] = field(default_factory=list)
    missing_packages: list[str] = field(default_factory=list)


def _log(event: str, **data) -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    with open(LOG_DIR / "ingest.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"t": time.strftime("%Y-%m-%d %H:%M:%S"), "event": event, **data},
                            ensure_ascii=False, default=str) + "\n")


def _safe_name(text: str) -> str:
    name = re.sub(r"[^a-z0-9_]+", "_", text.lower()).strip("_")
    if not name or name[0].isdigit():
        name = "f_" + name
    return name[:50]


def _license(folder: Path) -> str:
    for candidate in ("LICENSE", "LICENSE.txt", "LICENSE.md", "COPYING", "LICENCE"):
        path = folder / candidate
        if path.is_file():
            head = path.read_text(encoding="utf-8", errors="replace")[:3000].lower()
            for marker, label in (("gnu general public license", "GPL"), ("mit license", "MIT"),
                                  ("apache license", "Apache-2.0"), ("bsd", "BSD"),
                                  ("creative commons", "Creative Commons"),
                                  ("personal use", "personal-use only")):
                if marker in head:
                    return f"{label} ({candidate})"
            return f"custom license ({candidate})"
    return "no license file found"


def _call_name(node: ast.Call) -> str:
    parts, target = [], node.func
    while isinstance(target, ast.Attribute):
        parts.append(target.attr)
        target = target.value
    if isinstance(target, ast.Name):
        parts.append(target.id)
    return ".".join(reversed(parts))


def _literal_dict(node) -> dict | None:
    if not isinstance(node, ast.Dict):
        return None
    out = {}
    for k, v in zip(node.keys, node.values):
        if isinstance(k, ast.Constant) and isinstance(k.value, str):
            try:
                out[k.value] = ast.literal_eval(v)
            except Exception:
                out[k.value] = None
    return out


def _analyze_file(path: Path, folder: Path, local_modules: set[str]) -> Candidate | None:
    try:
        source = path.read_text(encoding="utf-8", errors="replace")
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return None
    rel = str(path.relative_to(folder))
    doc = (ast.get_docstring(tree) or "").strip()
    summary = " ".join(doc.split("\n\n")[0].split())[:240]

    tool_var, metadata = None, None
    functions = []
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            var = node.targets[0].id
            data = _literal_dict(node.value)
            if data and var in ("TOOL", "PLUGIN") and data.get("name"):
                tool_var, metadata = var, data
            elif data and var == "FEATURE_METADATA" and data.get("name"):
                tool_var, metadata = "FEATURE_METADATA", data
        elif isinstance(node, ast.FunctionDef) and not node.name.startswith("_"):
            functions.append(node.name)

    has_execute = "execute" in functions
    if not metadata and not functions:
        return None

    risks, missing = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = _call_name(node)
            for risky, why in _RISKY_CALLS.items():
                if name == risky or name.endswith("." + risky) or (risky.startswith("ctypes") and name.startswith(risky)):
                    risks.add(why)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            if isinstance(node, ast.ImportFrom) and node.level:
                continue
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
            for mod in names:
                top = mod.split(".")[0]
                if not top or top in _STDLIB or top in local_modules or top in ("core", "actions"):
                    continue
                if importlib.util.find_spec(top) is None:
                    missing.add(top)

    if metadata:
        name = str(metadata.get("name"))
        description = str(metadata.get("description") or summary)
        entry = f"tool:{tool_var}" if tool_var != "FEATURE_METADATA" else "feature"
        if entry == "feature" and not has_execute:
            return None
    else:
        name, description, entry = path.stem, summary, "functions"
        if not summary:
            return None  # undocumented helper module, not a feature
    return Candidate(name=_safe_name(name), file=rel, description=description, entry=entry,
                     functions=functions[:20], risks=sorted(risks), missing_packages=sorted(missing))


def _ira_tools() -> dict[str, str]:
    """Existing IRA capabilities: tool names -> descriptions, plus module names
    and the source files listed in IRA's *-ATTRIBUTION.md files (already adopted)."""
    tools: dict[str, str] = {}
    main_src = (APP_DIR / "core" / "main.py").read_text(encoding="utf-8")
    for m in re.finditer(r'"name":\s*"([a-z_0-9]+)",\s*\n?\s*"description":\s*\(?\s*"([^"]*)', main_src):
        tools[m.group(1)] = m.group(2)
    for folder in ("actions", "core"):
        for path in (APP_DIR / folder).rglob("*.py"):
            if "__pycache__" not in path.parts and not path.stem.startswith("_"):
                tools.setdefault(path.stem.replace("iris_", ""), "")
    for path in (APP_DIR / "actions").glob("*.py"):
        doc = re.search(r'"description":\s*\(?\s*"([^"]+)', path.read_text(encoding="utf-8", errors="replace"))
        if doc:
            tools[path.stem.replace("iris_", "")] = doc.group(1)
    for note in APP_DIR.glob("*ATTRIBUTION*.md"):
        for ref in re.findall(r"`([^`]+?)\.py`", note.read_text(encoding="utf-8", errors="replace")):
            tools.setdefault(Path(ref).stem, "adopted earlier")
    return tools


def _name_words(name: str) -> set[str]:
    return {w for w in name.lower().split("_") if len(w) >= 3} - {"mcp", "engine", "controller", "manager"}


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]{4,}", text.lower())} - {
        "with", "from", "that", "this", "using", "user", "users", "into", "based", "feature",
        "features", "tool", "tools", "data", "allows", "provides", "current", "returns"}


def scan(folder: str) -> dict:
    root = Path(folder.strip().strip('"')).expanduser()
    if not root.is_dir():
        return {"ok": False, "message": f"I can't find the folder {root}."}
    try:
        root.resolve().relative_to(APP_DIR.resolve())
        return {"ok": False, "message": "That folder is inside IRA itself, so there is nothing to add."}
    except ValueError:
        pass

    files = []
    for path in root.rglob("*.py"):
        if any(part in _SKIP_DIRS for part in path.relative_to(root).parts[:-1]):
            continue
        if path.name in _SKIP_FILES or path.name.startswith("test_") or path.stat().st_size > _MAX_FILE_BYTES:
            continue
        files.append(path)
        if len(files) >= _MAX_FILES:
            break
    local_modules = {p.stem for p in files} | {p.name for p in root.iterdir() if p.is_dir()}

    existing = _ira_tools()
    existing_words = {n: _words(n.replace("_", " ") + " " + d) for n, d in existing.items()}
    candidates: list[Candidate] = []
    seen = set()
    for path in sorted(files):
        cand = _analyze_file(path, root, local_modules)
        if not cand or cand.name in seen:
            continue
        seen.add(cand.name)
        words = _words(cand.name.replace("_", " ") + " " + cand.description)
        bare = re.sub(r"^(?:brahma|iris|jarvis)_", "", cand.name)
        match = ""
        for existing_name, existing_desc in existing.items():
            if bare == existing_name or difflib.SequenceMatcher(None, bare, existing_name).ratio() >= 0.85:
                match = existing_name
                break
            cand_words, ex_words = _name_words(bare), _name_words(existing_name)
            if cand_words and ex_words and len(cand_words & ex_words) / len(cand_words | ex_words) >= 0.5:
                match = existing_name
                break
            if cand_words and existing_desc and cand_words <= _words(existing_desc) and len(cand_words) >= 2:
                match = existing_name
                break
        overlap = max(((len(words & w) / max(1, len(words | w)), n) for n, w in existing_words.items()),
                      default=(0, ""))
        if match:
            cand.status, cand.reason = "exists", f"IRA already has '{match}'"
        elif overlap[0] >= 0.45:
            cand.status, cand.reason = "exists", f"looks like IRA's '{overlap[1]}'"
        elif cand.entry == "functions":
            cand.status = "review"
            cand.reason = "internal module without a tool definition; needs hand integration"
        elif cand.missing_packages:
            cand.status = "blocked"
            cand.reason = "needs packages not installed: " + ", ".join(cand.missing_packages)
        elif cand.risks:
            cand.status, cand.reason = "review", "; ".join(cand.risks)
        candidates.append(cand)

    result = {"ok": True, "folder": str(root), "license": _license(root),
              "python_files": len(files), "candidates": [asdict(c) for c in candidates]}
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    LAST_SCAN.write_text(json.dumps(result, indent=2), encoding="utf-8")
    _log("scan", folder=str(root), files=len(files), candidates=len(candidates))
    return result


def describe_scan(result: dict, limit: int = 12) -> str:
    if not result.get("ok"):
        return result.get("message", "Scan failed.")
    cands = result["candidates"]
    groups = {k: [c for c in cands if c["status"] == k] for k in ("new", "review", "blocked", "exists")}
    lines = [f"I read {result['python_files']} Python files in {result['folder']} without running any of them. "
             f"License: {result['license']}."]
    if groups["new"]:
        lines.append(f"New features I can add ({len(groups['new'])}): "
                     + "; ".join(f"{c['name']} - {c['description'][:80]}" for c in groups["new"][:limit]))
    if groups["review"]:
        lines.append(f"Need your review first ({len(groups['review'])}): "
                     + "; ".join(f"{c['name']} ({c['reason']})" for c in groups["review"][:limit]))
    if groups["blocked"]:
        lines.append(f"Blocked by missing packages ({len(groups['blocked'])}): "
                     + "; ".join(f"{c['name']} ({', '.join(c['missing_packages'])})" for c in groups["blocked"][:limit]))
    if groups["exists"]:
        lines.append(f"Already in IRA ({len(groups['exists'])}): "
                     + ", ".join(c["name"] for c in groups["exists"][:limit * 2]))
    if groups["new"]:
        lines.append("Say 'add those features' to add the new ones; I'll ask you to confirm on screen.")
    if "GPL" in result["license"] or "personal" in result["license"] or "no license" in result["license"]:
        lines.append("Check the license before you share IRA with these features.")
    return "\n".join(lines)


def _adapter_source(cand: dict, impl_module: str, origin: str) -> str:
    name = cand["name"]
    desc = json.dumps(cand["description"][:400] or f"Feature {name}")
    header = (f'"""Ingested feature "{name}" (adapter).\n\nSource: {origin}\n'
              f'Added by IRA feature intake on {time.strftime("%Y-%m-%d")}."""\n')
    if cand["entry"].startswith("tool:"):
        var = cand["entry"].split(":", 1)[1]
        return header + f'''from . import {impl_module} as _impl

_src = getattr(_impl, "{var}")
_fn = _src.get("handler") or getattr(_impl, _src.get("name", ""), None) or getattr(_impl, "run", None)


def handler(parameters=None, player=None):
    try:
        return _fn(parameters=parameters or {{}}, player=player)
    except TypeError:
        return _fn(parameters or {{}})


TOOL = {{
    "name": "{name}",
    "description": _src.get("description") or {desc},
    "parameters": _src.get("parameters") or {{"type": "OBJECT", "properties": {{}}}},
    "handler": handler,
}}
'''
    if cand["entry"] == "feature":
        return header + f'''from . import {impl_module} as _impl

_meta = _impl.FEATURE_METADATA


def handler(parameters=None, player=None):
    result = _impl.execute(**(parameters or {{}}))
    if isinstance(result, dict):
        return str(result.get("message") or result.get("summary") or result.get("error") or result)
    return str(result)


TOOL = {{
    "name": "{name}",
    "description": _meta.get("description") or {desc},
    "parameters": _meta.get("parameters") or {{"type": "OBJECT", "properties": {{}}}},
    "handler": handler,
}}
'''
    funcs = json.dumps(cand["functions"])
    return header + f'''from . import {impl_module} as _impl

_FUNCTIONS = {funcs}


def handler(parameters=None, player=None):
    p = dict(parameters or {{}})
    fn_name = p.pop("function", "") or _FUNCTIONS[0]
    if fn_name not in _FUNCTIONS:
        return "Unknown function. Choose one of: " + ", ".join(_FUNCTIONS)
    args = p.pop("arguments", None) or p
    if isinstance(args, str):
        import json as _json
        try:
            args = _json.loads(args)
        except ValueError:
            args = {{}}
    return str(getattr(_impl, fn_name)(**args))


TOOL = {{
    "name": "{name}",
    "description": {desc} + " Functions: " + ", ".join(_FUNCTIONS),
    "parameters": {{
        "type": "OBJECT",
        "properties": {{
            "function": {{"type": "STRING", "description": "One of: " + ", ".join(_FUNCTIONS)}},
            "arguments": {{"type": "STRING", "description": "JSON object of keyword arguments"}},
        }},
        "required": ["function"],
    }},
    "handler": handler,
}}
'''


def add(names: Iterable[str] | None = None, include_review: bool = False) -> dict:
    """Copy the chosen features from the last scan into actions/ingested/."""
    try:
        scan_result = json.loads(LAST_SCAN.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"ok": False, "message": "Give me a folder to scan first."}
    wanted = {n.strip().lower() for n in (names or []) if n.strip()}
    allowed = {"new", "review"} if include_review else {"new"}
    root = Path(scan_result["folder"])
    if not (INGEST_DIR / "__init__.py").is_file():
        return {"ok": False, "message": "actions/ingested is missing its registry; reinstall that file."}

    added, skipped = [], []
    for cand in scan_result["candidates"]:
        if wanted and cand["name"] not in wanted:
            continue
        if cand["status"] not in allowed:
            if wanted:
                skipped.append(f"{cand['name']} ({cand['reason'] or cand['status']})")
            continue
        impl_module = f"_{cand['name']}_impl"
        adapter = INGEST_DIR / f"{cand['name']}.py"
        if adapter.exists():
            skipped.append(f"{cand['name']} (already added)")
            continue
        src_path = root / cand["file"]
        source = src_path.read_text(encoding="utf-8", errors="replace")
        impl_source = (f"# Ingested from {src_path} on {time.strftime('%Y-%m-%d')}. "
                       f"License of the source folder: {scan_result['license']}.\n" + source)
        adapter_source = _adapter_source(cand, impl_module, src_path.as_posix())
        try:
            compile(impl_source, impl_module, "exec")
            compile(adapter_source, cand["name"], "exec")
        except SyntaxError as exc:
            skipped.append(f"{cand['name']} (does not compile: {exc.msg})")
            continue
        (INGEST_DIR / f"{impl_module}.py").write_text(impl_source, encoding="utf-8")
        adapter.write_text(adapter_source, encoding="utf-8")
        added.append(cand["name"])
    _log("add", folder=str(root), added=added, skipped=skipped)
    return {"ok": True, "added": added, "skipped": skipped, "license": scan_result["license"]}


def describe_add(result: dict) -> str:
    if not result.get("ok"):
        return result.get("message", "Nothing was added.")
    parts = []
    if result["added"]:
        parts.append(f"Added {len(result['added'])} features as tools: {', '.join(result['added'])}. "
                     "They are ready now and load automatically on restart.")
    else:
        parts.append("No new features were added.")
    if result["skipped"]:
        parts.append("Skipped: " + "; ".join(result["skipped"][:10]) + ".")
    return " ".join(parts)


def find_folder_path(text: str) -> str:
    """A folder path from the user's words, else from the clipboard ("" if none)."""
    m = re.search(r'([A-Za-z]:[\\/][^"\n\r<>|?*]*)', text or "")
    if m:
        candidate = m.group(1).strip().rstrip(".,;")
        while candidate and not Path(candidate).is_dir() and " " in candidate:
            candidate = candidate.rsplit(" ", 1)[0]
        if Path(candidate).is_dir():
            return candidate
    try:
        import pyperclip
        clip = (pyperclip.paste() or "").strip().strip('"')
        if clip and len(clip) < 400 and Path(clip).is_dir():
            return clip
    except Exception:
        pass
    return ""


TOOL = {
    "name": "feature_ingest",
    "description": (
        "Adopt features from a folder the user gives you. action=scan reads the folder "
        "(read-only, nothing is run) and reports new, existing, risky and blocked features. "
        "action=add copies the chosen new features into IRA as tools after the user confirms on screen."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "scan | add"},
            "path": {"type": "STRING", "description": "Folder path, for scan"},
            "names": {"type": "STRING", "description": "Comma-separated feature names to add (default: all new ones)"},
        },
        "required": ["action"],
    },
}
