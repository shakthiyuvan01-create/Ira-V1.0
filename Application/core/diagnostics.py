"""
core/diagnostics.py — one plain log file the user can send when something breaks.

"IRA, make a diagnostics report" writes IRA-diagnostics-<date>.log to the
Desktop: the IRA version, Windows and Python versions, which optional packages
are installed, which settings exist (names only, values hidden), the audio
devices, and the tail of IRA's crash and runtime logs. Every line goes through
core.safety.redact() first, so API keys and tokens never end up in the file.

Nothing is uploaded. The file stays on the computer until the user sends it.

Idea credit: the shareable, redacted diagnostics file follows Jarvis by Eric
Tech (github.com/EricTechPro/jarvis), based on Roamies by Ken Kai. Independent
Python implementation; no code was copied.
"""

from __future__ import annotations

import json
import platform
import sys
from datetime import datetime
from importlib import metadata
from pathlib import Path
from typing import Callable, Iterable, Optional

from core.safety import redact

APP_DIR = Path(__file__).resolve().parent.parent          # .../Application
ROOT_DIR = APP_DIR.parent                                  # install folder
LOG_TAIL_LINES = 300

_PACKAGES = (
    "google-genai", "PyQt6", "sounddevice", "numpy", "opencv-python", "mss", "pyautogui",
    "playwright", "faster-whisper", "vosk", "openwakeword", "edge-tts", "requests", "psutil",
    "face-recognition", "mediapipe", "ollama",
)


def _section(title: str, lines: Iterable[str]) -> list[str]:
    return ["", f"== {title} ==", *lines]


def _versions() -> list[str]:
    out = [
        f"Generated: {datetime.now():%Y-%m-%d %H:%M:%S}",
        f"System:    {platform.system()} {platform.release()} ({platform.version()}) {platform.machine()}",
        f"Python:    {sys.version.split()[0]} at {sys.executable}",
        f"IRA path:  {ROOT_DIR}",
    ]
    for candidate in (ROOT_DIR / "VERSION", APP_DIR / "VERSION"):
        if candidate.is_file():
            out.append(f"IRA:       {candidate.read_text(encoding='utf-8', errors='replace').strip()[:60]}")
            break
    head = ROOT_DIR / ".git" / "HEAD"
    if head.is_file():
        ref = head.read_text(encoding="utf-8", errors="replace").strip()
        if ref.startswith("ref: "):
            ref_file = ROOT_DIR / ".git" / ref[5:]
            commit = ref_file.read_text().strip()[:10] if ref_file.is_file() else "?"
            out.append(f"Git:       {ref[5:]} @ {commit}")
        else:
            out.append(f"Git:       {ref[:10]}")
    return out


def _packages(names: Iterable[str] = _PACKAGES) -> list[str]:
    out = []
    for name in names:
        try:
            out.append(f"{name:<18} {metadata.version(name)}")
        except metadata.PackageNotFoundError:
            out.append(f"{name:<18} not installed")
        except Exception as e:  # pragma: no cover - odd metadata
            out.append(f"{name:<18} unknown ({e.__class__.__name__})")
    return out


def _settings_shape(path: Path) -> list[str]:
    """Which keys a JSON settings file has, and whether each is set. Never the values."""
    if not path.is_file():
        return [f"{path.name}: missing"]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        return [f"{path.name}: unreadable ({e.__class__.__name__})"]
    if not isinstance(data, dict):
        return [f"{path.name}: {type(data).__name__}"]
    shown = []
    for key in sorted(data):
        value = data[key]
        state = "set" if value not in ("", None, [], {}) else "empty"
        shown.append(f"{path.name}: {key} = <{state}>")
    return shown or [f"{path.name}: empty"]


def _audio() -> list[str]:
    try:
        import sounddevice as sd  # type: ignore
        devices = sd.query_devices()
        default_in, default_out = sd.default.device
        out = []
        for i, d in enumerate(devices):
            tags = []
            if i == default_in:
                tags.append("default mic")
            if i == default_out:
                tags.append("default speaker")
            out.append(f"[{i}] {d['name']} in={d['max_input_channels']} out={d['max_output_channels']}"
                       + (f" ({', '.join(tags)})" if tags else ""))
        return out or ["no audio devices"]
    except Exception as e:
        return [f"audio devices unavailable: {e.__class__.__name__}: {e}"]


def _tail(path: Path, lines: int = LOG_TAIL_LINES) -> list[str]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except Exception as e:
        return [f"(could not read {path.name}: {e.__class__.__name__})"]
    return text[-lines:] or ["(empty)"]


def _log_files() -> list[Path]:
    found: list[Path] = []
    for folder in (ROOT_DIR / "Runtime", APP_DIR, APP_DIR / "core", ROOT_DIR):
        if folder.is_dir():
            found.extend(sorted(p for p in folder.glob("*.log") if p.is_file()))
    seen, unique = set(), []
    for p in found:
        if p.resolve() not in seen:
            seen.add(p.resolve())
            unique.append(p)
    return unique[:8]


def build_report(recent_log: Optional[Iterable[str]] = None) -> str:
    lines: list[str] = ["IRA diagnostics report",
                        "Keys, tokens and passwords are replaced with [hidden]. Nothing was uploaded."]
    lines += _section("Versions", _versions())
    lines += _section("Packages", _packages())
    cfg = APP_DIR / "core" / "config"
    settings = []
    for name in ("api_keys.json",):
        settings += _settings_shape(cfg / name)
    lines += _section("Settings (names only)", settings)
    lines += _section("Audio", _audio())
    if recent_log:
        lines += _section("Recent activity", list(recent_log)[-LOG_TAIL_LINES:])
    try:
        from core import loop_guard
        calls = loop_guard.recent()
        if calls:
            lines += _section("Recent tool calls", calls)
    except Exception:
        pass
    for log in _log_files():
        lines += _section(f"Log: {log.name}", _tail(log))
    return redact("\n".join(lines)) + "\n"


def _desktop() -> Path:
    try:
        from core.user_paths import desktop_dir
        return desktop_dir()
    except Exception:
        d = Path.home() / "Desktop"
        return d if d.is_dir() else Path.home()


def write_report(folder: Optional[Path] = None, recent_log: Optional[Iterable[str]] = None) -> Path:
    folder = Path(folder) if folder else _desktop()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"IRA-diagnostics-{datetime.now():%Y%m%d-%H%M}.log"
    path.write_text(build_report(recent_log), encoding="utf-8")
    return path


def diagnostics_report(parameters: dict | None = None, player=None, **_) -> str:
    recent = None
    if player is not None:
        getter: Optional[Callable] = getattr(player, "recent_log_lines", None)
        if callable(getter):
            try:
                recent = getter()
            except Exception:
                recent = None
    try:
        path = write_report(recent_log=recent)
    except Exception as e:
        return f"I couldn't write the diagnostics report: {e}"
    return (f"Diagnostics report saved to {path}. API keys and passwords are hidden in it. "
            "It stays on this computer until you send it to someone.")


TOOL = {
    "name": "diagnostics_report",
    "description": (
        "Writes one shareable log file to the Desktop for troubleshooting: versions, installed "
        "packages, which settings exist (values hidden), audio devices and the tail of IRA's logs. "
        "API keys and passwords are removed. Use when the user says something is broken, or asks "
        "for logs or a diagnostics/bug report."
    ),
    "parameters": {"type": "OBJECT", "properties": {}, "required": []},
    "handler": diagnostics_report,
}
