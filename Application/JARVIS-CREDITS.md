# Ideas from Jarvis

Several IRA features follow the design of **Jarvis** by Eric Tech
(<https://github.com/EricTechPro/jarvis>), which is itself based on
**Roamies** by Ken Kai (<https://github.com/KenKaiii/Roamies>).

Jarvis is licensed under AGPL-3.0. IRA does **not** contain Jarvis or Roamies
code: Jarvis is written in Rust, Node.js and Swift, and every feature listed
here was written fresh in Python for IRA, following only the described
behaviour. No source files, artwork, sounds or fonts were copied.

| IRA file | Jarvis feature it follows |
| --- | --- |
| `core/safety.py` | One allow / ask / never policy for commands, files, links and other apps; secret folders; read-only raw notes; hands-off apps; risky-button clicks; log redaction |
| `core/diagnostics.py` | A single shareable diagnostics log with keys removed |
| `core/screen_ink.py`, `core/ink_window.py`, `actions/screen_ink.py` | Pointing and drawing over the real screen on a 0–1000 grid, list cards, asking about a dragged area |
| `core/second_brain.py` | The notes folder as working memory: AGENTS.md first, `_context`, read-only `_raw`, outputs in `_research` |
| `core/skills.py` | Markdown SKILL.md how-tos, saved after long requests or installed from a link, with unsafe text refused |
| `core/loop_guard.py` | A per-call outcome log and a stop for repeated tool calls |
| `core/commitments.py` | Reminders IRA remembers: list, snooze ("10 minutes", "tomorrow"), done, and today's list at the first talk of the day |
| `core/focus.py` | Focus mode: a timed block with a glance at the front window and a playful nudge |
| `core/mcp_hub.py` | Claude-compatible `mcp.json` connections; tools that act ask first |
| `core/memory_sync.py` | Memory and skills synced between computers through a folder the user already syncs, one file per computer |
| `core/wake_word.py` (wake phrase choice) | A wake word with a name the user picks |

Thank you to Eric Tech and Ken Kai for publishing their work.
