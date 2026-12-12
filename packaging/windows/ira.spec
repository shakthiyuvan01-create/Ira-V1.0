# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for IRA (one-folder build).

Build from the repository root:

    pyinstaller --noconfirm --clean --distpath dist --workpath build packaging/windows/ira.spec

Output: dist/IRA/IRA.exe plus everything it needs. ``contents_directory='.'``
keeps the folder laid out like Application/ (core/, actions/, assets/ next to
IRA.exe), which is what IRA's ``Path(__file__).parent.parent`` lookups expect.

The Python source of IRA itself is also copied in as plain files, because
several loaders discover features by globbing ``actions/*.py``, ``plugins/*.py``
and so on. Third-party packages stay compiled inside the bundle.

Environment variables read here:
    IRA_VERSION   e.g. 1.0.42 (defaults to 1.0.0)
    IRA_COMMIT    git commit the build came from (optional)
"""
import json
import os
import re
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, copy_metadata

SPEC_DIR = Path(SPECPATH).resolve()
ROOT = SPEC_DIR.parents[1]
APP = ROOT / "Application"
BUILD_TMP = ROOT / "build" / "ira-generated"
BUILD_TMP.mkdir(parents=True, exist_ok=True)

VERSION = os.environ.get("IRA_VERSION", "1.0.0").strip() or "1.0.0"
COMMIT = os.environ.get("IRA_COMMIT", "").strip()

# ── IRA's own code ────────────────────────────────────────────────────────
# Folders that hold IRA's Python code. Everything under them is imported as a
# hidden import (so PyInstaller finds their dependencies) and copied as data.
CODE_DIRS = ["core", "actions", "agents", "plugins", "smart_home", "iris_connect",
             "memory", "roomhub", "dashboard"]
TOP_LEVEL_MODULES = ["plugin_manager", "smart_home_page", "snake_game"]

# Never ship these (secrets, per-user data, dev-only or unrelated sub-projects).
SKIP_DIRS = {"__pycache__", ".venv", "venv", "node_modules", ".next", "tests",
             "_scratch", "staging", ".git", "orb-ui", "brahma-connect-android",
             "Data", "reports", "certs"}
SKIP_FILES = {
    ".env", "api_keys.json", "ui_settings.json", "firebase_config.json",
    "smart_home.key", "learned_rules.json", "user_profile.json",
    "user_profile.backup.json", "contacts.json", "MEMORY.md.lock",
    "chat_history.jsonl", "clipboard_history.json", "long_term.json",
    "benchmarks.json", "CLAUDE.md",
}
SKIP_SUFFIXES = (".pyc", ".pyo", ".db", ".sqlite3", ".log", ".lock", ".tmp")
# core/memory keeps personal notes next to code; ship only the code there.
MEMORY_DATA = {("core", "memory", "MEMORY.md"), ("core", "memory", "USER.md")}

IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _skip_file(rel: Path) -> bool:
    name = rel.name
    if name in SKIP_FILES or name.endswith(SKIP_SUFFIXES) or ".bak" in name:
        return True
    return tuple(rel.parts) in MEMORY_DATA


def app_files():
    """(source, dest_dir) pairs for every shippable file under Application/."""
    pairs = []
    for top in CODE_DIRS + ["assets", "docs"]:
        base = APP / top
        if not base.exists():
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            for fn in filenames:
                src = Path(dirpath) / fn
                rel = src.relative_to(APP)
                if _skip_file(rel):
                    continue
                pairs.append((str(src), str(rel.parent)))
    for name in ["requirements.txt", ".env.example", "README.md"] + [m + ".py" for m in TOP_LEVEL_MODULES]:
        if (APP / name).exists():
            pairs.append((str(APP / name), "."))
    for lic in APP.glob("*LICENSE*"):
        pairs.append((str(lic), "."))
    for att in APP.glob("*ATTRIBUTION*.md"):
        pairs.append((str(att), "."))
    # Optional pre-fetched models (packaging/windows/fetch_models.py).
    models = APP / "models"
    if models.exists():
        for src in models.rglob("*"):
            if src.is_file():
                pairs.append((str(src), str(src.relative_to(APP).parent)))
    return pairs


def app_modules():
    """Dotted names of every IRA module, found by walking the source tree."""
    mods = list(TOP_LEVEL_MODULES)
    for top in CODE_DIRS:
        base = APP / top
        if not base.exists():
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and IDENT.match(d)]
            rel = Path(dirpath).relative_to(APP)
            pkg = ".".join(rel.parts)
            for fn in filenames:
                if not fn.endswith(".py"):
                    continue
                stem = fn[:-3]
                if not IDENT.match(stem):
                    continue
                mods.append(pkg if stem == "__init__" else f"{pkg}.{stem}")
    return sorted(set(mods))


# ── Third-party packages that need their data files / metadata ────────────
datas, binaries, hiddenimports = [], [], []

COLLECT_ALL = [
    "kokoro", "misaki", "espeakng_loader", "phonemizer", "en_core_web_sm",
    "spacy", "thinc", "language_tags", "mediapipe", "openwakeword",
    "edge_tts", "miniaudio", "soundfile", "sounddevice", "pycaw", "comtypes",
    "pywinauto", "win10toast", "duckduckgo_search", "kasa", "tinytuya",
    "composio", "google.genai", "googleapiclient", "youtube_transcript_api",
    "kernels",  # transformers imports it; it reads python_depends.json at import
]
for pkg in COLLECT_ALL:
    try:
        d, b, h = collect_all(pkg)
    except Exception as exc:  # not installed on this build machine
        print(f"[ira.spec] skipping {pkg}: {exc}")
        continue
    datas += d
    binaries += b
    hiddenimports += h

METADATA = [
    "kokoro", "misaki", "spacy", "transformers", "torch", "tqdm", "regex",
    "requests", "packaging", "filelock", "numpy", "tokenizers",
    "huggingface-hub", "safetensors", "pyyaml", "google-genai",
    "google-generativeai", "google-api-python-client", "playwright",
    "composio", "openwakeword", "mediapipe", "edge-tts", "fastapi",
    "uvicorn", "httpx", "pydantic",
]
for dist in METADATA:
    try:
        datas += copy_metadata(dist)
    except Exception as exc:
        print(f"[ira.spec] no metadata for {dist}: {exc}")

hiddenimports += app_modules()
hiddenimports += [
    "playwright.__main__", "playwright.sync_api", "playwright.async_api",
    "http.server", "uvicorn.logging", "uvicorn.loops.auto",
    "uvicorn.protocols.http.auto", "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan.on", "PyQt6.QtWebEngineWidgets", "PyQt6.QtWebEngineCore",
    "PyQt6.QtWebChannel", "PyQt6.QtMultimedia", "win32timezone",
]

datas += app_files()

# version.json next to IRA.exe (read by the launcher and the updater).
version_json = BUILD_TMP / "version.json"
version_json.write_text(json.dumps({"version": VERSION, "commit": COMMIT}, indent=2), encoding="utf-8")
datas.append((str(version_json), "."))

# Windows file properties (right-click → Properties → Details).
version_file = None
if os.name == "nt":
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo, StringFileInfo, StringStruct, StringTable,
        VarFileInfo, VarStruct, VSVersionInfo,
    )

    nums = [int(x) for x in re.findall(r"\d+", VERSION)[:4]]
    nums += [0] * (4 - len(nums))
    version_file = VSVersionInfo(
        ffi=FixedFileInfo(filevers=tuple(nums), prodvers=tuple(nums)),
        kids=[
            StringFileInfo([StringTable("040904B0", [
                StringStruct("CompanyName", "IRA"),
                StringStruct("FileDescription", "IRA personal voice assistant"),
                StringStruct("FileVersion", VERSION),
                StringStruct("InternalName", "IRA"),
                StringStruct("OriginalFilename", "IRA.exe"),
                StringStruct("ProductName", "IRA"),
                StringStruct("ProductVersion", VERSION),
            ])]),
            VarFileInfo([VarStruct("Translation", [1033, 1200])]),
        ],
    )

a = Analysis(
    [str(SPEC_DIR / "ira_launcher.py")],
    # core/ too: run as a script, main.py puts its own folder on sys.path and some
    # modules rely on that (e.g. "from config import is_windows" = core/config).
    pathex=[str(APP), str(APP / "core")],
    binaries=binaries,
    datas=datas,
    hiddenimports=sorted(set(hiddenimports)),
    hookspath=[],
    runtime_hooks=[],
    excludes=["pytest", "IPython", "jupyter", "notebook", "PyQt5", "PySide2", "PySide6"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="IRA",
    icon=str(APP / "assets" / "logo" / "ira.ico"),
    version=version_file,
    console=False,
    debug=False,
    strip=False,
    upx=False,  # UPX-packed exes trip antivirus and Smart App Control far more often
    contents_directory=".",  # keep core/, actions/, assets/ right next to IRA.exe
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="IRA",
)
