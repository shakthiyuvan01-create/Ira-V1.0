"""Tidy a folder (the Desktop by default) into Images, Documents, Videos and so on.

IRA's own implementation. "preview" only reports what would move; "apply" moves the
files and can be undone with IRA's undo ("undo that"). Shortcuts, folders, hidden
files and anything already sorted are left where they are, and nothing is deleted.
"""
from __future__ import annotations

import shutil
from pathlib import Path

CATEGORIES = {
    "Images": {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".svg", ".heic", ".ico", ".tif", ".tiff"},
    "Documents": {".pdf", ".doc", ".docx", ".txt", ".rtf", ".odt", ".md", ".xls", ".xlsx", ".csv",
                  ".ppt", ".pptx", ".odp", ".ods", ".epub"},
    "Videos": {".mp4", ".mkv", ".mov", ".avi", ".wmv", ".webm", ".flv", ".m4v"},
    "Audio": {".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a", ".wma"},
    "Archives": {".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz"},
    "Installers": {".exe", ".msi", ".msix", ".appx", ".apk"},
    "Code": {".py", ".js", ".ts", ".html", ".css", ".json", ".java", ".c", ".cpp", ".cs", ".go",
             ".rs", ".ipynb", ".sql", ".sh", ".bat", ".ps1"},
    "3D Models": {".glb", ".gltf", ".obj", ".fbx", ".stl", ".blend"},
}
_KEEP = {".lnk", ".url", ".ini"}


def _plan(folder: Path) -> list[tuple[Path, Path]]:
    moves = []
    for item in sorted(folder.iterdir()):
        if not item.is_file() or item.name.startswith(".") or item.suffix.lower() in _KEEP:
            continue
        category = next((name for name, exts in CATEGORIES.items() if item.suffix.lower() in exts), None)
        if category is None:
            continue
        target = folder / category / item.name
        counter = 1
        while target.exists():
            target = folder / category / f"{item.stem} ({counter}){item.suffix}"
            counter += 1
        moves.append((item, target))
    return moves


def _summary(moves: list[tuple[Path, Path]]) -> str:
    counts: dict[str, int] = {}
    for _, target in moves:
        counts[target.parent.name] = counts.get(target.parent.name, 0) + 1
    return ", ".join(f"{n} to {cat}" for cat, n in sorted(counts.items(), key=lambda x: -x[1]))


def folder_organizer(parameters: dict | None = None, player=None) -> str:
    p = parameters or {}
    action = (p.get("action") or "preview").strip().lower()
    raw = str(p.get("path") or "").strip().strip('"')
    folder = Path(raw).expanduser() if raw else Path.home() / "Desktop"
    if not folder.is_dir():
        onedrive = Path.home() / "OneDrive" / "Desktop"
        folder = onedrive if not raw and onedrive.is_dir() else folder
    if not folder.is_dir():
        return f"I can't find the folder {folder}."

    moves = _plan(folder)
    if not moves:
        return f"{folder} is already tidy; nothing to move."
    if action != "apply":
        return (f"I would move {len(moves)} files in {folder}: {_summary(moves)}. "
                "Shortcuts and folders stay put. Say 'organize it' to do it; you can undo it afterwards.")

    done: list[tuple[Path, Path]] = []
    for source, target in moves:
        try:
            target.parent.mkdir(exist_ok=True)
            shutil.move(str(source), str(target))
            done.append((source, target))
        except OSError as exc:
            print(f"[Organizer] skipped {source.name}: {exc}")

    def _undo() -> str:
        restored = 0
        for source, target in reversed(done):
            try:
                if target.exists() and not source.exists():
                    shutil.move(str(target), str(source))
                    restored += 1
            except OSError:
                pass
        for category in {t.parent for _, t in done}:
            try:
                category.rmdir()  # only removes folders that are now empty
            except OSError:
                pass
        return f"Moved {restored} files back to {folder}."

    try:
        from core.undo import push_undo
        push_undo(f"organize {folder.name}", _undo)
    except Exception:
        pass
    skipped = len(moves) - len(done)
    return (f"Organized {folder}: {_summary(done)}." + (f" {skipped} files were in use and stayed put." if skipped else "")
            + " Say 'undo that' to put everything back.")


TOOL = {
    "name": "folder_organizer",
    "description": (
        "Tidy a folder (the Desktop by default) by moving files into Images, Documents, Videos, "
        "Audio, Archives, Installers, Code and 3D Models subfolders. action=preview reports what "
        "would move; action=apply moves them (undoable). Nothing is deleted."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "preview (default) or apply"},
            "path": {"type": "STRING", "description": "Folder to tidy; default is the Desktop"},
        },
        "required": [],
    },
    "handler": folder_organizer,
}
