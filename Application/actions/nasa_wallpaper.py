"""NASA Astronomy Picture of the Day as the desktop wallpaper.

Downloads the day's APOD image (the most recent day that has a still image,
since some days publish a video) into Application/Data/Wallpapers and sets it
as the Windows wallpaper. Uses NASA_API_KEY from .env, or NASA's DEMO_KEY.
"""
from __future__ import annotations

import ctypes
import os
import re
import sys
from datetime import date, timedelta
from pathlib import Path

import requests

_API = "https://api.nasa.gov/planetary/apod"
_WALLPAPER_DIR = Path(__file__).resolve().parents[1] / "Data" / "Wallpapers"
_SPI_SETDESKWALLPAPER = 20
_SPIF_UPDATE_AND_BROADCAST = 0x01 | 0x02


def _fetch_entry(day: date) -> dict:
    r = requests.get(
        _API,
        params={"api_key": os.getenv("NASA_API_KEY", "").strip() or "DEMO_KEY",
                "date": day.isoformat(), "thumbs": "true"},
        timeout=40,
    )
    if r.status_code == 429:
        raise RuntimeError("NASA's API rate limit was reached. Add a free NASA_API_KEY to .env.")
    r.raise_for_status()
    return r.json()


def _latest_image(start: date, attempts: int = 7) -> dict:
    """Walk back from `start` to the newest day whose APOD is a still image."""
    last_error = None
    for offset in range(attempts):
        day = start - timedelta(days=offset)
        try:
            entry = _fetch_entry(day)
        except requests.HTTPError as exc:
            last_error = exc  # today's entry may not be published yet
            continue
        if entry.get("media_type") == "image" and (entry.get("hdurl") or entry.get("url")):
            return entry
    raise RuntimeError(f"No still APOD image found in the last {attempts} days ({last_error}).")


def _download(entry: dict) -> Path:
    url = entry.get("hdurl") or entry["url"]
    suffix = Path(url.split("?")[0]).suffix.lower()
    if suffix not in (".jpg", ".jpeg", ".png", ".bmp"):
        suffix = ".jpg"
    slug = re.sub(r"[^A-Za-z0-9]+", "_", entry.get("title", "apod")).strip("_")[:60]
    _WALLPAPER_DIR.mkdir(parents=True, exist_ok=True)
    target = _WALLPAPER_DIR / f"apod_{entry.get('date', 'latest')}_{slug}{suffix}"
    if not target.is_file():
        with requests.get(url, timeout=60, stream=True) as r:
            r.raise_for_status()
            tmp = target.with_suffix(target.suffix + ".part")
            with open(tmp, "wb") as fh:
                for chunk in r.iter_content(1 << 16):
                    fh.write(chunk)
            tmp.replace(target)
    return target


def _set_wallpaper(path: Path) -> None:
    if sys.platform != "win32":
        raise RuntimeError("Setting the wallpaper is only supported on Windows.")
    ok = ctypes.windll.user32.SystemParametersInfoW(
        _SPI_SETDESKWALLPAPER, 0, str(path), _SPIF_UPDATE_AND_BROADCAST
    )
    if not ok:
        raise ctypes.WinError()


def nasa_wallpaper(parameters: dict | None = None, player=None) -> str:
    params = parameters or {}
    action = (params.get("action") or "set").strip().lower()
    requested = (params.get("date") or "").strip()
    try:
        start = date.fromisoformat(requested) if requested else date.today()
    except ValueError:
        return "Please give the date as YYYY-MM-DD."

    try:
        entry = _latest_image(start)
        title = entry.get("title", "Astronomy Picture of the Day")
        summary = (entry.get("explanation") or "").strip()
        first_sentences = " ".join(re.split(r"(?<=[.!?])\s+", summary)[:2])
        if action in ("info", "describe", "today"):
            return f"NASA's picture for {entry.get('date')} is \"{title}\". {first_sentences}"
        path = _download(entry)
        _set_wallpaper(path)
        if player is not None:
            try:
                player.write_log(f"SYS: Wallpaper set to NASA APOD: {title}")
            except Exception:
                pass
        return (f"Your wallpaper is now NASA's Astronomy Picture of the Day for "
                f"{entry.get('date')}: \"{title}\". {first_sentences}")
    except Exception as exc:
        return f"I couldn't update the NASA wallpaper: {exc}"


TOOL = {
    "name": "nasa_wallpaper",
    "description": (
        "Sets the desktop wallpaper to NASA's Astronomy Picture of the Day (APOD), "
        "or describes today's astronomy picture. Use for space wallpaper, NASA picture, "
        "or astronomy image requests."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "set (default) to change the wallpaper, or info to only describe the picture"},
            "date": {"type": "STRING", "description": "Optional date YYYY-MM-DD; defaults to today"},
        },
        "required": [],
    },
    "handler": nasa_wallpaper,
}
