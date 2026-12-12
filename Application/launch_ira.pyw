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
    log = open(RUNTIME / "ira_startup.log", "w", encoding="utf-8")
    subprocess.Popen(
        [_python(), str(APP / "core" / "main.py")],
        cwd=str(APP),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=log,
        stderr=subprocess.STDOUT,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


if __name__ == "__main__":
    main()
