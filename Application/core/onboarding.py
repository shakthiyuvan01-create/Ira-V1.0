"""
core/onboarding.py — first-run setup logic (no Qt, so it can be unit-tested).

Onboarding runs when core/persona/user_profile.json does not exist, which is
the case on a fresh install from GitHub. The owner's machine already has a
profile, so it never runs there unless "Reset onboarding" is pressed in
Settings → Profile.

Where things are saved (the same places the rest of IRA already reads):
  * Gemini key            -> core/config/api_keys.json ("gemini_api_key") + os.environ
  * Xkiro / other keys    -> Application/.env + os.environ
  * Profile & personality -> core/persona/user_profile.json
"""
from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
from pathlib import Path
from typing import Callable, Dict, List, Optional

from core import user_profile

BASE_DIR = Path(__file__).resolve().parent.parent          # Application/
CONFIG_DIR = BASE_DIR / "core" / "config"
API_FILE = CONFIG_DIR / "api_keys.json"
ENV_FILE = BASE_DIR / ".env"

# ── Links shown beside each field ("How to get it?") ──────────────────────
GEMINI_KEY_URL = "https://aistudio.google.com/apikey"
XKIRO_KEY_URL = "https://xkiro.com"
OLLAMA_DOWNLOAD_URL = "https://ollama.com/download/windows"

# The third API slot: one of IRA's other supported providers.
OTHER_PROVIDERS: List[Dict[str, str]] = [
    {"id": "openrouter", "label": "OpenRouter (free models)", "env": "OPENROUTER_API_KEY",
     "url": "https://openrouter.ai/settings/keys"},
    {"id": "groq", "label": "Groq (fast screen vision)", "env": "GROQ_API_KEY",
     "url": "https://console.groq.com/keys"},
    {"id": "aimlapi", "label": "AI/ML API", "env": "AIMLAPI_API_KEY",
     "url": "https://aimlapi.com/app/keys"},
    {"id": "composio", "label": "Composio (Gmail, Drive, apps)", "env": "COMPOSIO_API_KEY",
     "url": "https://platform.composio.dev"},
]


def default_ollama_model() -> str:
    return (os.getenv("OLLAMA_MODEL") or "qwen3:4b-instruct").strip()


def ollama_pull_command() -> str:
    return f"ollama pull {default_ollama_model()}"


# ── Should onboarding run? ────────────────────────────────────────────────

def needs_onboarding() -> bool:
    if os.environ.get("IRA_SKIP_ONBOARDING", "").strip() == "1":
        return False
    return not user_profile.profile_exists()


# ── API keys ──────────────────────────────────────────────────────────────

def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _set_env(key: str, value: str) -> None:
    """Upsert KEY=value in Application/.env (created if missing)."""
    os.environ[key] = value
    lines: list[str] = []
    if ENV_FILE.exists():
        lines = ENV_FILE.read_text(encoding="utf-8").splitlines()
    out, found = [], False
    for line in lines:
        stripped = line.lstrip()
        if not stripped.startswith("#") and stripped.split("=", 1)[0].strip() == key:
            out.append(f"{key}={value}")
            found = True
        else:
            out.append(line)
    if not found:
        out.append(f"{key}={value}")
    ENV_FILE.write_text("\n".join(out) + "\n", encoding="utf-8")


def current_keys() -> Dict[str, str]:
    """Keys already configured (to prefill the form). Values stay local."""
    cfg = _read_json(API_FILE)
    keys = {
        "gemini": os.getenv("GEMINI_API_KEY") or cfg.get("gemini_api_key", ""),
        "xkiro": os.getenv("XKIRO_API_KEY", ""),
    }
    for p in OTHER_PROVIDERS:
        keys[p["id"]] = os.getenv(p["env"], "")
    return keys


def validate_keys(gemini: str, xkiro: str, other: str) -> List[str]:
    """Warnings (not errors) about the entered keys. Every key may be skipped."""
    warn: list[str] = []
    gemini, xkiro, other = gemini.strip(), xkiro.strip(), other.strip()
    if not gemini:
        warn.append("No Gemini key: live voice chat will not work until you add one.")
    elif not gemini.startswith("AIza") or len(gemini) < 30:
        warn.append("The Gemini key doesn't look right (it normally starts with 'AIza').")
    if not xkiro:
        warn.append("No Xkiro key: IRA loses its cloud fallback brain.")
    if not (gemini or xkiro or other):
        warn.append("With no keys at all, IRA can only use the local Ollama model (slow).")
    for name, key in (("Gemini", gemini), ("Xkiro", xkiro), ("Other", other)):
        if key and any(c.isspace() for c in key):
            warn.append(f"The {name} key contains spaces; check you copied it exactly.")
    return warn


def save_keys(gemini: str, xkiro: str, other: str = "", other_id: str = "") -> List[str]:
    """Save non-empty keys. Blank fields never wipe an existing key."""
    saved: list[str] = []
    gemini, xkiro, other = gemini.strip(), xkiro.strip(), other.strip()
    cfg = _read_json(API_FILE)
    if gemini:
        cfg["gemini_api_key"] = gemini
        os.environ["GEMINI_API_KEY"] = gemini
        saved.append("Gemini")
    # The main window's first-boot check needs os_system as well.
    if not cfg.get("os_system"):
        cfg["os_system"] = {"darwin": "mac", "windows": "windows"}.get(
            platform.system().lower(), "linux")
    _write_json(API_FILE, cfg)
    if xkiro:
        _set_env("XKIRO_API_KEY", xkiro)
        saved.append("Xkiro")
    if other:
        prov = next((p for p in OTHER_PROVIDERS if p["id"] == other_id), OTHER_PROVIDERS[0])
        _set_env(prov["env"], other)
        saved.append(prov["label"])
    if not ENV_FILE.exists():
        ENV_FILE.write_text("", encoding="utf-8")
    return saved


# ── Ollama ────────────────────────────────────────────────────────────────

def find_ollama_exe() -> Optional[str]:
    exe = os.getenv("OLLAMA_EXE", "").strip() or shutil.which("ollama")
    if exe:
        return exe
    local = Path(os.getenv("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe"
    return str(local) if local.exists() else None


def ollama_status(timeout: float = 2.0) -> Dict[str, object]:
    """{installed, running, models, has_model, model} — never raises."""
    model = default_ollama_model()
    status: Dict[str, object] = {
        "installed": bool(find_ollama_exe()),
        "running": False,
        "models": [],
        "has_model": False,
        "model": model,
    }
    url = (os.getenv("OLLAMA_URL") or "http://127.0.0.1:11434").rstrip("/")
    try:
        import requests
        r = requests.get(f"{url}/api/tags", timeout=timeout)
        if r.ok:
            status["running"] = True
            status["installed"] = True
            names = [m.get("name", "") for m in r.json().get("models", [])]
            status["models"] = names
            base = model.split(":")[0]
            status["has_model"] = any(
                n == model or n == f"{model}:latest" or (":" not in model and n.split(":")[0] == base)
                for n in names
            )
    except Exception:
        pass
    return status


def start_ollama() -> bool:
    """Start `ollama serve` in the background if it is installed."""
    exe = find_ollama_exe()
    if not exe:
        return False
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.Popen([exe, "serve"], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, creationflags=flags)
        return True
    except Exception:
        return False


def pull_model(on_line: Callable[[str], None]) -> bool:
    """Run `ollama pull <model>`, streaming progress lines. Returns success."""
    exe = find_ollama_exe()
    if not exe:
        on_line("Ollama is not installed yet.")
        return False
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.Popen(
            [exe, "pull", default_ollama_model()],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", creationflags=flags,
        )
        buf = ""
        assert proc.stdout is not None
        while True:
            ch = proc.stdout.read(1)
            if not ch:
                break
            if ch in "\r\n":
                if buf.strip():
                    on_line(buf.strip())
                buf = ""
            else:
                buf += ch
        return proc.wait() == 0
    except Exception as e:
        on_line(f"Download failed: {e}")
        return False


# ── Profile ───────────────────────────────────────────────────────────────

def build_profile(name: str, city: str = "", state: str = "", country: str = "",
                  hobbies: str = "", news_interests: List[str] | None = None,
                  personality: str = user_profile.DEFAULT_PERSONALITY,
                  profession: str = "", language: str = "English") -> Dict[str, object]:
    name = name.strip()
    if not name:
        raise ValueError("Name is required")
    if personality not in user_profile.PERSONALITIES:
        personality = user_profile.DEFAULT_PERSONALITY
    location = {k: v.strip() for k, v in
                (("city", city), ("state", state), ("country", country)) if v.strip()}
    return {
        "name": name,
        "address_as": name.split()[0],
        "location": location,
        "profession": profession.strip(),
        "hobbies": user_profile._as_list(hobbies),
        "news_interests": [n.strip() for n in (news_interests or []) if n.strip()],
        "personality": personality,
        "language": language.strip() or "English",
    }


def finish(profile: Dict[str, object]) -> None:
    """Save the profile; also point weather at the user's city."""
    user_profile.save_profile(profile)
    loc = profile.get("location") or {}
    city = loc.get("city") if isinstance(loc, dict) else ""
    if city:
        try:
            _set_env("HOME_CITY", str(city))
        except Exception:
            pass
