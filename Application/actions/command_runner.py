"""
command_runner.py — IRA runs CMD / PowerShell commands for Yuvan.

Safety: commands that look destructive (delete, format, shutdown, registry
edits, etc.) are refused unless confirm=True is passed. IRA is instructed to
ask Yuvan for confirmation first, then re-run with confirm=true.
"""
import os
import subprocess
import sys
from pathlib import Path

# Substrings that flag a command as potentially destructive.
_DANGER = [
    "del ", "erase ", "rm ", "rm -", "rmdir", "rd /s", "remove-item", "ri ",
    "format ", "diskpart", "mkfs", "fdisk", "deltree", "cipher /w", "sdelete",
    "reg delete", "reg add", "shutdown", "restart-computer", "stop-computer",
    "takeown", "icacls", "net user", "bcdedit", "> ", "clear-content",
]


def _is_dangerous(cmd: str) -> bool:
    c = f" {cmd.lower()} "
    return any(tok in c for tok in _DANGER)


def run_command(parameters=None, response=None, player=None, session_memory=None) -> str:
    params  = parameters or {}
    cmd     = (params.get("command") or params.get("cmd") or "").strip()
    confirm = bool(params.get("confirm", False))
    shell = str(params.get("shell") or "powershell").strip().lower()
    cwd = str(params.get("working_directory") or "").strip()

    if not cmd:
        return "What command should I run, Yuvan?"

    try:
        from core.safety import classify_command
        verdict = classify_command(cmd)
        if verdict.blocked:
            # Never-list: no confirmation, spoken or on screen, unlocks these.
            return f"I won't run that, Yuvan. {verdict.reason}"
    except ImportError:
        pass

    if _is_dangerous(cmd) and not confirm:
        return (
            f"That command looks destructive, Yuvan:\n  {cmd}\n"
            "I won't run it until you confirm. Say 'yes, run it' and I will."
        )

    try:
        if sys.platform == "win32":
            if shell in {"cmd", "command prompt", "command_prompt"}:
                shell_name = "Command Prompt"
                full = ["cmd.exe", "/d", "/s", "/c", cmd]
            elif shell in {"powershell", "pwsh", "ps"}:
                shell_name = "PowerShell"
                executable = "pwsh.exe" if shell == "pwsh" else "powershell.exe"
                full = [executable, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", cmd]
            else:
                return "Choose 'cmd' or 'powershell' for the shell."
        else:
            shell_name = "Bash"
            full = ["bash", "-lc", cmd]
        run_cwd = Path(cwd).expanduser() if cwd else None
        if run_cwd is not None and not run_cwd.is_dir():
            return f"Working directory does not exist or is not a folder: {run_cwd}"
        proc = subprocess.run(
            full,
            cwd=str(run_cwd) if run_cwd else None,
            capture_output=True,
            text=True,
            timeout=60,
            encoding="utf-8",
            errors="replace",
            env=os.environ.copy(),
        )
        out  = ((proc.stdout or "") + (proc.stderr or "")).strip() or "(no output)"
        if len(out) > 1500:
            out = out[:1500] + "…"
        status = "success" if proc.returncode == 0 else f"exit code {proc.returncode}"
        location = f" in {run_cwd}" if run_cwd else ""
        return f"{shell_name} command finished ({status}){location}, Yuvan:\n{out}"
    except subprocess.TimeoutExpired:
        return "The command timed out after 60 seconds, Yuvan."
    except FileNotFoundError:
        return "I couldn't find the shell to run that, Yuvan."
    except Exception as e:
        return f"Command failed, Yuvan: {e}"
