"""Build IRA-Windows.zip: the download a new user extracts.

The zip holds one IRA folder with only what a person needs to see, plus the app:

    IRA/
        Setup IRA.bat
        Launch IRA.bat
        Install Shortcut.bat
        Application/        (hidden by Setup IRA once it has run)

Developer files at the top of the repository (README.md, docs, install-site,
render.yaml, Install-IRA.ps1, tests) are left out. Only files tracked by git are
packed, so keys, profiles, logs and Runtime\\.venv can never end up in the zip.

Usage (from anywhere inside the repository):
    python Application/tools/build_zip.py [--out dist/IRA-Windows.zip]
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ENTRY_POINTS = ("Setup IRA.bat", "Launch IRA.bat", "Install Shortcut.bat")
TOP = "IRA"


def tracked_files() -> list[str]:
    out = subprocess.run(
        ["git", "-C", str(REPO), "ls-files", "-z"],
        check=True, capture_output=True,
    ).stdout.decode("utf-8")
    return [p for p in out.split("\0") if p]


def wanted(path: str) -> bool:
    return path in ENTRY_POINTS or path.startswith("Application/")


def build(out: Path) -> int:
    files = [p for p in tracked_files() if wanted(p)]
    missing = [e for e in ENTRY_POINTS if e not in files]
    if missing:
        raise SystemExit(f"Missing entry points: {', '.join(missing)}")
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for rel in sorted(files):
            src = REPO / rel
            if src.is_file():
                zf.write(src, f"{TOP}/{rel}")
    return len(files)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=REPO / "dist" / "IRA-Windows.zip")
    args = ap.parse_args(argv)
    n = build(args.out)
    print(f"Wrote {args.out} ({n} files, {args.out.stat().st_size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
