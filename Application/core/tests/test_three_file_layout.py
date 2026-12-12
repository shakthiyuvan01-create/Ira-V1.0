"""The IRA folder shows only Setup IRA, Launch IRA and Install Shortcut."""
import importlib.util
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
TOOLS = REPO / "Application" / "tools"
ENTRY = {"Setup IRA.bat", "Launch IRA.bat", "Install Shortcut.bat"}


def _load(name):
    spec = importlib.util.spec_from_file_location(name, TOOLS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_only_three_launchers_at_root():
    scripts = {p.name for p in REPO.iterdir() if p.suffix.lower() in {".bat", ".cmd", ".vbs"}}
    # "Update IRA.bat" stays for the self-updater; tidy_folder hides it with the rest.
    assert ENTRY <= scripts <= ENTRY | {"Update IRA.bat"}


def test_launchers_avoid_powershell_and_vbscript():
    for name in ENTRY:
        lines = (REPO / name).read_text(encoding="utf-8").lower().splitlines()
        code = "\n".join(l for l in lines if not l.strip().startswith("rem"))
        for banned in ("powershell", "wscript", "cscript", ".vbs"):
            assert banned not in code, f"{name} uses {banned}"
        assert b"\r\n" in (REPO / name).read_bytes(), f"{name} needs CRLF line endings"


def test_hide_clutter_keeps_only_entry_points(tmp_path, monkeypatch):
    tidy = _load("tidy_folder")
    for name in [*ENTRY, "README.md", "render.yaml"]:
        (tmp_path / name).write_text("x")
    for name in ["Application", "Runtime", "docs"]:
        (tmp_path / name).mkdir()
    calls = {}
    monkeypatch.setattr(tidy, "_set_hidden", lambda p, h: calls.__setitem__(p.name, h) or True)
    hidden = tidy.hide_clutter(tmp_path)
    assert {n for n, h in calls.items() if not h} == ENTRY
    assert hidden == 5


def test_zip_holds_entry_points_and_application_only():
    build_zip = _load("build_zip")
    assert build_zip.wanted("Setup IRA.bat")
    assert build_zip.wanted("Application/core/main.py")
    for dev in ("README.md", "render.yaml", "install-site/index.html", "Install-IRA.ps1", "docs/hud/a.png"):
        assert not build_zip.wanted(dev)
