# IRA for Windows: IRA.exe and IRA-Setup.exe

Users install IRA with **IRA-Setup.exe**. No Python, pip or Git needed.

Download: https://github.com/shakthiyuvan01-create/Ira-V1.0/releases/latest/download/IRA-Setup.exe

## How it's built

| File | What it does |
|---|---|
| `ira_launcher.py` | Entry point of IRA.exe. Runs `core.main`, and acts like `python` for `-c`, `-m` and `script.py` command lines so IRA's helper processes don't open a second IRA. Extra switches: `--console`, `--selftest FILE`, `--setup-voice`, `--version`. |
| `ira.spec` | PyInstaller one-folder build. `contents_directory="."` keeps `core/`, `actions/`, `assets/` next to IRA.exe, so IRA's `Path(__file__)` lookups work unchanged. IRA's own `.py` files are also copied as plain files for the loaders that glob `actions/*.py`. |
| `ira.iss` | Inno Setup installer. Per-user install to `%LOCALAPPDATA%\Programs\IRA` (no admin, and IRA can write its settings next to IRA.exe). Upgrades in place; `core\persona\*` is only written on first install. Optional tasks download the Kokoro voice and Playwright's Chromium. |
| `fetch_models.py` | Hook for files to bake into the build (writes to `Application/models/`). Empty on purpose: the voice downloads at install or first launch. |
| `build.ps1` | Same steps as CI, for building on your own PC. |
| `../../.github/workflows/build-windows.yml` | Builds on `windows-latest` with Python 3.11 on every push to `main`, self-tests the exe, and publishes a GitHub Release `build-N` (latest) with `IRA-Setup.exe`, `IRA-portable.zip` and `version.json`. Keeps the 5 newest builds. |

Silent upgrade (used by the auto-updater): `IRA-Setup.exe /SILENT /SUPPRESSMSGBOXES /NORESTART`.
Keep the asset names `IRA-Setup.exe` and `version.json` (`{"version", "commit"}`) stable: the updater and the install site depend on them.

## Why PyInstaller and not Nuitka

* **Dependencies.** IRA pulls in torch (via Kokoro), mediapipe, OpenCV, PyQt6 WebEngine, spaCy and Playwright. PyInstaller has maintained hooks for all of them; Nuitka compiles them to C, which takes hours on a CI runner for torch alone and needs per-package fixes.
* **Dynamic code.** IRA loads actions and plugins from files at runtime and writes new skills. PyInstaller still runs real Python, so this keeps working.
* **One folder, not one file.** A single-file exe would unpack ~1 GB to a temp folder on every launch (slow, and antivirus dislikes it). One folder wrapped in an installer starts fast and upgrades cleanly.
* Nuitka's speed-up matters little here: IRA spends its time waiting on the network, audio and models.

## Signing and Smart App Control

The exe is not code-signed, so SmartScreen shows "Windows protected your PC" (More info → Run anyway) and Smart App Control blocks it outright. Signing turns on automatically when the repo has the secrets `WINDOWS_SIGN_PFX` (base64 .pfx) and `WINDOWS_SIGN_PASSWORD`.

## Build locally

```powershell
powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1 -Version 1.0.0
```
Needs Python 3.11 (64-bit) and Inno Setup 6.
