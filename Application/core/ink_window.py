"""
core/ink_window.py — IRA's ink layer: marks drawn over the whole screen.

Two windows, both created on the Qt thread and driven from any thread:

  InkOverlay      a transparent, click-through layer over the primary screen.
                  Rings, boxes, underlines and arrows draw themselves in like a
                  pen stroke, one after another; labels and an optional list
                  card fade in; everything fades away after a few seconds.
  AreaSelector    a dimmed full-screen layer with a crosshair. The user drags a
                  box around something; Esc or right-click cancels.

Public helpers (thread-safe, return quickly):

  show_marks(marks, card_title, card_items, hold)
  clear()
  select_area(timeout) -> (x, y, w, h, screen_rect) | None     (blocks the caller)
  primary_rect() -> (left, top, width, height)

The overlay never takes the mouse or keyboard, so the user can keep working
while IRA points. Design follows IRA's HUD: cyan glass, soft glow, 4 px strokes.

Idea credit: drawing over the real screen and asking about a dragged area
follow Jarvis by Eric Tech (github.com/EricTechPro/jarvis), based on Roamies by
Ken Kai. Independent PyQt implementation; no code was copied.
"""

from __future__ import annotations

import math
import threading
import time
from typing import Optional

from PyQt6.QtCore import QCoreApplication, QObject, QPointF, QRectF, Qt, QTimer, pyqtSignal, pyqtSlot
from PyQt6.QtGui import (QColor, QFont, QFontMetricsF, QGuiApplication, QPainter, QPainterPath, QPen,
                         QPolygonF)
from PyQt6.QtWidgets import QWidget

STROKE = 4.0
DRAW_MS = 420          # one stroke drawing itself in
STAGGER_MS = 260       # gap before the next mark starts
FADE_MS = 450
DEFAULT_HOLD = 14.0    # seconds the marks stay up


def _font(size: float, bold: bool = False) -> QFont:
    f = QFont("Segoe UI")
    f.setPointSizeF(size)
    f.setBold(bold)
    return f


def primary_rect() -> tuple[int, int, int, int]:
    screen = QGuiApplication.primaryScreen()
    if screen is None:
        return 0, 0, 1920, 1080
    g = screen.geometry()
    return g.x(), g.y(), g.width(), g.height()


def _ease(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 1 - (1 - t) ** 3


class InkOverlay(QWidget):
    def __init__(self):
        super().__init__(None)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                            | Qt.WindowType.Tool | Qt.WindowType.WindowTransparentForInput
                            | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._marks: list[dict] = []
        self._card_title = ""
        self._card_items: list[str] = []
        self._t0 = 0.0
        self._hold_until = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)

    # ---- state --------------------------------------------------------
    def present(self, marks: list[dict], card_title: str, card_items: list[str], hold: float):
        left, top, width, height = primary_rect()
        self.setGeometry(left, top, width, height)
        # Marks arrive in screen pixels; paint in window coordinates.
        self._marks = [{**m, "x1": m["x1"] - left, "y1": m["y1"] - top,
                        "x2": m["x2"] - left, "y2": m["y2"] - top} for m in marks]
        self._card_title, self._card_items = card_title, list(card_items)
        self._t0 = time.monotonic()
        draw_time = (len(self._marks) * STAGGER_MS + DRAW_MS) / 1000.0
        self._hold_until = self._t0 + draw_time + max(2.0, hold)
        self.show()
        self.raise_()
        self._timer.start()
        self.update()

    def wipe(self):
        self._marks, self._card_title, self._card_items = [], "", []
        self._timer.stop()
        self.hide()

    def _tick(self):
        now = time.monotonic()
        if now > self._hold_until + FADE_MS / 1000.0:
            self.wipe()
            return
        self.update()

    # ---- painting -----------------------------------------------------
    def _alpha(self, now: float) -> float:
        if now <= self._hold_until:
            return 1.0
        return max(0.0, 1.0 - (now - self._hold_until) * 1000.0 / FADE_MS)

    @staticmethod
    def _path(m: dict) -> Optional[QPainterPath]:
        x1, y1, x2, y2 = m["x1"], m["y1"], m["x2"], m["y2"]
        path = QPainterPath()
        if m["kind"] == "circle":
            pad = 10.0
            rect = QRectF(QPointF(x1 - pad, y1 - pad), QPointF(x2 + pad, y2 + pad))
            path.arcMoveTo(rect, 90)
            path.arcTo(rect, 90, -360)
        elif m["kind"] == "box":
            pad = 6.0
            path.addRoundedRect(QRectF(QPointF(x1 - pad, y1 - pad), QPointF(x2 + pad, y2 + pad)), 8, 8)
        elif m["kind"] == "underline":
            y = y2 + 4
            path.moveTo(x1, y)
            # a slight hand-drawn wave
            steps = 24
            for i in range(1, steps + 1):
                x = x1 + (x2 - x1) * i / steps
                path.lineTo(x, y + math.sin(i * 0.9) * 1.6)
        elif m["kind"] == "arrow":
            # a gentle curve reads as hand-drawn, a straight line as a UI glitch
            mx, my = (x1 + x2) / 2, (y1 + y2) / 2
            dx, dy = x2 - x1, y2 - y1
            bend = 0.18
            path.moveTo(x1, y1)
            path.quadTo(mx - dy * bend, my + dx * bend, x2, y2)
        else:
            return None
        return path

    @staticmethod
    def _partial(path: QPainterPath, p: float) -> QPainterPath:
        if p >= 1.0:
            return path
        out = QPainterPath()
        n = 60
        out.moveTo(path.pointAtPercent(0.0))
        for i in range(1, int(n * p) + 1):
            out.lineTo(path.pointAtPercent(min(1.0, i / n)))
        return out

    def _pen(self, rgb, alpha: float, width: float) -> QPen:
        pen = QPen(QColor(rgb[0], rgb[1], rgb[2], int(255 * alpha)), width)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        return pen

    def _label_anchor(self, m: dict) -> QPointF:
        if m["kind"] == "arrow":
            return QPointF(m["x1"], m["y1"] - 22)
        if m["kind"] in ("circle", "box", "underline"):
            return QPointF((m["x1"] + m["x2"]) / 2, max(m["y1"], m["y2"]) + 30)
        return QPointF(m["x1"], m["y1"] + 24)

    def _draw_label(self, qp: QPainter, text: str, at: QPointF, rgb, alpha: float):
        if not text:
            return
        font = _font(10.5, bold=True)
        fm = QFontMetricsF(font)
        w, h = fm.horizontalAdvance(text) + 22, fm.height() + 10
        x = min(max(8.0, at.x() - w / 2), self.width() - w - 8)
        y = min(max(8.0, at.y() - h / 2), self.height() - h - 8)
        rect = QRectF(x, y, w, h)
        qp.setPen(Qt.PenStyle.NoPen)
        qp.setBrush(QColor(4, 12, 20, int(225 * alpha)))
        qp.drawRoundedRect(rect, h / 2, h / 2)
        qp.setPen(self._pen(rgb, alpha * 0.9, 1.2))
        qp.setBrush(Qt.BrushStyle.NoBrush)
        qp.drawRoundedRect(rect, h / 2, h / 2)
        qp.setFont(font)
        qp.setPen(QColor(236, 244, 250, int(255 * alpha)))
        qp.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)

    def _draw_card(self, qp: QPainter, alpha: float):
        if not (self._card_title or self._card_items):
            return
        title_f, item_f = _font(13, bold=True), _font(11)
        tfm, ifm = QFontMetricsF(title_f), QFontMetricsF(item_f)
        width = 360.0
        line_h = ifm.height() + 8
        height = 28 + (tfm.height() + 10 if self._card_title else 0) + line_h * len(self._card_items)
        rect = QRectF(self.width() - width - 32, 72, width, height)
        qp.setPen(Qt.PenStyle.NoPen)
        qp.setBrush(QColor(0, 8, 14, int(232 * alpha)))
        qp.drawRoundedRect(rect, 14, 14)
        qp.setPen(QPen(QColor(0, 212, 255, int(110 * alpha)), 1.2))
        qp.setBrush(Qt.BrushStyle.NoBrush)
        qp.drawRoundedRect(rect, 14, 14)
        y = rect.top() + 16
        if self._card_title:
            qp.setFont(title_f)
            qp.setPen(QColor(0, 212, 255, int(255 * alpha)))
            qp.drawText(QRectF(rect.left() + 20, y, width - 40, tfm.height()),
                        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                        tfm.elidedText(self._card_title, Qt.TextElideMode.ElideRight, width - 40))
            y += tfm.height() + 10
        qp.setFont(item_f)
        for i, item in enumerate(self._card_items, 1):
            qp.setPen(QColor(0, 212, 255, int(200 * alpha)))
            qp.drawText(QRectF(rect.left() + 20, y, 26, line_h), Qt.AlignmentFlag.AlignLeft, f"{i}.")
            qp.setPen(QColor(230, 238, 244, int(240 * alpha)))
            qp.drawText(QRectF(rect.left() + 46, y, width - 66, line_h), Qt.AlignmentFlag.AlignLeft,
                        ifm.elidedText(item, Qt.TextElideMode.ElideRight, width - 66))
            y += line_h

    def paintEvent(self, _event):
        if not (self._marks or self._card_items or self._card_title):
            return
        now = time.monotonic()
        alpha = self._alpha(now)
        elapsed_ms = (now - self._t0) * 1000.0
        qp = QPainter(self)
        qp.setRenderHint(QPainter.RenderHint.Antialiasing)
        self._draw_card(qp, alpha * _ease(elapsed_ms / 300.0))
        for i, m in enumerate(self._marks):
            p = _ease((elapsed_ms - i * STAGGER_MS) / DRAW_MS)
            if p <= 0:
                continue
            rgb = m["rgb"]
            if m["kind"] == "dot":
                pulse = 1 + 0.25 * math.sin(now * 5.0 + i)
                r = 9 * pulse
                qp.setPen(Qt.PenStyle.NoPen)
                qp.setBrush(QColor(rgb[0], rgb[1], rgb[2], int(70 * alpha * p)))
                qp.drawEllipse(QPointF(m["x1"], m["y1"]), r * 2.2, r * 2.2)
                qp.setBrush(QColor(rgb[0], rgb[1], rgb[2], int(255 * alpha * p)))
                qp.drawEllipse(QPointF(m["x1"], m["y1"]), r * 0.7, r * 0.7)
            elif m["kind"] != "label":
                path = self._path(m)
                if path is None:
                    continue
                part = self._partial(path, p)
                qp.setBrush(Qt.BrushStyle.NoBrush)
                qp.setPen(self._pen(rgb, alpha * 0.22, STROKE * 3.2))   # glow
                qp.drawPath(part)
                qp.setPen(self._pen(rgb, alpha, STROKE))
                qp.drawPath(part)
                if m["kind"] == "arrow" and p >= 0.98:
                    tip = path.pointAtPercent(1.0)
                    back = path.pointAtPercent(0.94)
                    ang = math.atan2(tip.y() - back.y(), tip.x() - back.x())
                    size = 16.0
                    head = QPolygonF([
                        tip,
                        QPointF(tip.x() - size * math.cos(ang - 0.45), tip.y() - size * math.sin(ang - 0.45)),
                        QPointF(tip.x() - size * math.cos(ang + 0.45), tip.y() - size * math.sin(ang + 0.45)),
                    ])
                    qp.setPen(self._pen(rgb, alpha, 2))
                    qp.setBrush(QColor(rgb[0], rgb[1], rgb[2], int(255 * alpha)))
                    qp.drawPolygon(head)
            if m.get("label") and p > 0.6:
                self._draw_label(qp, m["label"], self._label_anchor(m), rgb, alpha * (p - 0.6) / 0.4)
        qp.end()


class AreaSelector(QWidget):
    """Full-screen crosshair; drag a box. Calls on_done(rect or None) once."""

    def __init__(self, on_done):
        super().__init__(None)
        self._on_done = on_done
        self._start: Optional[QPointF] = None
        self._end: Optional[QPointF] = None
        self._finished = False
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                            | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setMouseTracking(True)
        left, top, width, height = primary_rect()
        self.setGeometry(left, top, width, height)

    def _finish(self, rect):
        if self._finished:
            return
        self._finished = True
        self.hide()
        self.deleteLater()
        self._on_done(rect)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self._finish(None)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.RightButton:
            self._finish(None)
            return
        self._start = self._end = e.position()
        self.update()

    def mouseMoveEvent(self, e):
        if self._start is not None:
            self._end = e.position()
            self.update()

    def mouseReleaseEvent(self, e):
        if self._start is None or e.button() != Qt.MouseButton.LeftButton:
            return
        r = QRectF(self._start, e.position()).normalized()
        if r.width() < 8 or r.height() < 8:
            self._start = self._end = None
            self.update()
            return
        g = self.geometry()
        self._finish((g.x() + r.x(), g.y() + r.y(), r.width(), r.height(),
                      (g.x(), g.y(), g.width(), g.height())))

    def paintEvent(self, _event):
        qp = QPainter(self)
        qp.setRenderHint(QPainter.RenderHint.Antialiasing)
        full = QRectF(self.rect())
        dim = QPainterPath()
        dim.addRect(full)
        sel = None
        if self._start is not None and self._end is not None:
            sel = QRectF(self._start, self._end).normalized()
            hole = QPainterPath()
            hole.addRoundedRect(sel, 6, 6)
            dim = dim.subtracted(hole)
        qp.fillPath(dim, QColor(0, 6, 12, 120))
        if sel is not None:
            qp.setPen(QPen(QColor(0, 212, 255, 70), 10))
            qp.drawRoundedRect(sel, 6, 6)
            qp.setPen(QPen(QColor(0, 212, 255, 255), 2))
            qp.drawRoundedRect(sel, 6, 6)
        hint = "Drag around what you want to ask about  ·  Esc to cancel"
        font = _font(11, bold=True)
        fm = QFontMetricsF(font)
        w, h = fm.horizontalAdvance(hint) + 36, fm.height() + 16
        pill = QRectF((self.width() - w) / 2, 36, w, h)
        qp.setPen(Qt.PenStyle.NoPen)
        qp.setBrush(QColor(0, 8, 14, 230))
        qp.drawRoundedRect(pill, h / 2, h / 2)
        qp.setFont(font)
        qp.setPen(QColor(230, 240, 248))
        qp.drawText(pill, Qt.AlignmentFlag.AlignCenter, hint)
        qp.end()


class _Dispatcher(QObject):
    show_sig = pyqtSignal(object, str, object, float)
    clear_sig = pyqtSignal()
    select_sig = pyqtSignal(object)

    def __init__(self):
        super().__init__()
        self._overlay: Optional[InkOverlay] = None
        self.show_sig.connect(self._show, Qt.ConnectionType.QueuedConnection)
        self.clear_sig.connect(self._clear, Qt.ConnectionType.QueuedConnection)
        self.select_sig.connect(self._select, Qt.ConnectionType.QueuedConnection)

    def _ensure(self) -> InkOverlay:
        if self._overlay is None:
            self._overlay = InkOverlay()
        return self._overlay

    @pyqtSlot(object, str, object, float)
    def _show(self, marks, title, items, hold):
        self._ensure().present(list(marks), title, list(items), hold)

    @pyqtSlot()
    def _clear(self):
        if self._overlay is not None:
            self._overlay.wipe()

    @pyqtSlot(object)
    def _select(self, waiter):
        self._clear()

        def done(rect):
            waiter["rect"] = rect
            waiter["event"].set()

        sel = AreaSelector(done)
        sel.show()
        sel.raise_()
        sel.activateWindow()
        waiter["widget"] = sel


_dispatcher: Optional[_Dispatcher] = None
_dlock = threading.Lock()


def _get() -> Optional[_Dispatcher]:
    global _dispatcher
    app = QCoreApplication.instance()
    if app is None:
        return None
    with _dlock:
        if _dispatcher is None:
            _dispatcher = _Dispatcher()
            _dispatcher.moveToThread(app.thread())
    return _dispatcher


def available() -> bool:
    return QCoreApplication.instance() is not None


def show_marks(marks: list[dict], card_title: str = "", card_items: Optional[list[str]] = None,
               hold: float = DEFAULT_HOLD) -> bool:
    d = _get()
    if d is None:
        return False
    d.show_sig.emit(list(marks), card_title or "", list(card_items or []), float(hold))
    return True


def clear() -> None:
    d = _get()
    if d is not None:
        d.clear_sig.emit()


def select_area(timeout: float = 60.0):
    """Let the user drag a box. Blocks the calling (non-Qt) thread until they
    finish, cancel, or `timeout` passes. Returns (x, y, w, h, screen_rect) or None."""
    d = _get()
    if d is None:
        return None
    waiter = {"event": threading.Event(), "rect": None}
    d.select_sig.emit(waiter)
    if not waiter["event"].wait(timeout):
        widget = waiter.get("widget")
        if widget is not None:
            QTimer.singleShot(0, d, lambda: widget._finish(None))
        return None
    return waiter["rect"]
