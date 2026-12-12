"""Keep the IRA folder down to three things a person needs to see.

After setup the IRA folder should show only:

    Setup IRA.bat       Launch IRA.bat       Install Shortcut.bat

Everything else at the top of the folder (Application, Runtime, README.md, docs,
install-site and so on) is given Windows' "hidden" attribute. Nothing is moved or
deleted, so updates, git and IRA itself keep working. Turn on "Hidden items" in File
Explorer's View menu to see them again.

It also removes the "downloaded from the internet" mark (the Zone.Identifier stream)
from every file in the folder. Smart App Control refuses to open .bat and .lnk files
that carry that mark, and its dialog has no "Run anyway" button.

Usage:  Runtime\\.venv\\Scripts\\python.exe Application\\tools\\tidy_folder.py [--hide-only]
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# The only things a person should see in the IRA folder.
VISIBLE = {"setup ira.bat", "launch ira.bat", "install shortcut.bat"}

FILE_ATTRIBUTE_HIDDEN = 0x2
INVALID_FILE_ATTRIBUTES = 0xFFFFFFFF


def _set_hidden(path: Path, hidden: bool) -> bool:
    if os.name != "nt":
        return False
    import ctypes

    k32 = ctypes.windll.kernel32
    k32.GetFileAttributesW.restype = ctypes.c_uint32
    attrs = k32.GetFileAttributesW(str(path))
    if attrs == INVALID_FILE_ATTRIBUTES:
        return False
    new = (attrs | FILE_ATTRIBUTE_HIDDEN) if hidden else (attrs & ~FILE_ATTRIBUTE_HIDDEN)
    if new == attrs:
        return True
    return bool(k32.SetFileAttributesW(str(path), new))


def hide_clutter(root: Path = ROOT) -> int:
    """Hide every top-level item except the three entry points. Returns how many."""
    count = 0
    for entry in root.iterdir():
        keep = entry.name.lower() in VISIBLE
        if _set_hidden(entry, not keep) and not keep:
            count += 1
    return count


def unblock_all(root: Path = ROOT) -> int:
    """Delete the Zone.Identifier stream from every file. Returns how many had one."""
    if os.name != "nt":
        return 0
    count = 0
    skip = {".venv", "node_modules", ".git", "__pycache__"}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in skip]
        for name in filenames:
            stream = os.path.join(dirpath, name) + ":Zone.Identifier"
            try:
                os.remove(stream)
                count += 1
            except OSError:
                pass  # no mark on this file, which is the normal case
    return count


def main(argv: list[str]) -> int:
    if "--hide-only" not in argv:
        n = unblock_all()
        print(f"Cleared the internet mark from {n} file(s).")
    n = hide_clutter()
    print(f"Tidied the IRA folder: {n} item(s) hidden. You'll see Setup IRA, Launch IRA and Install Shortcut.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
