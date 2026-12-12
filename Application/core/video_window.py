"""IRA Player: a small video window IRA can open, pause, seek and close by voice.

Plays local files, direct media links and YouTube streams (resolved by
actions/video_player.py). YouTube serves picture and sound as separate streams,
so the window can run a second, sound-only player alongside the video and keep
the two in step.

The window lives on the Qt thread. Everything public here is safe to call from
tool worker threads: calls are forwarded through queued signals, the same way
the Knowledge Galaxy window works.
"""
from __future__ import annotations

import threading

from PyQt6.QtCore import QCoreApplication, QObject, Qt, QTimer, QUrl, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QFont, QIcon, QKeySequence, QShortcut
from PyQt6.QtWidgets import (QHBoxLayout, QLabel, QPushButton, QSizePolicy, QSlider,
                             QVBoxLayout, QWidget)

from core.ui import C, R, T, _font, icon_pm

_DRIFT_LIMIT_MS = 300      # re-align separate sound when it drifts further than this
_SYNC_EVERY_MS = 1000


def _clock(ms: int) -> str:
    seconds = max(0, int(ms // 1000))
    hours, rest = divmod(seconds, 3600)
    minutes, seconds = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes}:{seconds:02d}"


class _ControlButton(QPushButton):
    """Square icon button matching the HUD's outline icon set."""

    def __init__(self, icon: str, tip: str, parent=None):
        super().__init__(parent)
        self.setFixedSize(34, 34)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setStyleSheet(f"""
            QPushButton {{
                background: rgba(255, 255, 255, 0.04);
                border: 1px solid rgba(255, 255, 255, 0.08);
                border-radius: {R.SM}px;
            }}
            QPushButton:hover {{
                background: rgba({C.BLUE_RGB}, 0.14);
                border: 1px solid rgba({C.BLUE_RGB}, 0.40);
            }}
            QPushButton:focus {{ border: 1px solid rgba({C.BLUE_RGB}, 0.70); }}
        """)
        self.set_icon(icon, tip)

    def set_icon(self, icon: str, tip: str) -> None:
        self.setIcon(QIcon(icon_pm(icon, C.TEXT_MED, 16)))
        self.setToolTip(tip)
        self.setAccessibleName(tip)


class VideoWindow(QWidget):
    _instance: "VideoWindow | None" = None

    open_sig = pyqtSignal(str, str, str, bool)       # video, sound, title, muted
    pause_sig = pyqtSignal(bool)
    mute_sig = pyqtSignal(bool)
    seek_sig = pyqtSignal(int, bool)                 # milliseconds, relative
    close_sig = pyqtSignal()

    def __init__(self):
        super().__init__(None)
        from PyQt6.QtMultimedia import QAudioOutput, QMediaPlayer
        from PyQt6.QtMultimediaWidgets import QVideoWidget

        self.setWindowTitle("IRA Player")
        self.resize(960, 600)
        self.setMinimumSize(480, 300)
        self.setStyleSheet(f"background: {C.BG}; color: {C.TEXT};")

        self._muted = True
        self._split_sound = False
        self.active = False        # set before the queued open/close reaches the Qt thread
        self.state = {"title": "", "playing": False, "position_ms": 0, "duration_ms": 0}

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self._screen = QVideoWidget(self)
        self._screen.setStyleSheet("background: #000;")
        self._screen.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        root.addWidget(self._screen, stretch=1)

        bar = QWidget(self)
        bar.setStyleSheet(f"background: {C.PANEL2}; border-top: 1px solid {C.BORDER};")
        bar_lay = QVBoxLayout(bar)
        bar_lay.setContentsMargins(16, 10, 16, 12)
        bar_lay.setSpacing(8)

        self._title = QLabel("")
        self._title.setFont(_font(T.BODY, QFont.Weight.DemiBold))
        self._title.setStyleSheet(f"color: {C.TEXT}; background: transparent; border: none;")
        bar_lay.addWidget(self._title)

        row = QHBoxLayout()
        row.setSpacing(10)
        self._play_btn = _ControlButton("pause", "Pause")
        self._play_btn.clicked.connect(lambda: self._set_paused(self.state["playing"]))
        self._sound_btn = _ControlButton("volume-x", "Sound on")
        self._sound_btn.clicked.connect(lambda: self._set_muted(not self._muted))
        self._close_btn = _ControlButton("x", "Close player")
        self._close_btn.clicked.connect(self._close)

        self._seek = QSlider(Qt.Orientation.Horizontal)
        self._seek.setRange(0, 0)
        self._seek.setAccessibleName("Playback position")
        self._seek.sliderReleased.connect(lambda: self._seek_to(self._seek.value(), False))
        self._seek.setStyleSheet(f"""
            QSlider::groove:horizontal {{ height: 4px; background: rgba(255,255,255,0.10); border-radius: 2px; }}
            QSlider::sub-page:horizontal {{ background: {C.BLUE}; border-radius: 2px; }}
            QSlider::handle:horizontal {{ width: 12px; margin: -5px 0; border-radius: 6px; background: {C.TEXT}; }}
        """)
        self._time = QLabel("0:00 / 0:00")
        self._time.setFont(_font(T.CAPTION))
        self._time.setStyleSheet(f"color: {C.MUTED}; background: transparent; border: none;")

        row.addWidget(self._play_btn)
        row.addWidget(self._seek, stretch=1)
        row.addWidget(self._time)
        row.addWidget(self._sound_btn)
        row.addWidget(self._close_btn)
        bar_lay.addLayout(row)
        root.addWidget(bar)

        # Picture (with its own sound when the stream carries it).
        self._audio = QAudioOutput(self)
        self._player = QMediaPlayer(self)
        self._player.setAudioOutput(self._audio)
        self._player.setVideoOutput(self._screen)
        # Separate sound stream for sources that split picture and sound.
        self._sound_audio = QAudioOutput(self)
        self._sound = QMediaPlayer(self)
        self._sound.setAudioOutput(self._sound_audio)

        self._player.positionChanged.connect(self._on_position)
        self._player.durationChanged.connect(self._on_duration)
        self._player.playbackStateChanged.connect(self._on_state)
        self._player.errorOccurred.connect(lambda _e, msg: self._title.setText(f"Could not play: {msg}"))

        self._sync = QTimer(self)
        self._sync.setInterval(_SYNC_EVERY_MS)
        self._sync.timeout.connect(self._keep_sound_in_step)

        QShortcut(QKeySequence(Qt.Key.Key_Space), self, activated=lambda: self._set_paused(self.state["playing"]))
        QShortcut(QKeySequence(Qt.Key.Key_M), self, activated=lambda: self._set_muted(not self._muted))
        QShortcut(QKeySequence(Qt.Key.Key_Right), self, activated=lambda: self._seek_to(10_000, True))
        QShortcut(QKeySequence(Qt.Key.Key_Left), self, activated=lambda: self._seek_to(-10_000, True))
        QShortcut(QKeySequence(Qt.Key.Key_Escape), self, activated=self._close)

        self.open_sig.connect(self._open)
        self.pause_sig.connect(self._set_paused)
        self.mute_sig.connect(self._set_muted)
        self.seek_sig.connect(self._seek_to)
        self.close_sig.connect(self._close)

    # ── Qt-thread slots ──────────────────────────────────────────────────────
    @pyqtSlot(str, str, str, bool)
    def _open(self, video: str, sound: str, title: str, muted: bool):
        self._stop_players()
        self.state.update(title=title, position_ms=0, duration_ms=0)
        self._title.setText(title or "Video")
        self.setWindowTitle(f"{title} — IRA Player" if title else "IRA Player")
        self._split_sound = bool(sound)
        self._player.setSource(QUrl.fromUserInput(video))
        if self._split_sound:
            self._sound.setSource(QUrl.fromUserInput(sound))
        self._set_muted(muted)
        self.showNormal()
        self.raise_()
        self.activateWindow()
        self._player.play()
        if self._split_sound:
            self._sound.play()
            self._sync.start()

    @pyqtSlot(bool)
    def _set_paused(self, paused: bool):
        if paused:
            self._player.pause()
            self._sound.pause()
        else:
            self._player.play()
            if self._split_sound:
                self._sound.setPosition(self._player.position())
                self._sound.play()

    @pyqtSlot(bool)
    def _set_muted(self, muted: bool):
        self._muted = bool(muted)
        # Separate sound stream carries the audio; the picture stream stays silent.
        self._audio.setMuted(self._muted or self._split_sound)
        self._sound_audio.setMuted(self._muted)
        self._sound_btn.set_icon("volume-x" if self._muted else "volume-2",
                                 "Sound on" if self._muted else "Sound off")
        self.state["muted"] = self._muted

    @pyqtSlot(int, bool)
    def _seek_to(self, ms: int, relative: bool):
        target = self._player.position() + ms if relative else ms
        duration = self._player.duration()
        target = max(0, min(target, duration - 500) if duration > 0 else max(0, target))
        self._player.setPosition(target)
        if self._split_sound:
            self._sound.setPosition(target)

    @pyqtSlot()
    def _close(self):
        self.active = False
        self._stop_players()
        self.hide()

    def _stop_players(self):
        self._sync.stop()
        self._player.stop()
        self._sound.stop()
        self._sound.setSource(QUrl())
        self.state["playing"] = False

    def closeEvent(self, event):
        self.active = False
        self._stop_players()
        super().closeEvent(event)

    def _keep_sound_in_step(self):
        if not self._split_sound or not self.state["playing"]:
            return
        if abs(self._sound.position() - self._player.position()) > _DRIFT_LIMIT_MS:
            self._sound.setPosition(self._player.position())

    def _on_position(self, ms: int):
        self.state["position_ms"] = ms
        if not self._seek.isSliderDown():
            self._seek.setValue(ms)
        self._time.setText(f"{_clock(ms)} / {_clock(self.state['duration_ms'])}")

    def _on_duration(self, ms: int):
        self.state["duration_ms"] = ms
        self._seek.setRange(0, max(0, ms))

    def _on_state(self, state):
        from PyQt6.QtMultimedia import QMediaPlayer
        playing = state == QMediaPlayer.PlaybackState.PlayingState
        self.state["playing"] = playing
        self._play_btn.set_icon("pause" if playing else "play", "Pause" if playing else "Play")

    # ── thread-safe API ─────────────────────────────────────────────────────
    @classmethod
    def instance(cls) -> "VideoWindow":
        if cls._instance is None:
            if threading.current_thread() is threading.main_thread():
                cls._instance = VideoWindow()
            else:
                _get_dispatcher().create_sig.emit()
        return cls._instance

    @classmethod
    def is_open(cls) -> bool:
        return cls._instance is not None and cls._instance.active


class _Dispatcher(QObject):
    create_sig = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.create_sig.connect(self._create, Qt.ConnectionType.BlockingQueuedConnection)

    @pyqtSlot()
    def _create(self):
        if VideoWindow._instance is None:
            VideoWindow._instance = VideoWindow()


_dispatcher: _Dispatcher | None = None


def _get_dispatcher() -> _Dispatcher:
    global _dispatcher
    if _dispatcher is None:
        _dispatcher = _Dispatcher()
        app = QCoreApplication.instance()
        if app is not None:
            _dispatcher.moveToThread(app.thread())
    return _dispatcher
