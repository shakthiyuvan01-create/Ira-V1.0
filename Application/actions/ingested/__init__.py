"""Features IRA adopted from folders the user gave it (see core/feature_ingest.py).

Each adapter module here defines a TOOL dict. registry() imports them on demand;
a feature that fails to import is skipped and reported, never fatal.
"""
from __future__ import annotations

import importlib
from pathlib import Path

_DIR = Path(__file__).resolve().parent
_cache: dict[str, dict] = {}
errors: dict[str, str] = {}


def registry(refresh: bool = False) -> dict[str, dict]:
    if refresh:
        _cache.clear()
        errors.clear()
    for path in sorted(_DIR.glob("*.py")):
        if path.stem.startswith("_") or path.stem in _cache:
            continue
        try:
            module = importlib.import_module(f"{__name__}.{path.stem}")
            tool = getattr(module, "TOOL", None)
            if isinstance(tool, dict) and tool.get("name") and callable(tool.get("handler")):
                _cache[tool["name"]] = tool
        except Exception as exc:  # a broken feature must not break IRA
            errors[path.stem] = f"{type(exc).__name__}: {exc}"
    return dict(_cache)


def declarations() -> list[dict]:
    return [{k: t[k] for k in ("name", "description", "parameters")} for t in registry().values()]
