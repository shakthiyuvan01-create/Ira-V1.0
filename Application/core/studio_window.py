"""IRA 3D Studio: a separate window for designing 3D scenes by voice.

The scene runs in Three.js (assets/studio/index.html) inside a QWebEngineView.
IRA's tools and voice commands call StudioWindow.run({...}) from any thread; the
call is marshalled to the Qt thread and waits for the scene's answer. The orb
HUD and the microphone are not touched.

Gesture mode streams webcam hand poses into the page (core/studio_gesture.py).
The page's Gesture button reaches Python through a QWebChannel bridge.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path

from PyQt6.QtCore import QCoreApplication, QObject, Qt, QTimer, QUrl, pyqtSignal, pyqtSlot

from core import studio_scenes
from PyQt6.QtWidgets import QVBoxLayout, QWidget

_PAGE = Path(__file__).resolve().parents[1] / "assets" / "studio" / "index.html"


class _Dispatcher(QObject):
    """Lives on the Qt thread; creates the window and runs JavaScript there."""
    create_sig = pyqtSignal()
    js_sig = pyqtSignal(str, object)

    def __init__(self):
        super().__init__()
        self.create_sig.connect(self._create, Qt.ConnectionType.BlockingQueuedConnection)
        self.js_sig.connect(self._run_js, Qt.ConnectionType.QueuedConnection)

    @pyqtSlot()
    def _create(self):
        if StudioWindow._instance is None:
            StudioWindow._instance = StudioWindow()

    @pyqtSlot(str, object)
    def _run_js(self, script: str, waiter: dict | None):
        window = StudioWindow._instance
        if waiter is None:  # fire-and-forget (gesture frames)
            if window is not None and window.loaded.is_set():
                window.view.page().runJavaScript(script)
            if window is not None:
                window._push_pending.clear()
            return
        if window is None or not window.loaded.is_set():
            waiter["result"] = None
            waiter["event"].set()
            return

        def done(value):
            waiter["result"] = value
            waiter["event"].set()

        window.view.page().runJavaScript(script, done)


_dispatcher: _Dispatcher | None = None


def _get_dispatcher() -> _Dispatcher:
    global _dispatcher
    if _dispatcher is None:
        _dispatcher = _Dispatcher()
        app = QCoreApplication.instance()
        if app is not None:
            _dispatcher.moveToThread(app.thread())
    return _dispatcher


class _PageBridge(QObject):
    """Exposed to the page as `ira`: lets the Gesture button switch the camera."""

    def __init__(self, window: "StudioWindow"):
        super().__init__(window)
        self._window = window

    @pyqtSlot(bool)
    def setGestureMode(self, on: bool) -> None:
        self._window.set_gesture_mode(bool(on))


class _SceneBridge(QObject):
    """Exposed to the page as `studio` over QWebChannel: the Save / Open buttons."""

    @pyqtSlot(str, str, result=str)
    def saveScene(self, name: str, data: str) -> str:
        try:
            path = studio_scenes.save_scene(name, data)
            return json.dumps({"ok": True, "name": path.stem, "path": str(path), "message": f"Saved {path.name}."})
        except Exception as exc:  # shown in the studio status bar
            return json.dumps({"ok": False, "message": f"Couldn't save: {exc}"})

    @pyqtSlot(result=str)
    def listScenes(self) -> str:
        return json.dumps(studio_scenes.list_scenes())

    @pyqtSlot(str, result=str)
    def loadScene(self, name: str) -> str:
        return studio_scenes.load_scene(name) or ""


class StudioWindow(QWidget):
    _instance: "StudioWindow | None" = None
    # Set by IRA: frees the webcam from other features before gesture mode starts.
    before_gesture_start = None
    show_sig = pyqtSignal(bool)

    def __init__(self):
        super().__init__(None)
        from PyQt6.QtWebEngineWidgets import QWebEngineView

        self.setWindowTitle("IRA 3D Studio")
        self.resize(1180, 760)
        self.setMinimumSize(640, 420)
        self.loaded = threading.Event()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.view = QWebEngineView(self)
        layout.addWidget(self.view)
        self.view.loadFinished.connect(lambda ok: ok and self.loaded.set())
        self._gesture = None
        self._gesture_lock = threading.Lock()
        self._push_pending = threading.Event()
        self.on_gesture_status = None  # optional callback(str), e.g. IRA's log
        # One web channel for the page: `studio` (Save / Open buttons; the page
        # falls back to download/upload without it) and `ira` (Gesture button).
        try:
            from PyQt6.QtWebChannel import QWebChannel
            self._bridge = _SceneBridge(self)
            self._page_bridge = _PageBridge(self)
            self._channel = QWebChannel(self.view.page())
            self._channel.registerObject("studio", self._bridge)
            self._channel.registerObject("ira", self._page_bridge)
            self.view.page().setWebChannel(self._channel)
        except Exception as exc:
            print(f"[Studio] page bridge unavailable: {exc}")
        self.view.load(QUrl.fromLocalFile(str(_PAGE)))
        self.show_sig.connect(self._set_visible)

    def hideEvent(self, event):  # noqa: N802 - Qt override
        # Closing the studio frees the webcam (minimising does not).
        if self._gesture is not None and not event.spontaneous():
            self.set_gesture_mode(False)
        super().hideEvent(event)

    @pyqtSlot(bool)
    def _set_visible(self, visible: bool):
        if visible:
            self.showNormal()
            self.raise_()
            self.activateWindow()
        else:
            self.hide()

    # ── thread-safe API ────────────────────────────────────────────────────
    @classmethod
    def instance(cls) -> "StudioWindow":
        if cls._instance is None:
            if threading.current_thread() is threading.main_thread():
                cls._instance = StudioWindow()
            else:
                _get_dispatcher().create_sig.emit()
        return cls._instance

    @classmethod
    def is_open(cls) -> bool:
        return cls._instance is not None and cls._instance.isVisible()

    def open(self) -> None:
        self.show_sig.emit(True)

    def close_studio(self) -> None:
        self.show_sig.emit(False)

    def _eval(self, script: str, timeout: float = 10.0):
        if not self.loaded.wait(timeout):
            raise RuntimeError("the 3D studio page did not load")
        waiter = {"event": threading.Event(), "result": None}
        _get_dispatcher().js_sig.emit(script, waiter)
        if not waiter["event"].wait(timeout):
            raise RuntimeError("the 3D studio did not answer")
        return waiter["result"]

    def run(self, command: dict) -> dict:
        """Run one scene operation, e.g. {"op": "add", "type": "cube"}."""
        raw = self._eval(f"window.Studio.run({json.dumps(json.dumps(command))})")
        result = json.loads(raw) if raw else {"ok": False, "message": "The studio returned nothing."}
        if result.get("pending") and command.get("op") == "export":
            for _ in range(50):
                exported = self._eval("window.Studio.takeExport()")
                if exported:
                    result["export"] = json.loads(exported)
                    break
                threading.Event().wait(0.2)
        return result

    # ── gesture mode ───────────────────────────────────────────────────────
    def gesture_mode(self) -> bool:
        return self._gesture is not None and self._gesture.is_running

    def set_gesture_mode(self, on: bool) -> str:
        """Start or stop webcam hand control. Safe from any thread."""
        from core.studio_gesture import StudioGestureService

        with self._gesture_lock:
            if on and not self.gesture_mode():
                hook = type(self).before_gesture_start
                if callable(hook):
                    try:
                        hook()
                    except Exception as exc:
                        print(f"[Studio] could not free the webcam: {exc}")
                self._gesture = StudioGestureService(push=self._push_frame, on_status=self._gesture_status)
                self._gesture.start()
                self._push("window.StudioGesture && StudioGesture.setActive(true)")
                return "Gesture mode on. Pinch or make a fist on an object to grab it."
            if not on and self._gesture is not None:
                service, self._gesture = self._gesture, None
                service.stop()
                self._push("window.StudioGesture && StudioGesture.setActive(false)")
                return "Gesture mode off."
        return "Gesture mode is already on." if on else "Gesture mode is already off."

    def _gesture_status(self, text: str) -> None:
        service = self._gesture
        if service is not None and service.error:
            with self._gesture_lock:
                if self._gesture is service:
                    self._gesture = None
            self._push(f"window.StudioGesture && StudioGesture.setActive(false, {json.dumps(text)})")
        if callable(self.on_gesture_status):
            try:
                self.on_gesture_status(text)
            except Exception:
                pass

    def _push(self, script: str) -> None:
        if self.loaded.is_set():
            _get_dispatcher().js_sig.emit(script, None)

    def _push_frame(self, payload: dict) -> None:
        # Drop a frame rather than queue it if the page is still busy with the
        # last one: a stale hand position is worse than a skipped one.
        if self._push_pending.is_set() or not self.loaded.is_set():
            return
        self._push_pending.set()
        _get_dispatcher().js_sig.emit(f"window.StudioGesture && StudioGesture.feed({json.dumps(payload)})", None)
