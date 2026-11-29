"""Check any code project: what it is built with, syntax and static problems, and its tests.

Uses the project checks adapted from Mark-LVII (CC BY-NC 4.0, see
MARK-LVII-ATTRIBUTION.md). Reading and syntax checks never run the project's code;
running its tests does, so that only happens when asked (run_tests=true).
"""
from __future__ import annotations

from pathlib import Path

_CODE_SUFFIXES = {".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".json"}
_SKIP = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", ".next"}
_MAX_FILES = 400


def project_check(parameters: dict | None = None, player=None) -> str:
    from core import code_checks

    p = parameters or {}
    folder = Path(str(p.get("path") or "").strip().strip('"')).expanduser()
    if not folder.is_dir():
        return f"I can't find the folder {folder}."

    stack = code_checks.detect_stack(folder)
    lines = [f"Project {folder.name}: {code_checks.describe_stack(stack)}"]

    files: dict[str, str] = {}
    for path in folder.rglob("*"):
        if len(files) >= _MAX_FILES:
            break
        if path.suffix.lower() in _CODE_SUFFIXES and path.is_file() \
                and not any(part in _SKIP for part in path.relative_to(folder).parts):
            try:
                files[str(path.relative_to(folder))] = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue

    problems = code_checks.static_problems(folder, files, stack)
    if problems:
        lines.append(f"{len(problems)} files with problems:")
        lines += [f"- {rel}: {issue}" for rel, issue in list(problems.items())[:20]]
    else:
        lines.append(f"Checked {len(files)} files: no syntax or static problems found.")

    if str(p.get("run_tests", "")).lower() in ("true", "1", "yes"):
        result = code_checks.run_tests(folder, stack)
        if result is None:
            lines.append("No test runner was found for this project.")
        else:
            if result["ok"]:
                lines.append("Tests: all passed.")
            else:
                failed = ", ".join(result["failed"][:10]) or "see output"
                tail = result["output"].strip().splitlines()[-1:] or [""]
                lines.append(f"Tests failed: {failed}. {tail[0][:200]}")
    return "\n".join(lines)


TOOL = {
    "name": "project_check",
    "description": (
        "Check a code project folder: detect its languages and frameworks, find syntax and "
        "static problems without running it, and optionally run its tests (run_tests=true)."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "path": {"type": "STRING", "description": "Full path of the project folder"},
            "run_tests": {"type": "BOOLEAN", "description": "Also run the project's tests"},
        },
        "required": ["path"],
    },
    "handler": project_check,
}
