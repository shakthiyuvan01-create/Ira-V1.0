<div align="center">

<img src="../Branding/IRA.png" alt="IRA Logo" width="160"/>

# 🤖 IRA

**The Ultimate Cross-Platform Personal AI Assistant**

[![Made by Yuvan](https://img.shields.io/badge/Made%20by-Yuvan-gold?style=for-the-badge)](https://github.com)
[![Python](https://img.shields.io/badge/Python-3.11%2B-blue?style=for-the-badge&logo=python)](https://python.org)
[![Voice](https://img.shields.io/badge/Real--Time-Voice-purple?style=for-the-badge)](https://github.com)
[![Providers](https://img.shields.io/badge/Providers-4--chain%20failover-46E3B7?style=for-the-badge)](https://github.com)
[![Platforms](https://img.shields.io/badge/OS-Windows%20%7C%20macOS%20%7C%20Linux-black?style=for-the-badge)](https://github.com)

> *A real-time voice AI that can hear, see, understand, and control your computer — on any OS.*
> — Made by Yuvan

> 📺 **[Watch the full setup video on YouTube](https://www.youtube.com/watch?v=BhOsnGC_sAA)**

</div>

---

## ✨ What is IRA?

**IRA** — **I**ntelligent **R**esponse **A**ssistant — is a personal AI assistant that bridges
the gap between your operating system, real-time web intelligence, and hardware metrics. Through
natural dialogue it monitors your hardware, prepares your day, and visualizes complex web data
through an adaptive interface. It's not just an assistant — it's an extension of your digital life.

Built with a **PyQt6 desktop UI** for ultra-low-latency voice, a **FastAPI dashboard** for remote
control, and the **JARVIS live-audio loop** for conversation in any language. Zero subscriptions,
total digital autonomy.

---

## 🚀 Quick Start

```bash
git clone https://github.com/shakthiyuvan01-create/IRA.git
cd IRA
pip install -r requirements.txt
playwright install
python main.py
```

### Windows shortcuts

| Shortcut | What it does |
|---|---|
| `Setup IRA.bat` (repo root) | One-time setup: Python, packages, shortcuts, tidy folder |
| `Launch IRA.bat` (repo root) | Silent launch via `pythonw.exe` + `launch_ira.pyw` |
| `Install Shortcut.bat` (repo root) | Creates the Desktop and Start menu shortcuts |
| `tools/Launch IRA (debug).bat` | Debug launch — shows errors in a window |
| `tools/build_zip.py` | Builds `dist/IRA-Windows.zip` with only the three entry points and `Application/` |

> ⚠️ **Installation Note:** some OS-specific dependencies are not bundled in `requirements.txt`.
> If you hit a `ModuleNotFoundError`, install the missing package via `pip install <module_name>`
> for your specific system.

---

## 🔑 Environment

IRA's active AI provider is Gemini. Its key can live in `.env` or
`core/config/api_keys.json` (merged into the environment at boot).

| Key | Purpose | Get a key |
|---|---|---|
| `GEMINI_API_KEY` + `GEMINI_MODEL` | Google Gemini (default `gemini-2.5-flash`) — also drives the voice loop | [aistudio.google.com/apikey](https://aistudio.google.com/apikey) |
| `AI_PROVIDER_ORDER` | Order for chat and tool calls; names: `gemini`, `aimlapi`, `xkiro`, `openrouter`, `ollama`, `local_gguf` |
| `OLLAMA_MODEL`, `OLLAMA_URL` | Local Ollama model (default `qwen3:4b-instruct`) and server (default `http://127.0.0.1:11434`) |
| `NASA_API_KEY` | Optional key for the NASA picture-of-the-day wallpaper (`DEMO_KEY` is used otherwise) |
| `XKIRO_API_KEY`, `XKIRO_BASE_URL`, `XKIRO_MODEL` | Xkiro fallback (`https://api.xkiro.com/v1`, `cohere/command-a`, free tier) |
| `HF_GGUF_MODEL` and `LLAMA_SERVER_PATH` | Optional local GGUF fallback served by llama.cpp |

### Active AI provider

- **Google Gemini** — handles text chat, voice transcription, and spoken replies.

### Local AI with Ollama

IRA can answer and run its tools fully offline through [Ollama](https://ollama.com).

1. Install Ollama, then pull a model once: `ollama pull qwen3:4b-instruct`
   (2.5 GB; `qwen3:8b` is smarter but slower on a CPU-only PC).
2. In `.env`, set `OLLAMA_MODEL` and put `ollama` where you want it in
   `AI_PROVIDER_ORDER`. First means local answers by default, with the cloud
   providers as fallback; last means Ollama is only used when the cloud is unavailable.
3. Start IRA. It launches `ollama serve` if needed. The activity log shows
   `Answered by ollama (model)` so you always know which provider replied.

To keep a small local model fast and accurate, IRA sends it only the tools most
relevant to each request (`OLLAMA_MAX_TOOLS`, default 8). Short commands such as
"volume up", "play lo-fi on YouTube" or "open Notepad and type hello" skip the
model entirely and run instantly.

### Features merged from Brahma Sol

These tools came from the owner's Brahma Sol assistant (see `BRAHMA-SOL-ATTRIBUTION.md`):

- **Globe** (`globe_view`): 3D Earth with places, flight and driving routes, live ISS, earthquakes, nearby places, live flights and weather radar.
- **Music** (`spotify_controller`): play songs in Chrome or Spotify, pause, skip and volume.
- **PC diagnostics** (`system_diagnostics`): top RAM and CPU apps, battery, disk space, brightness.
- **Live info** (`live_info`): internet speed test, crypto and stock prices, live cricket scores.
- **Workspace snapshots** (`workspace_snapshot`): "save my workspace as study", then "restore study".
- **Learned rules** (`learned_rules`): say "from now on, ..." or "always ..." and IRA keeps following it.
- **Window awareness**: IRA knows which app is in front, so "close this" or "summarize this" has a target.
- **NASA wallpaper** (`nasa_wallpaper`) and instant voice commands for volume, brightness, YouTube and Notepad.

### More tools

- **Food calories** (`food_nutrition`): "how many calories are in my food?" looks through the webcam
  (or a photo file) and estimates calories and macros.
- **Tidy a folder** (`folder_organizer`): "organize my desktop" previews the moves into Images,
  Documents, Videos and so on; "organize it" applies them, and "undo that" puts everything back.

### 3D Studio (design by voice)

Say **"Ira, open 3D studio"** (or "design with Ira"). A separate window opens; the orb
stays as it is. Then talk to it:

| Say | What happens |
|---|---|
| "add a red cube", "add three spheres", "add a light" | Adds shapes: cube, sphere, cylinder, cone, plane, torus, light |
| "make it blue", "make the torus gold", "make it metallic" / "matte" | Colour and finish |
| "move it up 2", "move the cube left", "rotate it 45 degrees", "make it bigger" | Position, rotation, size |
| "duplicate it", "delete the sphere", "undo", "redo", "clear the scene" | Editing |
| "top view", "front view", "reset the camera" | Camera |
| "save the scene as robot", "export as GLB called robot", "export as OBJ" | Files go to `Application/Data/3D Studio` |

"It" means the selected (or last added) object. Simple commands run instantly; anything
more complex ("group the spheres as eyes", "rename cube1 to body") goes through the AI.
With the mouse: drag to orbit, scroll to zoom, click to select, **Del** to delete,
**Ctrl+Z** to undo, **Ctrl+D** to duplicate.

### Iris protocol (self-check and self-repair)

Say **"do Iris protocol"** or press **CHECK** on the dashboard. IRA checks its config,
AI providers, every action module, tool wiring, globe assets, memory, voice engines,
dashboard, internet and unit tests. For failures in its own code it proposes a minimal
fix (searching the web when the first attempt fails) and saves the diff. Say
**"apply Iris protocol fixes"** and confirm on screen to apply them: each patch keeps a
backup and is rolled back if the re-check still fails. Config, memory, tests and user
data are never edited, nothing is committed, and the audit log (secrets redacted) is
in `Runtime/logs/iris_protocol`.

### Giving IRA a folder

Say **"Ira, I am giving you a folder"** (with a path, or with the path on your clipboard) or
**"see the folder C:\path and add its features"**. IRA reads the Python files without
running them and reports new features, ones it already has, risky ones that need your
review, and ones blocked by missing packages, plus the folder's license. Say
**"add those features"** (or "add calorie counter feature") and confirm on screen; they
are copied into `actions/ingested` and become tools immediately. Packages are never
installed automatically.

Xero is a separate accounting service, not an AI provider. This checkout does not
currently include a Xero connector.

---

## 🎙️ Real-Time Voice (JARVIS)

- **Live audio conversation** — streaming mic in, streaming speech out, ultra-low latency
- **Any language** — speaks whatever you speak; dialect is learned silently into your identity
- **Hybrid input** — seamlessly switch between keyboard typing and voice commands
- **Visual awareness** — real-time screen processing and webcam vision (`screen_processor`,
  `hand_gesture_control`)

---

## 🧠 Persistent Memory

- **Memory manager** — long-term project, preference, and personal context (`core/memory/memory_manager.py`)
- **Session search** — full-text search across past conversations (`core/memory/session_search.py`)
- **Memory tools** — exposed to the model as tools (`memory_tool`, `session_search_tool`) so it can
  store and recall on its own
- **Persona files** — `persona/SOUL.md`, `IDENTITY.md`, `USER.md`, `TOOLS.md`, `AGENTS.md`,
  `HEARTBEAT.md` define who IRA is and how it remembers

## Background Work and Routines

- **Background tasks** — ask IRA to do longer work while the conversation continues. Tasks are
  checkpointed to local storage, can be listed, stopped, redirected, or resumed after an app restart.
- **Deep research** — choose the `researcher` agent for multi-source research. It reads pages in full,
  checks quoted evidence against fetched page text, reviews for gaps, and saves a cited report in
  `reports/`.
- **Editable agents** — Markdown profiles in `agents/` define the `general` and `researcher` roles.
- **Routines and quiet hours** — schedule a spoken reminder, a prompt, or a background task for a
  time, interval, startup, or quiet period. Set quiet hours by voice; routine state stays local.
- **Task and routine panels** — task status, results, agent profiles, and routines display in IRA's
  content panel as well as returning to the conversation.

Background tasks use the tool-capable providers in `AI_PROVIDER_ORDER`. To prefer the local GGUF
server for these jobs, set `AI_PROVIDER_ORDER=local_gguf,gemini,aimlapi,xkiro,openrouter` in `.env`
and start llama-server on the configured local endpoint first. Function calling on llama.cpp
requires `--jinja` and a chat template compatible with the model's tool format.

The background task, research, routine, and profile modules are adapted from Mark-LVII by
FatihMakes. See [MARK-LVII-ATTRIBUTION.md](MARK-LVII-ATTRIBUTION.md) and the included license before
redistributing these adaptations.

---

## 🛠️ 46 Built-in Actions

Actions auto-import and register as tools the assistant can call:

| Category | Actions |
|---|---|
| **System & Desktop** | `open_app`, `computer_control`, `computer_settings`, `desktop`, `command_runner`, `clipboard_manager`, `task_manager`, `system_monitor` |
| **Web & Search** | `web_search`, `web_scraper`, `browser_control`, `youtube_video`, `rss_collector`, `website_builder` |
| **Files & Docs** | `file_controller`, `file_processor`, `folder_analyzer`, `pdf_tools`, `docx_tools`, `ppt_builder`, `ppt_template_workflow`, `office_builder` |
| **Productivity** | `reminder`, `scheduler`, `daily_briefing`, `expense_tracker`, `content_drafter`, `content_writer`, `meeting_assistant`, `attention_monitor` |
| **Communication** | `send_message`, `gmail_reader`, `mail_reader`, `telegram_control`, `discord_control`, `slack_control` |
| **Dev & Code** | `code_helper`, `dev_agent` (Gemini), `game_updater` |
| **Life & Media** | `weather_report`, `flight_finder`, `image_generator`, `screen_overlay`, `screen_processor`, `hand_gesture_control` |

---

## 🔨 Tool Forge

IRA can **write, test, and install its own tools** at runtime (`dashboard/forge/`, ~6,500 lines):

- **`tools_engine.py`** — dynamic tool loading, execution, manifest management, interactive skills
- **`tool_creator.py`** — AI code generation pipeline (plan → codegen → validate → preview → install)
- **`tool_verify.py`** — ephemeral venv verification of forged tools
- **`tool_build_stream.py`** — streaming build pipeline (codegen → validate → sandbox → QA → preview → install)
- **`build_pipeline.py`** — shared build/install with pip + runtime verification
- **`build_ui_qa.py`** — interactive skill UI QA (UI validation, API contract tests, automated review)
- **`forge_batch.py`** — multi-tool batch orchestration (2–10 tools in parallel)

The forge uses LiteLLM for AI code generation when configured, or falls back to IRA's own
provider chain.

---

## 🐳 Tool Runtime (sandboxed execution)

- `dashboard/tool_runtime/` — a **Dockerized Python sandbox** (port **8090**) that runs forged
  tools in isolated venvs
- `runner.py` + FastAPI `server.py` + Python 3.12-slim Dockerfile
- Mounts `dashboard/custom_tools/` and a persistent tool venv

```bash
docker compose up tool-runtime -d
```

---

## 🖥️ Dashboard & API

- **FastAPI dashboard** on port **8000** (`dashboard/server.py`) — remote control from a browser
- **22 forge routes** (`dashboard/forge_router.py`):
  - Tool plans: create, approve, revise, reject, cancel
  - Tool management: list, delete
  - Pip packages: list, uninstall
  - Batch forge: create, approve, reject, cancel, revise, start build
  - Skill UI: serve files, execute actions, read/write data
- **Static UI** — `dashboard/static/skill-sdk.js` (SDK for custom interactive skill iframes),
  `forge-ui.html` (web chat interface), icons and assets

---

## 🧬 Self-Improvement (bounded & verifiable)

| System | What it does |
|---|---|
| **Heartbeat** | On a timer, reviews recent activity and rewrites its own memory with durable new facts |
| **Self-optimizer** | Runs the eval, tweaks its system prompt for the weakest area, keeps the change ONLY if the score improves, else reverts |
| **Eval harness** | Golden prompts scored automatically; regressions reported (`core/services/eval_harness.py`, `self_eval.py`) |
| **Experience DB** | Distills reusable strategies from past runs; failures write "avoid" lessons (`core/services/experience_db.py`) |
| **Curator** | Curates learned knowledge (`core/services/curator.py`) |

---

## 🏗️ Architecture

```
User ⇄ PyQt6 Desktop UI (JarvisUI) · voice (STT ⇄ Gemini live ⇄ TTS)
          │
core/ (main.py) ── Gemini ── actions (46) ── memory (persistent)
          │
providers/ ── Gemini only (text and vision)
          │
Self-improvement ── heartbeat · self-optimize · eval harness · experience DB · curator
          │
Tool Forge (dashboard/forge) ── tool_creator · tool_verify · tool_build_stream · forge_batch
          │
Tool Runtime (Docker, :8090) ── sandboxed venv execution of forged tools
          │
Dashboard (FastAPI, :8000) ── 22 forge routes · skill UI · remote control
```

---

## 🗺️ Project Structure

```
IRA/
├── core/                    # The brain — entry point, agents, memory, providers, services
│   ├── main.py              # Entry point — JARVIS voice loop, tool routing, briefing
│   ├── ui.py                # JarvisUI — PyQt6 desktop interface
│   ├── discord_bot.py       # Discord channel
│   ├── or_client.py         # OpenRouter client
│   ├── updater.py           # Self-update logic
│   ├── providers/           # Gemini is the active provider
│   │   ├── manager.py       # Racing + failover + caching
│   │   ├── base.py          # Abstract provider
│   │   ├── gemini.py        # Google Gemini (text and vision)
│   ├── memory/              # memory_manager, memory_tool, session_search
│   ├── persona/             # SOUL · IDENTITY · USER · TOOLS · AGENTS · HEARTBEAT
│   ├── agent/               # planner, executor, task_queue, error_handler
│   ├── services/            # heartbeat, self_optimize, self_eval, eval_harness, curator…
│   ├── auth/ · config/ · plugins/ · data/   # auth, secrets (never committed), plugins, runtime data
├── actions/                 # 46 built-in tools (web, files, system, comms, dev…)
├── dashboard/               # Web control + forge + sandboxed tool runtime
│   ├── server.py            # FastAPI dashboard (port 8000)
│   ├── forge_router.py      # 22 forge routes
│   ├── forge/               # Tool Forge — tool_creator, tool_verify, build_pipeline…
│   ├── tool_runtime/        # Docker sandbox — runner.py, server.py, Dockerfile
│   ├── custom_tools/        # Forged & installed tools
│   └── staging/             # Forge verification scratch
└── smart_home/              # Smart device manager (python-kasa)
```

---

## 🏠 Smart Home

- `smart_home/` — control smart devices via python-kasa (TP-Link Kasa ecosystem)
- `smart_device_manager.py`, `storage.py`, `service.py`

---

## 🔐 Safety & Privacy

- **Secrets never committed** — `.env`, `core/config/api_keys.json`,
  `core/config/firebase_config.json`, `core/config/smart_home.key`, and certs are all gitignored
- **Local-first memory** — your data, `core/data/`, and `core/memory/` stay on your machine
- **Personal & non-commercial** — see the license below

---

## 🐍 Requirements

See `requirements.txt`. Highlights:
- **Voice:** google-genai, sounddevice, pyaudio, edge-tts, miniaudio
- **UI:** PyQt6
- **Vision/control:** playwright, pyautogui, opencv-python, mss, mediapipe
- **Docs:** python-docx, python-pptx, openpyxl, reportlab, pdf (playwright)
- **Web:** requests, beautifulsoup4, duckduckgo-search, feedparser, google-api-python-client
- **Backend:** fastapi, uvicorn, httpx, discord.py, slack_sdk, python-kasa
- **System:** psutil, pyperclip, pygetwindow, send2trash, qrcode[pil], cryptography

---

## ⚠️ License

Personal and non-commercial use only.
Licensed under **[Creative Commons BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/)**.

---

<div align="center">

**Built with ⚡ by Yuvan** — *a real-time voice AI that can hear, see, understand, and control your computer.*

</div>


## User profile and first-run onboarding

Who IRA is talking to lives in `core/persona/user_profile.json` (git-ignored; `user_profile.example.json` shows the format). It is loaded by `core/user_profile.py`, which feeds the system prompt (`prompt_block()`: name, location, hobbies, news interests and the chosen personality), spoken greetings and the HUD. `personalize()` swaps the original owner's name in the built-in persona files, tool descriptions and canned replies for the current user's name.

When that file is missing (a fresh clone), `core/ui.py` shows `core/onboarding_ui.py` after face unlock: API keys → Ollama → about you → personality → summary. The saving logic is in `core/onboarding.py` (Gemini key → `core/config/api_keys.json`; other keys and `HOME_CITY` → `.env`). Settings → Profile → **Reset onboarding** moves the profile to `user_profile.backup.json` and runs it again with answers prefilled. Set `IRA_SKIP_ONBOARDING=1` to bypass it. Tests: `core/tests/test_onboarding.py`.

## V1.0 performance notes

- **Knowledge Galaxy**: note linking no longer runs one giant regex per note; titles are pre-filtered by their words and each note's lowercase text, word set and wikilinks are cached. Scanning 2,000 notes went from ~16 s to ~2.8 s, adding a note ("remember that…") from ~160 ms to ~18 ms, and ranking uses an inverted index. The notes index is built in the background after IRA starts, and the window now loads while the index is built.
- **Galaxy rendering**: rendering pauses when the window is hidden, the layout settles sooner, node meshes use half the triangles and pixel ratio is capped at 1.5.
- **3D Studio**: renders only when the camera or scene changes (idle CPU dropped from ~100% of a core to ~1%), primitive geometry is built once and shared, and pixel ratio is capped at 1.5.
