# IRA V1.0

> **Version 1.0.0** — Yuvan's personal AI assistant.


IRA is organized into three folders:

- **Application** — source code, configuration, documentation, and project data.
- **Runtime** — Python environment, local model, logs, and temporary files.
- **Branding** — IRA logo and poster artwork.

## Start IRA

Double-click **Launch IRA.vbs** for a quiet launch, or **Launch IRA (debug).bat** to see startup errors.

Use **Install IRA Shortcut.bat** to create the IRA desktop shortcut. Keep the three folders beside the launch files.

## Connected apps (Composio)

IRA reaches every app connected in your Composio account — Gmail, Google Calendar, Drive, Docs, Sheets, GitHub, Reddit and anything else you add — through one `composio` tool.

1. Put your Composio project key in `Application/.env` as `COMPOSIO_API_KEY` (see `Application/.env.example`).
2. Leave `COMPOSIO_TOOLKITS=all` to expose every connected app, or list slugs (`gmail,googledrive`) to narrow it.
3. Connect apps either in the Composio dashboard or by asking IRA, for example "connect Google Drive". IRA opens the sign-in link and picks the new account up within a minute, no restart needed.

Ask IRA "which apps are connected?" to see what it can use. IRA always finds an action with a search before running it, and asks before sending, deleting or publishing anything.

## Who IRA works for

IRA is personalised for **Yuvan** — a software / AI developer from Kothagudem, Telangana, whose hobby is building AIs and improving IRA. IRA always addresses him as "Yuvan".

The profile lives in `Application/core/persona/user_profile.json` and is loaded by `Application/core/user_profile.py`, which feeds IRA's system prompt, spoken status lines, greetings and the HUD. Edit the JSON to change it; IRA picks up the change on the next session.

## V1.0 performance notes

- **Knowledge Galaxy**: note linking no longer runs one giant regex per note; titles are pre-filtered by their words and each note's lowercase text, word set and wikilinks are cached. Scanning 2,000 notes went from ~16 s to ~2.8 s, adding a note ("remember that…") from ~160 ms to ~18 ms, and ranking uses an inverted index. The notes index is built in the background after IRA starts, and the window now loads while the index is built.
- **Galaxy rendering**: rendering pauses when the window is hidden, the layout settles sooner, node meshes use half the triangles and pixel ratio is capped at 1.5.
- **3D Studio**: renders only when the camera or scene changes (idle CPU dropped from ~100% of a core to ~1%), primitive geometry is built once and shared, and pixel ratio is capped at 1.5.
