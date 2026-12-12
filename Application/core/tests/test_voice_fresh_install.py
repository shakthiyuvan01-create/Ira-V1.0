"""Fresh-install voice: Gemini Live on v1beta, mic model fallback, Kokoro never blocks speech.

main.py imports the whole app (Qt, audio devices), so the voice methods are
lifted out of its source and run on a small stand-in object.
"""
import ast
import json
import os
import threading
import time
from pathlib import Path

CORE = Path(__file__).resolve().parents[1]
METHODS = {
    "_GEMINI_MIC_MODELS", "_gemini_mic_models", "_gemini_mic_model_missing",
    "_speak_configured_tts", "_speak_edge_fallback", "_tts_signature",
    "_get_configured_tts_player", "_kokoro_player_if_ready",
    "_load_kokoro_background", "_kokoro_status_note",
}


def _voice_class(namespace):
    tree = ast.parse((CORE / "main.py").read_text(encoding="utf-8"))
    body = []
    for cls in (n for n in tree.body if isinstance(n, ast.ClassDef)):
        for node in cls.body:
            name = getattr(node, "name", None) or (
                node.targets[0].id if isinstance(node, ast.Assign) else None)
            if name in METHODS:
                body.append(node)
    assert len(body) == len(METHODS), "voice methods missing from main.py"
    module = ast.Module(body=[ast.ClassDef(
        name="Voice", bases=[], keywords=[], body=body, decorator_list=[])], type_ignores=[])
    ast.fix_missing_locations(module)
    exec(compile(module, "main.py", "exec"), namespace)
    return namespace["Voice"]


def test_core_package_pins_gemini_v1beta(monkeypatch):
    monkeypatch.delenv("GOOGLE_GENAI_API_VERSION", raising=False)
    exec((CORE / "__init__.py").read_text(encoding="utf-8"), {})
    assert os.environ["GOOGLE_GENAI_API_VERSION"] == "v1beta"
    assert 'environ.setdefault("GOOGLE_GENAI_API_VERSION", "v1beta")' in (
        CORE / "main.py").read_text(encoding="utf-8")


def test_mic_models_custom_first_and_404_detection(tmp_path):
    cfg = tmp_path / "api_keys.json"
    cfg.write_text(json.dumps({"gemini_live_model": "models/gemini-3.8-live"}))
    Voice = _voice_class({"API_CONFIG_PATH": cfg, "json": json})
    models = Voice()._gemini_mic_models()
    assert models[0] == ("gemini-3.8-live", "AUDIO")
    assert [m for m, _ in models].count("gemini-3.8-live") == 1
    assert ("gemini-3.5-transcribe-live", "TEXT") in models
    assert Voice._gemini_mic_model_missing(
        Exception("server rejected WebSocket connection: HTTP 404"))
    assert not Voice._gemini_mic_model_missing(Exception("getaddrinfo failed"))


class _FakeTTS:
    @staticmethod
    def use_token(token=None):
        return token or 1

    class SpeechFeed:          # stand-in: these tests only pass plain strings
        pass

    @staticmethod
    def speech_speed(config=None):
        return float((config or {}).get("speech_speed", 1.2))

    @staticmethod
    def speak_parts(engine, parts):
        for part in parts:
            engine.speak(part)

    class EdgeTTSEngine:
        spoken = []

        def __init__(self, voice, speed=1.0):
            self.voice = voice
            self.speed = speed

        def speak(self, text):
            _FakeTTS.EdgeTTSEngine.spoken.append(text)


def _voice(monkeypatch, create_player):
    import sys
    import types as _types
    core_pkg = _types.ModuleType("core")
    core_pkg.tts = _FakeTTS
    tts_mod = _types.ModuleType("core.tts")
    tts_mod.create_tts_player = create_player
    tts_mod.use_token = _FakeTTS.use_token
    tts_mod.EdgeTTSEngine = _FakeTTS.EdgeTTSEngine
    tts_mod.SpeechFeed = _FakeTTS.SpeechFeed
    tts_mod.speech_speed = _FakeTTS.speech_speed
    tts_mod.speak_parts = _FakeTTS.speak_parts
    core_pkg.tts = tts_mod
    monkeypatch.setitem(sys.modules, "core", core_pkg)
    monkeypatch.setitem(sys.modules, "core.tts", tts_mod)
    Voice = _voice_class({"time": time, "threading": threading})
    v = Voice()
    v._tts_engine_lock = threading.Lock()
    v._tts_lock = threading.Lock()
    v._configured_tts_player = None
    v._configured_tts_signature = None
    v._speech_cancelled = lambda *a: False
    v.set_speaking = lambda on: None
    v.sapi = []
    v._speak_windows_sapi = lambda text, speed=None: v.sapi.append(text)
    v.ui = type("UI", (), {"write_log": lambda self, m: None})()
    return v


def test_kokoro_loading_does_not_block_speech(monkeypatch):
    release = threading.Event()

    def slow_kokoro(config):          # first-run download
        release.wait(5)
        raise RuntimeError("Kokoro model download failed.")

    _FakeTTS.EdgeTTSEngine.spoken = []
    v = _voice(monkeypatch, slow_kokoro)
    start = time.monotonic()
    v._speak_configured_tts("hello there", {"tts_engine": "kokoro"}, 0)
    assert time.monotonic() - start < 1.0
    assert _FakeTTS.EdgeTTSEngine.spoken == ["hello there"]
    release.set()
    for _ in range(50):
        if not getattr(v, "_kokoro_loading", False):
            break
        time.sleep(0.05)
    # A failed load is not retried on the next reply.
    assert v._kokoro_player_if_ready({"tts_engine": "kokoro"}) is None
    assert not v._kokoro_loading
    assert "download failed" in v._kokoro_status_note()


def test_windows_voice_when_edge_fails(monkeypatch):
    v = _voice(monkeypatch, lambda c: (_ for _ in ()).throw(RuntimeError("no kokoro")))
    monkeypatch.setattr(_FakeTTS.EdgeTTSEngine, "speak",
                        lambda self, t: (_ for _ in ()).throw(RuntimeError("offline")))
    v._kokoro_retry_after = time.monotonic() + 600
    v._speak_configured_tts("hi", {"tts_engine": "kokoro"}, 0)
    assert v.sapi == ["hi"]


def test_kokoro_used_once_loaded(monkeypatch):
    spoken = []
    player = type("P", (), {"_engine": type("E", (), {"speak": lambda self, t: spoken.append(t)})()})()
    v = _voice(monkeypatch, lambda config: player)
    cfg = {"tts_engine": "kokoro", "tts_voice": "af_heart"}
    assert v._kokoro_player_if_ready(cfg) is None      # starts the background load
    for _ in range(50):
        if v._kokoro_player_if_ready(cfg) is player:
            break
        time.sleep(0.02)
    v._speak_configured_tts("from kokoro", cfg, 0)
    assert spoken == ["from kokoro"] and v.sapi == []
