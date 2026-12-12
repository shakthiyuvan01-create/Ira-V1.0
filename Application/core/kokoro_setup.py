"""
core/kokoro_setup.py: fetch IRA's offline Kokoro voice ahead of time.

Kokoro downloads its model (about 330 MB from Hugging Face) and an English
pronunciation model (spaCy en_core_web_sm, about 13 MB) the first time it is
used. On a new PC that happened in the middle of the first reply, so the voice
stayed silent. This module does the same download up front:

  * at install time, from "Setup IRA.bat" (or by hand):
        Runtime\\.venv\\Scripts\\python.exe Application\\core\\kokoro_setup.py
  * during first-run onboarding, as a fallback, with a progress bar.

Files go to the normal Hugging Face cache, exactly where Kokoro looks for them,
so nothing else in IRA has to change. Downloads resume if interrupted.
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, List, Optional

REPO_ID = "hexgrad/Kokoro-82M"
MODEL_FILES = ("config.json", "kokoro-v1_0.pth")
# af_heart is IRA's default and the voice every fallback path uses.
DEFAULT_VOICES = ("af_heart",)
SPACY_MODEL = "en_core_web_sm"
APPROX_TOTAL_MB = 330

# Only these voices are fetched by name; keeps a bad setting from building odd URLs.
_VOICE_OK = set("abcdefghijklmnopqrstuvwxyz0123456789_")


@dataclass
class Progress:
    """One progress update. fraction is 0.0 to 1.0 across the whole download."""
    stage: str
    done_bytes: int = 0
    total_bytes: int = 0

    @property
    def fraction(self) -> float:
        if self.total_bytes <= 0:
            return 0.0
        return max(0.0, min(1.0, self.done_bytes / self.total_bytes))

    def text(self) -> str:
        if self.total_bytes > 0:
            return (f"{self.stage}  {self.fraction * 100:.0f}%  ·  "
                    f"{self.done_bytes / 1e6:.0f} / {self.total_bytes / 1e6:.0f} MB")
        return self.stage


ProgressFn = Callable[[Progress], None]


# ── Checks ────────────────────────────────────────────────────────────────

def kokoro_installed() -> bool:
    """True when the kokoro package can be imported (it needs Python 3.10 to 3.12)."""
    return importlib.util.find_spec("kokoro") is not None


def _voices(voices: Optional[Iterable[str]]) -> List[str]:
    out: List[str] = []
    for v in list(DEFAULT_VOICES) + list(voices or []):
        v = (v or "").strip().lower()
        if v and set(v) <= _VOICE_OK and v not in out:
            out.append(v)
    return out


def needed_files(voices: Optional[Iterable[str]] = None) -> List[str]:
    return list(MODEL_FILES) + [f"voices/{v}.pt" for v in _voices(voices)]


def _cached(filename: str) -> bool:
    try:
        from huggingface_hub import try_to_load_from_cache
    except Exception:
        return False
    try:
        path = try_to_load_from_cache(REPO_ID, filename)
    except Exception:
        return False
    return isinstance(path, str) and os.path.isfile(path)


def missing_files(voices: Optional[Iterable[str]] = None) -> List[str]:
    return [f for f in needed_files(voices) if not _cached(f)]


def spacy_ready() -> bool:
    """True when the English pronunciation model is installed, or spaCy isn't used."""
    if importlib.util.find_spec("spacy") is None:
        return True
    return importlib.util.find_spec(SPACY_MODEL) is not None


def is_ready(voices: Optional[Iterable[str]] = None) -> bool:
    """True when Kokoro can speak without touching the internet."""
    return kokoro_installed() and not missing_files(voices) and spacy_ready()


# ── Download ──────────────────────────────────────────────────────────────

def _blobs_dir() -> Path:
    from huggingface_hub import constants
    return Path(constants.HF_HUB_CACHE) / ("models--" + REPO_ID.replace("/", "--")) / "blobs"


def _partial_bytes(blobs: Path) -> int:
    """Bytes written so far to the file Hugging Face is downloading."""
    total = 0
    try:
        for p in blobs.glob("*.incomplete"):
            try:
                total += p.stat().st_size
            except OSError:
                pass
    except OSError:
        pass
    return total


def _file_size(filename: str) -> int:
    try:
        from huggingface_hub import get_hf_file_metadata, hf_hub_url
        return int(get_hf_file_metadata(hf_hub_url(REPO_ID, filename)).size or 0)
    except Exception:
        return 0


def _install_spacy_model(report: ProgressFn) -> bool:
    if spacy_ready():
        return True
    report(Progress("Installing English pronunciation model…"))
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    r = subprocess.run(
        [sys.executable, "-m", "spacy", "download", SPACY_MODEL],
        capture_output=True, text=True, creationflags=flags,
    )
    importlib.invalidate_caches()
    if r.returncode != 0 or not spacy_ready():
        tail = (r.stderr or r.stdout or "").strip().splitlines()[-1:] or [""]
        report(Progress(f"Pronunciation model install failed: {tail[0][:140]}"))
        return False
    return True


def download(on_progress: Optional[ProgressFn] = None,
             voices: Optional[Iterable[str]] = None,
             retries: int = 3) -> bool:
    """Download everything Kokoro needs. Blocking: run it on a worker thread.

    Returns True when Kokoro is ready to speak offline. Progress updates go to
    on_progress (called from this thread and a small polling thread).
    """
    report: ProgressFn = on_progress or (lambda p: None)

    if not kokoro_installed():
        report(Progress("Kokoro is not installed (it needs Python 3.10 to 3.12). "
                        "IRA will use its online voice instead."))
        return False

    try:
        from huggingface_hub import hf_hub_download
        from huggingface_hub.utils import disable_progress_bars
    except Exception as e:
        report(Progress(f"huggingface_hub is missing: {e}"))
        return False
    disable_progress_bars()
    # A leftover offline flag would make every download fail instantly.
    for k in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE"):
        os.environ.pop(k, None)

    todo = missing_files(voices)
    if todo:
        report(Progress("Checking the voice download size…"))
        sizes = {f: _file_size(f) for f in todo}
        total = sum(sizes.values()) or APPROX_TOTAL_MB * 1_000_000
        done = 0
        blobs = _blobs_dir()
        current = {"stage": "Downloading IRA's voice"}
        stop = threading.Event()

        def _poll():
            while not stop.wait(0.3):
                report(Progress(current["stage"], min(done + _partial_bytes(blobs), total), total))

        poller = threading.Thread(target=_poll, daemon=True, name="IRA-KokoroProgress")
        poller.start()
        try:
            for f in todo:
                current["stage"] = ("Downloading IRA's voice" if f.endswith(".pth")
                                    else f"Downloading {Path(f).name}")
                last_err: Optional[Exception] = None
                for attempt in range(1, retries + 1):
                    try:
                        hf_hub_download(repo_id=REPO_ID, filename=f)
                        last_err = None
                        break
                    except Exception as e:  # network blip: the next try resumes
                        last_err = e
                        current["stage"] = f"Retrying {Path(f).name} ({attempt}/{retries})"
                        time.sleep(min(2 * attempt, 6))
                if last_err is not None:
                    stop.set()
                    report(Progress(f"Voice download failed: {str(last_err)[:160]}"))
                    return False
                done += sizes.get(f) or 0
        finally:
            stop.set()
            poller.join(timeout=1)
        report(Progress("Voice files downloaded", total, total))

    if not _install_spacy_model(report):
        return False

    ok = is_ready(voices)
    report(Progress("IRA's offline voice is ready" if ok else "Voice is not complete yet"))
    return ok


def verify(voice: str = "af_heart") -> Optional[str]:
    """Load Kokoro offline and render one word. Returns an error string, or None if OK."""
    os.environ["HF_HUB_OFFLINE"] = "1"
    try:
        from kokoro import KPipeline
        lang = (voice[:1] or "a").lower()
        pipe = KPipeline(lang_code=lang)
        for _, _, audio in pipe("hello", voice=voice):
            if audio is not None:
                return None
        return "Kokoro produced no audio"
    except Exception as e:
        return f"{type(e).__name__}: {e}"
    finally:
        os.environ.pop("HF_HUB_OFFLINE", None)


# ── Command line (used by Setup IRA.bat) ──────────────────────────────────

def _bar(p: Progress) -> str:
    if p.total_bytes <= 0:
        return p.stage
    width = 30
    filled = int(width * p.fraction)
    return f"[{'#' * filled}{'.' * (width - filled)}] {p.text()}"


def main(argv: Optional[List[str]] = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Download IRA's offline Kokoro voice.")
    ap.add_argument("--voice", action="append", default=[],
                    help="extra Kokoro voice to fetch, e.g. bf_emma (af_heart is always fetched)")
    ap.add_argument("--no-verify", action="store_true",
                    help="skip the test that loads Kokoro and renders one word")
    ap.add_argument("--check", action="store_true",
                    help="only report whether the voice is ready (exit 0 = ready)")
    args = ap.parse_args(argv)

    if args.check:
        ready = is_ready(args.voice)
        print("Kokoro voice ready." if ready else
              f"Kokoro voice not ready. Missing: {', '.join(missing_files(args.voice)) or 'pronunciation model'}")
        return 0 if ready else 1

    lock = threading.Lock()
    last = {"line": ""}

    def show(p: Progress):
        line = _bar(p)
        with lock:
            if line == last["line"]:
                return
            pad = max(0, len(last["line"]) - len(line))
            if p.total_bytes > 0 and p.done_bytes < p.total_bytes:
                sys.stdout.write("\r" + line + " " * pad)
            else:
                sys.stdout.write("\r" + line + " " * pad + "\n")
            sys.stdout.flush()
            last["line"] = "" if not (p.total_bytes and p.done_bytes < p.total_bytes) else line

    print(f"Fetching IRA's offline voice (Kokoro, about {APPROX_TOTAL_MB} MB, one time only)…")
    if not download(show, args.voice):
        if not kokoro_installed():
            return 1
        print("\nThe voice did not finish downloading. IRA still works and will try again "
              "during first-run setup.")
        return 1
    if not args.no_verify:
        print("Testing the voice…")
        err = verify((args.voice or list(DEFAULT_VOICES))[0])
        if err:
            print(f"Kokoro is downloaded but could not start: {err}")
            return 2
        print("Voice test passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
