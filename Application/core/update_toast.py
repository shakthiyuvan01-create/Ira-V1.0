"""
core/update_toast.py: the in-app "update ready" card, wired to core.updater.

A small glass card in the bottom-right corner of the main window.  It appears
only when there is something to act on:

  * an update finished downloading   -> "Restart now" / "Later"
  * IRA just restarted on a new build -> "Updated to v1.0.N" (auto-hides)
  * a manual check found nothing / failed (``check_for_updates(manual=True)``)

"Later" is safe: the downloaded update installs on its own when IRA closes.
"""
from __future__ import annotations

import json

from PyQt6.QtCore import QEasingCurve, QPropertyAnimation, QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import (
    QApplication, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QPushButton,
    QVBoxLayout, QWidget,
)

from core import updater
from core.ui import C, R, S, T, _font, icon_pm

_W = 340
_MARGIN = S.LG


def _button_qss(primary: bool) -> str:
    if primary:
        return (f"QPushButton {{ background: rgba({C.BLUE_RGB}, 0.18); color: {C.TEXT};"
                f" border: 1px solid rgba({C.BLUE_RGB}, 0.45); border-radius: {R.SM}px;"
                f" padding: 0 {S.MD}px; }}"
                f"QPushButton:hover {{ background: rgba({C.BLUE_RGB}, 0.28); }}"
                f"QPushButton:focus {{ border: 1px solid {C.BLUE}; }}"
                f"QPushButton:disabled {{ color: {C.MUTED}; }}")
    return (f"QPushButton {{ background: transparent; color: {C.SECONDARY};"
            f" border: 1px solid {C.BORDER}; border-radius: {R.SM}px; padding: 0 {S.MD}px; }}"
            f"QPushButton:hover {{ color: {C.TEXT}; background: rgba(255,255,255,0.05); }}"
            f"QPushButton:focus {{ border: 1px solid rgba({C.BLUE_RGB}, 0.6); }}")


class UpdateToast(QWidget):
    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedWidth(_W)
        self.setObjectName("UpdateToast")
        # The window's own stylesheet must not paint behind the card's children.
        self.setStyleSheet("#UpdateToast, #UpdateToast QWidget, #UpdateToast QLabel"
                           " { background: transparent; }")
        self.hide()
        self._accent = C.BLUE
        self._on_restart = None

        self._icon = QLabel()
        self._icon.setFixedSize(32, 32)
        self._icon.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._title = QLabel()
        self._title.setFont(_font(T.TITLE, QFont.Weight.DemiBold))
        self._title.setStyleSheet(f"color: {C.TEXT}; background: transparent;")
        self._body = QLabel()
        self._body.setFont(_font(T.SMALL))
        self._body.setWordWrap(True)
        self._body.setStyleSheet(f"color: {C.SECONDARY}; background: transparent;")

        self._close = QPushButton()
        self._close.setFixedSize(24, 24)
        self._close.setIcon(_qicon("x", C.MUTED, 14))
        self._close.setCursor(Qt.CursorShape.PointingHandCursor)
        self._close.setAccessibleName("Dismiss")
        self._close.setStyleSheet(
            f"QPushButton {{ background: transparent; border: none; border-radius: {R.SM}px; }}"
            "QPushButton:hover { background: rgba(255,255,255,0.06); }")
        self._close.clicked.connect(self.dismiss)

        self._primary = QPushButton("Restart now")
        self._secondary = QPushButton("Later")
        for b, prim in ((self._primary, True), (self._secondary, False)):
            b.setFixedHeight(30)
            b.setFont(_font(T.SMALL, QFont.Weight.Medium))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(_button_qss(prim))
        self._primary.clicked.connect(self._restart)
        self._secondary.clicked.connect(self.dismiss)

        text = QVBoxLayout()
        text.setSpacing(2)
        text.addWidget(self._title)
        text.addWidget(self._body)

        top = QHBoxLayout()
        top.setSpacing(S.MD)
        top.addWidget(self._icon, 0, Qt.AlignmentFlag.AlignTop)
        top.addLayout(text, 1)
        top.addWidget(self._close, 0, Qt.AlignmentFlag.AlignTop)

        self._buttons = QWidget()
        bl = QHBoxLayout(self._buttons)
        bl.setContentsMargins(32 + S.MD, 0, 0, 0)
        bl.setSpacing(S.SM)
        bl.addWidget(self._primary)
        bl.addWidget(self._secondary)
        bl.addStretch(1)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(S.LG, S.MD + 2, S.MD, S.MD + 2)
        lay.setSpacing(S.MD)
        lay.addLayout(top)
        lay.addWidget(self._buttons)

        self._fx = QGraphicsOpacityEffect(self)
        self._fx.setOpacity(0.0)
        self.setGraphicsEffect(self._fx)
        self._anim = QPropertyAnimation(self._fx, b"opacity", self)
        self._anim.setDuration(220)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.dismiss)

    # ── content ──
    def show_ready(self, info: updater.UpdateInfo, on_restart) -> None:
        self._on_restart = on_restart
        self._set("download", C.BLUE, "Update ready",
                  f"Restart to use IRA {info.label} now. Otherwise it installs "
                  f"when you close IRA.",
                  buttons=True)

    def show_updated(self, label: str) -> None:
        self._set("check", C.GREEN, "IRA is up to date",
                  f"Updated to {label}.", buttons=False, auto_hide_ms=7000)

    def show_message(self, title: str, body: str, ok: bool = True) -> None:
        self._set("check" if ok else "refresh", C.GREEN if ok else C.WARN,
                  title, body, buttons=False, auto_hide_ms=6000)

    def _set(self, icon: str, accent: str, title: str, body: str,
             buttons: bool, auto_hide_ms: int = 0) -> None:
        self._accent = accent
        self._icon.setPixmap(icon_pm(icon, accent, 18))
        self._title.setText(title)
        self._body.setText(body)
        self._buttons.setVisible(buttons)
        self._primary.setEnabled(True)
        self._primary.setText("Restart now")
        self.adjustSize()
        self.reposition()
        self._hide_timer.stop()
        if auto_hide_ms:
            self._hide_timer.start(auto_hide_ms)
        if not self.isVisible():
            self.show()
            self._fade(1.0)
        self.raise_()

    # ── actions ──
    def _restart(self) -> None:
        self._primary.setEnabled(False)
        self._primary.setText("Restarting...")
        if self._on_restart:
            QTimer.singleShot(50, self._on_restart)

    def dismiss(self) -> None:
        self._hide_timer.stop()
        self._fade(0.0, then_hide=True)

    def _fade(self, to: float, then_hide: bool = False) -> None:
        self._anim.stop()
        try:
            self._anim.finished.disconnect()
        except TypeError:
            pass
        self._anim.setStartValue(self._fx.opacity())
        self._anim.setEndValue(to)
        if then_hide:
            self._anim.finished.connect(self.hide)
        self._anim.start()

    # ── geometry / paint ──
    def reposition(self) -> None:
        p = self.parentWidget()
        if p is None:
            return
        lay = self.layout()
        lay.activate()
        h = lay.heightForWidth(_W) if lay.hasHeightForWidth() else self.sizeHint().height()
        h = max(h, lay.minimumSize().height())
        self.setGeometry(p.width() - _W - _MARGIN, p.height() - h - _MARGIN, _W, h)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(r, R.LG, R.LG)
        fill = QColor(C.PANEL)
        fill.setAlpha(242)
        p.fillPath(path, fill)
        p.setPen(QPen(QColor(255, 255, 255, 18), 1))
        p.drawPath(path)
        # accent hairline on the left edge
        a = QColor(self._accent)
        a.setAlpha(200)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(a)
        p.drawRoundedRect(QRectF(r.left() + 1, r.top() + R.LG, 2, r.height() - 2 * R.LG), 1, 1)
        p.end()


def _qicon(name: str, color: str, size: int):
    from PyQt6.QtGui import QIcon
    return QIcon(icon_pm(name, color, size))


class UpdateController:
    """Owns the UpdateService and the toast for one MainWindow."""

    def __init__(self, win):
        self._win = win
        self.toast = UpdateToast(win.centralWidget())
        self.service = updater.UpdateService(self._on_event)
        self._restarting = False
        self._manual = False
        QApplication.instance().aboutToQuit.connect(self._on_quit)
        QTimer.singleShot(1500, self._announce_last_update)
        self.service.start()

    def check_now(self) -> None:
        self._manual = True
        self.service.check_now(manual=True)

    # worker thread -> Qt thread
    def _on_event(self, kind: str, info, extra) -> None:
        self._win._invoke_sig.emit(lambda: self._handle(kind, info, extra))

    def _handle(self, kind: str, info, extra) -> None:
        if kind == "ready":
            self._win._log.append_log(f"SYS: IRA update {info.label} downloaded")
            self.toast.show_ready(info, self._restart_now)
        elif kind == "uptodate":
            self.toast.show_message("IRA is up to date", f"You have the latest build ({extra}).")
        elif kind == "error" and self._manual:
            self.toast.show_message("Could not check for updates",
                                    "IRA will try again later. Check your internet connection.",
                                    ok=False)
        elif kind == "available":
            self._win._log.append_log(f"SYS: downloading IRA update {info.label}")

    def _restart_now(self) -> None:
        info = self.service.ready
        if not info:
            return
        try:
            updater.launch_apply(info, relaunch=True)
        except Exception as e:
            self.toast.show_message("Update could not start", str(e), ok=False)
            return
        self._restarting = True
        QApplication.instance().quit()

    def _on_quit(self) -> None:
        self.service.stop()
        if not self._restarting:
            self.service.apply_on_exit()

    def _announce_last_update(self) -> None:
        res = updater.last_result()
        if not res or res.get("shown"):
            return
        res["shown"] = True
        try:
            (updater.UPDATES_DIR / "last_result.json").write_text(json.dumps(res), encoding="utf-8")
        except OSError:
            pass
        if res.get("ok"):
            self.toast.show_updated(updater.installed_label())
        else:
            self.toast.show_message("Update was not installed",
                                    f"{res.get('error') or 'Unknown error'}. "
                                    "IRA will try again.", ok=False)


def attach(win) -> UpdateController | None:
    try:
        return UpdateController(win)
    except Exception as e:
        print(f"[Updater] disabled: {e}")
        return None
