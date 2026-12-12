"""Create the IRA Desktop and Start menu shortcuts without PowerShell or VBScript.

Smart App Control can put PowerShell into Constrained Language mode (which blocks the
WScript.Shell COM object the old shortcut script used) and can block unsigned .vbs files.
This uses Python and comtypes instead, and points the shortcut at the venv's pythonw.exe
running Application/launch_ira.pyw, which Smart App Control allows.

Usage:  Runtime\\.venv\\Scripts\\python.exe Application\\tools\\make_shortcut.py
"""
import ctypes
import os
import sys
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
ROOT = APP.parent


def desktop_dir() -> Path:
    # CSIDL_DESKTOPDIRECTORY = 0x10. Follows OneDrive-redirected desktops.
    buf = ctypes.create_unicode_buffer(260)
    if ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, buf) == 0 and buf.value:
        return Path(buf.value)
    return Path(os.environ.get("USERPROFILE", str(Path.home()))) / "Desktop"


def start_menu_dir() -> Path:
    # CSIDL_PROGRAMS = 0x02: this user's Start menu Programs folder.
    buf = ctypes.create_unicode_buffer(260)
    if ctypes.windll.shell32.SHGetFolderPathW(None, 0x02, None, 0, buf) == 0 and buf.value:
        return Path(buf.value)
    return Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs"


def pythonw() -> Path:
    venv = ROOT / "Runtime" / ".venv" / "Scripts" / "pythonw.exe"
    if venv.exists():
        return venv
    return Path(sys.executable).with_name("pythonw.exe")


def make_shortcut(lnk: Path) -> None:
    import comtypes.client
    from comtypes.persist import IPersistFile
    from comtypes.shelllink import IShellLinkW, ShellLink

    link = comtypes.client.CreateObject(ShellLink, interface=IShellLinkW)
    link.SetPath(str(pythonw()))
    link.SetArguments(f'"{APP / "launch_ira.pyw"}"')
    link.SetWorkingDirectory(str(APP))
    link.SetIconLocation(str(APP / "assets" / "logo" / "ira.ico"), 0)
    link.SetDescription("Launch IRA Assistant")
    link.QueryInterface(IPersistFile).Save(str(lnk), True)


def main() -> int:
    if not pythonw().exists():
        print("IRA isn't set up yet. Double-click \"Setup IRA\" first.")
        return 1
    made = 0
    for folder in (desktop_dir(), start_menu_dir()):
        lnk = folder / "IRA.lnk"
        try:
            folder.mkdir(parents=True, exist_ok=True)
            make_shortcut(lnk)
        except Exception as exc:  # noqa: BLE001 - report any failure to the .bat caller
            print(f"Could not create {lnk}: {exc}")
            continue
        print(f"Created {lnk}")
        made += 1
    return 0 if made else 1


if __name__ == "__main__":
    sys.exit(main())
