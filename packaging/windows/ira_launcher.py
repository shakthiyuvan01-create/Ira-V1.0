"""Entry point for the packaged IRA.exe (PyInstaller one-folder build).

Why this file exists instead of pointing PyInstaller at core/main.py:

* IRA's modules locate their files with ``Path(__file__).parent.parent``.
  Running ``core.main`` as a module (not as a loose script) keeps ``__file__``
  at ``<install dir>/core/main.pyc``, so those paths resolve to the install
  folder exactly as they resolve to ``Application/`` in a source checkout.

* IRA starts helper processes with ``sys.executable`` (``-c code``,
  ``-m playwright install``, ``some_script.py``, ``-m http.server`` ...).
  In the packaged app ``sys.executable`` is IRA.exe, so without help each of
  those calls would open a second copy of IRA. This launcher recognises the
  usual interpreter command lines and behaves like ``python`` for them.

Extra switches handled here:
    IRA.exe --console        show a console window with IRA's log output
    IRA.exe --selftest FILE  import IRA and its heavy packages, write a report
                             to FILE and exit (used by CI)
    IRA.exe --setup-voice    download the offline Kokoro voice, then exit
    IRA.exe --version        write the version to stdout (or a message box)
"""
from __future__ import annotations

import multiprocessing
import os
import runpy
import sys

# Interpreter flags that take no argument and may precede -c / -m / script.
_NO_ARG_FLAGS = {"-u", "-B", "-E", "-s", "-S", "-I", "-O", "-OO", "-q", "-b", "-bb", "-d", "-v"}


def _app_dir() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    # Running the launcher from a source checkout: packaging/windows/ -> Application/
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "Application"))


def _ensure_streams() -> None:
    """A windowed exe starts with sys.stdout/stderr set to None. If the parent
    gave us real handles (pipes, files), use them so helper commands can
    report results; otherwise fall back to a sink that never raises."""
    for name, fd in (("stdout", 1), ("stderr", 2)):
        if getattr(sys, name) is not None:
            continue
        stream = None
        try:
            stream = open(fd, "w", encoding="utf-8", errors="replace", closefd=False)
        except OSError:
            stream = None
        if stream is None:
            stream = open(os.devnull, "w", encoding="utf-8")
        setattr(sys, name, stream)


def _attach_console() -> None:
    """Open a console window and route output to it (IRA.exe --console)."""
    if os.name != "nt":
        return
    try:
        import ctypes

        ctypes.windll.kernel32.AllocConsole()
        ctypes.windll.kernel32.SetConsoleOutputCP(65001)
        sys.stdout = open("CONOUT$", "w", encoding="utf-8", errors="replace", buffering=1)
        sys.stderr = sys.stdout
        sys.stdin = open("CONIN$", "r", encoding="utf-8", errors="replace")
    except Exception:
        pass


def _python_shim(args: list[str]) -> bool:
    """Act like ``python`` for interpreter-style command lines.

    Returns False when *args* is not one, so the normal app starts instead.
    SystemExit raised by the code we run propagates as the process exit code.
    """
    i = 0
    while i < len(args):
        a = args[i]
        if a in _NO_ARG_FLAGS:
            i += 1
        elif a == "-X" or a == "-W":
            i += 2
        elif a.startswith("-X") or a.startswith("-W"):
            i += 1
        else:
            break
    rest = args[i:]
    if not rest:
        return False
    head = rest[0]

    if head == "-c" and len(rest) >= 2:
        sys.argv = ["-c", *rest[2:]]
        code = compile(rest[1], "<string>", "exec")
        exec(code, {"__name__": "__main__", "__builtins__": __builtins__})
        return True

    if head == "-m" and len(rest) >= 2:
        module = rest[1]
        if module in ("pip", "ensurepip", "venv"):
            print(
                f"IRA.exe: '{module}' is not available in the installed app. "
                "Every package IRA needs is already bundled.",
                file=sys.stderr,
            )
            raise SystemExit(1)
        sys.argv = [module, *rest[2:]]
        runpy.run_module(module, run_name="__main__", alter_sys=True)
        return True

    if head.lower().endswith((".py", ".pyw")) and os.path.isfile(head):
        script = os.path.abspath(head)
        sys.argv = [script, *rest[1:]]
        sys.path.insert(0, os.path.dirname(script))
        runpy.run_path(script, run_name="__main__")
        return True

    return False


def _read_version(app_dir: str) -> str:
    try:
        import json

        with open(os.path.join(app_dir, "version.json"), encoding="utf-8") as f:
            return str(json.load(f).get("version", "dev"))
    except Exception:
        return "dev"


def _selftest(report_path: str) -> int:
    """Import IRA and the packages most likely to break when frozen."""
    import importlib
    import traceback

    modules = [
        "core.main",
        "PyQt6.QtWidgets",
        "PyQt6.QtWebEngineWidgets",
        "numpy",
        "cv2",
        "sounddevice",
        "soundfile",
        "google.genai",
        "edge_tts",
        "playwright.sync_api",
        "mediapipe",
        "openwakeword",
        "kokoro",
        "en_core_web_sm",
    ]
    lines, failed = [], 0
    for name in modules:
        try:
            importlib.import_module(name)
            lines.append(f"OK    {name}")
        except BaseException as exc:  # noqa: BLE001 - report everything
            failed += 1
            lines.append(f"FAIL  {name}: {exc!r}")
            lines.append(traceback.format_exc())
    lines.append(f"version {_read_version(_app_dir())}")
    lines.append("RESULT " + ("PASS" if failed == 0 else f"FAIL ({failed})"))
    with open(report_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return 0 if failed == 0 else 1


def _setup_voice() -> int:
    try:
        from core import kokoro_setup  # added by the Kokoro bundling work
    except ImportError:
        return 0  # nothing to do in builds without it
    return int(kokoro_setup.main(["--no-verify"]) or 0)


def main() -> None:
    multiprocessing.freeze_support()  # child processes of multiprocessing
    _ensure_streams()

    app_dir = _app_dir()
    # Same import roots as "python core/main.py": the script's own folder
    # (core/, so "import config" finds core/config) and Application/.
    for p in (os.path.join(app_dir, "core"), app_dir):  # app_dir ends up first
        if p in sys.path:
            sys.path.remove(p)
        sys.path.insert(0, p)
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")

    args = sys.argv[1:]
    if _python_shim(args):
        return

    os.chdir(app_dir)  # same working dir the .bat/.vbs launchers used

    if "--version" in args:
        print(_read_version(app_dir))
        return
    if "--selftest" in args:
        idx = args.index("--selftest")
        report = args[idx + 1] if idx + 1 < len(args) else os.path.join(app_dir, "selftest.txt")
        raise SystemExit(_selftest(report))
    if "--setup-voice" in args:
        raise SystemExit(_setup_voice())
    if "--console" in args:
        _attach_console()

    sys.argv = [sys.argv[0]] + [a for a in args if a != "--console"]
    runpy.run_module("core.main", run_name="__main__", alter_sys=True)


if __name__ == "__main__":
    main()
