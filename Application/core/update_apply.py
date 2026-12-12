"""
core/update_apply.py: installs a downloaded IRA update.  Started by core/updater.py.

It runs from a copy in Runtime/updates/ (never from the install it replaces) and
uses only the standard library.  Steps:

  1. wait for IRA (``--pid``) to exit
  2. back up every file it is about to replace into Runtime/updates/backup-<time>/
  3. copy the new build over the install:
       * code and app files are replaced
       * personal data files (persona, memory, config) are only added, never overwritten
       * files that the previous update installed but the new build dropped are removed
     If anything fails, the backup is restored and IRA starts on the old build.
  4. install Python packages when Application/requirements.txt changed
  5. record the new version in Runtime/ira_version.json and start IRA again

Everything is logged to Runtime/updates/update.log.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

# Personal data shipped as starter files: add when missing, never overwrite.
KEEP_USER_COPY_DIRS = (
    "Application/core/persona/",
    "Application/core/core/persona/",
    "Application/core/memory/",
    "Application/memory/",
    "Application/core/config/",
    "Application/core/data/",
)
CODE_SUFFIXES = {".py", ".pyw", ".js", ".ts", ".tsx", ".html", ".css", ".qss", ".svg"}
SKIP_TOP = {".git", "Runtime"}

LOG: Path | None = None


def log(msg: str) -> None:
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {msg}"
    try:
        print(line)
    except Exception:
        pass
    if LOG:
        try:
            with LOG.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass


# ── Waiting for IRA ─────────────────────────────────────────────────────────

def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        SYNCHRONIZE = 0x00100000
        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(SYNCHRONIZE, False, pid)
        if not h:
            return False
        try:
            return k32.WaitForSingleObject(h, 0) == 0x102      # WAIT_TIMEOUT
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def wait_for_exit(pid: int, timeout: float = 120.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if not _pid_alive(pid):
            time.sleep(1.0)            # let Windows release file handles
            return True
        time.sleep(0.5)
    return False


# ── File helpers ────────────────────────────────────────────────────────────

def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _list_files(root: Path) -> list[str]:
    out = []
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        rel = p.relative_to(root).as_posix()
        if rel.split("/", 1)[0] in SKIP_TOP or "__pycache__/" in rel:
            continue
        out.append(rel)
    return sorted(out)


def keep_user_copy(rel: str) -> bool:
    if not rel.startswith(KEEP_USER_COPY_DIRS):
        return False
    return Path(rel).suffix.lower() not in CODE_SUFFIXES


def _copy(src: Path, dst: Path, tries: int = 10) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    for i in range(tries):
        try:
            shutil.copy2(src, dst)
            return
        except PermissionError:                # file still locked by antivirus/indexer
            if i == tries - 1:
                raise
            time.sleep(0.5 * (i + 1))


# ── Install ─────────────────────────────────────────────────────────────────

def plan(src: Path, dest: Path, old_manifest: list[str]) -> tuple[list[str], list[str]]:
    """(files to write, files to delete)."""
    new_files = _list_files(src)
    writes = [rel for rel in new_files
              if not (keep_user_copy(rel) and (dest / rel).exists())]
    new_set = set(new_files)
    deletes = [rel for rel in old_manifest
               if rel not in new_set and not keep_user_copy(rel) and (dest / rel).is_file()]
    return writes, deletes


def install(src: Path, dest: Path, backup: Path, state_dir: Path) -> list[str]:
    manifest_file = state_dir / "ira_update_manifest.json"
    try:
        old_manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    except Exception:
        old_manifest = []
    writes, deletes = plan(src, dest, old_manifest)
    log(f"Installing {len(writes)} files, removing {len(deletes)} old files")

    replaced: list[str] = []
    created: list[str] = []
    try:
        for rel in writes + deletes:
            d = dest / rel
            if d.is_file():
                _copy(d, backup / rel)
        for rel in writes:
            d = dest / rel
            (replaced if d.exists() else created).append(rel)
            _copy(src / rel, d)
        for rel in deletes:
            (dest / rel).unlink(missing_ok=True)
    except Exception as e:
        log(f"Install failed ({e!r}); restoring the previous version")
        for rel in created:
            try:
                (dest / rel).unlink(missing_ok=True)
            except OSError:
                pass
        for p in backup.rglob("*"):
            if p.is_file():
                try:
                    _copy(p, dest / p.relative_to(backup))
                except Exception as e2:
                    log(f"  could not restore {p}: {e2!r}")
        raise
    manifest_file.write_text(json.dumps(_list_files(src)), encoding="utf-8")
    return writes


def venv_python(dest: Path) -> Path | None:
    for p in (dest / "Runtime" / ".venv" / "Scripts" / "python.exe",
              dest / "Runtime" / ".venv" / "bin" / "python"):
        if p.exists():
            return p
    return None


def install_requirements(dest: Path) -> bool:
    py = venv_python(dest)
    req = dest / "Application" / "requirements.txt"
    if not py or not req.exists():
        log("No IRA Python environment found; skipping package install")
        return True
    log("requirements.txt changed; installing new packages")
    kw: dict = {}
    if os.name == "nt":
        kw["creationflags"] = subprocess.CREATE_NEW_CONSOLE   # let the user see progress
    r = subprocess.run([str(py), "-m", "pip", "install", "-r", str(req)],
                       cwd=str(dest), **kw)
    log(f"pip finished with code {r.returncode}")
    return r.returncode == 0


def relaunch(dest: Path) -> None:
    kw: dict = {"cwd": str(dest), "close_fds": True}
    if os.name == "nt":
        # Same route as the IRA icon: signed pythonw.exe + launch_ira.pyw, which
        # Smart App Control allows (it blocks the old Launch IRA.vbs).
        launcher = dest / "Application" / "launch_ira.pyw"
        pythonw = dest / "Runtime" / ".venv" / "Scripts" / "pythonw.exe"
        if launcher.exists() and pythonw.exists():
            subprocess.Popen([str(pythonw), str(launcher)],
                             **{**kw, "creationflags": subprocess.DETACHED_PROCESS})
            return
        vbs = dest / "Launch IRA.vbs"
        if vbs.exists():
            subprocess.Popen(["wscript.exe", str(vbs)], **kw)
            return
        kw["creationflags"] = subprocess.DETACHED_PROCESS
    else:
        kw["start_new_session"] = True
    py = venv_python(dest) or Path(sys.executable)
    subprocess.Popen([str(py), str(dest / "Application" / "core" / "main.py")],
                     **{**kw, "cwd": str(dest / "Application")})


def main(argv: list[str] | None = None) -> int:
    global LOG
    ap = argparse.ArgumentParser()
    ap.add_argument("--pid", type=int, required=True)
    ap.add_argument("--src", required=True)
    ap.add_argument("--dest", required=True)
    ap.add_argument("--sha", required=True)
    ap.add_argument("--version", default="")
    ap.add_argument("--source", default="release")
    ap.add_argument("--relaunch", action="store_true")
    ap.add_argument("--cleanup", default="", help="download folder to delete after success")
    a = ap.parse_args(argv)

    src, dest = Path(a.src), Path(a.dest)
    state_dir = dest / "Runtime"
    updates = state_dir / "updates"
    updates.mkdir(parents=True, exist_ok=True)
    LOG = updates / "update.log"
    log(f"=== IRA update to {a.version or a.sha[:7]} ===")

    result = {"ok": False, "version": a.version, "sha": a.sha, "time": time.time()}
    if not wait_for_exit(a.pid):
        log("IRA did not close within 2 minutes; update postponed")
        result["error"] = "IRA was still running."
        (updates / "last_result.json").write_text(json.dumps(result), encoding="utf-8")
        return 1

    if not (src / "Application" / "core" / "main.py").is_file():
        log(f"Downloaded update at {src} is incomplete; nothing changed")
        result["error"] = "The downloaded update was incomplete."
        (updates / "last_result.json").write_text(json.dumps(result), encoding="utf-8")
        if a.relaunch:
            relaunch(dest)
        return 1

    req = dest / "Application" / "requirements.txt"
    old_req = _sha(req) if req.exists() else ""
    backup = updates / f"backup-{time.strftime('%Y%m%d-%H%M%S')}"
    try:
        install(src, dest, backup, state_dir)
        new_req = _sha(req) if req.exists() else ""
        if new_req != old_req:
            install_requirements(dest)
        (state_dir / "ira_version.json").write_text(json.dumps({
            "version": a.version, "sha": a.sha, "source": a.source,
            "installed": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }, indent=2), encoding="utf-8")
        result["ok"] = True
        log("Update installed")
        if a.cleanup and Path(a.cleanup).resolve().parent == updates.resolve():
            shutil.rmtree(a.cleanup, ignore_errors=True)             # the download
        for old in sorted(updates.glob("backup-*"))[:-2]:           # keep 2 backups
            shutil.rmtree(old, ignore_errors=True)
    except Exception as e:
        result["error"] = str(e)
    (updates / "last_result.json").write_text(json.dumps(result), encoding="utf-8")

    if a.relaunch:
        try:
            relaunch(dest)
            log("IRA restarted")
        except Exception as e:
            log(f"Could not restart IRA: {e!r}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
