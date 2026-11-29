"""IRA Knowledge Galaxy: a separate window showing your notes as a 3D galaxy.

Same pattern as IRA 3D Studio: the page (assets/galaxy/index.html) runs in a
QWebEngineView, and IRA calls GalaxyWindow.call(...) from any thread; calls are
marshalled to the Qt thread. The page talks back through a QWebChannel bridge
(typed questions, the mic button). The orb HUD and IRA's microphone are not
touched, except that the mic button unmutes IRA if it was muted.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path

from PyQt6.QtCore import QCoreApplication, QObject, Qt, QUrl, pyqtSignal, pyqtSlot
from PyQt6.QtWidgets import QVBoxLayout, QWidget

_PAGE = Path(__file__).resolve().parents[1] / "assets" / "galaxy" / "index.html"


class _Dispatcher(QObject):
    create_sig = pyqtSignal()
    js_sig = pyqtSignal(str, object)

    def __init__(self):
        super().__init__()
        self.create_sig.connect(self._create, Qt.ConnectionType.BlockingQueuedConnection)
        self.js_sig.connect(self._run_js, Qt.ConnectionType.QueuedConnection)

    @pyqtSlot()
    def _create(self):
        if GalaxyWindow._instance is None:
            GalaxyWindow._instance = GalaxyWindow()

    @pyqtSlot(str, object)
    def _run_js(self, script: str, waiter):
        window = GalaxyWindow._instance
        if window is None or not window.loaded.is_set():
            if waiter:
                waiter["event"].set()
            return

        def done(value):
            if waiter:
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


class _Bridge(QObject):
    """Exposed to the page as `ira` through QWebChannel."""

    def __init__(self, window: "GalaxyWindow"):
        super().__init__(window)
        self._window = window

    @pyqtSlot(str)
    def submit(self, text: str):
        handler = self._window.on_submit
        if handler and text.strip():
            threading.Thread(target=handler, args=(text.strip(),), daemon=True, name="Galaxy-submit").start()

    @pyqtSlot()
    def listen(self):
        handler = self._window.on_listen
        if handler:
            handler()

    @pyqtSlot()
    def ready(self):
        self._window.loaded.set()


class GalaxyWindow(QWidget):
    _instance: "GalaxyWindow | None" = None
    show_sig = pyqtSignal(bool)
    on_submit = None   # callable(text) — set by actions.knowledge_galaxy
    on_listen = None   # callable()

    def __init__(self):
        super().__init__(None)
        from PyQt6.QtWebChannel import QWebChannel
        from PyQt6.QtWebEngineCore import QWebEngineSettings
        from PyQt6.QtWebEngineWidgets import QWebEngineView

        self.setWindowTitle("IRA Knowledge Galaxy")
        self.resize(1280, 800)
        self.setMinimumSize(720, 480)
        self.setStyleSheet("background:#000;")
        self.loaded = threading.Event()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.view = QWebEngineView(self)
        self.view.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True)
        layout.addWidget(self.view)
        self._bridge = _Bridge(self)
        self._channel = QWebChannel(self.view.page())
        self._channel.registerObject("ira", self._bridge)
        self.view.page().setWebChannel(self._channel)
        self.view.load(QUrl.fromLocalFile(str(_PAGE)))
        self.show_sig.connect(self._set_visible)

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
    def instance(cls) -> "GalaxyWindow":
        if cls._instance is None:
            if threading.current_thread() is threading.main_thread():
                cls._instance = GalaxyWindow()
            else:
                _get_dispatcher().create_sig.emit()
        return cls._instance

    @classmethod
    def is_open(cls) -> bool:
        return cls._instance is not None and cls._instance.isVisible()

    def open(self) -> None:
        self.show_sig.emit(True)

    def close_galaxy(self) -> None:
        self.show_sig.emit(False)

    def wait_ready(self, timeout: float = 15.0) -> bool:
        return self.loaded.wait(timeout)

    def call(self, method: str, payload=None, wait: bool = False, timeout: float = 10.0):
        """Run window.Galaxy.<method>(payload) in the page."""
        script = f"window.Galaxy && window.Galaxy.{method}({json.dumps(payload)})"
        if not wait:
            _get_dispatcher().js_sig.emit(script, None)
            return None
        if not self.loaded.wait(timeout):
            raise RuntimeError("the knowledge galaxy page did not load")
        waiter = {"event": threading.Event(), "result": None}
        _get_dispatcher().js_sig.emit(script, waiter)
        if not waiter["event"].wait(timeout):
            raise RuntimeError("the knowledge galaxy did not answer")
        return waiter["result"]
