"""
core/updater.py: keeps an installed IRA up to date with GitHub.

How it works
------------
1. Every merge to ``main`` publishes a GitHub Release
   (``.github/workflows/build-windows.yml``) whose ``version.json`` asset names
   the version and commit.  If no release exists yet, the latest commit on
   ``main`` is used instead (GitHub serves a zip of any commit).
2. On launch, and every few hours, IRA asks GitHub for the latest build and
   compares it with the installed one (``Application/version.json``, then
   ``Runtime/ira_version.json``, then ``git HEAD``).
3. A newer build is downloaded in the background and unpacked into
   ``Runtime/updates/``.  Nothing in the running install is touched.
4. When IRA closes (or the user clicks "Restart now") a small helper,
   ``core/update_apply.py``, is copied out of the install and started.  It waits
   for IRA to exit, swaps the files in place, installs new Python packages if
   ``requirements.txt`` changed, and starts IRA again.
   The packaged IRA.exe instead runs the new ``IRA-Setup.exe`` silently.

Only the standard library is used, so this module also runs on its own:

    Runtime\\.venv\\Scripts\\python.exe Application\\core\\updater.py --now

which is what ``Update IRA.bat`` does.  Turn automatic updates off by putting
``"auto_update": false`` in ``Application/core/config/ui_settings.json``.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

REPO   = "shakthiyuvan01-create/Ira-V1.0"
BRANCH = "main"
API    = f"https://api.github.com/repos/{REPO}"

# Packaged build (IRA.exe from the Setup installer) vs. a source install
# (Application/ + Runtime/.venv).  The packaged app updates by running the new
# IRA-Setup.exe; a source install swaps its files in place.
FROZEN      = bool(getattr(sys, "frozen", False))
SETUP_ASSET = "IRA-Setup.exe"

APP_DIR     = Path(__file__).resolve().parent.parent       # .../IRA/Application
ROOT_DIR    = APP_DIR.parent                               # .../IRA
if FROZEN:
    _EXE_DIR    = Path(sys.executable).resolve().parent
    RUNTIME_DIR = Path(os.getenv("LOCALAPPDATA") or Path.home()) / "IRA"
    APP_VERSION_FILE = _EXE_DIR / "version.json"
else:
    RUNTIME_DIR = ROOT_DIR / "Runtime"
    APP_VERSION_FILE = APP_DIR / "version.json"
UPDATES_DIR = RUNTIME_DIR / "updates"
STATE_FILE  = RUNTIME_DIR / "ira_version.json"
UI_SETTINGS = APP_DIR / "core" / "config" / "ui_settings.json"

CHECK_EVERY_S = 3 * 60 * 60          # periodic re-check while IRA is open
HTTP_TIMEOUT  = 20
USER_AGENT    = "IRA-Updater"


@dataclass
class UpdateInfo:
    sha: str
    version: str                 # "1.0.42", or a short sha when built from a commit
    url: str                     # zip to download
    notes: str = ""
    published: str = ""
    source: str = "release"      # "release" | "commit"
    staged_dir: Path | None = field(default=None, compare=False)

    @property
    def label(self) -> str:
        return f"v{self.version}" if self.source == "release" else f"build {self.version}"


# ── Settings / installed version ────────────────────────────────────────────

def auto_update_enabled() -> bool:
    if os.getenv("IRA_NO_AUTO_UPDATE"):
        return False
    try:
        data = json.loads(UI_SETTINGS.read_text(encoding="utf-8"))
        return bool(data.get("auto_update", True))
    except Exception:
        return True


def _read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _git_head() -> str:
    """Commit of a git-cloned install, read straight from .git (no git.exe needed)."""
    git = ROOT_DIR / ".git"
    try:
        head = (git / "HEAD").read_text(encoding="utf-8").strip()
        if not head.startswith("ref:"):
            return head
        ref = head.split(" ", 1)[1].strip()
        ref_file = git / ref
        if ref_file.exists():
            return ref_file.read_text(encoding="utf-8").strip()
        for line in (git / "packed-refs").read_text(encoding="utf-8").splitlines():
            if line.endswith(" " + ref):
                return line.split(" ", 1)[0]
    except Exception:
        pass
    return ""


def installed_version() -> dict:
    """{"sha": ..., "version": ...}; sha is "" when the build is unknown."""
    paths = (APP_VERSION_FILE,) if FROZEN else (STATE_FILE, APP_VERSION_FILE)
    for path in paths:
        data = _read_json(path)
        sha = data.get("sha") or data.get("commit")
        if sha:
            return {"sha": sha, "version": str(data.get("version", ""))}
    if FROZEN:
        return {"sha": "", "version": ""}
    sha = _git_head()
    return {"sha": sha, "version": sha[:7] if sha else ""}


def installed_label() -> str:
    v = installed_version()
    if not v["version"]:
        return "unknown build"
    return f"v{v['version']}" if "." in v["version"] else f"build {v['version']}"


# ── GitHub ──────────────────────────────────────────────────────────────────

def _get_json(url: str):
    req = urllib.request.Request(url, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": USER_AGENT,
    })
    with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as r:
        return json.loads(r.read().decode("utf-8"))


def _asset(rel: dict, name: str) -> dict | None:
    return next((a for a in rel.get("assets", []) if a.get("name") == name), None)


def latest_build() -> UpdateInfo | None:
    """Newest published build: the latest Release, else the head of main.

    Releases come from ``.github/workflows/build-windows.yml``: tag ``build-N``,
    assets ``IRA-Setup.exe``, ``IRA-portable.zip`` and ``version.json``
    (``{"version": "1.0.N", "commit": "<sha>"}``).
    """
    try:
        rel = _get_json(f"{API}/releases/latest")
        meta_asset = _asset(rel, "version.json")
        meta = _get_json(meta_asset["browser_download_url"]) if meta_asset else {}
        sha = meta.get("commit") or meta.get("sha") or ""
        version = str(meta.get("version") or rel.get("tag_name", "")).lstrip("v")
        if not sha:
            sha = _get_json(f"{API}/commits/{rel['tag_name']}").get("sha", "")
        if FROZEN:
            setup = _asset(rel, SETUP_ASSET)
            url = setup["browser_download_url"] if setup else ""
        else:
            url = f"https://codeload.github.com/{REPO}/zip/{sha}"
        if sha and url:
            return UpdateInfo(sha=sha, version=version, url=url,
                              notes=rel.get("body") or "",
                              published=rel.get("published_at", ""),
                              source="release")
    except urllib.error.HTTPError as e:
        if e.code != 404:                     # 404 = no releases yet
            raise
    if FROZEN:                                # the packaged app only installs releases
        return None
    c = _get_json(f"{API}/commits/{BRANCH}")
    sha = c["sha"]
    msg = (c.get("commit", {}).get("message") or "").strip()
    return UpdateInfo(
        sha=sha,
        version=sha[:7],
        url=f"https://codeload.github.com/{REPO}/zip/{sha}",
        notes=msg,
        published=c.get("commit", {}).get("committer", {}).get("date", ""),
        source="commit",
    )


def check_for_update() -> UpdateInfo | None:
    """Return the newer build, or None when IRA is up to date."""
    latest = latest_build()
    if latest is None:
        return None
    if latest.sha and latest.sha == installed_version()["sha"]:
        return None
    return latest


# ── Download + stage ────────────────────────────────────────────────────────

def _find_install_root(extracted: Path) -> Path:
    """The folder inside the zip that holds Application/ (zips wrap it in one folder)."""
    if (extracted / "Application").is_dir():
        return extracted
    for child in extracted.iterdir():
        if child.is_dir() and (child / "Application").is_dir():
            return child
    raise RuntimeError("Downloaded update does not contain IRA's Application folder.")


def _fetch(url: str, dest: Path, progress: Callable[[float], None] | None) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = r.read(256 * 1024)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if progress and total:
                progress(min(done / total, 1.0))
    os.replace(tmp, dest)


def download(info: UpdateInfo, progress: Callable[[float], None] | None = None) -> Path:
    """Download ``info`` into Runtime/updates/<sha>/ and return what to install.

    Source install: the unpacked folder that holds Application/.
    Packaged app:   the folder holding IRA-Setup.exe.
    """
    UPDATES_DIR.mkdir(parents=True, exist_ok=True)
    target = UPDATES_DIR / info.sha[:12]
    meta_file = target / "meta.json"
    meta = _read_json(meta_file)
    if meta.get("staged") and Path(meta["staged"]).exists():
        info.staged_dir = Path(meta["staged"])
        return info.staged_dir
    shutil.rmtree(target, ignore_errors=True)
    target.mkdir(parents=True)

    if FROZEN:
        _fetch(info.url, target / SETUP_ASSET, progress)
        root = target
    else:
        zip_path = target / "update.zip"
        _fetch(info.url, zip_path, progress)
        extract = target / "files"
        with zipfile.ZipFile(zip_path) as z:
            bad = z.testzip()
            if bad:
                raise RuntimeError(f"Update download is damaged ({bad}).")
            base = extract.resolve()
            for name in z.namelist():                 # refuse paths that escape the folder
                if not (extract / name).resolve().is_relative_to(base):
                    raise RuntimeError("Update zip contains an unsafe path.")
            z.extractall(extract)
        zip_path.unlink(missing_ok=True)
        root = _find_install_root(extract)
        (root / "Application" / "version.json").write_text(json.dumps({
            "version": info.version, "sha": info.sha, "published": info.published,
            "source": info.source,
        }, indent=2), encoding="utf-8")

    meta_file.write_text(json.dumps({
        "sha": info.sha, "version": info.version, "published": info.published,
        "source": info.source, "notes": info.notes[:4000], "staged": str(root),
    }, indent=2), encoding="utf-8")
    info.staged_dir = root
    _cleanup_old_downloads(keep=target)
    return root


def _cleanup_old_downloads(keep: Path) -> None:
    try:
        for p in UPDATES_DIR.iterdir():
            if p.is_dir() and p != keep and not p.name.startswith("backup-"):
                shutil.rmtree(p, ignore_errors=True)
    except OSError:
        pass


def staged_update() -> UpdateInfo | None:
    """A build that was downloaded earlier and is waiting to be installed."""
    try:
        current = installed_version()["sha"]
        for d in UPDATES_DIR.iterdir():
            meta = _read_json(d / "meta.json")
            staged = Path(meta["staged"]) if meta.get("staged") else None
            if staged and staged.exists() and meta.get("sha") and meta["sha"] != current:
                return UpdateInfo(sha=meta["sha"], version=str(meta.get("version", "")),
                                  url="", notes=meta.get("notes", ""),
                                  published=meta.get("published", ""),
                                  source=meta.get("source", "release"), staged_dir=staged)
    except OSError:
        pass
    return None


# ── Apply (hand-off to the helper) ──────────────────────────────────────────

def _python_for_helper() -> str:
    """pythonw.exe on Windows so the helper never flashes a console."""
    exe = Path(sys.executable)
    venv_py = RUNTIME_DIR / ".venv" / ("Scripts" if os.name == "nt" else "bin")
    for cand in (venv_py / "pythonw.exe", exe.with_name("pythonw.exe"),
                 venv_py / "python.exe", venv_py / "python", exe):
        if os.name != "nt" and cand.suffix == ".exe":
            continue
        if cand.exists():
            return str(cand)
    return sys.executable


def launch_apply(info: UpdateInfo, relaunch: bool = True, wait_pid: int | None = None) -> None:
    """Start the helper that installs ``info`` once IRA (``wait_pid``) has exited."""
    if not info.staged_dir:
        raise RuntimeError("Update has not been downloaded yet.")
    if FROZEN:
        # Inno Setup waits for / closes IRA itself and restarts it afterwards.
        subprocess.Popen([str(info.staged_dir / SETUP_ASSET), "/SILENT",
                          "/SUPPRESSMSGBOXES", "/NOCANCEL"],
                         creationflags=subprocess.DETACHED_PROCESS, close_fds=True)
        return
    UPDATES_DIR.mkdir(parents=True, exist_ok=True)
    helper = UPDATES_DIR / "update_apply.py"
    # Run a copy: the helper replaces the install's own copy of itself.
    src_helper = info.staged_dir / "Application" / "core" / "update_apply.py"
    if not src_helper.exists():
        src_helper = Path(__file__).with_name("update_apply.py")
    shutil.copy2(src_helper, helper)
    args = [
        _python_for_helper(), "-I", str(helper),
        "--pid", str(wait_pid if wait_pid is not None else os.getpid()),
        "--src", str(info.staged_dir),
        "--dest", str(ROOT_DIR),
        "--sha", info.sha,
        "--version", info.version,
        "--source", info.source,
        "--cleanup", str(UPDATES_DIR / info.sha[:12]),
    ]
    if relaunch:
        args.append("--relaunch")
    kw: dict = {"cwd": str(UPDATES_DIR), "close_fds": True}
    if os.name == "nt":
        kw["creationflags"] = (subprocess.DETACHED_PROCESS
                               | subprocess.CREATE_NEW_PROCESS_GROUP
                               | 0x08000000)            # CREATE_NO_WINDOW
    else:
        kw["start_new_session"] = True
    subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, **kw)


def last_result() -> dict:
    """What the helper wrote after the previous update ({} if none)."""
    return _read_json(UPDATES_DIR / "last_result.json")


# ── Background service used by the UI ───────────────────────────────────────

class UpdateService:
    """Checks on launch and every few hours, downloads quietly, then tells the UI.

    ``on_event(kind, info, extra)`` is called from a worker thread with kind in
    ``"available" | "progress" | "ready" | "error" | "uptodate"``.
    """

    def __init__(self, on_event: Callable[[str, UpdateInfo | None, object], None]):
        self._on_event = on_event
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self.ready: UpdateInfo | None = None

    def start(self, first_delay: float = 20.0) -> None:
        threading.Thread(target=self._loop, args=(first_delay,), daemon=True,
                         name="IRA-Updater").start()

    def stop(self) -> None:
        self._stop.set()

    def check_now(self, manual: bool = False) -> None:
        threading.Thread(target=self._check, args=(manual,), daemon=True,
                         name="IRA-UpdateCheck").start()

    def _loop(self, first_delay: float) -> None:
        if self._stop.wait(first_delay):
            return
        while not self._stop.is_set():
            if auto_update_enabled():
                self._check(manual=False)
            if self._stop.wait(CHECK_EVERY_S):
                return

    def _check(self, manual: bool) -> None:
        if not self._lock.acquire(blocking=False):
            return
        try:
            staged = staged_update()
            info = staged or check_for_update()
            if info is None:
                if manual:
                    self._on_event("uptodate", None, installed_label())
                return
            if self.ready and self.ready.sha == info.sha:
                if manual:
                    self._on_event("ready", self.ready, None)
                return
            if not info.staged_dir:
                self._on_event("available", info, None)
                download(info, lambda f: self._on_event("progress", info, f))
            self.ready = info
            self._on_event("ready", info, None)
        except Exception as e:                      # offline, rate-limited, disk full...
            print(f"[Updater] check failed: {e}")
            if manual:
                self._on_event("error", None, str(e))
        finally:
            self._lock.release()

    def apply_on_exit(self) -> None:
        """Install a downloaded update after IRA closes, without relaunching."""
        if self.ready and auto_update_enabled():
            try:
                launch_apply(self.ready, relaunch=False)
            except Exception as e:
                print(f"[Updater] could not hand off update: {e}")


# ── Command line: "Update IRA.bat" ──────────────────────────────────────────

def _cli(argv: list[str]) -> int:
    print(f"IRA updater  (installed: {installed_label()})")
    try:
        info = check_for_update()
    except Exception as e:
        print(f"Could not reach GitHub: {e}")
        return 1
    if info is None:
        print("IRA is already up to date.")
        return 0
    print(f"New {info.label} found. Downloading...")
    last = [-1]

    def _p(f: float) -> None:
        pct = int(f * 100)
        if pct // 10 != last[0]:
            last[0] = pct // 10
            print(f"  {pct}%")
    download(info, _p)
    relaunch = "--no-relaunch" not in argv
    # Nothing to wait for: pass our own pid, which exits right after this.
    launch_apply(info, relaunch=relaunch, wait_pid=os.getpid())
    print("Installing the update now. IRA will start when it is done"
          if relaunch else "Installing the update now.")
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli(sys.argv[1:]))
