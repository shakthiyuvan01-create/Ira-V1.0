"""
core/settings_store.py — read/write IRA's user-facing settings.

One place that owns where Settings-panel values live so core/ui.py stays
presentation-only:

  * AI providers  -> config/api_keys.json (Gemini) + .env (next-boot) + live os.environ
  * Appearance /
    performance   -> config/ui_settings.json (read by core/ui.py at start-up)
  * User profile  -> memory/USER.md (via the MemoryStore, so AI-written entries
                     survive and the snapshot used by the live prompt is rebuilt)

Empty provider fields are treated as "leave unchanged" — a blank key never wipes
an existing one by accident.  Blank profile fields remove that profile entry.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

BASE_DIR   = Path(__file__).resolve().parent.parent
CONFIG_DIR = BASE_DIR / "core" / "config"
API_FILE   = CONFIG_DIR / "api_keys.json"
ENV_FILE   = BASE_DIR / ".env"
UI_FILE    = CONFIG_DIR / "ui_settings.json"

# Profile keys written to memory/USER.md as "key: value" entries.
PROFILE_KEYS = ("name", "city", "language", "dob", "favorites", "rules", "news_city")


# ── File helpers ────────────────────────────────────────────────────────────

def _read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _write_json(path: Path, data: dict) -> None:
    """Atomic write so a crash mid-write can never corrupt api_keys.json."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


# ── AI providers ────────────────────────────────────────────────────────────

def load_providers() -> dict:
    """Return the current provider settings shown in the Settings panel."""
    cfg = _read_json(API_FILE)
    return {
        "gemini_api_key":     os.getenv("GEMINI_API_KEY") or cfg.get("gemini_api_key", ""),
        "gemini_model":       os.getenv("GEMINI_MODEL") or cfg.get("gemini_model", "gemini-2.5-flash"),
        "gemini_backup_keys": list(cfg.get("gemini_backup_keys") or []),
        "xkiro_api_key":      os.getenv("XKIRO_API_KEY", ""),
        "xkiro_model":        os.getenv("XKIRO_MODEL", ""),
        "tts_engine":         str(cfg.get("tts_engine", "gemini")).strip().lower() or "gemini",
        "gemini_tts_first_audio_seconds": float(cfg.get("gemini_tts_first_audio_seconds", 2.5)),
        "provider_mode":      provider_mode(),
    }


def _clean_keys(keys) -> list[str]:
    """Strip, drop blanks and duplicates, keep order."""
    out: list[str] = []
    for k in keys or []:
        k = (k or "").strip()
        if k and k not in out:
            out.append(k)
    return out


def save_providers(updates: dict) -> dict:
    """Persist provider fields.  Returns {"saved": [...], "errors": [...]}.

    Blank key/model fields mean "leave unchanged".  ``gemini_backup_keys`` is a
    list and is replaced as a whole (an empty list removes all backups).
    """
    saved: list[str] = []
    errors: list[str] = []
    cfg = _read_json(API_FILE)
    env: dict[str, str] = {}
    cfg_changed = False

    gem_key = (updates.get("gemini_api_key") or "").strip()
    if gem_key:
        if cfg.get("gemini_api_key") != gem_key or os.getenv("GEMINI_API_KEY") != gem_key:
            saved.append("Gemini key")
        cfg["gemini_api_key"] = gem_key
        os.environ["GEMINI_API_KEY"] = gem_key
        cfg_changed = True

    gem_model = (updates.get("gemini_model") or "").strip()
    if gem_model:
        cfg["gemini_model"] = gem_model
        env["GEMINI_MODEL"] = gem_model
        saved.append("Gemini model")
        cfg_changed = True

    if "gemini_backup_keys" in updates:
        backups = [k for k in _clean_keys(updates["gemini_backup_keys"])
                   if k != (gem_key or cfg.get("gemini_api_key", ""))]
        if backups != list(cfg.get("gemini_backup_keys") or []):
            saved.append("Gemini backup keys")
        cfg["gemini_backup_keys"] = backups
        cfg_changed = True

    engine = (updates.get("tts_engine") or "").strip().lower()
    if engine:
        cfg["tts_engine"] = engine
        saved.append("Voice engine")
        cfg_changed = True

    if updates.get("gemini_tts_first_audio_seconds"):
        cfg["gemini_tts_first_audio_seconds"] = float(updates["gemini_tts_first_audio_seconds"])
        cfg_changed = True

    try:
        if cfg_changed:
            _write_json(API_FILE, cfg)
    except OSError as e:
        errors.append(f"Could not write api_keys.json: {e}")

    xk_key = (updates.get("xkiro_api_key") or "").strip()
    if xk_key:
        env["XKIRO_API_KEY"] = xk_key
        saved.append("xKiro key")
    xk_model = (updates.get("xkiro_model") or "").strip()
    if xk_model:
        env["XKIRO_MODEL"] = xk_model
        saved.append("xKiro model")

    mode = (updates.get("provider_mode") or "").strip().lower()
    if mode in PROVIDER_ORDERS and mode != provider_mode():
        env["AI_PROVIDER_ORDER"] = PROVIDER_ORDERS[mode]
        saved.append("Provider order")

    for key, value in env.items():
        os.environ[key] = value
        _set_env_file(key, value)

    return {"saved": saved, "errors": errors}


# ── Provider order (cloud first vs local first) ─────────────────────────────

PROVIDER_ORDERS = {
    "cloud": "gemini,aimlapi,xkiro,openrouter,ollama,local_gguf",
    "local": "ollama,local_gguf,gemini,aimlapi,xkiro,openrouter",
}


def provider_mode() -> str:
    """"local" when a local model leads AI_PROVIDER_ORDER, otherwise "cloud"."""
    order = os.getenv("AI_PROVIDER_ORDER", PROVIDER_ORDERS["cloud"])
    first = order.split(",", 1)[0].strip().lower()
    return "local" if first in ("ollama", "local_gguf") else "cloud"


# ── Gemini key rotation ─────────────────────────────────────────────────────

def gemini_keys() -> list[str]:
    """Primary key followed by the saved backup keys."""
    cfg = _read_json(API_FILE)
    saved = _clean_keys([cfg.get("gemini_api_key", "")]
                        + list(cfg.get("gemini_backup_keys") or []))
    live = os.getenv("GEMINI_API_KEY", "").strip()
    # A key set only in .env (never saved from Settings) still leads the list.
    return saved if (not live or live in saved) else [live] + saved


def rotate_gemini_key() -> str:
    """Switch the live GEMINI_API_KEY to the next saved key.

    Called when the current key runs out of quota.  Returns the new key, or ""
    when there is no other key to try.  Only the live environment changes; the
    saved primary key stays as the user set it.
    """
    keys = gemini_keys()
    if len(keys) < 2:
        return ""
    current = os.getenv("GEMINI_API_KEY", "").strip() or keys[0]
    try:
        nxt = keys[(keys.index(current) + 1) % len(keys)]
    except ValueError:
        nxt = keys[0]
    if nxt == current:
        return ""
    os.environ["GEMINI_API_KEY"] = nxt
    return nxt


# ── Key tests (used by the Settings "TEST" buttons) ─────────────────────────

GEMINI_API = "https://generativelanguage.googleapis.com/v1beta"


def _http_error(resp) -> str:
    try:
        err = resp.json().get("error", {})
        msg = err.get("message", "") if isinstance(err, dict) else str(err)
    except ValueError:
        msg = ""
    return f"HTTP {resp.status_code}: {(msg or resp.reason or '').strip()[:140]}"


def list_gemini_models(key: str, timeout: float = 8.0) -> list[str]:
    """Model ids this key can call with generateContent (raises on failure)."""
    import requests
    resp = requests.get(f"{GEMINI_API}/models", params={"pageSize": 200},
                        headers={"x-goog-api-key": key.strip()}, timeout=timeout)
    if not resp.ok:
        raise RuntimeError(_http_error(resp))
    out = []
    for m in resp.json().get("models", []):
        if "generateContent" in (m.get("supportedGenerationMethods") or []):
            name = m.get("name", "").removeprefix("models/")
            if name.startswith("gemini"):
                out.append(name)
    return sorted(set(out))


def test_gemini_key(key: str, model: str = "", timeout: float = 8.0) -> tuple[bool, str]:
    """Check a Gemini key (and that the chosen model exists for it)."""
    key = (key or "").strip()
    if not key:
        return False, "Enter a Gemini key first."
    if any(c.isspace() for c in key):
        return False, "The key contains spaces; copy it again."
    import requests
    model = (model or "").strip().removeprefix("models/")
    try:
        if model:
            resp = requests.get(f"{GEMINI_API}/models/{model}",
                                headers={"x-goog-api-key": key}, timeout=timeout)
            if resp.status_code == 404:
                return False, f"Key works, but model '{model}' was not found."
        else:
            resp = requests.get(f"{GEMINI_API}/models", params={"pageSize": 1},
                                headers={"x-goog-api-key": key}, timeout=timeout)
    except Exception as e:
        return False, f"Could not reach Google: {e.__class__.__name__}"
    if resp.ok:
        return True, f"Gemini key works{f' with {model}' if model else ''}."
    if resp.status_code in (400, 401, 403):
        return False, "Google rejected this key."
    return False, _http_error(resp)


def test_xkiro_key(key: str, model: str = "", timeout: float = 8.0) -> tuple[bool, str]:
    """Check an xKiro key against GET /models."""
    key = (key or "").strip()
    if not key:
        return False, "Enter an xKiro key first."
    import requests
    from core.providers.xkiro import _base_url
    try:
        resp = requests.get(f"{_base_url()}/models",
                            headers={"Authorization": f"Bearer {key}"}, timeout=timeout)
    except Exception as e:
        return False, f"Could not reach xKiro: {e.__class__.__name__}"
    if resp.status_code in (401, 403):
        return False, "xKiro rejected this key."
    if not resp.ok:
        return False, _http_error(resp)
    model = (model or "").strip()
    if model:
        try:
            ids = {m.get("id") for m in resp.json().get("data", [])}
        except ValueError:
            ids = set()
        if ids and model not in ids:
            return False, f"Key works, but model '{model}' is not offered."
    return True, "xKiro key works."


# ── Appearance & performance (config/ui_settings.json) ──────────────────────

UI_DEFAULTS = {
    "accent":        "#00AFFF",   # primary accent (blue)
    "accent2":       "#00FF88",   # secondary accent (green)
    "ambient_glow":  True,        # coloured background light behind the HUD
    "hud_quality":   "balanced",  # low | balanced | high  -> particle count
    "hud_fps":       "balanced",  # saver | balanced | smooth -> frame interval
    "auto_update":   True,        # core/updater.py: download and install new builds
}

HUD_PARTICLES = {"low": 450, "balanced": 900, "high": 1400}
# (idle ms, active ms) frame intervals for the centre HUD.
HUD_INTERVALS = {"saver": (100, 50), "balanced": (66, 33), "smooth": (33, 16)}


def _valid_hex(v) -> bool:
    v = str(v or "")
    return len(v) == 7 and v.startswith("#") and all(c in "0123456789abcdefABCDEF" for c in v[1:])


def load_ui_prefs() -> dict:
    """Appearance/performance prefs merged over defaults; never raises."""
    prefs = dict(UI_DEFAULTS)
    data = _read_json(UI_FILE)
    for k, default in UI_DEFAULTS.items():
        v = data.get(k, default)
        if k.startswith("accent") and not _valid_hex(v):
            v = default
        elif k == "hud_quality" and v not in HUD_PARTICLES:
            v = default
        elif k == "hud_fps" and v not in HUD_INTERVALS:
            v = default
        elif k in ("ambient_glow", "auto_update"):
            v = bool(v)
        prefs[k] = v
    return prefs


def save_ui_prefs(updates: dict) -> dict:
    """Merge and write UI prefs.  Returns {"saved": [...], "errors": [...]}."""
    current = load_ui_prefs()
    errors: list[str] = []
    changed: list[str] = []
    for k, v in updates.items():
        if k not in UI_DEFAULTS:
            continue
        if k.startswith("accent") and not _valid_hex(v):
            errors.append(f"'{v}' is not a colour like #00AFFF.")
            continue
        if current.get(k) != v:
            current[k] = v
            changed.append(k)
    if changed:
        try:
            _write_json(UI_FILE, current)
        except OSError as e:
            errors.append(f"Could not write ui_settings.json: {e}")
            changed = []
    return {"saved": changed, "errors": errors}


def _set_env_file(key: str, value: str) -> None:
    """Persist a provider value into .env so it survives restart."""
    try:
        from dotenv import set_key
        set_key(str(ENV_FILE), key, value)
    except Exception:
        # Best-effort — os.environ already carries the live value.
        pass


# ── User profile (memory/USER.md) ───────────────────────────────────────────

def _memory_store():
    """Return the shared MemoryStore with a fresh on-disk view."""
    from core.memory.memory_tool import get_memory_store
    store = get_memory_store()
    try:
        store.load_from_disk()
    except Exception:
        pass
    return store


def load_profile() -> dict:
    """Read the profile fields from USER.md entries ("key: value" blocks)."""
    store = _memory_store()
    result = {k: "" for k in PROFILE_KEYS}
    for entry in store.user_entries:
        key, _, value = entry.partition(":")
        key = key.strip().lower()
        if key in PROFILE_KEYS:
            result[key] = value.strip()
    return result


def save_profile(updates: dict) -> dict:
    """Upsert/remove profile entries atomically.  Returns {"saved": [...], "errors": [...]}.

    Manipulates the entry list directly (keyed by the leading "key:") rather than
    the MemoryStore's substring match — "city" would otherwise collide with
    "news_city" when both carry the same value.
    """
    saved: list[str] = []
    errors: list[str] = []
    store = _memory_store()
    from core.memory.memory_engine import ENTRY_DELIMITER

    try:
        with store._file_lock(store._path_for("user")):
            store.load_from_disk()
            touched: set[str] = set()
            result: list[str] = []
            for entry in store.user_entries:
                key = entry.partition(":")[0].strip().lower()
                if key in PROFILE_KEYS and key in updates:
                    touched.add(key)
                    value = (updates[key] or "").strip()
                    if value:
                        result.append(f"{key}: {value}")
                    # blank value -> drop the entry
                    continue
                result.append(entry)

            # New keys that weren't present get appended at the end.
            for key in PROFILE_KEYS:
                if key in updates and key not in touched:
                    value = (updates[key] or "").strip()
                    if value:
                        result.append(f"{key}: {value}")

            if len(ENTRY_DELIMITER.join(result)) > store.user_char_limit:
                errors.append(f"Profile would exceed the {store.user_char_limit:,} char limit.")
                return {"saved": [], "errors": errors}

            store.user_entries = result
            store.save_to_disk("user")
            # Rebuild the frozen snapshot used by the live system prompt.
            store.load_from_disk()
    except Exception as e:
        errors.append(str(e))
        return {"saved": [], "errors": errors}

    saved = [key for key in PROFILE_KEYS if key in updates]
    return {"saved": saved, "errors": errors}


def get_spoken_language() -> str:
    """Return the saved spoken-language setting ("" if none)."""
    try:
        return load_profile().get("language", "").strip()
    except Exception:
        return ""


# ── Social accounts (Settings → Social) ─────────────────────────────────────

def load_social() -> dict:
    """Current Instagram / YouTube setup for the Social page."""
    cfg = _read_json(API_FILE)
    try:
        from actions import social_youtube
        yt_status = social_youtube.status()
    except Exception as e:
        yt_status = f"Unavailable: {e}"
    return {
        "instagram_access_token": cfg.get("instagram_access_token", ""),
        "instagram_user_id":      cfg.get("instagram_user_id", ""),
        "instagram_page_id":      cfg.get("instagram_page_id", ""),
        "youtube_status":         yt_status,
    }


def save_social(updates: dict) -> dict:
    """Persist non-empty social fields. Blank fields are left unchanged.
    Returns {"saved": [...], "errors": [...]}."""
    saved: list[str] = []
    errors: list[str] = []

    client = (updates.get("youtube_client_secret") or "").strip()
    if client:
        try:
            from actions import social_youtube
            msg = social_youtube.save_client_secret(client)
            saved.append("YouTube client")
            if "Web client" in msg:
                errors.append("Use a Desktop app OAuth client for YouTube.")
        except Exception as e:
            errors.append(f"YouTube: {e}")

    try:
        from actions import social_instagram
        saved += social_instagram.save_credentials(
            updates.get("instagram_access_token", ""),
            updates.get("instagram_user_id", ""),
            updates.get("instagram_page_id", ""),
        )
    except Exception as e:
        errors.append(f"Instagram: {e}")

    return {"saved": saved, "errors": errors}
