"""
core/onboarding_ui.py — IRA's first-run onboarding, shown on a new device.

Five steps, styled like the Settings panel (dark glass, blue accent):

  1. API keys      Gemini, Xkiro and one other provider, each with "How to get it?"
  2. Ollama        detects install / running / model, with download + pull buttons
  3. About you     name (required), location, hobbies, news interests
  4. Personality   "Smart & concise" or "Conversational"
  5. Summary       review, Edit any step, then ENTER IRA

Across every step a slim strip downloads IRA's offline Kokoro voice in the
background if "Setup IRA.bat" did not already fetch it (see core/kokoro_setup.py).

All saving goes through core/onboarding.py.
"""
from __future__ import annotations

import threading

from PyQt6.QtCore import Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QFont, QGuiApplication
from PyQt6.QtWidgets import (
    QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QProgressBar, QPushButton, QScrollArea, QStackedWidget, QTextEdit, QVBoxLayout, QWidget,
)

from core import kokoro_setup
from core import onboarding as ob
from core import user_profile as up
from core.ui import C, SettingsOverlay, _add_glass_shadow, _font

NEWS_TOPICS = [
    "Technology", "AI", "Science", "Business", "Sports", "Cricket",
    "Movies", "Music", "Gaming", "Health", "World", "Local news",
]

_BTN_PRIMARY = f"""
    QPushButton {{
        background: rgba(0, 175, 255, 0.12); color: {C.PRI};
        border: 1px solid rgba(0, 175, 255, 0.30); border-radius: 10px;
        letter-spacing: 0.6px; padding: 0 18px;
    }}
    QPushButton:hover {{ background: rgba(0, 175, 255, 0.20); border: 1px solid rgba(0, 175, 255, 0.50); }}
    QPushButton:disabled {{ color: {C.TEXT_DIM}; border: 1px solid rgba(255,255,255,0.06); background: transparent; }}
"""
_BTN_GHOST = f"""
    QPushButton {{
        background: transparent; color: {C.TEXT_MED};
        border: 1px solid rgba(255, 255, 255, 0.08); border-radius: 10px;
        letter-spacing: 0.4px; padding: 0 14px;
    }}
    QPushButton:hover {{ color: {C.TEXT}; border: 1px solid rgba(0, 175, 255, 0.25); }}
"""
_LINK_QSS = f"color: {C.PRI}; background: transparent;"
_CHECK_QSS = f"""
    QCheckBox {{ color: {C.TEXT_MED}; background: transparent; spacing: 8px; }}
    QCheckBox::indicator {{ width: 16px; height: 16px; border-radius: 5px;
        border: 1px solid rgba(255,255,255,0.18); background: rgba(16,18,20,0.8); }}
    QCheckBox::indicator:checked {{ background: {C.PRI}; border: 1px solid {C.PRI}; }}
"""


def _label(text: str, size: int = 12, color: str = C.TEXT, bold: bool = False,
           wrap: bool = True) -> QLabel:
    w = QLabel(text)
    w.setFont(_font(size, QFont.Weight.DemiBold if bold else QFont.Weight.Normal))
    w.setStyleSheet(f"color: {color}; background: transparent;")
    w.setWordWrap(wrap)
    w.setTextFormat(Qt.TextFormat.RichText)
    w.setOpenExternalLinks(True)
    return w


def _button(text: str, primary: bool = False, h: int = 34) -> QPushButton:
    b = QPushButton(text)
    b.setFixedHeight(h)
    b.setFont(_font(11, QFont.Weight.DemiBold))
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setStyleSheet(_BTN_PRIMARY if primary else _BTN_GHOST)
    return b


def _line(placeholder: str = "", secret: bool = False) -> QLineEdit:
    e = QLineEdit()
    e.setPlaceholderText(placeholder)
    e.setFixedHeight(36)
    e.setFont(_font(13))
    e.setStyleSheet(SettingsOverlay._INPUT_QSS)
    if secret:
        e.setEchoMode(QLineEdit.EchoMode.Password)
    return e


class _Card(QPushButton):
    """Selectable personality card."""

    def __init__(self, title: str, body: str, example: str):
        super().__init__()
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(150)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(8)
        lay.addWidget(_label(title, 16, C.TEXT, bold=True))
        lay.addWidget(_label(body, 11, C.TEXT_MED))
        lay.addStretch(1)
        lay.addWidget(_label(f"<i>“{example}”</i>", 11, C.MUTED))
        for child in self.findChildren(QLabel):
            child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.toggled.connect(self._restyle)
        self._restyle(False)

    def _restyle(self, on: bool):
        border = "rgba(0, 175, 255, 0.65)" if on else "rgba(255, 255, 255, 0.08)"
        bg = "rgba(0, 175, 255, 0.10)" if on else "rgba(16, 18, 20, 0.70)"
        self.setStyleSheet(f"QPushButton {{ background: {bg}; border: 1px solid {border}; "
                           f"border-radius: 16px; text-align: left; }}"
                           f"QPushButton:hover {{ border: 1px solid rgba(0, 175, 255, 0.45); }}")


class OnboardingOverlay(QWidget):
    """Multi-step first-run setup. Emits finished(profile_dict) on ENTER."""

    finished = pyqtSignal(dict)
    _pull_line = pyqtSignal(str)
    _pull_done = pyqtSignal(bool)
    _voice_progress = pyqtSignal(object)
    _voice_done = pyqtSignal(bool)

    _OW, _OH = 760, 660
    STEPS = ["API keys", "Ollama", "About you", "Personality", "Enter"]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setObjectName("OnboardingOverlay")
        self.setStyleSheet("""
            #OnboardingOverlay {
                background: rgba(11, 12, 15, 248);
                border: 1px solid rgba(255, 255, 255, 0.09);
                border-radius: 22px;
            }
        """)
        _add_glass_shadow(self, blur=48, alpha=170)
        self._prev = up.previous_profile()
        self._pulling = False

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addLayout(self._build_header())
        root.addWidget(self._build_voice_strip())

        self._stack = QStackedWidget()
        self._stack.setStyleSheet("QStackedWidget { background: transparent; }")
        self._build_keys_page()
        self._build_ollama_page()
        self._build_about_page()
        self._build_personality_page()
        self._build_summary_page()
        root.addWidget(self._stack, stretch=1)
        root.addLayout(self._build_footer())

        self._pull_line.connect(self._on_pull_line)
        self._pull_done.connect(self._on_pull_done)
        self._voice_progress.connect(self._on_voice_progress)
        self._voice_done.connect(self._on_voice_done)
        self._go(0)
        QTimer.singleShot(600, self._start_voice)

    # ── chrome ────────────────────────────────────────────────────────────

    def _build_header(self) -> QVBoxLayout:
        col = QVBoxLayout()
        col.setContentsMargins(28, 22, 28, 8)
        col.setSpacing(4)
        t = _label("Welcome to IRA", 20, C.TEXT, bold=True)
        top = QHBoxLayout()
        top.setSpacing(12)
        try:
            from core.branding import logo_pixmap
            pm = logo_pixmap(44)
        except Exception:
            pm = None
        if pm is not None:
            logo = QLabel()
            logo.setPixmap(pm)
            logo.setFixedSize(44, 44)
            logo.setStyleSheet("background: transparent;")
            top.addWidget(logo)
        top.addWidget(t, 1)
        col.addLayout(top)
        col.addWidget(_label("Let's set IRA up for you. This takes about 5 minutes and "
                             "only happens once.", 11, C.MUTED))
        dots = QHBoxLayout()
        dots.setSpacing(8)
        dots.setContentsMargins(0, 10, 0, 0)
        self._dots: list[QLabel] = []
        for i, name in enumerate(self.STEPS):
            d = QLabel(f"{i + 1}  {name}")
            d.setFont(_font(10, QFont.Weight.DemiBold))
            d.setFixedHeight(28)
            d.setAlignment(Qt.AlignmentFlag.AlignCenter)
            dots.addWidget(d, 1)
            self._dots.append(d)
        col.addLayout(dots)
        return col

    def _build_footer(self) -> QHBoxLayout:
        f = QHBoxLayout()
        f.setContentsMargins(28, 8, 28, 20)
        f.setSpacing(10)
        self._status = _label("", 11, C.WARN)
        f.addWidget(self._status, 1)
        self._back = _button("BACK")
        self._back.clicked.connect(lambda: self._go(self._stack.currentIndex() - 1))
        f.addWidget(self._back)
        self._next = _button("NEXT", primary=True)
        self._next.clicked.connect(self._on_next)
        f.addWidget(self._next)
        return f

    def _page(self, title: str, subtitle: str) -> QVBoxLayout:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.viewport().setAutoFillBackground(False)
        scroll.setStyleSheet(
            "QScrollArea { background: transparent; border: none; }"
            "QScrollBar:vertical { background: transparent; width: 8px; margin: 4px 2px; }"
            "QScrollBar::handle:vertical { background: rgba(255,255,255,0.14); border-radius: 3px;"
            " min-height: 30px; }"
            "QScrollBar::handle:vertical:hover { background: rgba(0,175,255,0.45); }"
            "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }"
            "QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: none; }")
        body = QWidget()
        body.setStyleSheet("background: transparent;")
        lay = QVBoxLayout(body)
        lay.setContentsMargins(28, 12, 28, 12)
        lay.setSpacing(12)
        lay.addWidget(_label(title, 16, C.TEXT, bold=True))
        lay.addWidget(_label(subtitle, 11, C.MUTED))
        scroll.setWidget(body)
        self._stack.addWidget(scroll)
        return lay

    def _field(self, lay: QVBoxLayout, title: str, widget: QWidget,
               link: str = "", hint: str = "") -> None:
        row = QHBoxLayout()
        row.addWidget(_label(title, 11, C.SECONDARY, bold=True, wrap=False))
        row.addStretch(1)
        if link:
            row.addWidget(_label(f'<a style="color:{C.PRI}; text-decoration:none" '
                                 f'href="{link}">How to get it? ↗</a>', 11, C.PRI, wrap=False))
        lay.addLayout(row)
        lay.addWidget(widget)
        if hint:
            lay.addWidget(_label(hint, 10, C.MUTED))

    # ── offline voice (Kokoro) ────────────────────────────────────────────

    _VOICE_BAR_QSS = f"""
        QProgressBar {{ background: rgba(255,255,255,0.06); border: none; border-radius: 2px; }}
        QProgressBar::chunk {{ background: {C.PRI}; border-radius: 2px; }}
    """

    def _build_voice_strip(self) -> QFrame:
        self._voice_state = "checking"   # checking | downloading | ready | failed | unavailable
        box = QFrame()
        box.setObjectName("voiceStrip")
        box.setStyleSheet("#voiceStrip { background: rgba(16,18,20,0.7); border: 1px solid "
                          "rgba(255,255,255,0.06); border-radius: 12px; }")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(14, 8, 10, 10)
        lay.setSpacing(6)
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(_label("OFFLINE VOICE", 10, C.SECONDARY, bold=True, wrap=False))
        self._voice_text = _label("Checking…", 10, C.MUTED)
        row.addWidget(self._voice_text, 1)
        self._voice_retry = _button("RETRY", h=24)
        self._voice_retry.clicked.connect(self._start_voice)
        self._voice_retry.hide()
        row.addWidget(self._voice_retry)
        lay.addLayout(row)
        self._voice_bar = QProgressBar()
        self._voice_bar.setRange(0, 1000)
        self._voice_bar.setTextVisible(False)
        self._voice_bar.setFixedHeight(4)
        self._voice_bar.setStyleSheet(self._VOICE_BAR_QSS)
        lay.addWidget(self._voice_bar)
        wrap = QFrame()
        wrap.setStyleSheet("background: transparent;")
        outer = QVBoxLayout(wrap)
        outer.setContentsMargins(28, 4, 28, 0)
        outer.addWidget(box)
        self._voice_strip = wrap
        return wrap

    def _start_voice(self):
        """Fetch Kokoro in the background unless Setup IRA.bat already did."""
        if self._voice_state == "downloading":
            return
        if not kokoro_setup.kokoro_installed():
            self._voice_state = "unavailable"   # nothing to fetch: IRA speaks with its online voice
            self._sync_voice_strip()
            return
        if kokoro_setup.is_ready():
            self._voice_state = "ready"
            self._sync_voice_strip()
            return
        self._voice_state = "downloading"
        self._voice_retry.hide()
        self._voice_text.setStyleSheet(f"color: {C.MUTED}; background: transparent;")
        self._voice_bar.show()
        self._voice_bar.setRange(0, 0)   # busy until the size is known
        self._voice_text.setText(f"Downloading IRA's voice, about {kokoro_setup.APPROX_TOTAL_MB} MB. "
                                 "Keep going, it runs in the background.")
        self._sync_voice_strip()
        if self._stack.currentIndex() == self._stack.count() - 1:
            self._refresh_summary()

        def emit(sig, value):
            try:
                sig.emit(value)
            except RuntimeError:   # the overlay closed before the download finished
                pass

        threading.Thread(
            target=lambda: emit(self._voice_done,
                                kokoro_setup.download(lambda p: emit(self._voice_progress, p))),
            daemon=True, name="IRA-KokoroDownload",
        ).start()

    def _on_voice_progress(self, p: "kokoro_setup.Progress"):
        if self._voice_state != "downloading":
            return
        if p.total_bytes > 0:
            if self._voice_bar.maximum() == 0:
                self._voice_bar.setRange(0, 1000)
            self._voice_bar.setValue(int(p.fraction * 1000))
        self._voice_text.setText(p.text())
        self._voice_last = p.stage

    def _on_voice_done(self, ok: bool):
        self._voice_bar.setRange(0, 1000)
        if ok:
            self._voice_state = "ready"
            self._voice_bar.setValue(1000)
            self._voice_text.setText("Ready. IRA can speak even without internet.")
            self._voice_text.setStyleSheet(f"color: {C.GREEN}; background: transparent;")
            QTimer.singleShot(2500, self._sync_voice_strip)
        else:
            self._voice_state = "failed"
            reason = (getattr(self, "_voice_last", "") or "Download did not finish").rstrip(". ")
            self._voice_bar.hide()
            self._voice_text.setText(f"{reason[:90]}. IRA will use its online voice until you retry.")
            self._voice_text.setStyleSheet(f"color: {C.WARN}; background: transparent;")
            self._voice_retry.show()
        if self._stack.currentIndex() == self._stack.count() - 1:
            self._refresh_summary()
        self._sync_voice_strip()

    def _sync_voice_strip(self):
        """The strip shows while work is pending; the summary page has its own voice row."""
        on_summary = self._stack.currentIndex() == self._stack.count() - 1
        self._voice_strip.setVisible(
            self._voice_state in ("downloading", "failed") and not on_summary)

    def _voice_summary(self) -> str:
        return {
            "ready": f"<span style='color:{C.GREEN}'>offline voice ready</span>",
            "downloading": "offline voice still downloading, IRA will switch to it when done",
            "failed": f"<span style='color:{C.WARN}'>offline voice not downloaded, "
                      "online voice will be used</span>",
            "unavailable": "online voice (offline voice needs Python 3.10 to 3.12)",
        }.get(self._voice_state, "checking")

    # ── step 1: keys ──────────────────────────────────────────────────────

    def _build_keys_page(self):
        lay = self._page(
            "1 · Your AI keys",
            "IRA's brain runs on online AI services. Each one gives you a free "
            "<b>API key</b>: a long password that lets IRA use it. Click "
            "<i>How to get it?</i>, sign in, copy the key and paste it here. "
            "Keys stay on this computer only. You can skip one and add it later "
            "in Settings.")
        have = ob.current_keys()
        self._k_gem = _line("AIza…", secret=True)
        self._k_gem.setText(have.get("gemini", ""))
        self._field(lay, "GEMINI API KEY  (recommended)", self._k_gem, ob.GEMINI_KEY_URL,
                    "Powers IRA's live voice. Free from Google AI Studio.")
        self._k_xk = _line("xk-…", secret=True)
        self._k_xk.setText(have.get("xkiro", ""))
        self._field(lay, "XKIRO API KEY", self._k_xk, ob.XKIRO_KEY_URL,
                    "IRA's cloud backup brain when Gemini is busy.")

        self._other_combo = QComboBox()
        self._other_combo.setFixedHeight(36)
        self._other_combo.setFont(_font(12))
        self._other_combo.setStyleSheet(SettingsOverlay._COMBO_QSS)
        for p in ob.OTHER_PROVIDERS:
            self._other_combo.addItem(p["label"], p["id"])
        self._k_other = _line("Optional", secret=True)
        self._other_link = _label("", 11, C.PRI, wrap=False)
        self._other_combo.currentIndexChanged.connect(self._on_other_changed)
        row = QHBoxLayout()
        row.addWidget(_label("ANOTHER API  (optional)", 11, C.SECONDARY, bold=True, wrap=False))
        row.addStretch(1)
        row.addWidget(self._other_link)
        lay.addLayout(row)
        lay.addWidget(self._other_combo)
        lay.addWidget(self._k_other)
        self._on_other_changed(0)

        show = QCheckBox("Show keys")
        show.setStyleSheet(_CHECK_QSS)
        show.setFont(_font(11))
        show.toggled.connect(self._toggle_show_keys)
        lay.addWidget(show)
        lay.addStretch(1)

    def _on_other_changed(self, idx: int):
        p = ob.OTHER_PROVIDERS[max(0, idx)]
        self._other_link.setText(f'<a style="color:{C.PRI}; text-decoration:none" '
                                 f'href="{p["url"]}">How to get it? ↗</a>')
        self._k_other.setText(ob.current_keys().get(p["id"], ""))

    def _toggle_show_keys(self, on: bool):
        mode = QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password
        for e in (self._k_gem, self._k_xk, self._k_other):
            e.setEchoMode(mode)

    # ── step 2: ollama ────────────────────────────────────────────────────

    def _build_ollama_page(self):
        lay = self._page(
            "2 · Install Ollama (offline brain)",
            "Ollama runs a small AI model on your own computer, so IRA still "
            "answers when the internet or your keys stop working. It's free. "
            "The model download is about 2.5 GB.")
        self._ol_state = _label("Checking…", 13, C.TEXT, bold=True)
        lay.addWidget(self._ol_state)
        steps = _label(
            "<b>1.</b> Click <i>Open Ollama download page</i> and install it like any app.<br>"
            "<b>2.</b> Click <i>Check again</i>. IRA starts Ollama for you if it isn't running.<br>"
            f"<b>3.</b> Click <i>Download model</i>, or type <code>{ob.ollama_pull_command()}</code> "
            "in a Command Prompt.", 11, C.TEXT_MED)
        lay.addWidget(steps)

        g = QGridLayout()
        g.setSpacing(8)
        b_dl = _button("OPEN OLLAMA DOWNLOAD PAGE", primary=True)
        b_dl.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(ob.OLLAMA_DOWNLOAD_URL)))
        b_chk = _button("I'VE INSTALLED IT · CHECK AGAIN")
        b_chk.clicked.connect(lambda: self._check_ollama(start=True))
        self._b_pull = _button("DOWNLOAD MODEL")
        self._b_pull.clicked.connect(self._pull)
        b_copy = _button("COPY COMMAND")
        b_copy.clicked.connect(self._copy_cmd)
        g.addWidget(b_dl, 0, 0)
        g.addWidget(b_chk, 0, 1)
        g.addWidget(self._b_pull, 1, 0)
        g.addWidget(b_copy, 1, 1)
        lay.addLayout(g)

        self._ol_log = _label("", 10, C.MUTED)
        lay.addWidget(self._ol_log)
        lay.addWidget(_label("You can skip this step: IRA works with just the online keys.",
                             10, C.MUTED))
        lay.addStretch(1)

    def _copy_cmd(self):
        QGuiApplication.clipboard().setText(ob.ollama_pull_command())
        self._ol_log.setText("Copied. Paste it into Command Prompt and press Enter.")

    def _check_ollama(self, start: bool = False):
        s = ob.ollama_status()
        if start and s["installed"] and not s["running"]:
            ob.start_ollama()
            self._ol_state.setText("Starting Ollama…")
            QTimer.singleShot(3000, self._check_ollama)
            return
        model = s["model"]
        if not s["installed"]:
            text, color = "✗  Ollama is not installed yet", C.WARN
        elif not s["running"]:
            text, color = "!  Ollama is installed but not running. Click Check again.", C.WARN
        elif not s["has_model"]:
            text, color = f"!  Ollama is running. Now download the model {model}.", C.WARN
        else:
            text, color = f"✓  Ollama is running and {model} is ready.", C.GREEN
        self._ol_state.setText(text)
        self._ol_state.setStyleSheet(f"color: {color}; background: transparent;")
        self._b_pull.setEnabled(bool(s["running"]) and not s["has_model"] and not self._pulling)
        self._ollama_ok = bool(s["has_model"])

    def _pull(self):
        if self._pulling:
            return
        self._pulling = True
        self._b_pull.setEnabled(False)
        self._ol_log.setText("Downloading… you can keep going; it continues in the background.")
        threading.Thread(
            target=lambda: self._pull_done.emit(ob.pull_model(self._pull_line.emit)),
            daemon=True, name="IRA-OllamaPull",
        ).start()

    def _on_pull_line(self, line: str):
        self._ol_log.setText(line[:120])

    def _on_pull_done(self, ok: bool):
        self._pulling = False
        self._ol_log.setText("Model downloaded." if ok else "Download did not finish. Try again.")
        self._check_ollama()

    # ── step 3: about you ─────────────────────────────────────────────────

    def _build_about_page(self):
        lay = self._page("3 · About you",
                         "IRA uses this to talk to you personally. Only your name is required.")
        prev = self._prev
        loc = prev.get("location") or {}
        if isinstance(loc, str):
            loc = {"city": loc}
        self._f_name = _line("e.g. Ravi")
        self._f_name.setText(str(prev.get("name") or ""))
        self._field(lay, "YOUR NAME  *", self._f_name,
                    hint="IRA will call you by this name.")
        row = QHBoxLayout()
        row.setSpacing(8)
        self._f_city = _line("City / town")
        self._f_state = _line("State")
        self._f_country = _line("Country")
        for w, k in ((self._f_city, "city"), (self._f_state, "state"), (self._f_country, "country")):
            w.setText(str(loc.get(k) or ""))
            row.addWidget(w)
        lay.addWidget(_label("WHERE YOU LIVE", 11, C.SECONDARY, bold=True))
        lay.addLayout(row)
        lay.addWidget(_label("Used for weather, local news and time.", 10, C.MUTED))

        self._f_hobbies = QTextEdit()
        self._f_hobbies.setFixedHeight(64)
        self._f_hobbies.setFont(_font(12))
        self._f_hobbies.setStyleSheet(SettingsOverlay._TEXT_QSS)
        self._f_hobbies.setPlaceholderText("e.g. cricket, coding, cooking, guitar")
        self._f_hobbies.setPlainText(", ".join(up._as_list(prev.get("hobbies"))))
        self._field(lay, "HOBBIES", self._f_hobbies,
                    hint="IRA brings these up in conversation.")

        lay.addWidget(_label("NEWS YOU WANT TO HEAR ABOUT", 11, C.SECONDARY, bold=True))
        grid = QGridLayout()
        grid.setSpacing(6)
        had = set(up._as_list(prev.get("news_interests")))
        self._news_boxes: list[QCheckBox] = []
        for i, topic in enumerate(NEWS_TOPICS):
            cb = QCheckBox(topic)
            cb.setFont(_font(11))
            cb.setStyleSheet(_CHECK_QSS)
            cb.setChecked(topic in had)
            grid.addWidget(cb, i // 4, i % 4)
            self._news_boxes.append(cb)
        lay.addLayout(grid)
        self._f_news_other = _line("Other topics, comma separated")
        self._f_news_other.setText(", ".join(t for t in had if t not in NEWS_TOPICS))
        lay.addWidget(self._f_news_other)
        lay.addStretch(1)

    def _news(self) -> list[str]:
        picked = [cb.text() for cb in self._news_boxes if cb.isChecked()]
        return picked + up._as_list(self._f_news_other.text())

    # ── step 4: personality ───────────────────────────────────────────────

    def _build_personality_page(self):
        lay = self._page("4 · How should IRA be?",
                         "Pick the style you like. You can change it any time from "
                         "Settings → Profile → Reset onboarding.")
        row = QHBoxLayout()
        row.setSpacing(14)
        self._c_smart = _Card("Smart & concise",
                              "Short, factual answers. No small talk. Gets straight to the point.",
                              "Done. Chrome is open.")
        self._c_chat = _Card("Conversational",
                             "Speaks warmly, chats with you, asks about your day and uses your name often.",
                             "Sure thing! Opening Chrome for you now. Anything fun planned today?")
        self._c_smart.clicked.connect(lambda: self._pick("smart"))
        self._c_chat.clicked.connect(lambda: self._pick("conversational"))
        row.addWidget(self._c_smart)
        row.addWidget(self._c_chat)
        lay.addLayout(row)
        lay.addStretch(1)
        self._pick(str(self._prev.get("personality") or up.DEFAULT_PERSONALITY))

    def _pick(self, key: str):
        self._personality = key if key in up.PERSONALITIES else up.DEFAULT_PERSONALITY
        self._c_smart.setChecked(self._personality == "smart")
        self._c_chat.setChecked(self._personality == "conversational")

    # ── step 5: summary ───────────────────────────────────────────────────

    def _build_summary_page(self):
        lay = self._page("5 · All set: check and enter",
                         "Here's what you chose. Click Edit to change anything, "
                         "then press ENTER IRA.")
        self._sum_rows: list[QLabel] = []
        for step in range(4):
            row = QHBoxLayout()
            lbl = _label("", 12, C.TEXT_MED, wrap=False)
            row.addWidget(lbl, 1)
            edit = _button("EDIT", h=28)
            edit.clicked.connect(lambda _, s=step: self._go(s))
            row.addWidget(edit, 0, Qt.AlignmentFlag.AlignTop)
            box = QFrame()
            box.setObjectName("sumBox")
            box.setStyleSheet("#sumBox { background: rgba(16,18,20,0.7); border: 1px solid "
                              "rgba(255,255,255,0.06); border-radius: 12px; }")
            box.setLayout(row)
            row.setContentsMargins(14, 10, 10, 10)
            lay.addWidget(box)
            self._sum_rows.append(lbl)
        # Offline voice: status only, with RETRY when the download failed.
        row = QHBoxLayout()
        row.setContentsMargins(14, 10, 10, 10)
        self._sum_voice = _label("", 12, C.TEXT_MED, wrap=False)
        row.addWidget(self._sum_voice, 1)
        self._sum_voice_retry = _button("RETRY", h=28)
        self._sum_voice_retry.clicked.connect(self._start_voice)
        row.addWidget(self._sum_voice_retry, 0, Qt.AlignmentFlag.AlignTop)
        self._sum_voice_box = QFrame()
        self._sum_voice_box.setObjectName("sumBox")
        self._sum_voice_box.setStyleSheet("#sumBox { background: rgba(16,18,20,0.7); border: 1px solid "
                                          "rgba(255,255,255,0.06); border-radius: 12px; }")
        self._sum_voice_box.setLayout(row)
        lay.addWidget(self._sum_voice_box)
        lay.addStretch(1)

    def _refresh_summary(self):
        def mark(v: str) -> str:
            return f"<span style='color:{C.GREEN}'>✓ added</span>" if v.strip() \
                else f"<span style='color:{C.WARN}'>skipped</span>"
        other = self._other_combo.currentText()
        self._sum_rows[0].setText(
            f"<b>API keys</b><br>Gemini: {mark(self._k_gem.text())} · "
            f"Xkiro: {mark(self._k_xk.text())} · {other}: {mark(self._k_other.text())}")
        ol = "ready" if getattr(self, "_ollama_ok", False) else "not set up (optional)"
        self._sum_rows[1].setText(f"<b>Ollama</b><br>{ol}")
        loc = ", ".join(w.text().strip() for w in (self._f_city, self._f_state, self._f_country)
                        if w.text().strip()) or "not given"
        hob = self._f_hobbies.toPlainText().strip() or "none"
        news = ", ".join(self._news()) or "none"
        self._sum_rows[2].setText(
            f"<b>{self._f_name.text().strip()}</b><br>Lives in: {loc}<br>"
            f"Hobbies: {hob}<br>News: {news}")
        self._sum_rows[3].setText(
            f"<b>Personality</b><br>{up.PERSONALITIES[self._personality]['title']}")
        self._sum_voice_box.setVisible(self._voice_state != "unavailable")
        self._sum_voice.setText(f"<b>Offline voice</b><br>{self._voice_summary()}")
        self._sum_voice_retry.setVisible(self._voice_state == "failed")
        for lbl in self._sum_rows + [self._sum_voice]:
            lbl.setMinimumHeight(lbl.sizeHint().height())

    # ── navigation ────────────────────────────────────────────────────────

    def _go(self, idx: int):
        idx = max(0, min(idx, self._stack.count() - 1))
        self._stack.setCurrentIndex(idx)
        for i, d in enumerate(self._dots):
            on, done = i == idx, i < idx
            color = C.PRI if on else (C.GREEN if done else C.TEXT_DIM)
            border = "rgba(0,175,255,0.45)" if on else "rgba(255,255,255,0.06)"
            d.setStyleSheet(f"color: {color}; background: rgba(16,18,20,0.6); "
                            f"border: 1px solid {border}; border-radius: 12px;")
        self._back.setVisible(idx > 0)
        self._next.setText("ENTER IRA" if idx == self._stack.count() - 1 else "NEXT")
        self._status.setText("")
        if idx == 1:
            self._check_ollama()
        self._sync_voice_strip()
        if idx == self._stack.count() - 1:
            self._refresh_summary()
        if idx == 2:
            self._f_name.setFocus()

    def _on_next(self):
        idx = self._stack.currentIndex()
        if idx == 0:
            warn = ob.validate_keys(self._k_gem.text(), self._k_xk.text(), self._k_other.text())
            if warn and not getattr(self, "_keys_warned", False):
                self._keys_warned = True
                self._status.setText(warn[0] + "  Press NEXT again to continue anyway.")
                return
        if idx == 2 and not self._f_name.text().strip():
            self._status.setText("Please enter your name: IRA will call you by it.")
            self._f_name.setFocus()
            return
        if idx < self._stack.count() - 1:
            self._go(idx + 1)
            return
        self._finish()

    def _finish(self):
        try:
            ob.save_keys(self._k_gem.text(), self._k_xk.text(), self._k_other.text(),
                         self._other_combo.currentData() or "")
            profile = ob.build_profile(
                name=self._f_name.text(),
                city=self._f_city.text(), state=self._f_state.text(),
                country=self._f_country.text(),
                hobbies=self._f_hobbies.toPlainText(),
                news_interests=self._news(),
                personality=self._personality,
                profession=str(self._prev.get("profession") or ""),
                language=str(self._prev.get("language") or "English"),
            )
            ob.finish(profile)
        except Exception as e:
            self._status.setText(f"Could not save: {e}")
            return
        self.finished.emit(profile)
