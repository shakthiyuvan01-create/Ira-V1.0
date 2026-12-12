"""Quiet launcher for IRA, used by the Desktop shortcut.

Runs with the venv's pythonw.exe (signed by the Python Software Foundation), so it
works when Smart App Control blocks unsigned script hosts such as Launch IRA.vbs.
It starts core/main.py with the venv's python.exe, with no console window, and writes
everything it prints to Runtime/ira_startup.log, exactly like Launch IRA.vbs did.
"""
import os
import subprocess
import sys
from pathlib import Path

APP = Path(__file__).resolve().parent
ROOT = APP.parent
RUNTIME = ROOT / "Runtime"


def _python() -> str:
    here = Path(sys.executable)
    console = here.with_name("python.exe")
    if console.exists():
        return str(console)
    venv = RUNTIME / ".venv" / "Scripts" / "python.exe"
    return str(venv) if venv.exists() else "python.exe"


def main() -> None:
    RUNTIME.mkdir(exist_ok=True)
    env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    log_path = RUNTIME / "ira_startup.log"
    log = open(log_path, "w", encoding="utf-8")
    proc = subprocess.Popen(
        [_python(), str(APP / "core" / "main.py")],
        cwd=str(APP),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=log,
        stderr=subprocess.STDOUT,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    _tidy_folder()
    _report_early_crash(proc, log_path)


def _tidy_folder() -> None:
    """Keep the IRA folder showing only Setup IRA, Launch IRA and Install Shortcut."""
    try:
        sys.path.insert(0, str(APP / "tools"))
        import tidy_folder

        tidy_folder.hide_clutter()
    except Exception:  # noqa: BLE001 - cosmetic only, never block the launch
        pass


def _report_early_crash(proc: subprocess.Popen, log_path: Path, wait_s: float = 25.0) -> None:
    """There is no console window, so if IRA dies while starting, say so in a dialog."""
    try:
        code = proc.wait(timeout=wait_s)
    except subprocess.TimeoutExpired:
        return  # still running: started fine
    if code == 0:
        return
    try:
        tail = log_path.read_text(encoding="utf-8", errors="replace").strip().splitlines()[-12:]
    except OSError:
        tail = []
    debug = APP / "tools" / "Launch IRA (debug).bat"
    text = (
        "IRA closed while starting.\n\n"
        + ("\n".join(tail) + "\n\n" if tail else "")
        + f"Full log: {log_path}\n"
        + f"To see every message, run: {debug}\n"
        + "Running Setup IRA again fixes most start-up problems."
    )
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, "IRA", 0x10)  # MB_ICONERROR
    except Exception:  # noqa: BLE001
        pass


if __name__ == "__main__":
    main()
