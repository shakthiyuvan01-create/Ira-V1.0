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

Thank you to Eric Tech and Ken Kai for publishing their work.
