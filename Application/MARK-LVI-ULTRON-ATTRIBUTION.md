# Mark 56 (ULTRON) port: inventory and attribution

Developer note, not shown in the app. Records what was compared from the
"MARK 56 — ULTRON" project by FatihMakes (CC BY-NC 4.0, same terms as
`MARK-LVII-LICENSE.txt`) and what IRA took from it. Every ported piece was
rewritten in IRA's own modules, names and UI; no file was copied.

## Ported (rewritten for IRA)

| ULTRON source | IRA result | What it adds |
|---|---|---|
| `actions/computer_settings.py` sound section | `actions/computer_settings.py` | Mute and unmute set a state instead of toggling, Windows volume read/set through the endpoint scalar on old and new pycaw, volume up/down by a given amount, system media keys (play/pause, next, previous, stop), undo of mute state |
| `core/hotkey.py` | `core/push_to_talk.py`, Settings > Audio | Hold-to-talk key; releasing ends the utterance at once |
| `core/speech_text.py` (pronunciation overrides) | `core/pronunciation.py`, `actions/pronunciation.py` | Voice-taught pronunciations applied to every TTS engine (ULTRON's version was Kokoro phoneme-only) |
| `actions/video_player.py` + HUD video surface in `gui/window.py` | `actions/video_player.py`, `core/video_window.py` | IRA Player window: local files, links, YouTube via yt-dlp, voice control |

## Already in IRA (from the Mark-LVII merge or IRA's own work)

Background tasks and agents (`core/tasks`, `agents/*.md`), routines, screen
view/act, app identity, undo, confirm gate, outcome, TLS, code checks, smoke
harness, lazy import, platform support, dashboard, wake word, reminders, web
search and news, weather, flight finder, game updater, file controller and
processor, open app, send message, code helper, system and background monitors,
proactive mode, memory manager, Ollama/OpenAI-compatible providers, Kokoro,
Edge and ElevenLabs voices, faster-whisper STT.

## Skipped

- ULTRON avatar, face mesh, visemes, voice profiles, deep vocal / metallic DSP,
  voice assets and voice benchmark recordings: ULTRON's own character and branding.
- `core/cloud.py` (server body with Telegram while the PC is off): needs a
  server and Telegram account; not ported without the owner's go-ahead.
- `providers/engine_pipeline.py`, `tts_piper.py`, `tts_system.py`: IRA has its
  own provider manager and voice engines; candidates for a later pass.
- `core/echo.py`: IRA's `voice_activity.py` already handles barge-in echo.
- `actions/dev_agent.py` build/improve jobs: IRA covers this with
  `claude_code_bridge.py` and `code_project.py`.
- `ULTRON LOCAL/`: an older offline copy of the same project.
