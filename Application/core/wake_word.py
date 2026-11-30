"""
Local wake-word detection for IRA ("Hey Jarvis").

Design goals:
  • ZERO cost when the feature is off — openwakeword is imported ONLY inside
    start()/install helpers, never at module load. If the user never enables
    wake word, none of this touches the app.
  • ZERO latency on the audio path — the microphone callback only ever does a
    cheap, non-blocking queue push (feed()); the actual model inference runs in
    this module's own background thread, so the real-time audio thread and the
    Gemini stream are never slowed.
  • Fully local & offline — audio fed here never leaves the machine; there is no
    network call except the one-time model download the user triggers from the UI.

openwakeword ships small ONNX models (a few MB each) and runs comfortably on a
CPU. The pretrained wake phrase used here is "Hey Jarvis".
"""
from __future__ import annotations

import queue
import subprocess
import sys
import threading
from pathlib import Path
from typing import Callable

# Pretrained openwakeword model that listens for "Hey Jarvis" (the default).
WAKE_MODEL = "hey_jarvis"
# Wake phrases openwakeword ships ready-made models for.
PRETRAINED = {"hey_jarvis": "Hey Jarvis", "alexa": "Alexa", "hey_mycroft": "Hey Mycroft",
              "hey_rhasspy": "Hey Rhasspy"}
_SETTINGS = Path(__file__).resolve().parents[1] / "Data" / "wake_word.json"


# ── which wake phrase ─────────────────────────────────────────────────────
# The user can pick another pretrained phrase, or their own model: train
# "Hey Friday" (or any phrase) with openwakeword's free training notebook and
# point IRA at the .onnx file. Idea credit: a wake word with the user's own
# name follows Jarvis by Eric Tech (github.com/EricTechPro/jarvis), based on
# Roamies by Ken Kai. Independent implementation; no code was copied.
def _settings() -> dict:
    try:
        import json
        return json.loads(_SETTINGS.read_text(encoding="utf-8"))
    except Exception:
        return {}


def selected_model() -> str:
    """A pretrained model name, or the path of a custom .onnx/.tflite model."""
    import os
    choice = (os.getenv("IRA_WAKE_MODEL") or _settings().get("model") or WAKE_MODEL).strip()
    if choice in PRETRAINED:
        return choice
    path = Path(choice).expanduser()
    if path.suffix.lower() in (".onnx", ".tflite") and path.is_file():
        return str(path)
    return WAKE_MODEL


def wake_name() -> str:
    model = selected_model()
    if model in PRETRAINED:
        return PRETRAINED[model]
    return _settings().get("name") or Path(model).stem.replace("_", " ").title()


def _model_key(model: str) -> str:
    """The score-dict key fragment openwakeword uses for this model."""
    return (Path(model).stem if model not in PRETRAINED else model).lower().split("_v")[0]


def choose(phrase_or_path: str, name: str = "") -> tuple[bool, str]:
    """Save the wake phrase. Takes effect when wake word is next started."""
    import json
    raw = str(phrase_or_path or "").strip()
    key = raw.lower().replace(" ", "_")
    if key in PRETRAINED:
        data = {"model": key}
    else:
        path = Path(raw.strip('"')).expanduser()
        if path.suffix.lower() not in (".onnx", ".tflite") or not path.is_file():
            options = ", ".join(PRETRAINED.values())
            return False, (f"Ready-made wake phrases are {options}. For another phrase like 'Hey Friday', "
                           "train a model with openwakeword's free notebook and give me the .onnx file's path.")
        data = {"model": str(path), "name": name.strip() or path.stem.replace("_", " ").title()}
    _SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    _SETTINGS.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return True, f"Wake phrase set to '{wake_name()}'. Turn wake word off and on (or restart IRA) to use it."
# Score in [0,1]; above this counts as a detection. Tunable per environment.
DEFAULT_THRESHOLD = 0.5
# Mic frames arrive at 16 kHz int16; this is just the detector's input rate.
SAMPLE_RATE = 16000


def is_installed() -> bool:
    """True if the openwakeword package is importable (no model check)."""
    try:
        import importlib.util
        return importlib.util.find_spec("openwakeword") is not None
    except Exception:
        return False


def is_ready() -> bool:
    """True if openwakeword is installed AND its model files are present on disk.

    This is a cheap, DETERMINISTIC file-existence check. It deliberately does NOT
    construct a Model to probe readiness — doing that is slow and, worse, can clash
    with the detector's own Model when it's already running, which intermittently
    returned False and made the UI flicker to 'not downloaded'. Never raises.
    """
    if not is_installed():
        return False
    try:
        import openwakeword
        models_dir = Path(openwakeword.__file__).resolve().parent / "resources" / "models"
        if not models_dir.is_dir():
            return False
        model = selected_model()
        if model not in PRETRAINED:
            has_wake = Path(model).is_file()
        else:
            has_wake = (any(models_dir.glob(f"{model}*.onnx"))
                        or any(models_dir.glob(f"{model}*.tflite")))
        has_mel = (any(models_dir.glob("melspectrogram*.onnx"))
                   or any(models_dir.glob("melspectrogram*.tflite")))
        has_emb = (any(models_dir.glob("embedding_model*.onnx"))
                   or any(models_dir.glob("embedding_model*.tflite")))
        return bool(has_wake and has_mel and has_emb)
    except Exception:
        return False


def install_and_download(logger: Callable[[str], None] = print) -> tuple[bool, str]:
    """
    One-click setup for the UI button: pip-install openwakeword if missing, then
    download the wake model. Returns (ok, message). Never raises — every failure
    is reported through the returned message and the logger.
    """
    try:
        if not is_installed():
            logger("Wake word: installing openwakeword (one-time)…")
            r = subprocess.run(
                [sys.executable, "-m", "pip", "install", "openwakeword"],
                capture_output=True, text=True,
            )
            if r.returncode != 0:
                tail = (r.stderr or r.stdout or "").strip().splitlines()[-1:] or [""]
                return False, f"pip install failed: {tail[0][:160]}"
        # Download the pretrained melspectrogram/embedding + wake models.
        logger("Wake word: downloading models…")
        try:
            import openwakeword.utils as _u
            try:
                model = selected_model()
                _u.download_models([model] if model in PRETRAINED else [])
            except TypeError:
                _u.download_models()   # older signature downloads the default set
        except Exception as e:
            return False, f"model download failed: {e}"

        if not is_ready():
            return False, "installed, but the wake model could not be loaded."
        logger("Wake word: ready.")
        return True, "Wake word installed and ready."
    except Exception as e:
        return False, f"setup error: {e}"


class WakeWordDetector:
    """
    Runs the wake model in a dedicated thread. The mic thread calls feed() with
    raw int16 frames; detections invoke on_detect() (called from this thread —
    the callback must marshal to whatever loop/UI it needs).
    """

    def __init__(self, on_detect: Callable[[], None],
                 threshold: float = DEFAULT_THRESHOLD,
                 logger: Callable[[str], None] = print):
        self._on_detect = on_detect
        self._threshold = threshold
        self._logger    = logger
        self._queue: queue.Queue = queue.Queue(maxsize=50)
        self._thread: threading.Thread | None = None
        self._running = False
        self._model = None
        self._ready = False

    def start(self) -> bool:
        """Load the model and spawn the inference thread. Returns True on success.
        Safe to call again — a no-op if already running. Never raises."""
        if self._running:
            return True
        try:
            from openwakeword.model import Model
            model = selected_model()
            framework = "tflite" if model.lower().endswith(".tflite") else "onnx"
            self._model = Model(wakeword_models=[model], inference_framework=framework)
            self._key = _model_key(model)
        except Exception as e:
            self._logger(f"Wake word: could not load model — {e}")
            self._model = None
            return False
        self._running = True
        self._ready = True
        self._thread = threading.Thread(target=self._loop, daemon=True, name="WakeWordThread")
        self._thread.start()
        self._logger(f"Wake word: listening for '{wake_name()}'.")
        return True

    def stop(self) -> None:
        self._running = False
        # unblock the thread if it's waiting on the queue
        try:
            self._queue.put_nowait(None)
        except Exception:
            pass
        self._model = None
        self._ready = False

    @property
    def ready(self) -> bool:
        return self._ready

    def feed(self, frame_int16) -> None:
        """Called from the mic callback (real-time thread). Must stay cheap and
        never block — the frame is copied and dropped if the queue is backed up."""
        if not self._running:
            return
        try:
            # frame_int16 is a numpy int16 array (possibly 2-D mono) — flatten to 1-D
            data = frame_int16[:, 0].copy() if getattr(frame_int16, "ndim", 1) > 1 else frame_int16.copy()
            self._queue.put_nowait(data)
        except queue.Full:
            pass
        except Exception:
            pass

    def _loop(self) -> None:
        import numpy as np
        while self._running:
            try:
                frame = self._queue.get()
                if frame is None or not self._running:
                    break
                scores = self._model.predict(np.asarray(frame, dtype=np.int16))
                score = 0.0
                if isinstance(scores, dict):
                    # match the chosen model regardless of exact key suffix
                    key = getattr(self, "_key", "jarvis")
                    for k, v in scores.items():
                        if key in k.lower():
                            score = max(score, float(v))
                    if score == 0.0 and scores:
                        score = max(float(v) for v in scores.values())
                if score >= self._threshold:
                    # drain any backlog so we don't double-fire on the same utterance
                    self._drain()
                    try:
                        self._on_detect()
                    except Exception as e:
                        self._logger(f"Wake word: on_detect error — {e}")
            except Exception as e:
                self._logger(f"Wake word: inference error — {e}")

    def _drain(self) -> None:
        try:
            while True:
                self._queue.get_nowait()
        except Exception:
            pass


def wake_word_tool(parameters: dict | None = None, player=None, **_) -> str:
    params = parameters or {}
    if str(params.get("action") or "status").lower() == "set":
        ok, msg = choose(str(params.get("phrase") or params.get("model") or ""), str(params.get("name") or ""))
        return msg
    return (f"The wake phrase is '{wake_name()}'. Ready-made options: {', '.join(PRETRAINED.values())}, "
            "or a custom model file.")


TOOL = {
    "name": "wake_word",
    "description": (
        "The wake phrase IRA listens for. action=status says which; action=set (phrase) picks "
        "'Hey Jarvis', 'Alexa', 'Hey Mycroft' or 'Hey Rhasspy', or a path to a custom openwakeword "
        ".onnx model (e.g. one trained for 'Hey Friday', with name='Hey Friday')."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "status | set"},
            "phrase": {"type": "STRING", "description": "set: a ready-made phrase or a model file path"},
            "name": {"type": "STRING", "description": "set: what to call a custom phrase"},
        },
        "required": ["action"],
    },
    "handler": wake_word_tool,
}
