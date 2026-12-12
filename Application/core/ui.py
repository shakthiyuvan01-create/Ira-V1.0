from __future__ import annotations

import json
import math
import os
import platform
import random
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil

from PyQt6.QtCore import (
    QEasingCurve, QMimeData, QObject, QPointF, QRectF, QSize, Qt,
    QTimer, QUrl, pyqtSignal,
)
from PyQt6.QtGui import (
    QBrush, QColor, QDragEnterEvent, QDropEvent, QFont, QFontDatabase,
    QFontMetrics, QKeySequence, QLinearGradient, QPainter, QPainterPath,
    QPalette, QPen, QPixmap, QRadialGradient, QShortcut, QTextBlockFormat,
)
from PyQt6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout,
    QLabel, QLineEdit, QMainWindow, QPushButton, QScrollArea, QSizePolicy,
    QMessageBox, QStackedWidget, QTextEdit, QVBoxLayout, QWidget, QProgressBar,
    QGraphicsDropShadowEffect, QColorDialog,
)
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWebEngineWidgets import QWebEngineView


# ─────────────────────────────────────────────────────────────────────────────
#  Paths & constants
# ─────────────────────────────────────────────────────────────────────────────

def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent

BASE_DIR   = _base_dir()
CONFIG_DIR = BASE_DIR / "core" / "config"
API_FILE   = CONFIG_DIR / "api_keys.json"

_DEFAULT_W, _DEFAULT_H = 1180, 760
_MIN_W,     _MIN_H     = 900, 620
_LEFT_W  = 200
_RIGHT_W = 368   # widened — gives the activity log more room

_OS = platform.system()  # "Windows" | "Darwin" | "Linux"

# Stylesheet assets (QSS needs a file URL; forward slashes work on Windows too)
_CHEVRON_DOWN = (BASE_DIR / "assets" / "ui" / "chevron-down.svg").as_posix()


# ─────────────────────────────────────────────────────────────────────────────
#  Design tokens — premium dark glass (Apple / OpenAI / Microsoft / Linear)
# ─────────────────────────────────────────────────────────────────────────────

def _hex_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _shade(h: str, k: float) -> str:
    """Darken a #RRGGBB colour by factor k (0..1)."""
    return "#%02X%02X%02X" % tuple(max(0, min(255, int(v * k))) for v in _hex_rgb(h))


def _load_theme() -> dict:
    """Appearance/performance prefs saved from Settings (defaults on any error)."""
    defaults = {"accent": "#00AFFF", "accent2": "#00FF88", "ambient_glow": True,
                "hud_quality": "balanced", "hud_fps": "balanced"}
    try:
        from core.settings_store import load_ui_prefs
        return {**defaults, **load_ui_prefs()}
    except Exception:
        return defaults


_THEME = _load_theme()


class C:
    """Premium palette — two accents (blue / green) + grayscale glass tones."""

    # Surfaces
    BG        = "#050505"   # deep matte black
    GLASS     = "#101214"   # glass fill
    PANEL     = "#14181F"   # panel fill
    PANEL2    = "#0C0E11"   # deeper glass base

    # Accents (the only two) — user-selectable in Settings › Appearance
    BLUE      = _THEME["accent"]
    GREEN     = _THEME["accent2"]
    BLUE_T    = _hex_rgb(BLUE)                       # (r, g, b)
    GREEN_T   = _hex_rgb(GREEN)
    BLUE_RGB  = ", ".join(map(str, BLUE_T))          # "r, g, b" for rgba() in QSS
    GREEN_RGB = ", ".join(map(str, GREEN_T))

    # Text hierarchy
    TEXT      = "#FFFFFF"
    WHITE     = "#FFFFFF"
    SECONDARY = "#B8BDC5"
    TEXT_MED  = "#B8BDC5"
    MUTED     = "#7A7F87"
    TEXT_DIM  = "#5E646B"

    # Hairline borders (one shared token — was previously undefined)
    BORDER    = "rgba(255, 255, 255, 0.06)"

    # Status
    SUCCESS   = GREEN
    WARN      = "#E0A13C"
    ERROR     = "#E05555"

    # Chat
    CHAT_AI   = BLUE
    CHAT_USER = "#EAF0F6"

    # Legacy compatibility aliases
    PRI       = BLUE
    PRI_DIM   = _shade(BLUE, 0.73)
    PRI_GHO   = _shade(BLUE, 0.09)
    SEC       = GREEN
    SEC_DIM   = _shade(GREEN, 0.67)
    WARN_     = WARN
    ERROR_    = ERROR
    MUTED_C   = ERROR
    BAR_BG    = BLUE
    ACC       = BLUE
    ACC2      = GREEN
    C_GREEN   = GREEN
    BORDER_B  = BLUE
    BORDER_G  = GREEN
    RED       = ERROR
    GLOW      = BLUE


def _mix(a: tuple, b: tuple, k: float) -> tuple[int, int, int]:
    """Blend colour a towards b by k (0..1)."""
    return tuple(int(x + (y - x) * k) for x, y in zip(a, b))


_WHITE_T = (255, 255, 255)


def _orb_tint(blend: float, eb: int) -> tuple[int, int, int]:
    """Orb particle colour: secondary accent -> primary accent by ``blend``,
    lifted on red with energy bucket ``eb`` (matches the original blue/green
    orb exactly with the default accents)."""
    (r2, g2, b2), (r1, g1, b1) = C.GREEN_T, C.BLUE_T
    r = r2 + (r1 - r2) * blend
    g = g2 + (g1 - g2) * blend
    b = b2 + (b1 - b2) * blend
    lift = 40 + int((eb + 0.5) / 3.0 * 60)
    return min(255, int(r) + lift), max(0, min(255, int(g))), max(0, min(255, int(b)))


class T:
    """Type scale (pixel sizes). Every text in the shell picks one of these."""
    MICRO   = 9     # tiny meta labels (stat captions, shortcut hints)
    CAPTION = 10    # timestamps, helper text, section labels
    SMALL   = 11    # secondary rows, nav items
    BODY    = 12    # chat, inputs, primary rows
    TITLE   = 14    # card titles
    H2      = 18    # overlay titles
    H1      = 24    # hero numbers / clock


class R:
    """Corner radii."""
    SM = 8      # chips, small buttons
    MD = 10     # inputs, nav items, buttons
    LG = 14     # cards, panels
    XL = 20     # overlays / dialogs


class S:
    """Spacing scale (4 px grid)."""
    XS, SM, MD, LG, XL = 4, 8, 12, 16, 24


_SCROLLBAR_QSS = """
    QScrollBar:vertical {
        background: transparent; width: 6px; margin: 4px 1px; border: none;
    }
    QScrollBar::handle:vertical {
        background: rgba(255, 255, 255, 0.10);
        border-radius: 3px; min-height: 24px;
    }
    QScrollBar::handle:vertical:hover { background: rgba(255, 255, 255, 0.22); }
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: none; }
    QScrollBar:horizontal { height: 0; }
"""


def qcol(h: str, a: int = 255) -> QColor:
    c = QColor(h); c.setAlpha(a); return c


# ─────────────────────────────────────────────────────────────────────────────
#  Paint caches — avoid re-allocating brushes / pens / fonts / gradients
# ─────────────────────────────────────────────────────────────────────────────

_BRUSHES: dict = {}
_PENS:    dict = {}
_FONTS:   dict = {}
_GRADS:   dict = {}


def _brush(hexc: str, alpha: int = 255) -> QBrush:
    key = (hexc, alpha)
    b = _BRUSHES.get(key)
    if b is None:
        c = QColor(hexc)
        if alpha < 255:
            c.setAlpha(alpha)
        b = QBrush(c)
        _BRUSHES[key] = b
    return b


def _pen(hexc: str, width: float = 1.0, alpha: int = 255,
         style=Qt.PenStyle.SolidLine) -> QPen:
    sv = getattr(style, "value", style)   # PyQt6 enums need .value
    key = (hexc, round(width, 2), alpha, sv)
    p = _PENS.get(key)
    if p is None:
        c = QColor(hexc)
        if alpha < 255:
            c.setAlpha(alpha)
        p = QPen(c)
        p.setWidthF(width)
        p.setStyle(style)
        _PENS[key] = p
    return p


_FONT_FAMILY: str | None = None


def _ff() -> str:
    """Pick the platform's premium UI font family once (no DB query)."""
    global _FONT_FAMILY
    if _FONT_FAMILY is None:
        if _OS == "Windows":
            _FONT_FAMILY = "Segoe UI Variable Text"
        elif _OS == "Darwin":
            _FONT_FAMILY = "SF Pro Display"
        else:
            _FONT_FAMILY = "Inter"
    return _FONT_FAMILY


def _font(px: int, weight=QFont.Weight.Normal, ls: float = 0.0) -> QFont:
    key = (px, weight, round(ls, 2))
    f = _FONTS.get(key)
    if f is None:
        f = QFont(_ff())
        f.setPixelSize(px)
        f.setWeight(weight)
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, ls)
        f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        _FONTS[key] = f
    return f


def _radial(cx: float, cy: float, r: float, stops: list[tuple[float, QColor]]):
    """Cached radial gradient keyed by geometry + color stops."""
    key = (round(cx, 1), round(cy, 1), round(r, 1),
           tuple((round(s, 3), c.name(), c.alpha()) for s, c in stops))
    g = _GRADS.get(key)
    if g is None:
        g = QRadialGradient(cx, cy, max(r, 0.1))
        for s, c in stops:
            g.setColorAt(s, c)
        _GRADS[key] = g
    return g


def _linear(x1, y1, x2, y2, stops):
    key = (round(x1, 1), round(y1, 1), round(x2, 1), round(y2, 1),
           tuple((round(s, 3), c.name(), c.alpha()) for s, c in stops))
    g = _GRADS.get(key)
    if g is None:
        g = QLinearGradient(x1, y1, x2, y2)
        for s, c in stops:
            g.setColorAt(s, c)
        _GRADS[key] = g
    return g


# ─────────────────────────────────────────────────────────────────────────────
#  Icon system — single SVG outline library (Lucide), rendered & cached
# ─────────────────────────────────────────────────────────────────────────────

_ICON_SVG: dict[str, str] = {
    "activity":    '<polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/>',
    "archive":     '<rect x="2" y="3" width="20" height="5" rx="1"/>'
                   '<path d="M4 8v11a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8"/>'
                   '<path d="M10 12h4"/>',
    "arrow-right": '<path d="M5 12h14"/><path d="m12 5 7 7-7 7"/>',
    "arrow-up":    '<path d="m5 12 7-7 7 7"/><path d="M12 19V5"/>',
    "audio":       '<path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/>'
                   '<circle cx="18" cy="16" r="3"/>',
    "battery":     '<rect x="2" y="7" width="16" height="10" rx="2"/>'
                   '<line x1="22" x2="22" y1="11" y2="13"/>'
                   '<line x1="6" x2="6" y1="11" y2="13"/>',
    "bell":        '<path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/>'
                   '<path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/>',
    "bot":         '<path d="M12 8V4H8"/>'
                   '<rect width="16" height="12" x="4" y="8" rx="2"/>'
                   '<path d="M2 14h2"/><path d="M20 14h2"/>'
                   '<path d="M15 13v2"/><path d="M9 13v2"/>',
    "calendar":    '<rect x="3" y="4" width="18" height="18" rx="2"/>'
                   '<line x1="16" x2="16" y1="2" y2="6"/>'
                   '<line x1="8" x2="8" y1="2" y2="6"/>'
                   '<line x1="3" x2="21" y1="10" y2="10"/>',
    "check":       '<path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/>'
                   '<polyline points="22 4 12 14.01 9 11.01"/>',
    "chip":        '<rect x="5" y="5" width="14" height="14" rx="2"/>'
                   '<rect x="9" y="9" width="6" height="6"/>'
                   '<path d="M9 2v2"/><path d="M15 2v2"/>'
                   '<path d="M9 20v2"/><path d="M15 20v2"/>'
                   '<path d="M2 9h2"/><path d="M2 15h2"/>'
                   '<path d="M20 9h2"/><path d="M20 15h2"/>',
    "clock":       '<circle cx="12" cy="12" r="10"/>'
                   '<polyline points="12 6 12 12 16 14"/>',
    "code":        '<polyline points="16 18 22 12 16 6"/>'
                   '<polyline points="8 6 2 12 8 18"/>',
    "cpu":         '<rect x="4" y="4" width="16" height="16" rx="2"/>'
                   '<rect x="9" y="9" width="6" height="6"/>'
                   '<path d="M9 2v2"/><path d="M15 2v2"/>'
                   '<path d="M9 20v2"/><path d="M15 20v2"/>'
                   '<path d="M2 9h2"/><path d="M2 15h2"/>'
                   '<path d="M20 9h2"/><path d="M20 15h2"/>',
    "download":    '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/>'
                   '<polyline points="7 10 12 15 17 10"/>'
                   '<line x1="12" x2="12" y1="15" y2="3"/>',
    "refresh":     '<path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8"/>'
                   '<path d="M21 3v5h-5"/>'
                   '<path d="M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16"/>'
                   '<path d="M8 16H3v5"/>',
    "database":    '<ellipse cx="12" cy="5" rx="9" ry="3"/>'
                   '<path d="M3 5V19A9 3 0 0 0 21 19V5"/>'
                   '<path d="M3 12A9 3 0 0 0 21 12"/>',
    "eye":         '<path d="M2 12s3-7 10-7 10 7 10 7-3 7-10 7-10-7-10-7Z"/>'
                   '<circle cx="12" cy="12" r="3"/>',
    "file":        '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/>'
                   '<path d="M14 2v4a2 2 0 0 0 2 2h4"/>',
    "file-text":   '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/>'
                   '<path d="M14 2v4a2 2 0 0 0 2 2h4"/>'
                   '<path d="M10 9H8"/><path d="M16 13H8"/><path d="M16 17H8"/>',
    "folder":      '<path d="M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z"/>',
    "gauge":       '<path d="m12 14 4-4"/>'
                   '<path d="M3.34 19a10 10 0 1 1 17.32 0"/>',
    "globe":       '<circle cx="12" cy="12" r="10"/>'
                   '<path d="M12 2a14.5 14.5 0 0 0 0 20 14.5 14.5 0 0 0 0-20"/>'
                   '<path d="M2 12h20"/>',
    "hand":        '<path d="M11 12V5a2 2 0 0 1 4 0v7"/>'
                   '<path d="M15 12V4a2 2 0 0 1 4 0v8"/>'
                   '<path d="M19 12V6a2 2 0 0 1 4 0v6a7 7 0 0 1-7 7h-2a7 7 0 0 1-5-2L4.2 13.8a2 2 0 0 1 2.83-2.83L11 15"/>',
    "hand-control": '<path d="M18 11V6a2 2 0 0 0-2-2 2 2 0 0 0-2 2"/>'
                   '<path d="M14 10V4a2 2 0 0 0-2-2 2 2 0 0 0-2 2v2"/>'
                   '<path d="M10 10.5V6a2 2 0 0 0-2-2 2 2 0 0 0-2 2v8"/>'
                   '<path d="M18 8a2 2 0 1 1 4 0v6a8 8 0 0 1-8 8h-2c-2.8 0-4.5-.86-5.8-2.2L3 17.6a2 2 0 0 1 3-2.7L7 17"/>',
    "camera":      '<path d="M14.5 4h-5L7 7H4a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-3l-2.5-3z"/>'
                   '<circle cx="12" cy="13" r="3"/>',
    "layout-template": '<rect width="18" height="7" x="3" y="3" rx="1"/>'
                       '<rect width="9" height="7" x="3" y="14" rx="1"/>'
                       '<rect width="5" height="7" x="16" y="14" rx="1"/>',
    "hash":        '<line x1="4" x2="20" y1="9" y2="9"/>'
                   '<line x1="4" x2="20" y1="15" y2="15"/>'
                   '<line x1="10" x2="8" y1="3" y2="21"/>'
                   '<line x1="16" x2="14" y1="3" y2="21"/>',
    "home":        '<path d="m3 9 9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>'
                   '<polyline points="9 22 9 12 15 12 15 22"/>',
    "image":       '<rect x="3" y="3" width="18" height="18" rx="2"/>'
                   '<circle cx="9" cy="9" r="2"/>'
                   '<path d="m21 15-3.086-3.086a2 2 0 0 0-2.828 0L6 21"/>',
    "layout":      '<rect x="3" y="3" width="18" height="18" rx="2"/>'
                   '<line x1="3" x2="21" y1="9" y2="9"/>'
                   '<line x1="9" x2="9" y1="21" y2="9"/>',
    "list":        '<line x1="8" x2="21" y1="6" y2="6"/>'
                   '<line x1="8" x2="21" y1="12" y2="12"/>'
                   '<line x1="8" x2="21" y1="18" y2="18"/>'
                   '<line x1="3" x2="3.01" y1="6" y2="6"/>'
                   '<line x1="3" x2="3.01" y1="12" y2="12"/>'
                   '<line x1="3" x2="3.01" y1="18" y2="18"/>',
    "mail":        '<rect x="2" y="4" width="20" height="16" rx="2"/>'
                   '<path d="m22 7-8.97 5.7a1.94 1.94 0 0 1-2.06 0L2 7"/>',
    "maximize":    '<path d="M8 3H5a2 2 0 0 0-2 2v3"/>'
                   '<path d="M21 8V5a2 2 0 0 0-2-2h-3"/>'
                   '<path d="M3 16v3a2 2 0 0 0 2 2h3"/>'
                   '<path d="M16 21h3a2 2 0 0 0 2-2v-3"/>',
    "message":     '<path d="M7.9 20A9 9 0 1 0 4 16.1L2 22Z"/>',
    "message-sq":  '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>',
    "mic":         '<path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z"/>'
                   '<path d="M19 10v2a7 7 0 0 1-14 0v-2"/>'
                   '<line x1="12" x2="12" y1="19" y2="22"/>',
    "mic-off":     '<line x1="2" x2="22" y1="2" y2="22"/>'
                   '<path d="M18.89 13.23A7.12 7.12 0 0 0 19 12v-2"/>'
                   '<path d="M5 10v2a7 7 0 0 0 12 5"/>'
                   '<path d="M15 9.34V5a3 3 0 0 0-5.68-1.33"/>'
                   '<path d="M9 9v3a3 3 0 0 0 5.12 2.12"/>'
                   '<line x1="12" x2="12" y1="19" y2="22"/>',
    "monitor":     '<rect x="2" y="3" width="20" height="14" rx="2"/>'
                   '<line x1="8" x2="16" y1="21" y2="21"/>'
                   '<line x1="12" x2="12" y1="17" y2="21"/>',
    "music":       '<path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/>'
                   '<circle cx="18" cy="16" r="3"/>',
    "newspaper":   '<path d="M4 22h16a2 2 0 0 0 2-2V4a2 2 0 0 0-2-2H8a2 2 0 0 0-2 2v16a2 2 0 0 1-2 2Zm0 0a2 2 0 0 1-2-2v-9c0-1.1.9-2 2-2h2"/>'
                   '<path d="M18 14h-8"/><path d="M15 18h-5"/>'
                   '<path d="M10 6h8v4h-8V6Z"/>',
    "palette":     '<circle cx="13.5" cy="6.5" r=".5" fill="currentColor"/>'
                   '<circle cx="17.5" cy="10.5" r=".5" fill="currentColor"/>'
                   '<circle cx="8.5" cy="7.5" r=".5" fill="currentColor"/>'
                   '<circle cx="6.5" cy="12.5" r=".5" fill="currentColor"/>'
                   '<path d="M12 2C6.5 2 2 6.5 2 12s4.5 10 10 10c.93 0 1.65-.75 1.65-1.69 0-.44-.18-.84-.44-1.13-.29-.29-.44-.65-.44-1.13a1.64 1.64 0 0 1 1.67-1.67h2c3.05 0 5.56-2.5 5.56-5.55C21.97 6.01 17.46 2 12 2z"/>',
    "pen":         '<path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z"/>',
    "pie":         '<path d="M21.21 15.89A10 10 0 1 1 8 2.83"/>'
                   '<path d="M22 12A10 10 0 0 0 12 2v10z"/>',
    "plane":       '<path d="M17.8 19.2 16 11l3.5-3.5C21 6 21.5 4 21 3c-1-.5-3 0-4.5 1.5L13 8 4.8 6.2c-.5-.1-.9.1-1.1.5l-.3.5c-.2.5-.1 1 .3 1.3L9 12l-2 3H4l-1 1 3 2 2 3 1-1v-3l3-2 3.5 5.3c.3.4.8.5 1.3.3l.5-.2c.4-.3.6-.7.5-1.2z"/>',
    "presentation": '<path d="M2 3h20"/><path d="M21 3v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V3"/>'
                    '<path d="m7 21 5-5 5 5"/>',
    "rss":         '<path d="M4 11a9 9 0 0 1 9 9"/><path d="M4 4a16 16 0 0 1 16 16"/>'
                   '<circle cx="5" cy="19" r="1"/>',
    "mouse-pointer": '<path d="M4.04 4.25a.5.5 0 0 1 .65-.65l16 6.5a.5.5 0 0 1-.06.95l-6.13 1.58a2 2 0 0 0-1.44 1.44l-1.58 6.13a.5.5 0 0 1-.95.06Z"/>',
    "search":      '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>',
    "send":        '<path d="m22 2-7 20-4-9-9-4Z"/><path d="M22 2 11 13"/>',
    "server":      '<rect x="2" y="2" width="20" height="8" rx="2"/>'
                   '<rect x="2" y="14" width="20" height="8" rx="2"/>'
                   '<line x1="6" x2="6.01" y1="6" y2="6"/>'
                   '<line x1="6" x2="6.01" y1="18" y2="18"/>',
    "settings":    '<circle cx="12" cy="12" r="3"/>'
                   '<path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-2 2 2 2 0 0 1-2-2v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1-2-2 2 2 0 0 1 2-2h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 2-2 2 2 0 0 1 2 2v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 2 2 2 2 0 0 1-2 2h-.09a1.65 1.65 0 0 0-1.51 1z"/>',
    "smartphone":  '<rect x="5" y="2" width="14" height="20" rx="2"/>'
                   '<line x1="12" x2="12.01" y1="18" y2="18"/>',
    "sparkles":    '<path d="M12 3l1.9 5.8a2 2 0 0 0 1.3 1.3L21 12l-5.8 1.9a2 2 0 0 0-1.3 1.3L12 21l-1.9-5.8a2 2 0 0 0-1.3-1.3L3 12l5.8-1.9a2 2 0 0 0 1.3-1.3Z"/>',
    "stop":        '<rect x="6" y="6" width="12" height="12" rx="2"/>',
    "sunrise":     '<path d="M12 2v8"/><path d="m4.93 10.93 1.41 1.41"/>'
                   '<path d="M2 18h2"/><path d="M20 18h2"/>'
                   '<path d="m19.07 10.93-1.41 1.41"/>'
                   '<path d="M22 22H2"/><path d="m8 6 4-4 4 4"/>'
                   '<path d="M16 18a4 4 0 0 0-8 0"/>',
    "table":       '<rect x="3" y="3" width="18" height="18" rx="2"/>'
                   '<path d="M3 9h18"/><path d="M3 15h18"/><path d="M12 3v18"/>',
    "terminal":    '<polyline points="4 17 10 11 4 5"/>'
                   '<line x1="12" x2="20" y1="19" y2="19"/>',
    "thermometer": '<path d="M14 4v10.54a4 4 0 1 1-4 0V4a2 2 0 0 1 4 0Z"/>',
    "timer":       '<line x1="10" x2="14" y1="2" y2="2"/>'
                   '<line x1="12" x2="15" y1="14" y2="11"/>'
                   '<circle cx="12" cy="14" r="8"/>',
    "upload":      '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/>'
                   '<polyline points="17 8 12 3 7 8"/>'
                   '<line x1="12" x2="12" y1="3" y2="15"/>',
    "users":       '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/>'
                   '<circle cx="9" cy="7" r="4"/>'
                   '<path d="M22 21v-2a4 4 0 0 0-3-3.87"/>'
                   '<path d="M16 3.13a4 4 0 0 1 0 7.75"/>',
    "video":       '<polygon points="23 7 16 12 23 17 23 7"/>'
                   '<rect x="1" y="5" width="15" height="14" rx="2"/>',
    "waveform":    '<path d="M2 10v3"/><path d="M6 7v7"/><path d="M10 4v13"/>'
                   '<path d="M14 6v9"/><path d="M18 8v6"/><path d="M22 10v3"/>',
    "wallet":      '<path d="M19 7V4a1 1 0 0 0-1-1H5a2 2 0 0 0 0 4h15a1 1 0 0 1 1 1v4h-3a2 2 0 0 0 0 4h3a1 1 0 0 0 1-1v-2a1 1 0 0 0-1-1"/>'
                   '<path d="M3 5v14a2 2 0 0 0 2 2h15a1 1 0 0 0 1-1v-4"/>',
    "wifi":        '<path d="M5 13a10 10 0 0 1 14 0"/><path d="M8.5 16.5a5 5 0 0 1 7 0"/>'
                   '<path d="M2 8.82a15 15 0 0 1 20 0"/>'
                   '<line x1="12" x2="12.01" y1="20" y2="20"/>',
    "x":           '<line x1="18" x2="6" y1="6" y2="18"/>'
                   '<line x1="6" x2="18" y1="6" y2="18"/>',
    "youtube":     '<path d="M2.5 17a24.12 24.12 0 0 1 0-10 2 2 0 0 1 1.4-1.4 49.56 49.56 0 0 1 16.2 0A2 2 0 0 1 21.5 7a24.12 24.12 0 0 1 0 10 2 2 0 0 1-1.4 1.4 49.55 49.55 0 0 1-16.2 0A2 2 0 0 1 2.5 17"/>'
                   '<path d="m10 15 5-3-5-3z"/>',
    "zap":         '<path d="M13 2 3 14h9l-1 8 10-12h-9l1-8z"/>',
    "circle":      '<circle cx="12" cy="12" r="8"/>',
    "gamepad":     '<line x1="6" y1="12" x2="10" y2="12"/><line x1="8" y1="10" x2="8" y2="14"/>'
                   '<line x1="15" y1="13" x2="15.01" y2="13"/><line x1="18" y1="11" x2="18.01" y2="11"/>'
                   '<rect x="2" y="6" width="20" height="12" rx="2"/>',
    "book":        '<path d="M4 19.5v-15A2.5 2.5 0 0 1 6.5 2H20v20H6.5a2.5 2.5 0 0 1 0-5H20"/>',
    "cake":        '<path d="M20 21v-8a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8"/>'
                   '<path d="M4 16s.5-1 2-1 2.5 2 4 2 2.5-2 4-2 2.5 2 4 2 2-1 2-1"/>'
                   '<path d="M2 21h20"/><path d="M7 8v3"/><path d="M12 8v3"/>'
                   '<path d="M17 8v3"/><path d="M7 4h.01"/><path d="M12 4h.01"/>'
                   '<path d="M17 4h.01"/>',
    "eye-off":     '<path d="M9.88 9.88a3 3 0 1 0 4.24 4.24"/>'
                   '<path d="M10.73 5.08A10.43 10.43 0 0 1 12 5c7 0 10 7 10 7a13.16 13.16 0 0 1-1.67 2.68"/>'
                   '<path d="M6.61 6.61A13.526 13.526 0 0 0 2 12s3 7 10 7a9.74 9.74 0 0 0 5.39-1.61"/>'
                   '<line x1="2" x2="22" y1="2" y2="22"/>',
    "heart":       '<path d="M19 14c1.49-1.46 3-3.21 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.76 0-3 .5-4.5 2-1.5-1.5-2.74-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4.05 3 5.5l7 7Z"/>',
    "key":         '<path d="m21 2-2 2m-7.61 7.61a5.5 5.5 0 1 1-7.778 7.778 5.5 5.5 0 0 1 7.777-7.777zm0 0L15.5 7.5m0 0 3 3L22 7l-3-3m-3.5 3.5L19 4"/>',
    "map-pin":     '<path d="M20 10c0 6-8 12-8 12s-8-6-8-12a8 8 0 0 1 16 0Z"/><circle cx="12" cy="10" r="3"/>',
    "shield":      '<path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z"/>',
    "speaker":     '<path d="M12 2a3 3 0 0 1 3 3v7a3 3 0 0 1-6 0V5a3 3 0 0 1 3-3z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/>',
    "volume-2":    '<polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><path d="M19.07 4.93a10 10 0 0 1 0 14.14M15.54 8.46a5 5 0 0 1 0 7.07"/>',
    "volume-x":    '<polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><line x1="22" x2="16" y1="9" y2="15"/><line x1="16" x2="22" y1="9" y2="15"/>',
    "play":        '<polygon points="6 3 20 12 6 21 6 3"/>',
    "keyboard":    '<rect width="20" height="16" x="2" y="4" rx="2"/><path d="M6 8h.01"/><path d="M10 8h.01"/>'
                   '<path d="M14 8h.01"/><path d="M18 8h.01"/><path d="M8 12h.01"/><path d="M12 12h.01"/>'
                   '<path d="M16 12h.01"/><path d="M7 16h10"/>',
    "pause":       '<rect x="14" y="4" width="4" height="16" rx="1"/><rect x="6" y="4" width="4" height="16" rx="1"/>',
    "user":        '<path d="M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/>',
    "fan":         '<path d="M10.827 16.379a6.082 6.082 0 0 1-8.618-7.002l5.412 1.45a6.082 6.082 0 0 1 7.002-8.618l-1.45 5.412a6.082 6.082 0 0 1 8.618 7.002l-5.412-1.45a6.082 6.082 0 0 1-7.002 8.618l1.45-5.412Z"/><path d="M12 12v.01"/>',
    "plug":        '<path d="M12 22v-5"/><path d="M9 8V2"/><path d="M15 8V2"/><path d="M18 8v5a4 4 0 0 1-4 4h-4a4 4 0 0 1-4-4V8Z"/>',
    "lightbulb":   '<path d="M15 14c.2-1 .7-1.7 1.5-2.5 1-.9 1.5-2.2 1.5-3.5A6 6 0 0 0 6 8c0 1 .2 2.2 1.5 3.5.7.7 1.3 1.5 1.5 2.5"/><path d="M9 18h6"/><path d="M10 22h4"/>',
    "tv":          '<rect width="20" height="15" x="2" y="7" rx="2" ry="2"/><polyline points="17 2 12 7 7 2"/>',
    "snowflake":   '<line x1="2" x2="22" y1="12" y2="12"/><line x1="12" x2="12" y1="2" y2="22"/><path d="m20 16-4-4 4-4"/><path d="m4 8 4 4-4 4"/><path d="m16 4-4 4-4-4"/><path d="m8 20 4-4 4 4"/>',
    "radio":       '<path d="M4.9 19.1C1 15.2 1 8.8 4.9 4.9"/><path d="M7.8 16.2c-2.3-2.3-2.3-6.1 0-8.5"/><circle cx="12" cy="12" r="2"/><path d="M16.2 7.8c2.3 2.3 2.3 6.1 0 8.5"/><path d="M19.1 4.9C23 8.8 23 15.2 19.1 19.1"/>',
}

_ICON_PM: dict = {}


def icon_pm(name: str, color: str = C.TEXT, size: int = 16,
            weight: float = 1.8) -> QPixmap:
    """Return a cached, crisp (2×) outline-icon pixmap."""
    key = (name, color, size, round(weight, 2))
    pm = _ICON_PM.get(key)
    if pm is not None:
        return pm
    body = _ICON_SVG.get(name)
    if not body:
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
    else:
        scale = 2
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
               f'fill="none" stroke="{color}" stroke-width="{weight}" '
               f'stroke-linecap="round" stroke-linejoin="round">{body}</svg>')
        pm = QPixmap(int(size * scale), int(size * scale))
        pm.fill(Qt.GlobalColor.transparent)
        r = QSvgRenderer()
        r.load(svg.encode("utf-8"))
        if r.isValid():
            p = QPainter(pm)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            r.render(p, QRectF(0, 0, size * scale, size * scale))
            p.end()
        pm.setDevicePixelRatio(scale)
    _ICON_PM[key] = pm
    return pm


# ─────────────────────────────────────────────────────────────────────────────
#  Glass / shadow helpers
# ─────────────────────────────────────────────────────────────────────────────

def _add_glow(widget, color: str = C.BLUE, radius: int = 20):
    glow = QGraphicsDropShadowEffect()
    glow.setBlurRadius(radius)
    glow.setColor(QColor(color))
    glow.setOffset(0, 0)
    widget.setGraphicsEffect(glow)
    return widget


def _add_glass_shadow(widget, blur: int = 26, alpha: int = 120):
    """Ultra-soft floating shadow — panels appear to hover above the desk."""
    glow = QGraphicsDropShadowEffect()
    glow.setBlurRadius(blur)
    c = QColor(0, 0, 0)
    c.setAlpha(alpha)
    glow.setColor(c)
    glow.setOffset(0, 6)
    widget.setGraphicsEffect(glow)
    return widget


def _paint_glass(p: QPainter, rect: QRectF, radius: float,
                 fill: str = C.GLASS, fill_a: int = 170,
                 border_a: int = 24, border_col: str = "#FFFFFF"):
    """Draw a premium glass panel — dark fill, hairline border, top sheen."""
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(_brush(fill, fill_a))
    p.setPen(_pen(border_col, 1.0, border_a))
    p.drawRoundedRect(rect, radius, radius)
    # top edge highlight (soft reflection)
    hi = QRectF(rect.x() + 1, rect.y() + 1, rect.width() - 2, max(1.0, rect.height() * 0.35))
    g = _linear(hi.x(), hi.y(), hi.x(), hi.y() + hi.height(),
                [(0.0, QColor(255, 255, 255, 14)),
                 (1.0, QColor(255, 255, 255, 0))])
    p.setBrush(QBrush(g))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(hi, max(1.0, radius - 1), max(1.0, radius - 1))


# ─────────────────────────────────────────────────────────────────────────────
#  Ambient environment — matte black + blue (left) / green (right) + vignette
# ─────────────────────────────────────────────────────────────────────────────

class _AmbientGlow(QWidget):
    """Full-window ambient light. The four radial fills are rendered ONCE into
    a cached pixmap (debounced 60ms after resize) — painting is a single blit
    instead of four full-window gradient fills per frame, which made window
    dragging stutter."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self._bg_cache: QPixmap | None = None
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(60)
        self._debounce.timeout.connect(self._rebuild)

    enabled = bool(_THEME.get("ambient_glow", True))

    def set_enabled(self, on: bool):
        """Settings › Performance: turn the coloured background light on/off."""
        _AmbientGlow.enabled = bool(on)
        self._rebuild()
        self.update()

    def _rebuild(self):
        W, H = self.width(), self.height()
        if W <= 1 or H <= 1:
            return
        pm = QPixmap(W, H)
        pm.fill(QColor("#050505"))   # central background — ambient sits on top
        if not _AmbientGlow.enabled:
            self._bg_cache = pm
            return
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        # Blue ambient light from the left
        blue = _radial(0, H * 0.45, max(W * 0.62, 1), [
            (0.0, QColor(*C.BLUE_T, 18)),
            (0.45, QColor(*C.BLUE_T, 7)),
            (1.0, QColor(*C.BLUE_T, 0)),
        ])
        p.setBrush(QBrush(blue))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRect(self.rect())

        # Green ambient light from the right
        green = _radial(W, H * 0.45, max(W * 0.62, 1), [
            (0.0, QColor(*C.GREEN_T, 15)),
            (0.45, QColor(*C.GREEN_T, 6)),
            (1.0, QColor(*C.GREEN_T, 0)),
        ])
        p.setBrush(QBrush(green))
        p.drawRect(self.rect())

        # Extremely subtle central lift — soft depth behind the AI core
        core = _radial(W * 0.5, H * 0.42, min(W, H) * 0.5, [
            (0.0, QColor(255, 255, 255, 7)),
            (1.0, QColor(255, 255, 255, 0)),
        ])
        p.setBrush(QBrush(core))
        p.drawRect(self.rect())

        # Very subtle vignette — darker, quieter edges
        vg = _radial(W * 0.5, H * 0.5, max(W, H) * 0.72, [
            (0.55, QColor(0, 0, 0, 0)),
            (1.0, QColor(0, 0, 0, 110)),
        ])
        p.setBrush(QBrush(vg))
        p.drawRect(self.rect())
        p.end()

        self._bg_cache = pm
        self.update()

    def resizeEvent(self, e):
        # keep the old cache — paintEvent stretches it while dragging (soft
        # gradients make this invisible) and _rebuild fires 60ms after the
        # drag settles with the exact-size render
        self._debounce.start()
        super().resizeEvent(e)

    def paintEvent(self, _):
        c = self._bg_cache
        if c is None:
            self._rebuild()
            c = self._bg_cache
        p = QPainter(self)
        if c is not None and c.size() == self.size():
            p.drawPixmap(0, 0, c)
        elif c is not None:
            # mid-drag with a stale cache — stretch the soft glow (invisible)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.drawPixmap(self.rect(), c)
        p.end()


# ─────────────────────────────────────────────────────────────────────────────
#  System metrics collector
# ─────────────────────────────────────────────────────────────────────────────

class _SysMetrics:
    def __init__(self):
        self.cpu  = 0.0
        self.mem  = 0.0
        self.net  = 0.0
        self.gpu  = -1.0
        self.tmp  = -1.0
        self.batt = -1.0
        self.stor = 0.0
        self._lock = threading.Lock()
        self._last_net = psutil.net_io_counters()
        self._last_net_t = time.time()
        self._running = True
        t = threading.Thread(target=self._loop, daemon=True)
        t.start()

    def _loop(self):
        while self._running:
            try:
                self._update()
            except Exception:
                pass
            time.sleep(1.5)

    def _update(self):
        cpu = psutil.cpu_percent(interval=None)
        mem = psutil.virtual_memory().percent

        nc  = psutil.net_io_counters()
        now = time.time()
        dt  = now - self._last_net_t
        if dt > 0:
            sent = (nc.bytes_sent - self._last_net.bytes_sent) / dt
            recv = (nc.bytes_recv - self._last_net.bytes_recv) / dt
            net  = (sent + recv) / (1024 * 1024)
        else:
            net = 0.0
        self._last_net   = nc
        self._last_net_t = now

        gpu = self._get_gpu()
        tmp = self._get_temp()
        batt = self._get_battery()
        try:
            stor = psutil.disk_usage("/").percent
        except Exception:
            stor = 0.0

        with self._lock:
            self.cpu = cpu
            self.mem = mem
            self.net = net
            self.gpu = gpu
            self.tmp = tmp
            self.batt = batt
            self.stor = stor

    def _get_battery(self) -> float:
        try:
            b = psutil.sensors_battery()
            if b:
                return float(b.percent)
        except Exception:
            pass
        return -1.0

    def _get_gpu(self) -> float:
        try:
            r = subprocess.run(
                ["nvidia-smi", "--query-gpu=utilization.gpu",
                 "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=2
            )
            if r.returncode == 0:
                vals = [float(v.strip()) for v in r.stdout.strip().split("\n") if v.strip()]
                if vals:
                    return sum(vals) / len(vals)
        except Exception:
            pass

        if _OS == "Linux":
            try:
                r = subprocess.run(
                    ["rocm-smi", "--showuse", "--csv"],
                    capture_output=True, text=True, timeout=2
                )
                if r.returncode == 0:
                    for line in r.stdout.strip().split("\n"):
                        parts = line.split(",")
                        if len(parts) >= 2:
                            try:
                                return float(parts[1].strip().replace("%", ""))
                            except ValueError:
                                pass
            except Exception:
                pass
            try:
                r = subprocess.run(
                    ["intel_gpu_top", "-J", "-s", "500"],
                    capture_output=True, text=True, timeout=1
                )
                if r.returncode == 0 and "Render/3D" in r.stdout:
                    import re
                    m = re.search(r'"busy":\s*([\d.]+)', r.stdout)
                    if m:
                        return float(m.group(1))
            except Exception:
                pass

        if _OS == "Darwin":
            try:
                r = subprocess.run(
                    ["sudo", "-n", "powermetrics", "-n", "1", "-i", "500",
                     "--samplers", "gpu_power"],
                    capture_output=True, text=True, timeout=2
                )
                if r.returncode == 0 and "GPU" in r.stdout:
                    import re
                    m = re.search(r'GPU\s+Active:\s+([\d.]+)%', r.stdout)
                    if m:
                        return float(m.group(1))
            except Exception:
                pass
        return -1.0

    def _get_temp(self) -> float:
        try:
            temps = psutil.sensors_temperatures()
            candidates = ["coretemp", "k10temp", "cpu_thermal", "acpitz",
                          "cpu-thermal", "zenpower", "it8688"]
            for name in candidates:
                if name in temps:
                    entries = temps[name]
                    if entries:
                        return entries[0].current
            for entries in temps.values():
                if entries:
                    return entries[0].current
        except Exception:
            pass
        if _OS == "Darwin":
            try:
                r = subprocess.run(
                    ["osx-cpu-temp"], capture_output=True, text=True, timeout=2
                )
                if r.returncode == 0:
                    import re
                    m = re.search(r"([\d.]+)", r.stdout)
                    if m:
                        return float(m.group(1))
            except Exception:
                pass
        if _OS == "Windows":
            try:
                r = subprocess.run(
                    ["powershell", "-Command",
                     "(Get-WmiObject MSAcpi_ThermalZoneTemperature -Namespace root/wmi).CurrentTemperature"],
                    capture_output=True, text=True, timeout=3
                )
                if r.returncode == 0 and r.stdout.strip():
                    raw = float(r.stdout.strip().split("\n")[0])
                    return (raw / 10.0) - 273.15
            except Exception:
                pass
        return -1.0

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "cpu": self.cpu,
                "mem": self.mem,
                "net": self.net,
                "gpu": self.gpu,
                "tmp": self.tmp,
                "batt": self.batt,
                "stor": self.stor,
            }


_metrics = _SysMetrics()


# ─────────────────────────────────────────────────────────────────────────────
#  Particle AI Core — volumetric, organic, two-tone suspended particle sphere
# ─────────────────────────────────────────────────────────────────────────────

class HudCanvas(QWidget):
    _PARTICLES_BY_QUALITY = {"low": 450, "balanced": 900, "high": 1400}
    _INTERVALS_BY_FPS = {"saver": (100, 50), "balanced": (66, 33), "smooth": (33, 16)}
    _NUM_PARTICLES = _PARTICLES_BY_QUALITY.get(_THEME.get("hud_quality"), 900)
    _IDLE_MS, _ACTIVE_MS = _INTERVALS_BY_FPS.get(_THEME.get("hud_fps"), (66, 33))
    _NUM_ORBIT = 132        # sparks riding three tilted orbit rings
    _NUM_MOTES = 64         # faint dust drifting in the halo around the core
    _MAX_BURST = 90         # cap on live burst sparks (keeps frames cheap)
    _ADD = QPainter.CompositionMode.CompositionMode_Plus
    _OVER = QPainter.CompositionMode.CompositionMode_SourceOver
    _SPEC_N = 44

    def __init__(self, face_path: str, parent=None):
        super().__init__(parent)
        self.setMinimumSize(300, 300)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self.muted    = False
        self.speaking = False
        self.state    = "INITIALISING"

        self._tick       = 0
        self._blink      = True
        self._blink_tick = 0
        self._rot_x      = 0.0
        self._rot_y      = 0.0
        self._motion_time = 0.0

        self._particles = self._init_particles(HudCanvas._NUM_PARTICLES)
        self._glow_cache: dict[int, QPixmap] = {}
        self._dot_cache: dict[tuple, QPixmap] = {}
        self._ambient_cache: dict[int, QPixmap] = {}
        self._ambient_size = (0, 0)
        self._energy = 0.0
        self._target_energy = 0.0
        self._burst_particles: list[dict] = []
        self._orbit_rings = self._init_orbit_rings()
        self._orbit = self._init_orbit(HudCanvas._NUM_ORBIT)
        self._motes = [self._new_mote(fresh=True) for _ in range(HudCanvas._NUM_MOTES)]
        self._bloom_cache: dict[tuple, QPixmap] = {}
        self._pulse = 0.0   # smoothed live voice level, drives the core bloom
        self._spec_heights: list[float] = [0.0] * HudCanvas._SPEC_N

        # Live audio levels (0..1), written from audio threads, read each frame.
        # mic_level: the user's voice; voice_level: IRA's own speech output.
        self.mic_level = 0.0
        self.voice_level = 0.0
        self._mic_at = 0.0
        self._voice_at = 0.0
        self._drive = 0.0      # kept for paint code; the user's voice no longer drives the orb
        self._ira_audible = False  # True only while IRA's voice is coming out

        self._idle_mode = True
        self._tmr = QTimer(self)
        self._tmr.timeout.connect(self._step)
        self._tmr.start(HudCanvas._IDLE_MS)

    def apply_performance(self, quality: str, fps: str) -> None:
        """Settings › Performance: change particle count and frame rate live."""
        count = HudCanvas._PARTICLES_BY_QUALITY.get(quality, HudCanvas._NUM_PARTICLES)
        HudCanvas._IDLE_MS, HudCanvas._ACTIVE_MS = HudCanvas._INTERVALS_BY_FPS.get(
            fps, (HudCanvas._IDLE_MS, HudCanvas._ACTIVE_MS))
        if count != len(self._particles):
            HudCanvas._NUM_PARTICLES = count
            self._particles = self._init_particles(count)
        self._tmr.setInterval(HudCanvas._IDLE_MS if self._idle_mode else HudCanvas._ACTIVE_MS)

    def set_mic_level(self, level: float) -> None:
        self.mic_level = max(0.0, min(1.0, float(level)))
        self._mic_at = time.monotonic()

    def set_voice_level(self, level: float) -> None:
        self.voice_level = max(0.0, min(1.0, float(level)))
        self._voice_at = time.monotonic()

    # ── Particle generation ─────────────────────────────────────────────────

    def _init_particles(self, count: int) -> list[dict]:
        particles = []
        for _ in range(count):
            theta = random.uniform(0, 2 * math.pi)
            phi = math.acos(2 * random.uniform(0, 1) - 1)
            # three radial bands: a soft inner core (denser centre), a clustered
            # mid shell, and the outer organic shell — keeps the volume alive
            roll = random.random()
            if roll < 0.14:
                r_base = random.uniform(0.52, 0.78)
            elif roll < 0.49:
                r_base = 0.92 + random.uniform(-0.06, 0.08)
            else:
                r_base = 1.0
            wf1 = random.uniform(1.5, 4.0)
            wf2 = random.uniform(2.0, 5.0)
            wa  = random.uniform(0.02, 0.06)
            da  = random.uniform(0.0, 0.15)
            df  = random.uniform(0.3, 1.0)
            dp  = random.uniform(0, 2 * math.pi)
            dt  = random.uniform(0, 2 * math.pi)
            dphi = math.acos(2 * random.uniform(0, 1) - 1)
            particles.append({
                "theta": theta,
                "phi": phi,
                "r_factor": r_base + random.uniform(-0.06, 0.06),
                "size": (
                    random.uniform(4.0, 5.5) if random.random() < 0.13
                    else random.uniform(2.8, 3.8) if random.random() < 0.25
                    else random.uniform(1.6, 2.4)
                ),
                "color_blend": random.uniform(0, 1),
                "br": random.uniform(0.50, 1.0),
                "use_glow": random.random() < 0.24,
                "phase": random.uniform(0, 2 * math.pi),
                "wf1": wf1,
                "wf2": wf2,
                "wa": wa,
                "da": da,
                "df": df,
                "dp": dp,
                "dt": dt,
                "dphi": dphi,
                # static trig precomputed once — saves ~8 trig calls per
                # particle per frame in the paint hot path
                "ct": math.cos(theta), "st": math.sin(theta),
                "cp": math.cos(phi), "sp": math.sin(phi),
                "cdt": math.cos(dt), "sdt": math.sin(dt),
                "cdp": math.cos(dphi), "sdp": math.sin(dphi),
                "tw1": theta * wf1, "tw2": phi * wf2,
                "tp": (theta + phi) * 2.5,
            })
        return particles

    @staticmethod
    def _init_orbit_rings() -> list[tuple[float, float, float, float, float]]:
        """Three tilted rings around the sphere: (radius, cos/sin of the tilt,
        cos/sin of the node angle). Precomputed so the paint path is just mults."""
        rings = []
        for radius, incl, node in ((1.26, 1.18, 0.35), (1.36, -0.92, 2.2), (1.14, 0.34, 4.1)):
            rings.append((radius, math.cos(incl), math.sin(incl),
                          math.cos(node), math.sin(node)))
        return rings

    def _init_orbit(self, count: int) -> list[dict]:
        orbit = []
        for i in range(count):
            ring = i % len(self._orbit_rings)
            orbit.append({
                "ring": ring,
                "a": random.uniform(0, 2 * math.pi),
                # alternate rings spin opposite ways; jitter keeps them loose
                "w": (1 if ring != 1 else -1) * random.uniform(0.7, 1.3),
                "rj": random.uniform(-0.05, 0.05),
                "yj": random.uniform(-0.035, 0.035),
                "size": random.uniform(3.0, 4.8) if random.random() < 0.2
                        else random.uniform(1.6, 2.6),
                "cb": int(random.uniform(0, 7.99)),
                "tw": random.uniform(0, 2 * math.pi),
            })
        return orbit

    @staticmethod
    def _new_mote(fresh: bool = False) -> dict:
        return {
            "ang": random.uniform(0, 2 * math.pi),
            # radius as a fraction of the widget's short side
            "r": random.uniform(0.20, 0.44) if fresh else random.uniform(0.20, 0.30),
            "vr": random.uniform(0.0004, 0.0014),
            "va": random.uniform(-0.004, 0.004),
            "life": random.uniform(0.2, 1.0) if fresh else 1.0,
            "size": random.uniform(1.0, 2.6),
            "cb": int(random.uniform(0, 7.99)),
            "tw": random.uniform(0, 2 * math.pi),
        }

    def _get_bloom(self, r: int, eb: int) -> QPixmap:
        """Bright core bloom sprite: white-hot centre fading through cyan into
        a blue/green halo. Cached per (radius, energy bucket)."""
        key = (r, eb)
        pm = self._bloom_cache.get(key)
        if pm is None:
            if len(self._bloom_cache) > 48:
                self._bloom_cache.clear()
            d = r * 2 + 2
            pm = QPixmap(d, d)
            pm.fill(Qt.GlobalColor.transparent)
            q = QPainter(pm)
            q.setRenderHint(QPainter.RenderHint.Antialiasing)
            eq = eb / 7.0
            g = QRadialGradient(d / 2, d / 2, r)
            g.setColorAt(0.0,  QColor(*_mix(C.BLUE_T, _WHITE_T, 0.85), 130 + int(eq * 60)))
            g.setColorAt(0.06, QColor(*_mix(C.BLUE_T, _WHITE_T, 0.55), 95 + int(eq * 45)))
            g.setColorAt(0.22, QColor(*_mix(C.BLUE_T, _WHITE_T, 0.10), 45 + int(eq * 25)))
            g.setColorAt(0.55, QColor(*_mix(C.BLUE_T, C.GREEN_T, 0.55), 14 + int(eq * 12)))
            g.setColorAt(1.0,  QColor(*C.GREEN_T, 0))
            q.setBrush(QBrush(g))
            q.setPen(Qt.PenStyle.NoPen)
            q.drawEllipse(QPointF(d / 2, d / 2), r, r)
            q.end()
            self._bloom_cache[key] = pm
        return pm

    def _rotate(self, x: float, y: float, z: float) -> tuple[float, float, float]:
        cos_y, sin_y = math.cos(self._rot_y), math.sin(self._rot_y)
        x, z = x * cos_y + z * sin_y, -x * sin_y + z * cos_y
        cos_x, sin_x = math.cos(self._rot_x), math.sin(self._rot_x)
        y, z = y * cos_x - z * sin_x, y * sin_x + z * cos_x
        return x, y, z

    def _get_glow_sprite(self, size: int) -> QPixmap:
        key = min(max(size, 2), 40)
        if key not in self._glow_cache:
            d = key * 2 + 4
            pm = QPixmap(d, d)
            pm.fill(Qt.GlobalColor.transparent)
            qp = QPainter(pm)
            qp.setRenderHint(QPainter.RenderHint.Antialiasing)
            g = QRadialGradient(key + 2, key + 2, key)
            g.setColorAt(0.0, QColor(255, 255, 255, 255))
            g.setColorAt(0.2, QColor(255, 255, 255, 120))
            g.setColorAt(0.6, QColor(255, 255, 255, 30))
            g.setColorAt(1.0, QColor(255, 255, 255, 0))
            qp.setBrush(QBrush(g))
            qp.setPen(Qt.PenStyle.NoPen)
            qp.drawEllipse(QPointF(key + 2, key + 2), key, key)
            qp.end()
            self._glow_cache[key] = pm
        return self._glow_cache[key]

    def _get_tinted_glow(self, size: int, cb: int, eb: int) -> QPixmap:
        """Tinted halo sprite (halo + core merged) for shell glow particles —
        keyed by (size, blend, energy) so the per-frame path is one blit."""
        key = (min(max(size, 2), 40), cb, eb)
        pm = self._glow_cache.get(key)
        if pm is None:
            d = key[0] * 2 + 4
            pm = QPixmap(d, d)
            pm.fill(Qt.GlobalColor.transparent)
            q = QPainter(pm)
            q.setRenderHint(QPainter.RenderHint.Antialiasing)
            blend = cb / 7.0
            r_, g_, b_ = _orb_tint(blend, eb)
            c = QColor(r_, g_, b_)
            hi = QColor(min(255, r_ + 70), min(255, g_ + 70), min(255, b_ + 70))
            g = QRadialGradient(d / 2, d / 2, key[0])
            g.setColorAt(0.0, QColor(hi.red(), hi.green(), hi.blue(), 255))
            g.setColorAt(0.2, QColor(c.red(), c.green(), c.blue(), 190))
            g.setColorAt(0.6, QColor(c.red(), c.green(), c.blue(), 60))
            g.setColorAt(1.0, QColor(c.red(), c.green(), c.blue(), 0))
            q.setBrush(QBrush(g))
            q.setPen(Qt.PenStyle.NoPen)
            q.drawEllipse(QPointF(d / 2, d / 2), key[0], key[0])
            q.end()
            self._glow_cache[key] = pm
        return pm

    def _render_ambient(self, W: int, H: int, cx: float, cy: float,
                        fw: float, eq: float) -> QPixmap:
        """Pre-render the volumetric glow layer into a half-resolution pixmap
        once per (size, energy-bucket). The layer is pure soft gradient — the
        half-res render is visually identical and costs 1/4 the fill work."""
        sw, sh = max(1, W // 2), max(1, H // 2)
        pm = QPixmap(sw, sh)
        pm.fill(Qt.GlobalColor.transparent)
        q = QPainter(pm)
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        q.scale(sw / W, sh / H)   # draw in widget coords, rasterised at 0.5×

        glow_r = fw * 0.46
        gi = 22 + int(eq * 30)
        q.setBrush(QBrush(_radial(cx, cy, glow_r, [
            (0.0,  QColor(*_mix(C.BLUE_T, _WHITE_T, 0.45), gi)),
            (0.35, QColor(*C.BLUE_T, max(0, gi - 5))),
            (0.75, QColor(*C.GREEN_T, max(0, gi - 12))),
            (1.0,  QColor(*C.GREEN_T, 0)),
        ])))
        q.setPen(Qt.PenStyle.NoPen)
        q.drawEllipse(QPointF(cx, cy), glow_r, glow_r)

        side_r = fw * 0.5
        q.setBrush(QBrush(_radial(cx - fw * 0.24, cy + fw * 0.10, side_r, [
            (0.0, QColor(*C.BLUE_T, 14 + int(eq * 12))),
            (1.0, QColor(*C.BLUE_T, 0)),
        ])))
        q.drawEllipse(QPointF(cx, cy), side_r, side_r)
        q.setBrush(QBrush(_radial(cx + fw * 0.24, cy + fw * 0.10, side_r, [
            (0.0, QColor(*C.GREEN_T, 12 + int(eq * 12))),
            (1.0, QColor(*C.GREEN_T, 0)),
        ])))
        q.drawEllipse(QPointF(cx, cy), side_r, side_r)
        q.end()
        return pm

    def _make_dot_sprite(self, sb: int, cb: int, eb: int) -> QPixmap:
        """Pre-render a soft round particle sprite, colour-bucketed by
        (size, blend, energy) — replaces the per-particle AA ellipse."""
        d = sb * 2 + 4
        pm = QPixmap(d, d)
        pm.fill(Qt.GlobalColor.transparent)
        q = QPainter(pm)
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        blend = cb / 7.0
        r_, g_, b_ = _orb_tint(blend, eb)
        c = QColor(r_, g_, b_)
        hi = QColor(min(255, r_ + 70), min(255, g_ + 70), min(255, b_ + 70))
        grad = QRadialGradient(d / 2, d / 2, sb + 1)
        grad.setColorAt(0.0, QColor(hi.red(), hi.green(), hi.blue(), 255))
        grad.setColorAt(0.45, QColor(c.red(), c.green(), c.blue(), 235))
        grad.setColorAt(0.75, QColor(c.red(), c.green(), c.blue(), 110))
        grad.setColorAt(1.0, QColor(c.red(), c.green(), c.blue(), 0))
        q.setBrush(QBrush(grad))
        q.setPen(Qt.PenStyle.NoPen)
        q.drawEllipse(QPointF(d / 2, d / 2), sb, sb)
        q.end()
        return pm

    def _step(self):
        self._tick += 1

        # The orb moves only while IRA's voice is actually coming out of the
        # speakers (levels reported by the audio player). It stays calm while
        # the user talks, while IRA is thinking or downloading speech, and
        # while IRA's voice is paused because the user spoke over her.
        now = time.monotonic()
        voice_fresh = now - self._voice_at < 0.35
        voice = self.voice_level if voice_fresh else 0.0
        self._ira_audible = voice_fresh and voice > 0.0
        if self._ira_audible:
            target, drive_target, k_up = 0.45 + voice * 0.55, 0.0, 12.0
        else:
            target, drive_target, k_up = 0.0, 0.0, 9.0
        k = k_up if target >= self._energy else 5.0
        frame_seconds = max(self._tmr.interval() / 1000.0, 0.001)
        self._energy += (target - self._energy) * (1.0 - math.exp(-k * frame_seconds))
        if abs(target - self._energy) < 0.002:
            self._energy = target
        kd = 18.0 if drive_target >= self._drive else 4.0
        self._drive += (drive_target - self._drive) * (1.0 - math.exp(-kd * frame_seconds))

        e = self._energy
        d = self._drive

        should_be_idle = e < 0.05 and d < 0.02
        if should_be_idle != self._idle_mode:
            self._idle_mode = should_be_idle
            # Keep the orb responsive while leaving more UI-thread time for
            # input, audio state changes, and the rest of the dashboard.
            self._tmr.setInterval(HudCanvas._IDLE_MS if should_be_idle else HudCanvas._ACTIVE_MS)

        # Advance only this center HUD's animation clock: slow while idle,
        # close to real time while IRA speaks, and faster still while the user
        # speaks. The rest of the interface is not tied to this clock.
        self._motion_time += (self._tmr.interval() / 1000.0) * (0.08 + e * 1.08 + d * 1.6)

        speed = 0.18 + e * 3.75 + d * 4.5
        # steady spin + a slow organic wander so the shell never reads as rigid
        self._rot_y += 0.005 * speed + 0.0012 * math.sin(self._motion_time * 0.2)
        self._rot_x += 0.002 * speed + 0.0006 * math.cos(self._motion_time * 0.26)

        # live voice level, smoothed — pulses the core bloom with each syllable
        self._pulse += ((voice if self._ira_audible else 0.0) - self._pulse) * 0.45

        # orbit sparks: a lazy drift at idle, whipping round while IRA speaks
        ow = (self._tmr.interval() / 1000.0) * (0.22 + e * 1.6)
        for o in self._orbit:
            o["a"] += o["w"] * ow

        # halo dust: drifts slowly outward, fades, respawns near the shell
        mote_k = 1.0 + e * 2.5
        for i, m in enumerate(self._motes):
            m["r"] += m["vr"] * mote_k
            m["ang"] += m["va"] * mote_k
            m["life"] -= 0.004 * mote_k
            if m["life"] <= 0 or m["r"] > 0.5:
                self._motes[i] = self._new_mote()

        # sparks thrown off the shell — a faint trickle at idle, a steady
        # spray while speaking (several per frame at peak), hard-capped
        rate = 0.04 + e * 0.9
        n_new = int(rate) + (1 if random.random() < rate - int(rate) else 0)
        n_new = min(n_new, HudCanvas._MAX_BURST - len(self._burst_particles))
        for _ in range(max(0, n_new)):
            theta = random.uniform(0, 2 * math.pi)
            phi = math.acos(2 * random.uniform(0, 1) - 1)
            speed_out = random.uniform(1.2, 2.4) + random.uniform(2.0, 5.0) * e
            self._burst_particles.append({
                "x": math.sin(phi) * math.cos(theta),
                "y": math.sin(phi) * math.sin(theta),
                "z": math.cos(phi),
                "vx": math.sin(phi) * math.cos(theta) * speed_out,
                "vy": math.sin(phi) * math.sin(theta) * speed_out,
                "vz": math.cos(phi) * speed_out,
                "life": 1.0,
                "size": random.uniform(1.4, 4.2),
                "color_blend": random.uniform(0, 1),
            })

        dt = 0.033
        decay = 0.022 + e * 0.035
        alive = []
        for bp in self._burst_particles:
            bp["life"] -= decay
            if bp["life"] <= 0:
                continue
            bp["x"] += bp["vx"] * dt
            bp["y"] += bp["vy"] * dt
            bp["z"] += bp["vz"] * dt
            alive.append(bp)
        self._burst_particles = alive

        self._blink_tick += 1
        if self._blink_tick >= 38:
            self._blink = not self._blink
            self._blink_tick = 0

        self.update()

    # ── Rendering ───────────────────────────────────────────────────────────

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        W, H = self.width(), self.height()
        cx, cy = W / 2, H / 2
        fw = min(W, H)
        t = self._motion_time
        e = self._energy

        # ── Volumetric ambient behind the sphere (two-tone + bright core) ──
        # Pre-rendered per (size, energy-bucket): these three radial fills are
        # the heaviest static content on screen — render once per bucket and
        # blit, instead of filling three large AA ellipses every frame.
        eb = int(e * 11.99)
        if self._ambient_size != (W, H):
            self._ambient_cache.clear()
            self._ambient_size = (W, H)
        amb = self._ambient_cache.get(eb)
        if amb is None:
            amb = self._render_ambient(W, H, cx, cy, fw, (eb + 0.5) / 12.0)
            self._ambient_cache[eb] = amb
        # no SmoothPixmapTransform: the layer is pure soft gradient, an exact
        # 2x integer stretch is visually identical and far cheaper
        p.drawPixmap(QRectF(0, 0, W, H), amb,
                     QRectF(0, 0, amb.width(), amb.height()))

        # ── Breathing ───────────────────────────────────────────────────────
        # idle breathing — a slow dominant breath plus a barely-there harmonic
        breath_idle = 1.0 + 0.016 * math.sin(t * 0.5) + 0.004 * math.sin(t * 0.13 + 2.0)
        pulse_idle  = 1.0 + 0.008 * math.sin(t * 1.0 + 1.0) + 0.003 * math.sin(t * 0.31)
        breath_speak = 1.0 + 0.04 * math.sin(t * 0.8)
        pulse_speak  = 1.0 + 0.025 * math.sin(t * 1.4 + 0.5)
        if self.muted:
            breath_idle = 1.0 + 0.005 * math.sin(t * 0.3)
            pulse_idle  = 1.0 + 0.003 * math.sin(t * 0.5)
            breath_speak = breath_idle
            pulse_speak  = pulse_idle
        breath = breath_idle + (breath_speak - breath_idle) * e
        pulse  = pulse_idle + (pulse_speak - pulse_idle) * e
        sphere_r = fw * 0.30 * breath * pulse
        pv = self._pulse
        ADD, OVER = HudCanvas._ADD, HudCanvas._OVER

        # ── Core bloom: additive white-hot heart that swells with the voice ─
        if not self.muted:
            br_r = int(fw * (0.30 + 0.05 * e + 0.05 * pv) * breath / 4) * 4
            bloom = self._get_bloom(max(8, br_r), int(e * 7.99))
            p.setCompositionMode(ADD)
            p.setOpacity(min(1.0, 0.50 + 0.12 * e + 0.30 * pv
                             + 0.06 * math.sin(t * 0.9)))
            p.drawPixmap(int(cx - bloom.width() / 2), int(cy - bloom.height() / 2), bloom)
            p.setOpacity(1.0)
            p.setCompositionMode(OVER)

        # rotation trig hoisted once per frame — the old per-particle
        # _rotate() call re-computed 4 trig calls × 2000 particles/frame
        cy_, sy_ = math.cos(self._rot_y), math.sin(self._rot_y)
        cx_, sx_ = math.cos(self._rot_x), math.sin(self._rot_x)
        _sin = math.sin
        _cos = math.cos

        # ── Project particles ───────────────────────────────────────────────
        draw_list: list[tuple[float, float, float, float, float, float, bool]] = []
        # idle: half the field per frame — the drift is slow enough that the
        # shell reads identically at 20fps, at half the draw + sort cost
        stride = 2 if e < 0.05 else 1
        for i in range(0, len(self._particles), stride):
            pt = self._particles[i]
            wave_mul = 1.0 + e * 3.0 + self._drive * 3.5
            wave = wave_mul * (pt["wa"] * _sin(pt["tw1"] + t * 0.6 + e * 2.0)
                    + pt["wa"] * 0.7 * _sin(pt["tw2"] + t * 0.8 + e * 1.5)
                    + pt["wa"] * 0.5 * _sin(pt["tp"] + t * 0.4))
            r = pt["r_factor"] + wave

            x = r * pt["sp"] * pt["ct"]
            y = r * pt["sp"] * pt["st"]
            z = r * pt["cp"]

            drift = pt["da"] * (1.0 + e * 4.0) * _sin(t * (pt["df"] + e * 1.5) + pt["dp"])
            if abs(drift) > 0.001:
                x += drift * pt["sdp"] * pt["cdt"]
                y += drift * pt["sdp"] * pt["sdt"]
                z += drift * pt["cdp"]

            # inline rotation
            xx = x * cy_ + z * sy_
            zz = -x * sy_ + z * cy_
            yy = y * cx_ - zz * sx_
            z  = y * sx_ + zz * cx_
            x, y = xx, yy

            depth_val = z + 2.5
            persp     = 2.5 / depth_val
            px = cx + x * sphere_r * persp
            py = cy - y * sphere_r * persp

            # organic sway — phase is tied to each particle's depth so the shell
            # undulates gently instead of rotating as one rigid body
            px += _sin(t * 0.18 + z) * fw * 0.010
            py += _cos(t * 0.22 + 1.7 + z) * fw * 0.007

            d3 = (z + 1.5) / 3.0
            if d3 < 0.3:
                depth_fac = 0.3
            elif d3 > 1.0:
                depth_fac = 1.0
            else:
                depth_fac = d3
            psize = pt["size"] * persp * depth_fac

            if psize < 0.4 or px < -20 or px > W + 20 or py < -20 or py > H + 20:
                continue
            draw_list.append((z, px, py, psize, depth_fac,
                              pt["color_blend"], pt["use_glow"], pt["br"]))

        draw_list.sort()   # z is the first tuple element — no key lambda

        glow_boost = 1.0 + e * 0.8
        eb_dot = int(e * 2.99)

        # ── Orbit rings: project once, split into behind / in front ────────
        orbit_back: list[tuple] = []
        orbit_front: list[tuple] = []
        rings = self._orbit_rings
        tail_step = 0.045 + e * 0.05
        for o in self._orbit:
            R, ci, si, cn, sn = rings[o["ring"]]
            rr = R + o["rj"]
            yl = o["yj"]
            tw = 0.65 + 0.35 * _sin(t * 2.3 + o["tw"])
            # head + two fading ghosts trailing behind along the ring
            for k in range(3):
                a = o["a"] - o["w"] * tail_step * k
                xl = _cos(a) * rr
                zl = _sin(a) * rr
                y1 = yl * ci - zl * si
                z1 = yl * si + zl * ci
                x2 = xl * cn + z1 * sn
                z2 = -xl * sn + z1 * cn
                xx = x2 * cy_ + z2 * sy_
                zz = -x2 * sy_ + z2 * cy_
                yy = y1 * cx_ - zz * sx_
                z = y1 * sx_ + zz * cx_
                persp = 2.5 / (z + 2.5)
                px = cx + xx * sphere_r * persp
                py = cy - yy * sphere_r * persp
                d3 = (z + 1.5) / 3.0
                depth_fac = 0.25 if d3 < 0.25 else (1.0 if d3 > 1.0 else d3)
                fade = (1.0, 0.45, 0.18)[k]
                size = o["size"] * persp * (1.0 - 0.25 * k)
                item = (px, py, size, depth_fac * tw * fade, o["cb"])
                (orbit_back if z < 0 else orbit_front).append(item)

        def _draw_orbit(items):
            p.setCompositionMode(ADD)
            for px, py, size, op, cb in items:
                gs = self._get_tinted_glow(int(size * (2.0 + e * 0.8)) + 1, cb, eb_dot)
                p.setOpacity(min(1.0, op * (1.0 + 0.4 * e)))
                p.drawPixmap(int(px - gs.width() * 0.5), int(py - gs.height() * 0.5), gs)
            p.setOpacity(1.0)
            p.setCompositionMode(OVER)

        if not self.muted:
            _draw_orbit(orbit_back)
        for _z, px, py, psize, depth_fac, color_blend, use_glow, br in draw_list:
            de = depth_fac
            # per-particle brightness × depth falloff → richer tonal variation
            bri = br * (0.72 + 0.28 * de)
            opacity = de * bri * glow_boost
            cb = int(color_blend * 7.99)

            # glow particles: one tinted halo sprite (halo + core merged) —
            # a single blit instead of two, and the colour carries the warmth
            if use_glow and psize >= 1.5:
                # additive blit — overlapping halos stack into real bloom
                gs = self._get_tinted_glow(int(psize * (1.8 + e * 0.6)), cb, eb_dot)
                p.setCompositionMode(ADD)
                p.setOpacity(min(1.0, de * (0.85 + e * 0.15) * bri))
                p.drawPixmap(int(px - gs.width() * 0.5),
                             int(py - gs.height() * 0.5), gs)
                p.setCompositionMode(OVER)
            else:
                # cached soft-dot sprite instead of a per-particle AA ellipse —
                # a pixmap blit is ~20x cheaper than drawEllipse + antialiasing
                p.setOpacity(opacity)
                sb = psize * 1.4
                if sb < 1.0:
                    sb = 1
                elif sb > 8.0:
                    sb = 8
                else:
                    sb = int(sb)
                dkey = (sb, cb, eb_dot)
                spr = self._dot_cache.get(dkey)
                if spr is None:
                    spr = self._make_dot_sprite(sb, cb, eb_dot)
                    self._dot_cache[dkey] = spr
                p.drawPixmap(int(px - spr.width() / 2),
                             int(py - spr.height() / 2), spr)

        p.setOpacity(1.0)

        if not self.muted:
            _draw_orbit(orbit_front)

        # ── Halo dust: faint twinkling motes drifting outward ───────────────
        p.setCompositionMode(ADD)
        mote_boost = 0.55 + 0.45 * e
        for m in self._motes:
            life = m["life"]
            # fade in over the first 15% of life, out over the rest
            env = (1.0 - life) / 0.15 if life > 0.85 else life / 0.85
            op = env * mote_boost * (0.5 + 0.5 * _sin(t * 3.1 + m["tw"]))
            if op < 0.03:
                continue
            mx = cx + _cos(m["ang"]) * m["r"] * fw
            my = cy + _sin(m["ang"]) * m["r"] * fw * 0.94
            sb = max(1, int(m["size"]))
            dkey = (sb, m["cb"], eb_dot)
            spr = self._dot_cache.get(dkey)
            if spr is None:
                spr = self._make_dot_sprite(sb, m["cb"], eb_dot)
                self._dot_cache[dkey] = spr
            p.setOpacity(min(1.0, op))
            p.drawPixmap(int(mx - spr.width() / 2), int(my - spr.height() / 2), spr)
        p.setOpacity(1.0)

        # ── Burst particles ─────────────────────────────────────────────────
        for bp in self._burst_particles:
            bx, by, bz = self._rotate(bp["x"], bp["y"], bp["z"])
            depth_val = bz + 2.5
            persp = 2.5 / depth_val
            bpx = cx + bx * sphere_r * 1.0 * persp
            bpy = cy - by * sphere_r * 1.0 * persp
            bsize = bp["size"] * persp
            bdepth = max(0.3, min(1.0, (bz + 1.5) / 3.0))
            balpha = int(180 * bp["life"] * bdepth * glow_boost)
            col_blend = bp["color_blend"]
            bg = int((1.0 - col_blend * 0.314) * 255 * bdepth)
            bb = int((0.533 + col_blend * 0.467) * 255 * bdepth)

            sprite = self._get_tinted_glow(int(bsize * 3.0) + 1,
                                           int(col_blend * 7.99), eb_dot)
            p.setCompositionMode(ADD)
            p.setOpacity(min(1.0, bp["life"] * 0.9))
            p.drawPixmap(int(bpx - sprite.width() / 2),
                         int(bpy - sprite.height() / 2), sprite)
            p.setOpacity(1.0)

            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(
                min(255, int(60 * bdepth)),
                min(255, bg + 80),
                min(255, bb + 80),
                balpha,
            ))
            core_sz_b = max(0.5, bsize * 0.5)
            p.drawEllipse(QPointF(bpx, bpy), core_sz_b, core_sz_b)
            p.setCompositionMode(OVER)

        # ── Status capsule ──────────────────────────────────────────────────
        self._paint_status(p, cx, cy, fw, e)

        # ── Audio spectrum ──────────────────────────────────────────────────
        self._paint_spectrum(p, cx, cy, fw)

    def _paint_status(self, p: QPainter, cx: float, cy: float, fw: float, e: float):
        if self.muted:
            txt, col = "MUTED",     C.ERROR
        elif self.speaking:
            txt, col = "SPEAKING",  C.GREEN
        elif self.state == "THINKING":
            txt, col = "THINKING",  C.BLUE
        elif self.state == "PROCESSING":
            txt, col = "PROCESSING", C.BLUE
        elif self.state == "LISTENING":
            txt, col = "LISTENING",  C.GREEN
        else:
            txt, col = self.state, C.BLUE

        sy = cy + fw * 0.42
        f = _font(8, QFont.Weight.DemiBold, ls=1.2)
        fm = QFontMetrics(f)
        pad_x = 34
        pill_w = fm.horizontalAdvance(txt) + pad_x
        pill_h = 26
        pill_x = (self.width() - pill_w) / 2
        pill_y = sy - pill_h / 2

        # soft glow behind capsule — tinted to the active state
        gcol = qcol(col)
        eq = int(e * 11.99) / 12.0
        gg = _radial(pill_x + pill_w / 2, pill_y + pill_h / 2, pill_w * 0.9, [
            (0.0, QColor(gcol.red(), gcol.green(), gcol.blue(), 26 + int(eq * 18))),
            (1.0, QColor(gcol.red(), gcol.green(), gcol.blue(), 0)),
        ])
        p.setBrush(QBrush(gg))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QRectF(pill_x - pill_w * 0.2, pill_y - pill_h * 0.4,
                             pill_w * 1.4, pill_h * 1.8))

        # capsule
        p.setBrush(_brush(C.GLASS, 185))
        p.setPen(_pen(col, 1.0, 120 if self.muted else 150))
        p.drawRoundedRect(QRectF(pill_x, pill_y, pill_w, pill_h), pill_h / 2, pill_h / 2)

        # state dot
        dot_r = 3.0
        pulse = 0.6 + 0.4 * math.sin(self._tick * 0.10)
        dot_col = qcol(col, int(120 + 120 * pulse))
        p.setBrush(dot_col)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(pill_x + 12, pill_y + pill_h / 2), dot_r, dot_r)

        # text
        p.setPen(_pen(col, 1))
        p.setFont(f)
        p.drawText(QRectF(pill_x + 20, pill_y, pill_w - 24, pill_h),
                   Qt.AlignmentFlag.AlignCenter, txt)

    def _paint_spectrum(self, p: QPainter, cx: float, cy: float, fw: float):
        wy = cy + fw * 0.42 + 24
        N, gap = HudCanvas._SPEC_N, 2
        bw = 4
        max_h = 14
        total = N * bw + (N - 1) * gap
        wx0 = (self.width() - total) / 2

        # ease each bar toward its target — smooth idle, snappy speech attack
        k = 14.0 if self._ira_audible else (8.0 if not self.muted else 4.0)
        a = 1.0 - math.exp(-k * 0.033)
        prev = self._spec_heights

        for i in range(N):
            left = i < N // 2
            if self.muted:
                tgt = 2.0
                cl = C.MUTED
            elif self._ira_audible:
                # smooth traveling wave (no random flicker) — reads as speech energy
                tgt = 3.0 + max_h * 0.5 + (
                    math.sin(self._motion_time * 2.2 + i * 0.6) * max_h * 0.32
                    + math.sin(self._motion_time * 3.8 + i * 1.7) * max_h * 0.22)
                base = C.BLUE if left else C.GREEN
                cl = base if tgt > max_h * 0.55 else C.TEXT_DIM
            else:
                tgt = 3.0 + 2.2 * math.sin(self._motion_time * 0.8 + i * 0.55)
                base = C.BLUE if left else C.GREEN
                cl = base if tgt > 4.0 else C.TEXT_DIM

            hgt = prev[i] + (tgt - prev[i]) * a
            prev[i] = hgt

            x = wx0 + i * (bw + gap)
            y = wy - hgt / 2
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(_brush(cl, 200))
            p.drawRoundedRect(QRectF(x, y, bw, hgt), 2, 2)


# ─────────────────────────────────────────────────────────────────────────────
#  Glass icon button (rounded, outline SVG icon, soft hover glow)
# ─────────────────────────────────────────────────────────────────────────────

class _IconButton(QPushButton):
    def __init__(self, text: str, icon: str | None = None,
                 color: str = C.TEXT_MED, fixed_h: int = 30,
                 square: bool = False, parent=None):
        super().__init__(parent)
        self._txt = text
        self._icon = icon
        self._color = color
        self._hover = False
        self._hover_amt = 0.0
        self._icon_color: str | None = None
        self._badge = ""
        self._badge_color = C.MUTED
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        if text:
            self.setAccessibleName(text)
        self.setStyleSheet("QPushButton { background: transparent; border: none; }")
        if square:
            self.setFixedSize(fixed_h, fixed_h)
        else:
            self.setFixedHeight(fixed_h)
        self._isize = max(14, min(16, fixed_h - 14))
        # smooth hover fade — the timer only runs while a transition is in flight
        self._hover_tmr = QTimer(self)
        self._hover_tmr.setInterval(16)
        self._hover_tmr.timeout.connect(self._hover_tick)

    def _hover_tick(self):
        target = 1.0 if self._hover else 0.0
        d = target - self._hover_amt
        if abs(d) < 0.02:
            self._hover_amt = target
            self._hover_tmr.stop()
        else:
            self._hover_amt += d * 0.28
        self.update()

    # public API used by the mute toggle / dynamic labels
    def set_color(self, color: str):
        self._color = color
        self.update()

    def set_text(self, text: str):
        self._txt = text
        self.setAccessibleName(text)
        self.update()

    def set_icon_color(self, color: str | None):
        """Tint the icon separately from the label (None = follow label)."""
        self._icon_color = color
        self.update()

    def set_badge(self, text: str, color: str = C.MUTED):
        """Small right-aligned status chip, e.g. "On", "Muted", "F11"."""
        self._badge, self._badge_color = text, color
        self.update()

    def enterEvent(self, e):
        self._hover = True
        self._hover_tmr.start()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self._hover_tmr.start()
        super().leaveEvent(e)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()
        r = min(11, H / 2 - 1)

        down = self.isDown()
        ha = self._hover_amt
        if down or ha > 0.01:
            p.setBrush(_brush(C.WHITE, 22 if down else int(12 * ha)))
            p.setPen(_pen(C.WHITE, 1.0, 26 if down else int(16 * ha)))
            p.drawRoundedRect(QRectF(0.5, 0.5, W - 1, H - 1), r, r)
        if self.hasFocus():
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(_pen(C.BLUE, 1.2, 170))
            p.drawRoundedRect(QRectF(1, 1, W - 2, H - 2), r, r)

        # label brightens toward white on hover; the icon keeps its tint
        draw_color = self._color
        if ha > 0.01 or down:
            c = QColor(self._color)
            t = 1.0 if down else ha
            draw_color = QColor(
                int(c.red() + (255 - c.red()) * 0.55 * t),
                int(c.green() + (255 - c.green()) * 0.55 * t),
                int(c.blue() + (255 - c.blue()) * 0.55 * t)).name()
        icon_color = self._icon_color or draw_color
        if self._icon:
            size = self._isize
            pm = icon_pm(self._icon, icon_color, size)
            if self._txt:
                p.drawPixmap(10, int((H - size) / 2), pm)
                tx = 10 + size + 10
            else:
                p.drawPixmap(int((W - size) / 2), int((H - size) / 2), pm)
                tx = W
        else:
            tx = 12

        right = W - 10
        if self._badge:
            bf = _font(T.CAPTION, QFont.Weight.DemiBold, 0.2)
            bw = QFontMetrics(bf).horizontalAdvance(self._badge) + 14
            bh = min(18, H - 8)
            br = QRectF(W - 8 - bw, (H - bh) / 2, bw, bh)
            p.setBrush(_brush(self._badge_color, 30))
            p.setPen(_pen(self._badge_color, 1.0, 70))
            p.drawRoundedRect(br, bh / 2, bh / 2)
            p.setFont(bf)
            p.setPen(_pen(self._badge_color, 1))
            p.drawText(br, Qt.AlignmentFlag.AlignCenter, self._badge)
            right = br.left() - 8

        if self._txt and tx < right:
            p.setPen(_pen(draw_color, 1))
            f = _font(T.SMALL, QFont.Weight.Medium)
            p.setFont(f)
            txt = QFontMetrics(f).elidedText(self._txt, Qt.TextElideMode.ElideRight,
                                             int(right - tx))
            p.drawText(QRectF(tx, 0, right - tx, H),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, txt)


# ─────────────────────────────────────────────────────────────────────────────
#  System status dashboard — 3 × 2 premium metric cells
# ─────────────────────────────────────────────────────────────────────────────

class _StatCell(QWidget):
    def __init__(self, label: str, icon: str, color: str, parent=None):
        super().__init__(parent)
        self._label = label.upper()
        self._icon  = icon
        self._color = color
        self._value = "--"
        self._pct   = 0.0
        self.setMinimumHeight(38)

    def set(self, value: str, pct: float):
        self._value = value
        self._pct   = max(0.0, min(1.0, pct))
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()

        # value
        p.setPen(_pen(C.TEXT, 1))
        p.setFont(_font(13, QFont.Weight.Bold))
        p.drawText(QRectF(0, 0, W, 18),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   self._value)

        # label
        p.setPen(_pen(C.MUTED, 1))
        p.setFont(_font(7, QFont.Weight.DemiBold))
        p.drawText(QRectF(0, 17, W, 12),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   self._label)

        # icon
        pm = icon_pm(self._icon, self._color, 11)
        p.drawPixmap(W - 14, 2, pm)

        # thin progress
        bar_y = H - 3
        p.setBrush(_brush(C.WHITE, 12))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(QRectF(0, bar_y, W, 1.8), 1, 1)
        if self._pct > 0:
            p.setBrush(_brush(self._color, 200))
            p.drawRoundedRect(QRectF(0, bar_y, W * self._pct, 1.8), 1, 1)


class SysStatusCard(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(112)
        self.setMinimumWidth(360)

        lay = QGridLayout(self)
        lay.setContentsMargins(20, 14, 20, 12)
        lay.setHorizontalSpacing(26)
        lay.setVerticalSpacing(6)

        self._cells: dict[str, _StatCell] = {}
        specs = [
            ("cpu",  "CPU",     "cpu",   C.BLUE),
            ("gpu",  "GPU",     "chip",  C.BLUE),
            ("batt", "BATTERY", "battery", C.GREEN),
            ("stor", "STORAGE", "database", C.GREEN),
            ("proc", "PROCESS", "list",  C.BLUE),
            ("up",   "UPTIME",  "clock", C.GREEN),
        ]
        for i, (key, label, icon, color) in enumerate(specs):
            cell = _StatCell(label, icon, color)
            self._cells[key] = cell
            lay.addWidget(cell, i // 3, i % 3)

    def paintEvent(self, _):
        p = QPainter(self)
        _paint_glass(p, QRectF(0, 0, self.width(), self.height()), 16,
                     fill=C.PANEL, fill_a=120, border_a=20)

    def update_data(self, d: dict):
        self._cells["cpu"].set(f"{d['cpu']:.0f}%", d["cpu"] / 100)
        gpu = d["gpu"]
        if gpu >= 0:
            self._cells["gpu"].set(f"{gpu:.0f}%", gpu / 100)
        else:
            self._cells["gpu"].set("N/A", 0)
        batt = d["batt"]
        if batt >= 0:
            self._cells["batt"].set(f"{batt:.0f}%", batt / 100)
        else:
            self._cells["batt"].set("AC", 0.4)
        self._cells["stor"].set(f"{d['stor']:.0f}%", d["stor"] / 100)
        self._cells["proc"].set(d.get("proc", "--"), 0)
        self._cells["up"].set(d.get("up_text", "--"), d.get("up_pct", 0))


# ─────────────────────────────────────────────────────────────────────────────
#  Chat log — glass surface, refined bubbles, typewriter reveal
# ─────────────────────────────────────────────────────────────────────────────

class LogWidget(QTextEdit):
    """Conversation + activity feed.

    IRA and the user get chat bubbles (IRA left, user right) with a small
    "Name · time" caption above. System, command and error lines are quiet
    centred captions. IRA's replies are typed in; everything else lands at once.
    """

    _sig = pyqtSignal(str)

    # prefix -> (kind, caption). Prefixes are stripped from the shown text.
    _PREFIXES = (
        ("you:", "you", "You"),
        ("ira:", "ai", "IRA"),
        ("err:", "err", "Error"),
        ("cmd:", "cmd", ""),
        ("file:", "file", ""),
        ("sys:", "sys", ""),
        ("meeting:", "sys", "Meeting"),
        ("gesture:", "sys", "Gesture"),
    )
    _TYPE_MS = 12          # typewriter cadence for IRA replies
    _TYPE_CHUNK = 2        # characters per tick: keeps long replies snappy

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setReadOnly(True)
        self.setFont(_font(T.BODY))
        # bound the document so long sessions never degrade into a slow QTextEdit
        self.document().setMaximumBlockCount(1200)
        self.document().setDocumentMargin(10)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setStyleSheet(f"""
            QTextEdit {{
                background: rgba(16, 18, 20, 0.42);
                color: {C.TEXT};
                border: 1px solid {C.BORDER};
                border-radius: {R.LG}px;
                padding: 4px 2px;
                selection-background-color: rgba({C.BLUE_RGB}, 0.28);
            }}
            {_SCROLLBAR_QSS}
        """)
        self._queue: list[str] = []
        self._typing = False
        self._text = ""
        self._pos = 0
        self._cell_cur = None
        self._tmr = QTimer(self)
        self._tmr.timeout.connect(self._step)
        self._sig.connect(self._enqueue)

    # ── public ──────────────────────────────────────────────────────────────
    def append_log(self, text: str):
        self._sig.emit(text)

    # ── queue ───────────────────────────────────────────────────────────────
    def _enqueue(self, text: str):
        self._queue.append(str(text))
        if not self._typing:
            self._next()

    @classmethod
    def _classify(cls, text: str) -> tuple[str, str, str]:
        tl = text.lstrip().lower()
        for prefix, kind, caption in cls._PREFIXES:
            if tl.startswith(prefix):
                return kind, caption, text.lstrip()[len(prefix):].strip()
        if "error" in tl or tl.startswith("err"):
            return "err", "", text.strip()
        return "sys", "", text.strip()

    def _next(self):
        if not self._queue:
            self._typing = False
            return
        self._typing = True
        kind, caption, body = self._classify(self._queue.pop(0))
        if kind in ("you", "ai"):
            self._insert_bubble(kind, caption, body)
        else:
            self._insert_caption(kind, caption, body)
            QTimer.singleShot(0, self._next)

    # ── rendering ───────────────────────────────────────────────────────────
    def _end_cursor(self):
        cur = self.textCursor()
        cur.movePosition(cur.MoveOperation.End)
        return cur

    def _new_block(self, cur, align):
        bf = QTextBlockFormat()
        bf.setAlignment(align)
        bf.setTopMargin(0)
        bf.setBottomMargin(0)
        if self.document().isEmpty():
            cur.setBlockFormat(bf)
        else:
            cur.insertBlock(bf)

    def _scroll_end(self):
        sb = self.verticalScrollBar()
        sb.setValue(sb.maximum())

    def _insert_caption(self, kind: str, caption: str, body: str):
        colours = {"err": C.ERROR, "file": C.BLUE, "cmd": C.SECONDARY}
        colour = colours.get(kind, C.MUTED)
        text = f"{caption}: {body}" if caption and kind != "err" else body
        if kind == "err" and caption:
            text = f"{caption} \u2014 {body}" if body else caption

        cur = self._end_cursor()
        self._new_block(cur, Qt.AlignmentFlag.AlignHCenter)
        bf = cur.blockFormat()
        bf.setTopMargin(6)
        bf.setBottomMargin(6)
        cur.setBlockFormat(bf)
        cf = cur.charFormat()
        cf.setFont(_font(T.CAPTION))
        cf.setForeground(QBrush(qcol(colour)))
        cur.insertText(text, cf)
        self._scroll_end()

    def _insert_bubble(self, kind: str, caption: str, body: str):
        from datetime import datetime
        from PyQt6.QtGui import QTextTableFormat, QTextLength, QTextFrameFormat

        mine = kind == "you"
        align = Qt.AlignmentFlag.AlignRight if mine else Qt.AlignmentFlag.AlignLeft
        cur = self._end_cursor()

        # caption: "You · 14:02" / "IRA · 14:02"
        self._new_block(cur, align)
        bf = cur.blockFormat()
        bf.setTopMargin(10)
        bf.setBottomMargin(4)
        cur.setBlockFormat(bf)
        cf = cur.charFormat()
        cf.setFont(_font(T.CAPTION, QFont.Weight.DemiBold, 0.3))
        cf.setForeground(QBrush(qcol(C.SECONDARY if mine else C.BLUE)))
        cur.insertText(caption, cf)
        cf.setFont(_font(T.CAPTION))
        cf.setForeground(QBrush(qcol(C.MUTED)))
        cur.insertText("  \u00b7  " + datetime.now().strftime("%H:%M"), cf)

        # bubble: a one-cell table sized to its content, aligned to its side
        tf = QTextTableFormat()
        tf.setBorder(0)
        tf.setBorderStyle(QTextFrameFormat.BorderStyle.BorderStyle_None)
        tf.setCellPadding(9)
        tf.setCellSpacing(0)
        tf.setMargin(0)
        tf.setAlignment(align)
        tf.setBackground(QBrush(qcol("#FFFFFF", 14) if mine else qcol(C.BLUE, 24)))
        tf.setWidth(QTextLength(QTextLength.Type.VariableLength, 0))
        table = cur.insertTable(1, 1, tf)
        cell = table.cellAt(0, 0)
        cell_fmt = cell.format()
        cell_fmt.setBackground(tf.background())
        cell.setFormat(cell_fmt)
        self._cell_cur = cell.firstCursorPosition()
        cbf = self._cell_cur.blockFormat()
        cbf.setLineHeight(130, 1)   # ProportionalHeight
        self._cell_cur.setBlockFormat(cbf)
        self._cell_fmt = self._cell_cur.charFormat()
        self._cell_fmt.clearBackground()
        self._cell_fmt.setFont(_font(T.BODY))
        self._cell_fmt.setForeground(QBrush(qcol(C.CHAT_USER if mine else "#D6ECFF")))

        self._text = body
        if mine:
            # what the user said is already known: show it at once
            self._cell_cur.insertText(body, self._cell_fmt)
            self._finish_bubble()
        else:
            self._pos = 0
            self._tmr.start(self._TYPE_MS)

    def _step(self):
        if self._pos < len(self._text):
            chunk = self._text[self._pos:self._pos + self._TYPE_CHUNK]
            self._cell_cur.insertText(chunk, self._cell_fmt)
            self._pos += len(chunk)
            self._scroll_end()
        else:
            self._tmr.stop()
            self._finish_bubble()

    def _finish_bubble(self):
        self._cell_cur = None
        self._scroll_end()
        QTimer.singleShot(16, self._next)


# ─────────────────────────────────────────────────────────────────────────────
#  File upload card
# ─────────────────────────────────────────────────────────────────────────────

_FILE_ICONS = {
    "image":   ("image",      "#00d4ff"),
    "video":   ("video",      "#ff6b5e"),
    "audio":   ("audio",      "#cc6bff"),
    "pdf":     ("file-text",  "#ff5a5a"),
    "word":    ("file-text",  "#5a8bff"),
    "excel":   ("table",      "#44bb66"),
    "code":    ("code",       "#e5c44a"),
    "archive": ("archive",    "#ff9a44"),
    "pptx":    ("presentation", "#ff7a3d"),
    "text":    ("file-text",  "#b0b4ba"),
    "data":    ("database",   "#66ccf0"),
    "unknown": ("file",       "#9aa0a6"),
}
_EXT_TO_CAT = {
    **dict.fromkeys(["jpg","jpeg","png","gif","webp","bmp","tiff","svg","ico"], "image"),
    **dict.fromkeys(["mp4","avi","mov","mkv","wmv","flv","webm","m4v"],         "video"),
    **dict.fromkeys(["mp3","wav","ogg","m4a","aac","flac","wma","opus"],        "audio"),
    **dict.fromkeys(["pdf"],                                                     "pdf"),
    **dict.fromkeys(["doc","docx"],                                              "word"),
    **dict.fromkeys(["xls","xlsx","ods"],                                        "excel"),
    **dict.fromkeys(["ppt","pptx"],                                              "pptx"),
    **dict.fromkeys(["py","js","ts","jsx","tsx","html","css","java","c","cpp",
                     "cs","go","rs","rb","php","swift","kt","sh","sql","lua"],   "code"),
    **dict.fromkeys(["zip","rar","tar","gz","7z","bz2","xz"],                   "archive"),
    **dict.fromkeys(["txt","md","rst","log"],                                    "text"),
    **dict.fromkeys(["csv","tsv","json","xml"],                                  "data"),
}

def _file_category(path: Path) -> str:
    return _EXT_TO_CAT.get(path.suffix.lower().lstrip("."), "unknown")

def _fmt_size(size: int) -> str:
    if   size < 1024:    return f"{size} B"
    elif size < 1024**2: return f"{size/1024:.1f} KB"
    elif size < 1024**3: return f"{size/1024**2:.1f} MB"
    else:                return f"{size/1024**3:.1f} GB"


class FileDropZone(QWidget):
    file_selected = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(92)
        self._current_file: str | None = None
        self._hovering  = False
        self._drag_over = False
        self._dash_offset = 0.0
        self._anim_tmr = QTimer(self)
        self._anim_tmr.timeout.connect(self._animate)
        self._anim_tmr.start(80)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self._canvas = _DropCanvas(self)
        layout.addWidget(self._canvas)

    def _animate(self):
        # same visual dash speed at half the frame rate
        self._dash_offset = (self._dash_offset + 1.6) % 20
        self._canvas.update()

    def dragEnterEvent(self, e: QDragEnterEvent):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
            self._drag_over = True; self._canvas.update()

    def dragLeaveEvent(self, e):
        self._drag_over = False; self._canvas.update()

    def dropEvent(self, e: QDropEvent):
        self._drag_over = False
        urls = e.mimeData().urls()
        if urls:
            path = urls[0].toLocalFile()
            if Path(path).is_file():
                self._set_file(path)
        self._canvas.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._browse()

    def enterEvent(self, e):
        self._hovering = True; self._canvas.update()

    def leaveEvent(self, e):
        self._hovering = False; self._canvas.update()

    def current_file(self) -> str | None:
        return self._current_file

    def clear_file(self):
        self._current_file = None; self._canvas.update()

    def _browse(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Select a file for IRA", str(Path.home()),
            "All Files (*.*);;"
            "Images (*.jpg *.jpeg *.png *.gif *.webp *.bmp *.svg);;"
            "Documents (*.pdf *.docx *.txt *.md *.pptx);;"
            "Data (*.csv *.xlsx *.json *.xml);;"
            "Code (*.py *.js *.ts *.html *.css *.java *.cpp *.go);;"
            "Audio (*.mp3 *.wav *.ogg *.m4a *.aac *.flac);;"
            "Video (*.mp4 *.avi *.mov *.mkv *.wmv *.webm);;"
            "Archives (*.zip *.rar *.tar *.gz *.7z)",
        )
        if path:
            self._set_file(path)

    def _set_file(self, path: str):
        self._current_file = path
        self._canvas.update()
        self.file_selected.emit(path)


class _DropCanvas(QWidget):
    def __init__(self, zone: FileDropZone):
        super().__init__(zone)
        self._z = zone

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        z    = self._z
        W, H = self.width(), self.height()
        R    = 16
        pad  = 3
        rect = QRectF(pad, pad, W - pad * 2, H - pad * 2)

        # glass fill
        if z._drag_over:
            fill_a, border_a = 30, 95
        elif z._hovering:
            fill_a, border_a = 150, 60
        else:
            fill_a, border_a = 120, 20
        p.setBrush(_brush(C.GLASS, fill_a))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(rect, R, R)

        # dashed hairline border
        if z._current_file:   bc = C.GREEN
        elif z._drag_over:    bc = C.BLUE
        elif z._hovering:     bc = C.BLUE
        else:                 bc = C.WHITE
        pen = QPen(_pen(bc, 1.0, border_a))
        pen.setStyle(Qt.PenStyle.DashLine)
        pen.setDashOffset(z._dash_offset)
        p.setPen(pen); p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(rect, R, R)

        if z._current_file:   self._paint_file(p, W, H)
        elif z._drag_over:    self._paint_drag_over(p, W, H)
        else:                 self._paint_idle(p, W, H, z._hovering)

    def _paint_idle(self, p, W, H, hover):
        cx, cy = W / 2, H / 2 - 4
        col = C.PRI if hover else C.MUTED
        pm = icon_pm("upload", col, 20)
        p.drawPixmap(int(cx - 10), int(cy - 24), pm)

        p.setFont(_font(9, QFont.Weight.DemiBold))
        p.setPen(_pen(C.TEXT if hover else C.SECONDARY, 1))
        p.drawText(QRectF(0, cy + 4, W, 14), Qt.AlignmentFlag.AlignCenter,
                   "Drop file or click to browse")
        p.setFont(_font(8))
        p.setPen(_pen(C.MUTED, 1))
        p.drawText(QRectF(0, cy + 22, W, 12), Qt.AlignmentFlag.AlignCenter,
                   "Images · Video · Audio · PDF · Docs · Code")

    def _paint_drag_over(self, p, W, H):
        cx, cy = W / 2, H / 2
        pm = icon_pm("upload", C.BLUE, 26)
        p.drawPixmap(int(cx - 13), int(cy - 40), pm)
        p.setFont(_font(12, QFont.Weight.Bold))
        p.setPen(_pen(C.BLUE, 1))
        p.drawText(QRectF(0, cy - 6, W, 18), Qt.AlignmentFlag.AlignCenter, "DROP")
        p.setFont(_font(9))
        p.drawText(QRectF(0, cy + 16, W, 14), Qt.AlignmentFlag.AlignCenter,
                   "Release to load")

    def _paint_file(self, p, W, H):
        path = Path(self._z._current_file)
        cat  = _file_category(path)
        icon_name, icon_col = _FILE_ICONS.get(cat, _FILE_ICONS["unknown"])
        try:
            size_str = _fmt_size(path.stat().st_size)
        except OSError:
            size_str = "--"          # file vanished after selection — never crash in paint
        ext_str  = path.suffix.upper().lstrip(".") or "FILE"

        pm = icon_pm(icon_name, icon_col, 22)
        p.drawPixmap(int(16), int((H - 22) / 2), pm)

        tx = 50
        tw = W - tx - 40

        p.setFont(_font(10, QFont.Weight.DemiBold))
        p.setPen(_pen(C.TEXT, 1))
        name = path.name if len(path.name) <= 26 else path.name[:23] + "..."
        p.drawText(QRectF(tx, H * 0.16, tw, 14),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, name)

        p.setFont(_font(8))
        p.setPen(_pen(C.MUTED, 1))
        p.drawText(QRectF(tx, H * 0.16 + 17, tw, 12),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   f"{ext_str}  ·  {size_str}")

        # remove button
        xpm = icon_pm("x", C.MUTED, 12)
        p.drawPixmap(int(W - 26), int((H - 12) / 2), xpm)

    def mousePressEvent(self, e):
        z = self._z
        if z._current_file and e.pos().x() > self.width() - 34:
            z.clear_file()
        else:
            z.mousePressEvent(e)


# ─────────────────────────────────────────────────────────────────────────────
#  Header widgets — brand logo, online pill, floating stat cards
# ─────────────────────────────────────────────────────────────────────────────

class _BrandLogo(QWidget):
    _SIZE = 40

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(self._SIZE, self._SIZE)
        try:
            from core.branding import logo_pixmap
            self._logo = logo_pixmap(self._SIZE * 2)   # 2x for crisp HiDPI
        except Exception:
            self._logo = None

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._logo is not None:
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            path = QPainterPath()
            path.addRoundedRect(QRectF(0, 0, self._SIZE, self._SIZE), 10, 10)
            p.setClipPath(path)
            p.drawPixmap(self.rect(), self._logo)
            return
        r = QRectF(0.5, 0.5, 31, 31)
        g = _linear(0, 0, 31, 31,
                    [(0.0, qcol(C.BLUE, 60)), (1.0, qcol(C.GREEN, 36))])
        p.setBrush(QBrush(g))
        p.setPen(_pen(C.WHITE, 1.0, 26))
        p.drawRoundedRect(r, 9, 9)
        pm = icon_pm("sparkles", C.WHITE, 17)
        p.drawPixmap(int((32 - 17) / 2), int((32 - 17) / 2), pm)


class _StatusPill(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(20)
        # width depends only on the fixed "ONLINE" label — compute once here
        # instead of mutating geometry inside paintEvent
        fm = QFontMetrics(_font(8, QFont.Weight.DemiBold))
        self._tw = fm.horizontalAdvance("ONLINE")
        self.setFixedWidth(int(self._tw) + 24)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = self.width()
        tw = self._tw
        r = QRectF(0.5, 0.5, w - 1, 19)

        p.setBrush(_brush(C.GREEN, 12))
        p.setPen(_pen(C.GREEN, 1.0, 60))
        p.drawRoundedRect(r, 10, 10)

        dot_r = 2.6
        p.setBrush(_brush(C.GREEN, 230))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(10, 10), dot_r, dot_r)

        p.setPen(_pen(C.GREEN, 1))
        p.setFont(_font(8, QFont.Weight.DemiBold))
        p.drawText(QRectF(16, 0, tw, 20),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, "ONLINE")


class _HeaderCard(QWidget):
    def __init__(self, icon: str, label: str, value: str, parent=None):
        super().__init__(parent)
        self._icon = icon
        self._label = label.upper()
        self._value = value
        self._hover = False
        self._hover_amt = 0.0
        self.setFixedHeight(54)   # identical card heights — optical centre in header
        self._hover_tmr = QTimer(self)
        self._hover_tmr.setInterval(16)
        self._hover_tmr.timeout.connect(self._hover_tick)

    def set_value(self, value: str):
        if self._value != value:
            self._value = value
            self.update()

    def _hover_tick(self):
        target = 1.0 if self._hover else 0.0
        d = target - self._hover_amt
        if abs(d) < 0.02:
            self._hover_amt = target
            self._hover_tmr.stop()
        else:
            self._hover_amt += d * 0.28
        self.update()

    def enterEvent(self, e):
        self._hover = True
        self._hover_tmr.start()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self._hover_tmr.start()
        super().leaveEvent(e)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()
        R = 16

        _paint_glass(p, QRectF(0.5, 0.5, W - 1, H - 1), R,
                     fill=C.GLASS, fill_a=130, border_a=24)
        if self._hover_amt > 0.01:
            ha = self._hover_amt
            p.setBrush(QBrush(qcol(C.BLUE, int(8 * ha))))
            p.setPen(_pen(C.BLUE, 1.0, int(30 * ha)))
            p.drawRoundedRect(QRectF(0.5, 0.5, W - 1, H - 1), R, R)

        pad = 12
        # icon
        pm = icon_pm(self._icon, C.BLUE, 15)
        p.drawPixmap(pad, 9, pm)

        # value (large)
        p.setPen(_pen(C.TEXT, 1))
        p.setFont(_font(12, QFont.Weight.Bold))
        p.drawText(QRectF(pad, 25, W - pad * 2, 16),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   self._value)

        # label (small)
        p.setPen(_pen(C.MUTED, 1))
        p.setFont(_font(7, QFont.Weight.DemiBold))
        p.drawText(QRectF(pad, 40, W - pad * 2, 11),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   self._label)


# ─────────────────────────────────────────────────────────────────────────────
#  Setup overlay
# ─────────────────────────────────────────────────────────────────────────────

class SetupOverlay(QWidget):
    done = pyqtSignal(str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            SetupOverlay {{
                background: rgba(10, 11, 13, 240);
                border: 1px solid rgba(255, 255, 255, 0.08);
                border-radius: 22px;
            }}
        """)
        _add_glass_shadow(self, blur=40, alpha=160)

        detected = {"darwin": "mac", "windows": "windows"}.get(
            _OS.lower(), "linux"
        )
        self._sel_os = detected

        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 24, 32, 24)
        layout.setSpacing(10)

        def _lbl(txt, font_size=9, bold=False, color=C.PRI,
                 align=Qt.AlignmentFlag.AlignCenter):
            w = QLabel(txt)
            w.setAlignment(align)
            w.setFont(_font(font_size, QFont.Weight.Bold if bold else QFont.Weight.Normal))
            w.setStyleSheet(f"color: {color}; background: transparent;")
            return w

        layout.addWidget(_lbl("INITIALISATION REQUIRED", 13, True))
        layout.addWidget(_lbl("Configure I.R.A. before first boot.", 9, color=C.PRI_DIM))
        layout.addSpacing(6)

        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {C.BORDER};"); layout.addWidget(sep)
        layout.addSpacing(4)

        layout.addWidget(_lbl("GEMINI API KEY", 8, color=C.TEXT_DIM,
                               align=Qt.AlignmentFlag.AlignLeft))
        self._key_input = QLineEdit()
        self._key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self._key_input.setPlaceholderText("AIza…")
        self._key_input.setFont(_font(11))
        self._key_input.setFixedHeight(38)
        self._key_input.setStyleSheet(f"""
            QLineEdit {{
                background: rgba(16, 18, 20, 0.8);
                color: {C.TEXT};
                border: 1px solid rgba(255, 255, 255, 0.08);
                border-radius: 12px;
                padding: 4px 14px;
            }}
            QLineEdit:focus {{ border: 1px solid rgba({C.BLUE_RGB}, 0.45); }}
        """)
        layout.addWidget(self._key_input)
        layout.addSpacing(12)

        sep2 = QFrame(); sep2.setFrameShape(QFrame.Shape.HLine)
        sep2.setStyleSheet(f"color: {C.BORDER};"); layout.addWidget(sep2)
        layout.addSpacing(4)

        layout.addWidget(_lbl("OPERATING SYSTEM", 8, color=C.TEXT_DIM,
                               align=Qt.AlignmentFlag.AlignLeft))
        det_name = {"windows": "Windows", "mac": "macOS", "linux": "Linux"}[detected]
        layout.addWidget(_lbl(f"Auto-detected: {det_name}", 8, color=C.ACC2,
                               align=Qt.AlignmentFlag.AlignLeft))

        os_row = QHBoxLayout(); os_row.setSpacing(6)
        self._os_btns: dict[str, QPushButton] = {}
        for key, label in [("windows","Windows"),("mac","macOS"),("linux","Linux")]:
            btn = QPushButton(label)
            btn.setFont(_font(9, QFont.Weight.Bold))
            btn.setFixedHeight(34)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _, k=key: self._sel(k))
            os_row.addWidget(btn)
            self._os_btns[key] = btn
        layout.addLayout(os_row)
        self._sel(detected)
        layout.addSpacing(12)

        init_btn = QPushButton("INITIALISE SYSTEMS")
        init_btn.setFont(_font(9, QFont.Weight.DemiBold))
        init_btn.setFixedHeight(38)
        init_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        init_btn.setStyleSheet(f"""
            QPushButton {{
                background: rgba({C.BLUE_RGB}, 0.07);
                color: {C.PRI};
                border: 1px solid rgba({C.BLUE_RGB}, 0.16);
                border-radius: 12px;
                letter-spacing: 0.6px;
            }}
            QPushButton:hover {{
                background: rgba({C.BLUE_RGB}, 0.11);
                border: 1px solid rgba({C.BLUE_RGB}, 0.30);
            }}
        """)
        init_btn.clicked.connect(self._submit)
        layout.addWidget(init_btn)

    def _sel(self, key: str):
        self._sel_os = key
        pal = {"windows":(C.PRI,f"rgba({C.BLUE_RGB},0.15)"),
               "mac":(C.SEC,f"rgba({C.GREEN_RGB},0.15)"),
               "linux":(C.SEC,f"rgba({C.GREEN_RGB},0.15)")}
        for k, btn in self._os_btns.items():
            if k == key:
                fg, bg = pal[k]
                btn.setStyleSheet(f"""
                    QPushButton {{
                        background: {bg}; color: {fg};
                        border: 1px solid {fg}; border-radius: 9px; font-weight: bold;
                    }}
                """)
            else:
                btn.setStyleSheet(f"""
                    QPushButton {{
                        background: rgba(16, 18, 20, 0.5);
                        color: {C.TEXT_DIM};
                        border: 1px solid rgba(255, 255, 255, 0.06);
                        border-radius: 9px;
                    }}
                    QPushButton:hover {{ color: {C.TEXT_MED}; border: 1px solid rgba({C.BLUE_RGB}, 0.2); }}
                """)

    def _submit(self):
        key = self._key_input.text().strip()
        if not key:
            self._key_input.setStyleSheet(
                self._key_input.styleSheet() +
                f" QLineEdit {{ border: 1px solid {C.RED}; }}"
            )
            return
        self.done.emit(key, self._sel_os)


# ─────────────────────────────────────────────────────────────────────────────
#  Remote-key overlay
# ─────────────────────────────────────────────────────────────────────────────

class RemoteKeyOverlay(QWidget):
    closed = pyqtSignal()

    _OW, _OH = 400, 468

    def __init__(self, url: str, key: str, auto_login_url: str = "",
                 manual_url: str = "", expiry_secs: int = 600, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            RemoteKeyOverlay {{
                background: rgba(10, 11, 13, 240);
                border: 1px solid rgba(255, 255, 255, 0.08);
                border-radius: 22px;
            }}
        """)
        _add_glass_shadow(self, blur=40, alpha=160)
        self._expiry          = time.time() + expiry_secs
        self._on_new_key      = None
        self._auto_login_url  = auto_login_url
        self._manual_url      = manual_url or url

        lay = QVBoxLayout(self)
        lay.setContentsMargins(26, 18, 26, 18)
        lay.setSpacing(6)

        def _lbl(txt, fs=9, bold=False, color=C.PRI,
                 align=Qt.AlignmentFlag.AlignCenter):
            w = QLabel(txt)
            w.setAlignment(align)
            w.setFont(_font(fs, QFont.Weight.Bold if bold else QFont.Weight.Normal))
            w.setStyleSheet(f"color: {color}; background: transparent;")
            w.setWordWrap(True)
            return w

        lay.addWidget(_lbl("REMOTE ACCESS", 12, True))
        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {C.BORDER}; margin: 1px 0;")
        lay.addWidget(sep)

        self._qr_label = QLabel()
        self._qr_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._qr_label.setFixedSize(178, 178)
        self._qr_label.setStyleSheet(
            "background: white; border-radius: 12px; padding: 4px;"
        )
        qr_row = QHBoxLayout()
        qr_row.addStretch()
        qr_row.addWidget(self._qr_label)
        qr_row.addStretch()
        lay.addLayout(qr_row)

        self._update_qr(auto_login_url)

        lay.addWidget(_lbl("Scan with phone camera to connect instantly", 8, color=C.TEXT_DIM))

        sep2 = QFrame(); sep2.setFrameShape(QFrame.Shape.HLine)
        sep2.setStyleSheet(f"color: {C.BORDER}; margin: 1px 0;")
        lay.addWidget(sep2)

        lay.addWidget(_lbl("Or enter manually:", 7, color=C.TEXT_DIM,
                           align=Qt.AlignmentFlag.AlignLeft))

        self._url_lbl = QLabel(self._manual_url)
        self._url_lbl.setFont(QFont("Courier New", 8))
        self._url_lbl.setStyleSheet(f"color: {C.PRI_DIM}; background: transparent;")
        self._url_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._url_lbl.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self._url_lbl)

        self._key_lbl = QLabel(key)
        self._key_lbl.setFont(_font(28, QFont.Weight.Bold))
        self._key_lbl.setStyleSheet(f"""
            color: {C.PRI};
            background: rgba(16, 18, 20, 0.5);
            border: 1px solid rgba({C.BLUE_RGB}, 0.14);
            border-radius: 14px;
            padding: 6px 4px;
        """)
        self._key_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self._key_lbl)

        self._timer_lbl = QLabel()
        self._timer_lbl.setFont(_font(8))
        self._timer_lbl.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent;")
        self._timer_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self._timer_lbl)

        btn_row = QHBoxLayout(); btn_row.setSpacing(8)
        new_btn = QPushButton("NEW KEY")
        new_btn.setFixedHeight(30)
        new_btn.setFont(_font(7, QFont.Weight.DemiBold))
        new_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        new_btn.setStyleSheet(f"""
            QPushButton {{
                background: rgba(16, 18, 20, 0.5);
                color: {C.PRI};
                border: 1px solid rgba(255, 255, 255, 0.06);
                border-radius: 9px;
                letter-spacing: 0.6px;
            }}
            QPushButton:hover {{
                background: rgba({C.BLUE_RGB}, 0.07);
                border: 1px solid rgba({C.BLUE_RGB}, 0.18);
            }}
        """)
        new_btn.clicked.connect(self._refresh_key)
        btn_row.addWidget(new_btn)

        close_btn = QPushButton("DISMISS")
        close_btn.setFixedHeight(30)
        close_btn.setFont(_font(7, QFont.Weight.DemiBold))
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setStyleSheet(f"""
            QPushButton {{
                background: transparent; color: {C.TEXT_MED};
                border: 1px solid rgba(255, 255, 255, 0.06); border-radius: 9px;
            }}
            QPushButton:hover {{ color: {C.TEXT}; border: 1px solid rgba({C.BLUE_RGB}, 0.14); }}
        """)
        close_btn.clicked.connect(self._do_close)
        btn_row.addWidget(close_btn)
        lay.addLayout(btn_row)

        self._ctimer = QTimer(self)
        self._ctimer.timeout.connect(self._tick)
        self._ctimer.start(1000)
        self._tick()

    def set_new_key_callback(self, fn) -> None:
        self._on_new_key = fn

    def _update_qr(self, url: str) -> None:
        if not url:
            self._qr_label.setText("—")
            return
        try:
            import qrcode as _qrmod
            from io import BytesIO
            qr = _qrmod.QRCode(
                box_size=5, border=2,
                error_correction=_qrmod.constants.ERROR_CORRECT_M,
            )
            qr.add_data(url)
            qr.make(fit=True)
            img = qr.make_image(fill_color="black", back_color="white")
            buf = BytesIO()
            img.save(buf, format="PNG")
            px = QPixmap()
            px.loadFromData(buf.getvalue())
            self._qr_label.setPixmap(
                px.scaled(172, 172,
                          Qt.AspectRatioMode.KeepAspectRatio,
                          Qt.TransformationMode.SmoothTransformation)
            )
        except ImportError:
            self._qr_label.setText("pip install\nqrcode[pil]")
            self._qr_label.setFont(QFont("Courier New", 8))
            self._qr_label.setStyleSheet(
                "color: #888; background: white; border-radius: 12px; padding: 4px;"
            )
        except Exception:
            self._qr_label.setText(url[:28])
            self._qr_label.setFont(QFont("Courier New", 7))
            self._qr_label.setStyleSheet(
                f"color: {C.PRI}; background: white; border-radius: 12px; padding: 4px;"
            )

    def _tick(self):
        remaining = max(0, int(self._expiry - time.time()))
        m, s = divmod(remaining, 60)
        self._timer_lbl.setText(f"Key expires in  {m:02d}:{s:02d}")
        if remaining == 0:
            self._do_close()

    def mark_connected(self) -> None:
        self._ctimer.stop()
        self._key_lbl.setText("CONNECTED")
        self._key_lbl.setStyleSheet(f"""
            color: {C.GREEN};
            background: rgba({C.GREEN_RGB}, 0.08);
            border: 1px solid rgba({C.GREEN_RGB}, 0.40);
            border-radius: 9px;
            padding: 6px 4px;
            letter-spacing: 4px;
        """)
        self._qr_label.setText("✓")
        self._qr_label.setFont(QFont("Courier New", 54, QFont.Weight.Bold))
        self._qr_label.setStyleSheet(
            f"color: {C.GREEN}; background: #00140A; border-radius: 12px;"
        )
        self._timer_lbl.setText("Phone connected — IRA ready")
        self._timer_lbl.setStyleSheet(f"color: {C.GREEN}; background: transparent;")

    def _refresh_key(self):
        if self._on_new_key:
            result = self._on_new_key()
            if result:
                url    = result[0]
                key    = result[1]
                auto   = result[2] if len(result) >= 3 else ""
                manual = result[3] if len(result) >= 4 else url
                self._manual_url     = manual or url
                self._url_lbl.setText(self._manual_url)
                self._key_lbl.setText(key)
                self._auto_login_url = auto
                self._update_qr(auto or url)
                self._expiry = time.time() + 600
                self._key_lbl.setStyleSheet(f"""
                    color: {C.ACC};
                    background: rgba(16, 18, 20, 0.5);
                    border: 1px solid rgba({C.BLUE_RGB}, 0.16);
                    border-radius: 14px;
                    padding: 6px 4px;
                """)
                self._timer_lbl.setStyleSheet(
                    f"color: {C.TEXT_MED}; background: transparent;"
                )
                self._ctimer.start(1000)
                self._tick()

    def _do_close(self):
        self._ctimer.stop()
        self.hide()
        self.closed.emit()


# ─────────────────────────────────────────────────────────────────────────────
#  Settings overlay — premium glass settings dialog
# ─────────────────────────────────────────────────────────────────────────────

# ─────────────────────────────────────────────────────────────────────────────
#  Smart-home overlay (Brahma Echo port — premium device-control page)
# ─────────────────────────────────────────────────────────────────────────────

class SmartHomeOverlay(QWidget):
    closed = pyqtSignal()

    _OW, _OH = 980, 640

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            SmartHomeOverlay {{
                background: rgba(10, 11, 13, 242);
                border: 1px solid rgba(255, 255, 255, 0.08);
                border-radius: 22px;
            }}
        """)
        _add_glass_shadow(self, blur=40, alpha=160)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(0)
        from smart_home_page import SmartHomePage
        self._page = SmartHomePage()
        lay.addWidget(self._page, 1)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self._do_close()
        else:
            super().keyPressEvent(event)

    def _do_close(self):
        self.closed.emit()
        self.close()


class HandControlOverlay(QWidget):
    """Full-window IRA Hand Control — embeds the barehands air-board stage.

    The stage (hand-tracked 3D notes/3D-models board) is served by the external
    barehands server; IRA brands it (ring = IRA) and points its orbs at the
    active user's per-user folder. We render it inside a QWebEngineView so it
    is a true in-app panel (Approach A). barehands code is NOT copied into IRA.
    """

    closed = pyqtSignal()

    def __init__(self, user: str, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            HandControlOverlay {{
                background: rgba(8, 9, 11, 246);
                border: 1px solid rgba(255, 255, 255, 0.08);
                border-radius: 22px;
            }}
        """)
        _add_glass_shadow(self, blur=44, alpha=170)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)

        # ── Header (IRA brand, status, close) ──
        hdr = QHBoxLayout()
        hdr.setSpacing(10)
        chip = QLabel()
        chip.setPixmap(icon_pm("hand-control", C.PRI, 18))
        hdr.addWidget(chip)
        t = QLabel("HAND CONTROL")
        t.setFont(_font(12, QFont.Weight.Bold))
        t.setStyleSheet(f"color: {C.TEXT}; background: transparent; letter-spacing: 1.5px;")
        hdr.addWidget(t)
        s = QLabel(f"Air-board for {user} — allow camera, then use your hands")
        s.setFont(_font(9))
        s.setStyleSheet(f"color: {C.PRI_DIM}; background: transparent;")
        hdr.addWidget(s)
        hdr.addStretch()
        self._status = QLabel("connecting…")
        self._status.setFont(_font(8, QFont.Weight.DemiBold))
        self._status.setStyleSheet(f"color: {C.MUTED}; background: transparent;")
        hdr.addWidget(self._status)
        x_btn = _IconButton("", "x", color=C.TEXT_MED, fixed_h=26, square=True)
        x_btn.clicked.connect(self._do_close)
        hdr.addWidget(x_btn)
        lay.addLayout(hdr)

        # ── Web view (the barehands stage) ──
        self._view = QWebEngineView()
        self._view.setStyleSheet("border-radius: 16px; background: #050505;")
        self._view.page().loadFinished.connect(self._on_load)
        lay.addWidget(self._view, stretch=1)

        self._user = user
        self._bridge = HandControlBridge()
        self._load_stage()

    def _load_stage(self):
        from PyQt6.QtCore import QUrl
        if not self._bridge.write_config(self._user):
            self._status.setText("barehands not found at D:/barehands")
            self._status.setStyleSheet(f"color: {C.ERROR}; background: transparent;")
            return
        self._bridge.start_server()
        self._bridge.set_state("idle")
        self._view.setUrl(QUrl(self._bridge.server_url("stage")))

    def _on_load(self, ok: bool):
        if ok:
            self._status.setText("live — camera ready")
            self._status.setStyleSheet(f"color: {C.GREEN}; background: transparent;")
            self._bridge.set_state("listening")
        else:
            self._status.setText("stage failed to load")
            self._status.setStyleSheet(f"color: {C.ERROR}; background: transparent;")

    def set_ring_state(self, state: str):
        """Let IRA drive the ring (its face on the board)."""
        self._bridge.set_state(state)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self._do_close()
        else:
            super().keyPressEvent(event)

    def _do_close(self):
        self._bridge.set_state("idle")
        self.closed.emit()
        self.close()


class _NavButton(QPushButton):
    """Checkable nav item for the Settings rail — custom-painted icon + label."""

    def __init__(self, icon: str, text: str, parent=None):
        super().__init__(text, parent)
        self._icon = icon
        self._active = False
        self._hover = False
        self._hover_amt = 0.0
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setFixedHeight(38)
        self._tmr = QTimer(self)
        self._tmr.setInterval(16)
        self._tmr.timeout.connect(self._tick)

    def set_active(self, v: bool):
        self._active = bool(v)
        self.setChecked(v)
        self.update()

    def _tick(self):
        target = 1.0 if self._hover else 0.0
        d = target - self._hover_amt
        if abs(d) < 0.02:
            self._hover_amt = target
            self._tmr.stop()
        else:
            self._hover_amt += d * 0.28
        self.update()

    def enterEvent(self, e):
        self._hover = True
        self._tmr.start()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self._tmr.start()
        super().leaveEvent(e)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()
        ha = self._hover_amt

        if self._active:
            p.setBrush(_brush(C.PRI, 26))
            p.setPen(_pen(C.PRI, 1.0, 80))
            p.drawRoundedRect(QRectF(0.5, 0.5, W - 1, H - 1), 11, 11)
        elif ha > 0.01:
            p.setBrush(_brush(C.WHITE, int(9 * ha)))
            p.setPen(_pen(C.WHITE, 1.0, int(20 * ha)))
            p.drawRoundedRect(QRectF(0.5, 0.5, W - 1, H - 1), 11, 11)

        col = C.PRI if self._active else (C.TEXT_MED if ha > 0.01 else C.TEXT_DIM)
        pm = icon_pm(self._icon, col, 15)
        p.drawPixmap(14, int((H - 15) / 2), pm)

        p.setPen(_pen(col, 1))
        p.setFont(_font(T.SMALL, QFont.Weight.DemiBold if self._active else QFont.Weight.Normal))
        p.drawText(QRectF(40, 0, W - 44, H),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   self.text())


class _SecretEdit(QLineEdit):
    """Password field with an inline reveal toggle (eye / eye-off)."""

    def __init__(self, value="", placeholder="", parent=None):
        super().__init__(value, parent)
        self.setEchoMode(QLineEdit.EchoMode.Password)
        self.setFont(_font(10))
        self.setFixedHeight(34)
        self.setPlaceholderText(placeholder)
        self.setStyleSheet(
            SettingsOverlay._INPUT_QSS + " QLineEdit { padding-right: 34px; }"
        )
        self._visible = False
        self._toggle = _IconButton("", "eye", color=C.TEXT_DIM, fixed_h=22, square=True)
        self._toggle.setParent(self)
        self._toggle.clicked.connect(self._reveal)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        s = 22
        self._toggle.setGeometry(self.width() - s - 8, (self.height() - s) // 2, s, s)

    def _reveal(self):
        self._visible = not self._visible
        self.setEchoMode(QLineEdit.EchoMode.Normal
                         if self._visible else QLineEdit.EchoMode.Password)
        self._toggle._icon = "eye-off" if self._visible else "eye"
        self._toggle.update()


class _Dim(QWidget):
    """Full-window scrim behind the settings dialog — click to dismiss."""
    closed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet("background: rgba(4, 5, 6, 172);")

    def mousePressEvent(self, _):
        self.closed.emit()


class ClipboardPanel(QWidget):
    """Floating panel shown when text is copied — one-click JARVIS actions."""

    action_requested = pyqtSignal(str)
    _W, _H = 330, 118

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            ClipboardPanel {{
                background: rgba(0, 8, 14, 248);
                border: 1px solid {C.BORDER_B};
                border-radius: 8px;
            }}
        """)
        self.setFixedSize(self._W, self._H)
        self._clip_text = ""

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 9)
        lay.setSpacing(5)

        hdr = QHBoxLayout(); hdr.setSpacing(6)
        icon_lbl = QLabel("CLIPBOARD DETECTED")
        icon_lbl.setFont(_font(7, QFont.Weight.Bold))
        icon_lbl.setStyleSheet(f"color: {C.ACC2}; background: transparent; letter-spacing: 1px;")
        hdr.addWidget(icon_lbl); hdr.addStretch()
        x_btn = _IconButton("", "x", color=C.TEXT_DIM, fixed_h=18, square=True)
        x_btn.clicked.connect(self.hide)
        hdr.addWidget(x_btn)
        lay.addLayout(hdr)

        self._preview = QLabel()
        self._preview.setFont(_font(8))
        self._preview.setStyleSheet(
            f"color: {C.TEXT}; background: {C.PANEL2}; border: 1px solid {C.BORDER};"
            f" border-radius: 4px; padding: 5px 8px;"
        )
        self._preview.setFixedHeight(30)
        lay.addWidget(self._preview)

        btn_row = QHBoxLayout(); btn_row.setSpacing(5)
        _bs = (f"QPushButton {{ background: {C.PANEL2}; color: {C.TEXT_MED}; "
               f"border: 1px solid {C.BORDER}; border-radius: 3px; }}"
               f"QPushButton:hover {{ color: {C.PRI}; border-color: {C.BORDER_B}; }}")
        for label, cmd_fmt in [
            ("TRANSLATE", "Translate this text to English: {text}"),
            ("SUMMARISE", "Summarise this: {text}"),
            ("EXPLAIN",   "Explain this: {text}"),
            ("FIX",       "Fix grammar and spelling: {text}"),
        ]:
            b = QPushButton(label)
            b.setFixedHeight(24)
            b.setFont(_font(7, QFont.Weight.Bold))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(_bs)
            b.clicked.connect(lambda _, c=cmd_fmt: self._trigger(c))
            btn_row.addWidget(b)
        lay.addLayout(btn_row)

        self._dismiss_timer = QTimer(self)
        self._dismiss_timer.setSingleShot(True)
        self._dismiss_timer.timeout.connect(self.hide)
        self.hide()

    def _trigger(self, cmd_fmt: str):
        if self._clip_text:
            self.action_requested.emit(cmd_fmt.format(text=self._clip_text[:800]))
        self.hide()

    def show_clipboard(self, text: str):
        self._clip_text = text
        preview = text[:58].replace("\n", " ")
        if len(text) > 58:
            preview += "…"
        self._preview.setText(f'"{preview}"')
        self.show(); self.raise_()
        self._dismiss_timer.start(8000)


class SettingsOverlay(QWidget):
    """Modal settings dialog — the one place for IRA's configuration:
    Gemini, xKiro, appearance, performance, profile, rules, audio, remote."""
    closed = pyqtSignal()
    remoteRequested = pyqtSignal()
    _socialStatus = pyqtSignal(str, bool)   # (text, ok) from the YouTube sign-in thread
    _testDone = pyqtSignal(str, bool, str)       # (which, ok, message) from worker threads
    _modelsDone = pyqtSignal(str, list, str)     # (which, models, error)
    autostart_check = None      # callable: () -> bool (set by MainWindow)
    autostart_requested = None  # callable: () -> bool
    reset_onboarding_requested = None  # callable: () -> None
    performance_changed = None  # callable: (quality, fps, ambient_glow) -> None

    _OW, _OH = 820, 600

    _GEMINI_MODELS = [
        "gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.5-pro",
    ]
    _XKIRO_DEFAULT_MODEL = "cohere/command-a"
    _MAX_BACKUP_KEYS = 4

    # (label, hex) swatches offered for each accent
    _ACCENT_PRESETS = [
        ("Cyan", "#00AFFF"), ("Violet", "#8B5CF6"), ("Magenta", "#E040FB"),
        ("Amber", "#FFB300"), ("Coral", "#FF5A5F"), ("Ice", "#9AD8FF"),
    ]
    _ACCENT2_PRESETS = [
        ("Mint", "#00FF88"), ("Teal", "#14E0C8"), ("Lime", "#B6FF3B"),
        ("Gold", "#FFD54A"), ("Rose", "#FF7AB6"), ("Sky", "#4FC3F7"),
    ]
    _QUALITY = [("low", "Low — 450 particles (lightest)"),
                ("balanced", "Balanced — 900 particles"),
                ("high", "High — 1400 particles")]
    _FPS = [("saver", "Battery saver — 10 / 20 fps"),
            ("balanced", "Balanced — 15 / 30 fps"),
            ("smooth", "Smooth — 30 / 60 fps")]
    _ENGINES = [("gemini", "Gemini voice — most natural (cloud)"),
                ("kokoro", "Kokoro — local, starts fastest"),
                ("edgetts", "Edge voice — online, free")]
    _VOICE_WAIT = [(1.5, "1.5 s — switch to local voice sooner"),
                   (2.5, "2.5 s — balanced"),
                   (4.0, "4 s — wait longer for Gemini voice")]
    _MODES = [("cloud", "Cloud first — Gemini, then xKiro, then local"),
              ("local", "Local first — Ollama, then cloud")]

    _INPUT_QSS = f"""
        QLineEdit {{
            background: rgba(16, 18, 20, 0.82);
            color: {C.TEXT};
            border: 1px solid rgba(255, 255, 255, 0.08);
            border-radius: 10px;
            padding: 0 12px;
            selection-background-color: rgba({C.BLUE_RGB}, 0.35);
        }}
        QLineEdit:hover {{ border: 1px solid rgba(255, 255, 255, 0.14); }}
        QLineEdit:focus {{ border: 1px solid rgba({C.BLUE_RGB}, 0.45); }}
    """

    _TEXT_QSS = f"""
        QTextEdit {{
            background: rgba(16, 18, 20, 0.82);
            color: {C.TEXT};
            border: 1px solid rgba(255, 255, 255, 0.08);
            border-radius: 10px;
            padding: 7px 11px;
            selection-background-color: rgba({C.BLUE_RGB}, 0.35);
        }}
        QTextEdit:focus {{ border: 1px solid rgba({C.BLUE_RGB}, 0.45); }}
    """

    _COMBO_QSS = f"""
        QComboBox {{
            background: rgba(16, 18, 20, 0.82);
            color: {C.TEXT};
            border: 1px solid rgba(255, 255, 255, 0.08);
            border-radius: 10px;
            padding: 0 12px;
        }}
        QComboBox:focus {{ border: 1px solid rgba({C.BLUE_RGB}, 0.45); }}
        QComboBox:hover {{ border: 1px solid rgba(255, 255, 255, 0.14); }}
        QComboBox::drop-down {{ border: none; width: 30px; }}
        QComboBox::down-arrow {{
            image: url("{_CHEVRON_DOWN}");
            width: 12px; height: 12px;
            margin-right: 10px;
        }}
        QComboBox QAbstractItemView {{
            background: #13161B;
            color: {C.TEXT};
            border: 1px solid rgba(255, 255, 255, 0.10);
            border-radius: 10px;
            selection-background-color: rgba({C.BLUE_RGB}, 0.18);
            selection-color: {C.WHITE};
            outline: none;
        }}
    """

    _LANG_OPTIONS = [
        "English", "Hindi", "Telugu", "Tamil", "Malayalam", "Kannada",
        "Bengali", "Marathi", "Gujarati", "Punjabi", "Urdu", "Spanish",
        "French", "German", "Arabic", "Chinese",
    ]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            SettingsOverlay {{
                background: rgba(11, 12, 15, 246);
                border: 1px solid rgba(255, 255, 255, 0.09);
                border-radius: 22px;
            }}
        """)
        _add_glass_shadow(self, blur=48, alpha=170)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addLayout(self._build_header())
        root.addLayout(self._build_body(), stretch=1)
        root.addLayout(self._build_footer())

        QShortcut(QKeySequence("Escape"), self, activated=self._do_close)
        self._testDone.connect(self._on_test_done)
        self._modelsDone.connect(self._on_models_done)

    # ── construction ─────────────────────────────────────────────────────

    def _build_header(self) -> QHBoxLayout:
        h = QHBoxLayout()
        h.setContentsMargins(24, 18, 18, 10)
        h.setSpacing(12)

        brand = QHBoxLayout(); brand.setSpacing(10)
        chip = QLabel()
        chip.setFixedSize(32, 32)
        chip.setPixmap(icon_pm("settings", C.PRI, 17))
        chip.setStyleSheet(
            f"background: rgba({C.BLUE_RGB}, 0.10); border: 1px solid rgba({C.BLUE_RGB}, 0.22);"
            " border-radius: 10px;"
        )
        chip.setAlignment(Qt.AlignmentFlag.AlignCenter)
        brand.addWidget(chip)

        col = QVBoxLayout(); col.setSpacing(0)
        t = QLabel("SETTINGS")
        t.setFont(_font(13, QFont.Weight.Bold))
        t.setStyleSheet(f"color: {C.TEXT}; background: transparent; letter-spacing: 1.2px;")
        col.addWidget(t)
        s = QLabel("Configure IRA — AI keys, models, colours, performance & profile")
        s.setFont(_font(11))
        s.setStyleSheet(f"color: {C.MUTED}; background: transparent;")
        col.addWidget(s)
        brand.addLayout(col)
        h.addLayout(brand)
        h.addStretch(1)

        close = _IconButton("", "x", color=C.TEXT_DIM, fixed_h=28, square=True)
        close.clicked.connect(self._do_close)
        h.addWidget(close)
        return h

    def _build_body(self) -> QHBoxLayout:
        body = QHBoxLayout()
        body.setContentsMargins(18, 2, 18, 4)
        body.setSpacing(0)

        # Nav rail
        nav = QVBoxLayout()
        nav.setContentsMargins(4, 6, 14, 6)
        nav.setSpacing(4)
        self._nav_buttons = []
        for icon, label in [("sparkles", "Gemini"),
                            ("bot", "xKiro"),
                            ("palette", "Appearance"),
                            ("gauge", "Performance"),
                            ("user", "Profile"),
                            ("shield", "Rules"),
                            ("volume-2", "Audio"),
                            ("smartphone", "Remote"),
                            ("users", "Social")]:
            btn = _NavButton(icon, label)
            btn.setFixedWidth(150)
            btn.clicked.connect(lambda _, b=btn: self._switch(b))
            nav.addWidget(btn)
            self._nav_buttons.append(btn)
        nav.addStretch(1)
        body.addLayout(nav)

        sep = QFrame(); sep.setFrameShape(QFrame.Shape.VLine)
        sep.setStyleSheet(f"color: rgba(255, 255, 255, 0.06);")
        body.addWidget(sep)

        self._stack = QStackedWidget()
        self._stack.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._stack.setStyleSheet("QStackedWidget { background: transparent; }")
        self._build_gemini_page()
        self._build_xkiro_page()
        self._build_appearance_page()
        self._build_performance_page()
        self._build_profile_page()
        self._build_rules_page()
        self._build_audio_page()
        self._build_remote_page()
        self._build_social_page()
        body.addWidget(self._stack, stretch=1)

        self._nav_buttons[0].set_active(True)
        return body

    def _build_footer(self) -> QHBoxLayout:
        f = QHBoxLayout()
        f.setContentsMargins(24, 10, 24, 16)
        f.setSpacing(10)

        self._status = QLabel("")
        self._status.setFont(_font(11, QFont.Weight.DemiBold))
        self._status.setStyleSheet(f"color: {C.GREEN}; background: transparent;")
        f.addWidget(self._status)
        f.addStretch(1)

        discard = QPushButton("DISCARD")
        discard.setFixedHeight(32)
        discard.setFont(_font(10, QFont.Weight.DemiBold))
        discard.setCursor(Qt.CursorShape.PointingHandCursor)
        discard.setStyleSheet(f"""
            QPushButton {{
                background: transparent; color: {C.TEXT_MED};
                border: 1px solid rgba(255, 255, 255, 0.07); border-radius: 9px;
                letter-spacing: 0.6px; padding: 0 16px;
            }}
            QPushButton:hover {{ color: {C.TEXT}; border: 1px solid rgba({C.BLUE_RGB}, 0.16); }}
        """)
        discard.clicked.connect(self._do_close)
        f.addWidget(discard)

        save = QPushButton("SAVE CHANGES")
        save.setFixedHeight(32)
        save.setFont(_font(10, QFont.Weight.DemiBold))
        save.setCursor(Qt.CursorShape.PointingHandCursor)
        save.setStyleSheet(f"""
            QPushButton {{
                background: rgba({C.BLUE_RGB}, 0.10);
                color: {C.PRI};
                border: 1px solid rgba({C.BLUE_RGB}, 0.22); border-radius: 9px;
                letter-spacing: 0.6px; padding: 0 18px;
            }}
            QPushButton:hover {{
                background: rgba({C.BLUE_RGB}, 0.16);
                border: 1px solid rgba({C.BLUE_RGB}, 0.40);
            }}
        """)
        save.clicked.connect(self._save)
        f.addWidget(save)
        return f

    # ── field helpers ─────────────────────────────────────────────────────

    def _make_field(self, icon: str, title: str, subtitle: str = ""):
        box = QWidget()
        box.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(7)

        hdr = QHBoxLayout(); hdr.setSpacing(9)
        ic = QLabel()
        ic.setPixmap(icon_pm(icon, C.TEXT_DIM, 13))
        ic.setFixedSize(13, 13)
        hdr.addWidget(ic, 0, Qt.AlignmentFlag.AlignVCenter)

        col = QVBoxLayout(); col.setSpacing(1)
        t = QLabel(title)
        t.setFont(_font(11, QFont.Weight.DemiBold))
        t.setStyleSheet(f"color: {C.SECONDARY}; background: transparent; letter-spacing: 0.5px;")
        col.addWidget(t)
        if subtitle:
            s = QLabel(subtitle)
            s.setFont(_font(10))
            s.setWordWrap(True)
            s.setStyleSheet(f"color: {C.MUTED}; background: transparent;")
            col.addWidget(s)
        hdr.addLayout(col, 1)
        lay.addLayout(hdr)
        return box, lay

    def _line(self, value="", placeholder=""):
        ed = QLineEdit(value)
        ed.setFont(_font(12))
        ed.setFixedHeight(34)
        ed.setPlaceholderText(placeholder)
        ed.setStyleSheet(self._INPUT_QSS)
        return ed

    def _secret(self, value="", placeholder=""):
        return _SecretEdit(value, placeholder)

    def _textarea(self, value="", placeholder="", height=86):
        te = QTextEdit(value)
        te.setFont(_font(12))
        te.setFixedHeight(height)
        te.setPlaceholderText(placeholder)
        te.setStyleSheet(self._TEXT_QSS)
        return te

    def _combo(self, value="", items=None, editable=True):
        cb = QComboBox()
        cb.setFont(_font(12))
        cb.setFixedHeight(34)
        cb.setEditable(editable)
        cb.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        cb.addItems(items or self._LANG_OPTIONS)
        if value:
            idx = cb.findText(value, Qt.MatchFlag.MatchFixedString)
            if idx >= 0:
                cb.setCurrentIndex(idx)
            else:
                cb.setEditText(value)
        cb.setStyleSheet(self._COMBO_QSS)
        return cb

    def _page(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        scroll.viewport().setAutoFillBackground(False)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }"
                             + _SCROLLBAR_QSS)

        body = QWidget()
        body.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        body.setStyleSheet("background: transparent;")
        lay = QVBoxLayout(body)
        lay.setContentsMargins(24, 14, 24, 16)
        lay.setSpacing(14)
        scroll.setWidget(body)
        return scroll, lay

    def _page_title(self, title: str, subtitle: str):
        col = QVBoxLayout(); col.setSpacing(2)
        t = QLabel(title)
        t.setFont(_font(12, QFont.Weight.Bold))
        t.setStyleSheet(f"color: {C.TEXT}; background: transparent; letter-spacing: 0.8px;")
        col.addWidget(t)
        s = QLabel(subtitle)
        s.setFont(_font(11))
        s.setWordWrap(True)
        s.setStyleSheet(f"color: {C.MUTED}; background: transparent;")
        col.addWidget(s)
        return col

    # ── pages ─────────────────────────────────────────────────────────────

    # small styled buttons shared by the new pages
    def _ghost_btn(self, text: str, width: int = 0) -> QPushButton:
        b = QPushButton(text)
        b.setFixedHeight(34)
        if width:
            b.setFixedWidth(width)
        b.setFont(_font(10, QFont.Weight.DemiBold))
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setStyleSheet(f"""
            QPushButton {{
                background: rgba({C.BLUE_RGB}, 0.08); color: {C.PRI};
                border: 1px solid rgba({C.BLUE_RGB}, 0.22); border-radius: 10px;
                letter-spacing: 0.6px; padding: 0 12px;
            }}
            QPushButton:hover {{
                background: rgba({C.BLUE_RGB}, 0.16);
                border: 1px solid rgba({C.BLUE_RGB}, 0.42);
            }}
            QPushButton:disabled {{ color: {C.TEXT_DIM}; border-color: rgba(255,255,255,0.06); }}
        """)
        return b

    def _note(self, text: str = "") -> QLabel:
        lb = QLabel(text)
        lb.setFont(_font(10))
        lb.setWordWrap(True)
        lb.setStyleSheet(f"color: {C.MUTED}; background: transparent;")
        return lb

    def _set_note(self, lb: QLabel, ok: bool | None, text: str):
        col = C.MUTED if ok is None else (C.GREEN if ok else C.ERROR)
        lb.setText(text)
        lb.setStyleSheet(f"color: {col}; background: transparent;")

    def _choice(self, options, current) -> QComboBox:
        """Non-editable combo over (value, label) pairs; value in itemData."""
        cb = QComboBox()
        cb.setFont(_font(12))
        cb.setFixedHeight(34)
        cb.setStyleSheet(self._COMBO_QSS)
        for value, label in options:
            cb.addItem(label, value)
        self._select_data(cb, current)
        return cb

    @staticmethod
    def _select_data(cb: QComboBox, value):
        for i in range(cb.count()):
            d = cb.itemData(i)
            if d == value or (isinstance(d, float) and isinstance(value, (int, float))
                              and abs(d - float(value)) < 1e-6):
                cb.setCurrentIndex(i)
                return
        if value not in (None, ""):
            cb.addItem(f"{value} (current)", value)
            cb.setCurrentIndex(cb.count() - 1)

    def _row(self, *widgets, stretch_first=True) -> QHBoxLayout:
        r = QHBoxLayout(); r.setSpacing(8)
        for i, w in enumerate(widgets):
            r.addWidget(w, 1 if (i == 0 and stretch_first) else 0)
        return r

    # ── Gemini ────────────────────────────────────────────────────────────

    def _build_gemini_page(self):
        scroll, lay = self._page()
        self._stack.addWidget(scroll)
        lay.addLayout(self._page_title(
            "GEMINI",
            "Powers live voice, transcription and IRA's main brain. Keys stay on this PC."))

        box, bl = self._make_field("key", "API KEY", "From Google AI Studio — starts with 'AIza'")
        self._gem_key = self._secret(placeholder="AIza…")
        self._gem_test = self._ghost_btn("TEST KEY", 104)
        self._gem_test.clicked.connect(self._test_gemini)
        bl.addLayout(self._row(self._gem_key, self._gem_test))
        self._gem_note = self._note()
        bl.addWidget(self._gem_note)
        lay.addWidget(box)

        box, bl = self._make_field("chip", "MODEL",
                                   "Used for typed chat and tool calls. Pick one, or type any model id.")
        self._gem_model = self._combo(items=self._GEMINI_MODELS, editable=True)
        self._gem_model.lineEdit().setPlaceholderText("gemini-2.5-flash")
        self._gem_fetch = self._ghost_btn("LIST MODELS", 104)
        self._gem_fetch.setToolTip("Ask Google which models this key can use")
        self._gem_fetch.clicked.connect(self._fetch_gemini_models)
        bl.addLayout(self._row(self._gem_model, self._gem_fetch))
        lay.addWidget(box)

        box, bl = self._make_field(
            "shield", "BACKUP KEYS",
            "When the main key runs out of quota, IRA switches to the next backup key "
            "automatically instead of pausing Gemini.")
        self._backup_wrap = QVBoxLayout(); self._backup_wrap.setSpacing(6)
        bl.addLayout(self._backup_wrap)
        self._backup_rows: list[tuple[QWidget, _SecretEdit]] = []
        self._backup_add = self._ghost_btn("+ ADD BACKUP KEY")
        self._backup_add.clicked.connect(lambda: self._add_backup_row(""))
        add_row = QHBoxLayout(); add_row.addWidget(self._backup_add); add_row.addStretch(1)
        bl.addLayout(add_row)
        self._backup_note = self._note()
        bl.addWidget(self._backup_note)
        lay.addWidget(box)
        lay.addStretch(1)

    def _add_backup_row(self, value: str):
        if len(self._backup_rows) >= self._MAX_BACKUP_KEYS:
            return
        row = QWidget(); row.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        h = QHBoxLayout(row); h.setContentsMargins(0, 0, 0, 0); h.setSpacing(8)
        ed = self._secret(value, f"Backup key {len(self._backup_rows) + 1}")
        test = self._ghost_btn("TEST", 64)
        rm = _IconButton("", "x", color=C.TEXT_DIM, fixed_h=34, square=True)
        rm.setToolTip("Remove this backup key")
        h.addWidget(ed, 1); h.addWidget(test); h.addWidget(rm)
        entry = (row, ed)
        test.clicked.connect(lambda: self._test_backup(ed, test))
        rm.clicked.connect(lambda: self._remove_backup_row(entry))
        self._backup_rows.append(entry)
        self._backup_wrap.addWidget(row)
        self._backup_add.setEnabled(len(self._backup_rows) < self._MAX_BACKUP_KEYS)

    def _test_backup(self, ed: QLineEdit, button: QPushButton):
        from core.settings_store import test_gemini_key
        key = ed.text()
        self._run_test("backup", lambda: test_gemini_key(key, ""), button)

    def _remove_backup_row(self, entry):
        if entry in self._backup_rows:
            self._backup_rows.remove(entry)
            entry[0].setParent(None)
            entry[0].deleteLater()
        self._backup_add.setEnabled(True)

    # ── xKiro ─────────────────────────────────────────────────────────────

    def _build_xkiro_page(self):
        scroll, lay = self._page()
        self._stack.addWidget(scroll)
        lay.addLayout(self._page_title(
            "XKIRO",
            "Cloud fallback brain — answers with tools when Gemini is busy or out of quota."))

        box, bl = self._make_field("key", "API KEY", "From your xKiro account (xkiro.com)")
        self._xk_key = self._secret(placeholder="xk-…")
        self._xk_test = self._ghost_btn("TEST KEY", 104)
        self._xk_test.clicked.connect(self._test_xkiro)
        bl.addLayout(self._row(self._xk_key, self._xk_test))
        self._xk_note = self._note()
        bl.addWidget(self._xk_note)
        lay.addWidget(box)

        box, bl = self._make_field("chip", "MODEL",
                                   "Must be a tool-capable model id like 'cohere/command-a'.")
        self._xk_model = self._combo(items=[self._XKIRO_DEFAULT_MODEL], editable=True)
        self._xk_model.lineEdit().setPlaceholderText(self._XKIRO_DEFAULT_MODEL)
        self._xk_fetch = self._ghost_btn("LIST MODELS", 104)
        self._xk_fetch.clicked.connect(self._fetch_xkiro_models)
        bl.addLayout(self._row(self._xk_model, self._xk_fetch))
        lay.addWidget(box)
        lay.addStretch(1)

    # ── Appearance ────────────────────────────────────────────────────────

    def _build_appearance_page(self):
        scroll, lay = self._page()
        self._stack.addWidget(scroll)
        lay.addLayout(self._page_title(
            "APPEARANCE",
            "Colours of the HUD orb, buttons, highlights and glow. Applied the next time IRA starts."))

        self._accent_val = C.BLUE
        self._accent2_val = C.GREEN
        box, bl = self._make_field("palette", "PRIMARY ACCENT", "Buttons, highlights, AI chat and the orb's main colour")
        self._accent_swatches = self._swatch_row(bl, self._ACCENT_PRESETS, "accent")
        lay.addWidget(box)

        box, bl = self._make_field("palette", "SECONDARY ACCENT", "Speaking state, success messages and the orb's second colour")
        self._accent2_swatches = self._swatch_row(bl, self._ACCENT2_PRESETS, "accent2")
        lay.addWidget(box)

        box, bl = self._make_field("eye", "PREVIEW")
        self._preview = QLabel()
        self._preview.setFixedHeight(64)
        bl.addWidget(self._preview)
        reset = self._ghost_btn("RESET TO DEFAULT COLOURS")
        reset.clicked.connect(lambda: self._set_accents("#00AFFF", "#00FF88"))
        r = QHBoxLayout(); r.addWidget(reset); r.addStretch(1)
        bl.addLayout(r)
        lay.addWidget(box)
        lay.addStretch(1)
        self._refresh_swatches()

    def _swatch_row(self, layout, presets, which):
        row = QHBoxLayout(); row.setSpacing(8)
        buttons = []
        for name, hexv in presets:
            b = QPushButton()
            b.setFixedSize(34, 34)
            b.setToolTip(f"{name}  {hexv}")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setProperty("hex", hexv)
            b.clicked.connect(lambda _, h=hexv, w=which: self._pick_accent(w, h))
            row.addWidget(b)
            buttons.append(b)
        custom = self._ghost_btn("CUSTOM…")
        custom.clicked.connect(lambda _, w=which: self._custom_accent(w))
        row.addWidget(custom)
        hexlbl = QLabel()
        hexlbl.setFont(_font(11, QFont.Weight.DemiBold))
        row.addWidget(hexlbl)
        row.addStretch(1)
        layout.addLayout(row)
        return buttons, hexlbl

    def _pick_accent(self, which, hexv):
        if which == "accent":
            self._accent_val = hexv.upper()
        else:
            self._accent2_val = hexv.upper()
        self._refresh_swatches()

    def _custom_accent(self, which):
        cur = self._accent_val if which == "accent" else self._accent2_val
        col = QColorDialog.getColor(QColor(cur), self, "Pick a colour")
        if col.isValid():
            self._pick_accent(which, col.name())

    def _set_accents(self, a, a2):
        self._accent_val, self._accent2_val = a.upper(), a2.upper()
        self._refresh_swatches()

    def _refresh_swatches(self):
        for (buttons, lbl), cur in ((self._accent_swatches, self._accent_val),
                                    (self._accent2_swatches, self._accent2_val)):
            for b in buttons:
                h = b.property("hex")
                sel = h.upper() == cur.upper()
                b.setStyleSheet(
                    f"QPushButton {{ background: {h}; border-radius: 17px;"
                    f" border: {'3px solid #FFFFFF' if sel else '1px solid rgba(255,255,255,0.15)'}; }}"
                    f"QPushButton:hover {{ border: 2px solid rgba(255,255,255,0.7); }}")
            lbl.setText(cur.upper())
            lbl.setStyleSheet(f"color: {cur}; background: transparent; padding-left: 6px;")
        a, a2 = _hex_rgb(self._accent_val), _hex_rgb(self._accent2_val)
        self._preview.setStyleSheet(
            "border-radius: 12px; border: 1px solid rgba(255,255,255,0.08);"
            " background: qlineargradient(x1:0, y1:0, x2:1, y2:0,"
            f" stop:0 rgba({a[0]},{a[1]},{a[2]},0.35), stop:0.5 rgba(11,12,15,0.9),"
            f" stop:1 rgba({a2[0]},{a2[1]},{a2[2]},0.30));")
        self._preview.setText(
            f"<span style='color:{self._accent_val};font-weight:600'>● LISTENING</span>"
            f"&nbsp;&nbsp;&nbsp;<span style='color:{self._accent2_val};font-weight:600'>● SPEAKING</span>")
        self._preview.setAlignment(Qt.AlignmentFlag.AlignCenter)

    # ── Performance ───────────────────────────────────────────────────────

    def _build_performance_page(self):
        scroll, lay = self._page()
        self._stack.addWidget(scroll)
        lay.addLayout(self._page_title(
            "PERFORMANCE",
            "Trade visual detail and voice quality for speed. HUD changes apply as soon as you save."))

        box, bl = self._make_field("sparkles", "HUD ORB DETAIL", "Fewer particles = less CPU on slower PCs")
        self._perf_quality = self._choice(self._QUALITY, _THEME.get("hud_quality"))
        bl.addWidget(self._perf_quality)
        lay.addWidget(box)

        box, bl = self._make_field("activity", "HUD FRAME RATE", "Idle / while IRA speaks")
        self._perf_fps = self._choice(self._FPS, _THEME.get("hud_fps"))
        bl.addWidget(self._perf_fps)
        lay.addWidget(box)

        box, bl = self._make_field("sunrise", "BACKGROUND GLOW", "The coloured light behind the HUD")
        self._perf_glow = self._choice([(True, "On"), (False, "Off — flat black, lighter")],
                                       bool(_THEME.get("ambient_glow", True)))
        bl.addWidget(self._perf_glow)
        lay.addWidget(box)

        box, bl = self._make_field("server", "AI BRAIN ORDER",
                                   "Which brain answers first. Local needs Ollama running.")
        self._perf_mode = self._choice(self._MODES, "cloud")
        bl.addWidget(self._perf_mode)
        lay.addWidget(box)

        box, bl = self._make_field("speaker", "VOICE ENGINE", "How IRA's replies are spoken")
        self._perf_engine = self._choice(self._ENGINES, "gemini")
        bl.addWidget(self._perf_engine)
        lay.addWidget(box)

        box, bl = self._make_field("timer", "CLOUD VOICE WAIT",
                                   "How long to wait for Gemini voice before the local voice takes over")
        self._perf_wait = self._choice(self._VOICE_WAIT, 2.5)
        bl.addWidget(self._perf_wait)
        lay.addWidget(box)
        lay.addStretch(1)

    # ── key tests (run off the UI thread) ─────────────────────────────────

    def _run_test(self, which: str, fn, button: QPushButton | None = None):
        if button is not None:
            button.setEnabled(False)
            button.setProperty("_label", button.text())
            button.setText("TESTING…")
        self._test_buttons = getattr(self, "_test_buttons", {})
        self._test_buttons[which] = button

        def work():
            try:
                ok, msg = fn()
            except Exception as e:
                ok, msg = False, f"Test failed: {e}"
            try:
                self._testDone.emit(which, ok, msg)
            except RuntimeError:
                pass   # dialog closed meanwhile
        threading.Thread(target=work, daemon=True, name=f"IRA-KeyTest-{which}").start()

    def _on_test_done(self, which: str, ok: bool, msg: str):
        btn = getattr(self, "_test_buttons", {}).pop(which, None)
        if btn is not None:
            try:
                btn.setEnabled(True)
                btn.setText(btn.property("_label") or "TEST")
            except RuntimeError:
                pass
        target = {"gemini": self._gem_note, "xkiro": self._xk_note,
                  "backup": self._backup_note}.get(which)
        if target is not None:
            self._set_note(target, ok, ("✓ " if ok else "✕ ") + msg)

    def _test_gemini(self):
        from core.settings_store import test_gemini_key
        key, model = self._gem_key.text(), self._gem_model.currentText()
        self._run_test("gemini", lambda: test_gemini_key(key, model), self._gem_test)

    def _test_xkiro(self):
        from core.settings_store import test_xkiro_key
        key, model = self._xk_key.text(), self._xk_model.currentText()
        self._run_test("xkiro", lambda: test_xkiro_key(key, model), self._xk_test)

    def _fetch_models(self, which, fn, button):
        button.setEnabled(False)

        def work():
            try:
                models, err = fn(), ""
            except Exception as e:
                models, err = [], str(e)
            try:
                self._modelsDone.emit(which, models, err)
            except RuntimeError:
                pass
        threading.Thread(target=work, daemon=True, name=f"IRA-Models-{which}").start()

    def _fetch_gemini_models(self):
        from core.settings_store import list_gemini_models
        key = self._gem_key.text().strip()
        if not key:
            self._set_note(self._gem_note, False, "✕ Enter a Gemini key first.")
            return
        self._fetch_models("gemini", lambda: list_gemini_models(key), self._gem_fetch)

    def _fetch_xkiro_models(self):
        key = self._xk_key.text().strip()
        if not key:
            self._set_note(self._xk_note, False, "✕ Enter an xKiro key first.")
            return

        def fetch():
            import requests
            from core.providers.xkiro import _base_url
            r = requests.get(f"{_base_url()}/models",
                             headers={"Authorization": f"Bearer {key}"}, timeout=8)
            r.raise_for_status()
            return sorted({m.get("id", "") for m in r.json().get("data", []) if m.get("id")})
        self._fetch_models("xkiro", fetch, self._xk_fetch)

    def _on_models_done(self, which: str, models: list, err: str):
        cb, btn, note = ((self._gem_model, self._gem_fetch, self._gem_note) if which == "gemini"
                         else (self._xk_model, self._xk_fetch, self._xk_note))
        try:
            btn.setEnabled(True)
        except RuntimeError:
            return
        if err or not models:
            self._set_note(note, False, f"✕ Could not list models: {err or 'none returned'}"[:160])
            return
        current = cb.currentText().strip()
        cb.clear()
        cb.addItems(models)
        if current:
            idx = cb.findText(current, Qt.MatchFlag.MatchFixedString)
            if idx >= 0:
                cb.setCurrentIndex(idx)
            else:
                cb.setEditText(current)
        self._set_note(note, True, f"✓ {len(models)} models available for this key.")

    def _build_profile_page(self):
        scroll, lay = self._page()
        self._stack.addWidget(scroll)
        lay.addLayout(self._page_title("PROFILE", "What IRA knows about you — injected into every conversation."))

        self._name = self._line()
        box, bl = self._make_field("user", "NAME")
        bl.addWidget(self._name)
        lay.addWidget(box)

        self._city = self._line()
        box, bl = self._make_field("map-pin", "CITY / PLACE", "Where you live")
        bl.addWidget(self._city)
        lay.addWidget(box)

        self._lang = self._combo()
        box, bl = self._make_field("globe", "SPOKEN LANGUAGE", "How IRA should respond aloud")
        bl.addWidget(self._lang)
        lay.addWidget(box)

        self._dob = self._line()
        self._dob.setPlaceholderText("YYYY-MM-DD")
        box, bl = self._make_field("calendar", "DATE OF BIRTH")
        bl.addWidget(self._dob)
        lay.addWidget(box)

        self._fav = self._textarea()
        self._fav.setPlaceholderText("One favorite per line")
        box, bl = self._make_field("heart", "FAVORITES")
        bl.addWidget(self._fav)
        lay.addWidget(box)

        # Auto-start on boot (Mark-L)
        self._autostart_btn = QPushButton("AUTO-START: …")
        self._autostart_btn.setFixedHeight(30)
        self._autostart_btn.setFont(_font(11, QFont.Weight.Bold))
        self._autostart_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._autostart_btn.setStyleSheet(
            f"QPushButton {{ background: {C.PANEL2}; color: {C.TEXT_MED}; "
            f"border: 1px solid {C.BORDER}; border-radius: 10px; }}"
            f"QPushButton:hover {{ color: {C.PRI}; border-color: {C.BORDER_B}; }}"
        )
        self._autostart_btn.clicked.connect(self._on_autostart_click)
        box, bl = self._make_field("power", "AUTO-START ON BOOT", "Launch IRA when Windows starts")
        bl.addWidget(self._autostart_btn)
        lay.addWidget(box)

        # Re-run first-time setup (keys, Ollama, name, hobbies, personality).
        self._reset_onb_btn = QPushButton("RESET ONBOARDING")
        self._reset_onb_btn.setFixedHeight(30)
        self._reset_onb_btn.setFont(_font(11, QFont.Weight.Bold))
        self._reset_onb_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._reset_onb_btn.setStyleSheet(
            f"QPushButton {{ background: {C.PANEL2}; color: {C.TEXT_MED}; "
            f"border: 1px solid {C.BORDER}; border-radius: 10px; }}"
            f"QPushButton:hover {{ color: {C.WARN}; border-color: {C.WARN}; }}"
        )
        self._reset_onb_btn.clicked.connect(self._on_reset_onboarding)
        box, bl = self._make_field(
            "user", "FIRST-TIME SETUP",
            "Run the welcome setup again: API keys, Ollama, your name, hobbies, "
            "news and IRA's personality. Your current answers are pre-filled.")
        bl.addWidget(self._reset_onb_btn)
        lay.addWidget(box)
        lay.addStretch(1)

    def _on_reset_onboarding(self):
        if not getattr(self, "_reset_armed", False):
            self._reset_armed = True
            self._reset_onb_btn.setText("CLICK AGAIN TO CONFIRM")
            QTimer.singleShot(4000, self._disarm_reset)
            return
        self._reset_armed = False
        self._do_close()
        if self.reset_onboarding_requested:
            self.reset_onboarding_requested()

    def _disarm_reset(self):
        self._reset_armed = False
        try:
            self._reset_onb_btn.setText("RESET ONBOARDING")
        except RuntimeError:
            pass

    def _on_autostart_click(self):
        if self.autostart_requested:
            self.autostart_requested()
        self.refresh_autostart()

    def refresh_autostart(self):
        if self.autostart_check:
            on = self.autostart_check()
            self._autostart_btn.setText("AUTO-START: ON" if on else "AUTO-START: OFF")

    def _build_rules_page(self):
        scroll, lay = self._page()
        self._stack.addWidget(scroll)
        lay.addLayout(self._page_title("RULES", "Standing instructions IRA must follow in every conversation."))
        self._rules = self._textarea()
        self._rules.setPlaceholderText(
            "Never call before 9 am\n"
            "Always confirm before sending emails\n"
            "Keep replies under 3 sentences"
        )
        box, bl = self._make_field("shield", "YOUR RULES")
        bl.addWidget(self._rules)
        lay.addWidget(box)
        lay.addStretch(1)

    def _build_audio_page(self):
        scroll, lay = self._page()
        self._stack.addWidget(scroll)
        lay.addLayout(self._page_title(
            "SYSTEM AUDIO",
            "IRA uses the Windows default microphone and speaker. When unmuted, microphone audio and spoken reply text are sent to Gemini.",
        ))

        box, bl = self._make_field("speaker", "SPEAKER", "Windows default output — no device selection needed")
        bl.addWidget(QLabel("Automatic"))
        lay.addWidget(box)

        box, bl = self._make_field("mic", "MICROPHONE", "Windows default input — mute with the microphone button")
        bl.addWidget(QLabel("Automatic"))
        lay.addWidget(box)

        from core import push_to_talk
        box, bl = self._make_field("keyboard", "PUSH-TO-TALK",
                                   "Hold this key to talk; the microphone stays closed otherwise. Works in any app.")
        self._ptt_key = self._choice([(k, name) for k, (name, _codes) in push_to_talk.KEYS.items()],
                                     push_to_talk.saved_key())
        bl.addWidget(self._ptt_key)
        lay.addWidget(box)

        # Test buttons
        test_box = QWidget()
        test_box.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        test_lay = QHBoxLayout(test_box)
        test_lay.setContentsMargins(0, 8, 0, 0)
        test_lay.setSpacing(10)

        test_out_btn = QPushButton("TEST OUTPUT")
        test_out_btn.setFixedHeight(32)
        test_out_btn.setFont(_font(10, QFont.Weight.DemiBold))
        test_out_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        test_out_btn.setStyleSheet(f"""
            QPushButton {{
                background: rgba({C.BLUE_RGB}, 0.10);
                color: {C.PRI};
                border: 1px solid rgba({C.BLUE_RGB}, 0.22); border-radius: 9px;
                letter-spacing: 0.6px; padding: 0 18px;
            }}
            QPushButton:hover {{
                background: rgba({C.BLUE_RGB}, 0.16);
                border: 1px solid rgba({C.BLUE_RGB}, 0.40);
            }}
        """)
        test_out_btn.clicked.connect(self._test_audio_output)
        test_lay.addWidget(test_out_btn)

        test_in_btn = QPushButton("TEST INPUT")
        test_in_btn.setFixedHeight(32)
        test_in_btn.setFont(_font(10, QFont.Weight.DemiBold))
        test_in_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        test_in_btn.setStyleSheet(f"""
            QPushButton {{
                background: rgba(255, 180, 0, 0.10);
                color: #FFB400;
                border: 1px solid rgba(255, 180, 0, 0.22); border-radius: 9px;
                letter-spacing: 0.6px; padding: 0 18px;
            }}
            QPushButton:hover {{
                background: rgba(255, 180, 0, 0.16);
                border: 1px solid rgba(255, 180, 0, 0.40);
            }}
        """)
        test_in_btn.clicked.connect(self._test_audio_input)
        test_lay.addWidget(test_in_btn)

        test_lay.addStretch(1)
        lay.addWidget(test_box)

        lay.addStretch(1)

    def _build_remote_page(self):
        scroll, lay = self._page()
        self._stack.addWidget(scroll)
        lay.addLayout(self._page_title("REMOTE & NEWS", "Control IRA from your phone, and set your news region."))

        self._news = self._line()
        self._news.setPlaceholderText("e.g. Kothagudem, Telangana")
        box, bl = self._make_field("rss", "NEWS CITY", "City used for local news & weather")
        bl.addWidget(self._news)
        lay.addWidget(box)

        rbox = QWidget()
        rbox.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        rbox.setStyleSheet(f"""
            background: rgba({C.BLUE_RGB}, 0.05);
            border: 1px solid rgba({C.BLUE_RGB}, 0.14);
            border-radius: 14px;
        """)
        rl = QVBoxLayout(rbox)
        rl.setContentsMargins(16, 14, 16, 14)
        rl.setSpacing(8)
        field_box, _ = self._make_field("smartphone", "REMOTE CONTROL", "Scan a QR from your phone to control this desktop")
        rl.addWidget(field_box)
        btn = QPushButton("OPEN REMOTE CONTROL")
        btn.setFixedHeight(34)
        btn.setFont(_font(11, QFont.Weight.DemiBold))
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setStyleSheet(f"""
            QPushButton {{
                background: rgba({C.BLUE_RGB}, 0.12);
                color: {C.PRI};
                border: 1px solid rgba({C.BLUE_RGB}, 0.30); border-radius: 10px;
                letter-spacing: 0.6px;
            }}
            QPushButton:hover {{
                background: rgba({C.BLUE_RGB}, 0.20);
                border: 1px solid rgba({C.BLUE_RGB}, 0.50);
            }}
        """)
        btn.clicked.connect(self.remoteRequested.emit)
        rl.addWidget(btn)
        lay.addWidget(rbox)
        lay.addStretch(1)

    def _build_social_page(self):
        scroll, lay = self._page()
        self._stack.addWidget(scroll)
        lay.addLayout(self._page_title(
            "SOCIAL", "Let IRA read and post on your own YouTube and Instagram. "
                      "Keys stay on this PC. Posting, uploading and replying always ask you on screen first."))

        # YouTube
        box, bl = self._make_field(
            "youtube", "YOUTUBE · OAUTH CLIENT",
            "Desktop-app OAuth client from Google Cloud. Paste the JSON file's path or its text.")
        self._yt_client = self._line()
        self._yt_client.setPlaceholderText(r"C:\Users\you\Downloads\client_secret_….json")
        bl.addWidget(self._yt_client)

        row = QHBoxLayout(); row.setSpacing(10)
        self._yt_status = QLabel("")
        self._yt_status.setFont(_font(8, QFont.Weight.DemiBold))
        self._yt_status.setWordWrap(True)
        self._yt_status.setStyleSheet(f"color: {C.MUTED}; background: transparent;")
        row.addWidget(self._yt_status, 1)
        self._yt_connect = QPushButton("CONNECT YOUTUBE")
        self._yt_connect.setFixedHeight(32)
        self._yt_connect.setFont(_font(7, QFont.Weight.DemiBold))
        self._yt_connect.setCursor(Qt.CursorShape.PointingHandCursor)
        self._yt_connect.setStyleSheet(f"""
            QPushButton {{
                background: rgba(0, 175, 255, 0.10); color: {C.PRI};
                border: 1px solid rgba(0, 175, 255, 0.22); border-radius: 9px;
                letter-spacing: 0.6px; padding: 0 16px;
            }}
            QPushButton:hover {{ background: rgba(0, 175, 255, 0.16); border: 1px solid rgba(0, 175, 255, 0.40); }}
            QPushButton:disabled {{ color: {C.MUTED}; border: 1px solid rgba(255, 255, 255, 0.06); }}
        """)
        self._yt_connect.clicked.connect(self._connect_youtube)
        row.addWidget(self._yt_connect)
        bl.addLayout(row)
        lay.addWidget(box)
        self._socialStatus.connect(self._on_social_status)

        # Instagram
        note = QLabel("Instagram only works with a Business or Creator account. Personal accounts "
                      "can't use Meta's API. Switch for free in the Instagram app: Settings → "
                      "Account type and tools → Switch to professional account.")
        note.setFont(_font(8))
        note.setWordWrap(True)
        note.setStyleSheet(
            "color: #FFC861; background: rgba(255, 180, 0, 0.06);"
            " border: 1px solid rgba(255, 180, 0, 0.20); border-radius: 10px; padding: 9px 12px;")

        box, bl = self._make_field(
            "message", "INSTAGRAM · ACCESS TOKEN",
            "From Meta for Developers. Starts with IGAA (or EAA via a Facebook Page).")
        bl.addWidget(note)
        self._ig_token = self._secret()
        self._ig_token.setPlaceholderText("IGAA…")
        bl.addWidget(self._ig_token)
        self._ig_user = self._line()
        self._ig_user.setPlaceholderText("Instagram user id (optional, found automatically)")
        bl.addWidget(self._ig_user)
        self._ig_page = self._line()
        self._ig_page.setPlaceholderText("Facebook Page id (optional, EAA tokens only)")
        bl.addWidget(self._ig_page)
        lay.addWidget(box)

        lay.addStretch(1)

    def _set_social_status(self, text: str, ok: bool | None):
        color = C.GREEN if ok else (C.ERROR if ok is False else C.MUTED)
        self._yt_status.setText(text)
        self._yt_status.setStyleSheet(f"color: {color}; background: transparent;")

    def _on_social_status(self, text: str, ok: bool):
        self._set_social_status(text, ok)
        self._yt_connect.setEnabled(True)

    def _connect_youtube(self):
        """Save a freshly pasted client first, then run Google's sign-in in the
        browser on a worker thread (it waits for the redirect)."""
        from core.settings_store import save_social
        pasted = self._yt_client.text().strip()
        if pasted:
            r = save_social({"youtube_client_secret": pasted})
            if r["errors"]:
                self._set_social_status("  ".join(r["errors"]), False)
                return
            self._yt_client.clear()
        self._yt_connect.setEnabled(False)
        self._set_social_status("Finish signing in in your browser…", None)

        def _work():
            try:
                from actions import social_youtube
                self._socialStatus.emit(social_youtube.connect(), True)
            except Exception as e:
                self._socialStatus.emit(f"Not connected: {e}", False)

        threading.Thread(target=_work, daemon=True, name="youtube-connect").start()

    # ── behaviour ─────────────────────────────────────────────────────────

    def _switch(self, btn: _NavButton):
        for i, b in enumerate(self._nav_buttons):
            active = b is btn
            b.set_active(active)
            if active:
                self._stack.setCurrentIndex(i)

    def _focus(self):
        self.raise_()
        self.activateWindow()

    def _gather_providers(self) -> dict:
        out = {
            "gemini_api_key": self._gem_key.text().strip(),
            "gemini_model":   self._gem_model.currentText().strip(),
            "gemini_backup_keys": [ed.text().strip() for _, ed in self._backup_rows],
            "xkiro_api_key":  self._xk_key.text().strip(),
            "xkiro_model":    self._xk_model.currentText().strip(),
            "provider_mode":  self._perf_mode.currentData(),
            "tts_engine":     self._perf_engine.currentData(),
            "gemini_tts_first_audio_seconds": self._perf_wait.currentData(),
        }
        return {k: v for k, v in out.items() if v not in (None, "")}

    def _gather_ui_prefs(self) -> dict:
        return {
            "accent":       self._accent_val.upper(),
            "accent2":      self._accent2_val.upper(),
            "hud_quality":  self._perf_quality.currentData(),
            "hud_fps":      self._perf_fps.currentData(),
            "ambient_glow": bool(self._perf_glow.currentData()),
        }

    def _validate(self) -> str:
        """Return an error to show, or "" when the form can be saved."""
        keys = [("Gemini", self._gem_key.text()), ("xKiro", self._xk_key.text())]
        keys += [("Backup", ed.text()) for _, ed in self._backup_rows]
        for name, key in keys:
            if key.strip() and any(c.isspace() for c in key.strip()):
                return f"The {name} key contains spaces."
        model = self._gem_model.currentText().strip()
        if model and (" " in model or not model.lower().startswith(("gemini", "models/gemini", "learnlm", "gemma"))):
            return "Gemini model should look like 'gemini-2.5-flash'."
        xm = self._xk_model.currentText().strip()
        if xm and "/" not in xm:
            return "xKiro model needs a 'provider/model' id."
        return ""

    def _gather_profile(self) -> dict:
        fav = "\n".join(l for l in self._fav.toPlainText().splitlines() if l.strip())
        return {
            "name":       self._name.text().strip(),
            "city":       self._city.text().strip(),
            "language":   self._lang.currentText().strip(),
            "dob":        self._dob.text().strip(),
            "favorites":  fav,
            "rules":      self._rules.toPlainText().strip(),
            "news_city":  self._news.text().strip(),
        }

    def _gather_social(self) -> dict:
        return {
            "youtube_client_secret":  self._yt_client.text().strip(),
            "instagram_access_token": self._ig_token.text().strip(),
            "instagram_user_id":      self._ig_user.text().strip(),
            "instagram_page_id":      self._ig_page.text().strip(),
        }

    def _gather_audio(self) -> dict:
        out = {}
        if hasattr(self, '_audio_output'):
            v = self._audio_output.currentText().strip()
            if v:
                out["audio_output_device"] = v
        if hasattr(self, '_audio_input'):
            v = self._audio_input.currentText().strip()
            if v:
                out["audio_input_device"] = v
        if hasattr(self, '_ptt_key'):
            out["push_to_talk"] = self._ptt_key.currentData() or "off"
        return out

    def _save(self):
        from core.settings_store import save_providers, save_profile, save_ui_prefs

        problem = self._validate()
        if problem:
            self._status.setText(problem)
            self._status.setStyleSheet(f"color: {C.ERROR}; background: transparent;")
            return

        prov = self._gather_providers()
        prof = self._gather_profile()
        audio = self._gather_audio()
        ui_prefs = self._gather_ui_prefs()
        r1 = save_providers(prov)
        r2 = save_profile(prof)
        from core.settings_store import save_social
        r4 = save_social(self._gather_social())
        r3 = save_ui_prefs(ui_prefs)
        if self.performance_changed and not r3["errors"]:
            try:
                self.performance_changed(ui_prefs["hud_quality"], ui_prefs["hud_fps"],
                                         ui_prefs["ambient_glow"])
            except Exception as e:
                print(f"[Settings] Could not apply performance settings: {e}")

        # Save audio devices to persona_config.json
        if audio:
            try:
                import json as _json
                cfg_path = BASE_DIR / "core" / "persona" / "persona_config.json"
                cfg = {}
                if cfg_path.exists():
                    cfg = _json.loads(cfg_path.read_text(encoding="utf-8"))
                cfg.update(audio)
                cfg_path.parent.mkdir(parents=True, exist_ok=True)
                cfg_path.write_text(_json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
            except Exception as e:
                print(f"[Audio] Failed to save device config: {e}")
            if "push_to_talk" in audio:
                from core import push_to_talk
                push_to_talk.configure(audio["push_to_talk"])

        errs = r1["errors"] + r2["errors"] + r3["errors"] + r4["errors"]
        if errs:
            self._status.setText("  ".join(errs)[:56])
            self._status.setStyleSheet(f"color: {C.ERROR}; background: transparent;")
            return

        colours_changed = any(k in r3["saved"] for k in ("accent", "accent2"))
        self._status.setText("Saved — restart IRA to see the new colours"
                             if colours_changed else "Saved")
        self._status.setStyleSheet(f"color: {C.GREEN}; background: transparent;")
        QTimer.singleShot(1800 if colours_changed else 750, self._do_close)

    def _do_close(self):
        self.hide()
        self.closed.emit()

    def load_current_values(self):
        from core.settings_store import load_providers, load_profile
        p = load_providers()
        prof = load_profile()
        self._gem_key.setText(p.get("gemini_api_key", ""))
        model = p.get("gemini_model", "")
        if model:
            idx = self._gem_model.findText(model, Qt.MatchFlag.MatchFixedString)
            if idx >= 0:
                self._gem_model.setCurrentIndex(idx)
            else:
                self._gem_model.setEditText(model)
        for key in p.get("gemini_backup_keys", []):
            self._add_backup_row(key)
        self._xk_key.setText(p.get("xkiro_api_key", ""))
        self._xk_model.setEditText(p.get("xkiro_model", "") or self._XKIRO_DEFAULT_MODEL)
        self._select_data(self._perf_mode, p.get("provider_mode", "cloud"))
        self._select_data(self._perf_engine, p.get("tts_engine", "gemini"))
        self._select_data(self._perf_wait, p.get("gemini_tts_first_audio_seconds", 2.5))
        try:
            from core.settings_store import load_ui_prefs
            prefs = load_ui_prefs()
            self._set_accents(prefs["accent"], prefs["accent2"])
            self._select_data(self._perf_quality, prefs["hud_quality"])
            self._select_data(self._perf_fps, prefs["hud_fps"])
            self._select_data(self._perf_glow, bool(prefs["ambient_glow"]))
        except Exception as e:
            print(f"[Settings] Could not load appearance prefs: {e}")
        self._name.setText(prof.get("name", ""))
        self._city.setText(prof.get("city", ""))
        lang = prof.get("language", "")
        if lang:
            idx = self._lang.findText(lang, Qt.MatchFlag.MatchFixedString)
            if idx >= 0:
                self._lang.setCurrentIndex(idx)
            else:
                self._lang.setEditText(lang)
        self._dob.setText(prof.get("dob", ""))
        self._fav.setPlainText(prof.get("favorites", ""))
        self._rules.setPlainText(prof.get("rules", ""))
        self._news.setText(prof.get("news_city", ""))

        try:
            from core.settings_store import load_social
            soc = load_social()
            self._yt_client.clear()
            self._ig_token.setText(soc.get("instagram_access_token", ""))
            self._ig_user.setText(soc.get("instagram_user_id", ""))
            self._ig_page.setText(soc.get("instagram_page_id", ""))
            st = soc.get("youtube_status", "")
            self._set_social_status(st, True if st == "Connected." else None)
        except Exception as e:
            print(f"[Social] Could not load settings: {e}")

        # Load audio devices from persona_config.json
        try:
            import json as _json
            cfg_path = BASE_DIR / "core" / "persona" / "persona_config.json"
            if cfg_path.exists():
                cfg = _json.loads(cfg_path.read_text(encoding="utf-8"))
                out_dev = cfg.get("audio_output_device", "")
                in_dev = cfg.get("audio_input_device", "")
                if hasattr(self, '_ptt_key'):
                    self._select_data(self._ptt_key, cfg.get("push_to_talk", "off"))
                if out_dev and hasattr(self, '_audio_output'):
                    idx = self._audio_output.findText(out_dev, Qt.MatchFlag.MatchFixedString)
                    if idx >= 0:
                        self._audio_output.setCurrentIndex(idx)
                if in_dev and hasattr(self, '_audio_input'):
                    idx = self._audio_input.findText(in_dev, Qt.MatchFlag.MatchFixedString)
                    if idx >= 0:
                        self._audio_input.setCurrentIndex(idx)
        except Exception as e:
            print(f"[Audio] Failed to load device config: {e}")

    # ── Audio test methods ────────────────────────────────────────────────

    def _test_audio_output(self):
        """Play a test tone through the Windows default output device."""
        try:
            import sounddevice as sd
            import numpy as np
            # Play a 440 Hz tone for 500ms
            sr = 48000
            duration = 0.5
            t = np.arange(int(sr * duration)) / sr
            tone = (np.sin(2 * np.pi * 440 * t) * 32767 * 0.3).astype(np.int16)
            sd.play(tone, samplerate=sr, device=None, blocking=True)
            self._status.setText("Test played through the Windows default speaker")
            self._status.setStyleSheet(f"color: {C.GREEN}; background: transparent;")
        except Exception as e:
            self._status.setText(f"Test failed: {e}")
            self._status.setStyleSheet(f"color: {C.ERROR}; background: transparent;")

    def _test_audio_input(self):
        """Check the Windows default microphone input level."""
        try:
            import sounddevice as sd
            import numpy as np
            # Record 500ms
            sr = 16000
            duration = 0.5
            recording = sd.rec(int(sr * duration), samplerate=sr, channels=1, dtype='int16', device=None, blocking=True)
            rms = np.sqrt(np.mean(recording.astype(np.float32) ** 2))
            db = 20 * np.log10(max(rms, 1e-10))
            self._status.setText(f"Windows default microphone level: {db:.1f} dBFS")
            self._status.setStyleSheet(f"color: {C.GREEN}; background: transparent;")
        except Exception as e:
            self._status.setText(f"Test failed: {e}")
            self._status.setStyleSheet(f"color: {C.ERROR}; background: transparent;")


# ─────────────────────────────────────────────────────────────────────────────
#  Main window
# ─────────────────────────────────────────────────────────────────────────────

_BTN_ICON = {
    "Stop": "stop", "Mute": "mic-off", "See Screen": "eye",
    "Live Screen": "video", "Gestures": "hand", "Snap": "camera",
    "Hand Control": "hand-control",
    "System Status": "gauge", "Settings": "settings", "Browser": "globe",
    "Files": "folder", "Terminal": "terminal", "Desktop": "monitor",
    "Web Search": "search", "News": "newspaper", "Scrape": "code",
    "RSS Feeds": "rss", "YouTube": "youtube",
    "Send Message": "send", "Read Gmail": "mail", "Telegram": "send",
    "Discord": "message-sq", "Slack": "hash",
    "Write": "pen", "Images": "image", "Word Doc": "file-text",
    "PDF": "file-text", "PPT": "presentation", "Template PPT": "layout-template",
    "Spreadsheet": "table",
    "Website": "layout",
    "Task Manager": "list", "Expenses": "wallet", "Reminder": "bell",
    "Scheduler": "clock", "Briefing": "sunrise", "Meeting": "users",
    "Code Helper": "code", "Dev Agent": "bot", "Code Engine": "terminal",
    "Flights": "plane", "Games": "gamepad", "Analyze": "pie",
    "Smart Home": "home", "Self Check": "check", "Provider Status": "server",
}


class MainWindow(QMainWindow):
    _log_sig     = pyqtSignal(str)
    _state_sig   = pyqtSignal(str)
    _invoke_sig  = pyqtSignal(object)   # run a callable on the Qt thread
    _provider_sig = pyqtSignal(str)
    _content_sig = pyqtSignal(str, str)   # (title, text) — thread-safe content display
    _clipboard_sig = pyqtSignal(str)      # clipboard text changed (thread-safe)
    _confirm_sig = pyqtSignal(str, str)   # (title, detail) — user approval gate

    def __init__(self, face_path: str):
        super().__init__()
        self.setWindowTitle("I.R.A — V1.0")
        self.setMinimumSize(_MIN_W, _MIN_H)
        self.resize(_DEFAULT_W, _DEFAULT_H)

        screen = QApplication.primaryScreen().availableGeometry()
        self.move(
            (screen.width()  - _DEFAULT_W) // 2,
            (screen.height() - _DEFAULT_H) // 2,
        )

        self.on_text_command  = None
        self.on_remote_clicked = None   # callable: () -> (url, key) | None
        self.on_screen_captured = None  # callable: (image_bytes, mime) -> None
        self.on_interrupt       = None  # callable: () -> None
        self.on_live_screen     = None  # callable: (image_bytes, mime) -> None
        self.on_hand_gesture    = None  # callable: () -> None (toggle gesture control)
        self._muted           = False
        self._current_file: str | None = None
        self._remote_overlay: RemoteKeyOverlay | None = None
        self._settings_overlay: SettingsOverlay | None = None

        # ── Clipboard intelligence panel (Mark-L) ─────────────────────────
        self._clipboard_panel = ClipboardPanel(self.centralWidget())
        self._clipboard_panel.action_requested.connect(self._on_clipboard_action)
        self._clipboard_sig.connect(self._show_clipboard_panel)
        try:
            QApplication.clipboard().dataChanged.connect(self._on_clipboard_changed)
        except Exception:
            pass
        self._settings_dim: QWidget | None = None
        self._gesture_active  = False

        central = QWidget()
        central.setStyleSheet(f"background: {C.BG};")
        self.setCentralWidget(central)

        self._ambient = _AmbientGlow(central)
        self._ambient.lower()

        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_header())

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        self._left_panel = self._build_left_panel()
        body.addWidget(self._left_panel, stretch=0)

        # Center column: HUD on top + system status + content panel below
        _center = QWidget()
        _center.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        _center_lay = QVBoxLayout(_center)
        _center_lay.setContentsMargins(0, 0, 0, 0)
        _center_lay.setSpacing(8)
        self.hud = HudCanvas(face_path)
        self.hud.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        _center_lay.addWidget(self.hud, stretch=1)

        self._sys_card = SysStatusCard()
        _center_lay.addWidget(self._sys_card)

        self._content_panel = self._build_content_panel()
        _center_lay.addWidget(self._content_panel)
        body.addWidget(_center, stretch=5)

        self._right_panel = self._build_right_panel()
        body.addWidget(self._right_panel, stretch=0)

        root.addLayout(body, stretch=1)
        root.addWidget(self._build_footer())

        self._clock_tmr = QTimer(self)
        self._clock_tmr.timeout.connect(self._tick_clock)
        self._clock_tmr.start(1000)
        self._tick_clock()

        self._metric_tmr = QTimer(self)
        self._metric_tmr.timeout.connect(self._update_metrics)
        self._metric_tmr.start(2000)
        self._update_metrics()

        self._log_sig.connect(self._log.append_log)
        self._state_sig.connect(self._apply_state)
        self._invoke_sig.connect(lambda fn: fn())
        self._provider_sig.connect(self._apply_ai_provider)
        self._content_sig.connect(self._show_content)
        self._confirm_sig.connect(self._open_confirmation)

        self._overlay: QWidget | None = None
        self._onboard_dim: QWidget | None = None
        self.on_onboarded = None          # callable(greeting) set by main.py
        self._pending_greeting = ""
        self._ready = self._check_config() and not self._needs_onboarding()
        # Face lock: the main window opens first, then the face scan covers it.
        # IRA's voice loop waits until the face (or password) is verified.
        self._face_lock = None
        self._unlocked = os.environ.get("IRA_FACE_LOCK", "1").strip() == "0"
        if self._unlocked:
            if not self._ready:
                self._show_setup()
        else:
            QTimer.singleShot(700, self._show_face_lock)

        sc_mute = QShortcut(QKeySequence("F4"), self)
        sc_mute.activated.connect(self._toggle_mute)
        sc_full = QShortcut(QKeySequence("F11"), self)
        sc_full.activated.connect(self._toggle_fullscreen)
        sc_mouse = QShortcut(QKeySequence("Ctrl+Shift+M"), self)
        sc_mouse.activated.connect(self._toggle_mouse_control)

    def _toggle_fullscreen(self):
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def request_confirmation(self, title: str, detail: str):
        """Queue a native confirmation dialog from any worker thread."""
        self._confirm_sig.emit(title, detail)

    def _open_confirmation(self, title: str, detail: str):
        from core.confirm import resolve, TIMEOUT_SECONDS

        dialog = QMessageBox(self)
        dialog.setIcon(QMessageBox.Icon.Warning)
        dialog.setWindowTitle("IRA — Confirm action")
        dialog.setText(title)
        dialog.setInformativeText(detail)
        dialog.setStandardButtons(
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        dialog.setDefaultButton(QMessageBox.StandardButton.No)
        dialog.button(QMessageBox.StandardButton.Yes).setText("CONFIRM")
        dialog.button(QMessageBox.StandardButton.No).setText("CANCEL")
        dialog.setStyleSheet(f"""
            QMessageBox {{ background: {C.BG}; color: {C.TEXT}; }}
            QLabel {{ color: {C.TEXT}; min-width: 420px; }}
            QPushButton {{ min-width: 104px; min-height: 34px; padding: 0 12px;
                border-radius: 8px; color: {C.TEXT}; background: #182126;
                border: 1px solid rgba(255,255,255,0.14); }}
            QPushButton:hover {{ border-color: {C.PRI}; }}
        """)
        expiry = QTimer(dialog)
        expiry.setSingleShot(True)
        expiry.timeout.connect(dialog.reject)
        expiry.start(int(TIMEOUT_SECONDS * 1000))
        accepted = dialog.exec() == QMessageBox.StandardButton.Yes
        resolve(accepted)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        cw = self.centralWidget()
        toast = getattr(self, '_update_toast', None)
        if toast is not None and toast.isVisible():
            toast.reposition()
        if hasattr(self, '_ambient'):
            self._ambient.setGeometry(cw.rect())
        if getattr(self, '_face_lock', None) is not None and self._face_lock.isVisible():
            self._face_lock.setGeometry(cw.rect())
        if self._overlay and self._overlay.isVisible():
            ow, oh = 460, 420
            self._overlay.setGeometry(
                (cw.width()  - ow) // 2,
                (cw.height() - oh) // 2,
                ow, oh,
            )
        if self._remote_overlay and self._remote_overlay.isVisible():
            ow, oh = RemoteKeyOverlay._OW, RemoteKeyOverlay._OH
            self._remote_overlay.setGeometry(
                (cw.width()  - ow) // 2,
                (cw.height() - oh) // 2,
                ow, oh,
            )
        if self._settings_dim and self._settings_dim.isVisible():
            self._settings_dim.setGeometry(cw.rect())
        if getattr(self, "_onboard_dim", None) is not None:
            self._layout_onboarding()
        if self._settings_overlay and self._settings_overlay.isVisible():
            ow, oh = SettingsOverlay._OW, SettingsOverlay._OH
            self._settings_overlay.setGeometry(
                (cw.width()  - ow) // 2,
                (cw.height() - oh) // 2,
                ow, oh,
            )

    def _update_metrics(self):
        snap = _metrics.snapshot()

        cpu = snap["cpu"]

        gpu = snap["gpu"]

        # uptime
        try:
            boot_t  = psutil.boot_time()
            elapsed = time.time() - boot_t
            h = int(elapsed // 3600)
            m = int((elapsed % 3600) // 60)
            up_text = f"{h:02d}:{m:02d}"
            up_pct  = (elapsed % 86400) / 86400
        except Exception:
            up_text, up_pct = "--:--", 0.0

        # process count
        try:
            proc_count = len(psutil.pids())
        except Exception:
            proc_count = 0

        self._sys_card.update_data({
            "cpu": cpu, "gpu": gpu, "batt": snap["batt"], "stor": snap["stor"],
            "proc": f"{proc_count}", "up_text": up_text, "up_pct": up_pct,
        })

    # ── Header ──────────────────────────────────────────────────────────────

    def _build_header(self) -> QWidget:
        w = QWidget()
        w.setFixedHeight(76)
        w.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        lay = QHBoxLayout(w)
        lay.setContentsMargins(14, 8, 14, 8)
        lay.setSpacing(12)

        # Left: brand + version + online pill
        brand = QHBoxLayout(); brand.setSpacing(9)
        brand.addWidget(_BrandLogo())
        name_col = QVBoxLayout(); name_col.setSpacing(0)
        name = QLabel("IRA")
        name.setFont(_font(16, QFont.Weight.Bold))
        name.setStyleSheet(f"color: {C.WHITE}; background: transparent; letter-spacing: 2px;")
        name_col.addWidget(name)
        ver = QLabel("V1.0  ·  Made by Yuvan")
        ver.setFont(_font(8))
        ver.setStyleSheet(f"color: {C.MUTED}; background: transparent; letter-spacing: 0.4px;")
        name_col.addWidget(ver)
        brand.addLayout(name_col)
        brand.setAlignment(name_col, Qt.AlignmentFlag.AlignVCenter)
        brand.addSpacing(4)
        self._online_pill = _StatusPill()
        brand.addWidget(self._online_pill, alignment=Qt.AlignmentFlag.AlignVCenter)
        lay.addLayout(brand)
        lay.setAlignment(brand, Qt.AlignmentFlag.AlignVCenter)

        # Center: four floating glass stat cards
        cards = QHBoxLayout(); cards.setSpacing(8)
        self._header_cards = {}
        for icon, label, value in [
            ("sparkles", "AI MODEL", "Gemini"),
            ("zap",      "LATENCY",  "12ms"),
            ("database", "CONTEXT",  "2.1GB"),
            ("waveform", "VOICE",    "Iris"),
        ]:
            card = _HeaderCard(icon, label, value)
            if label == "AI MODEL":
                card.setToolTip("Shows the model used for IRA's latest reply: G = Gemini, X = Xkiro")
            self._header_cards[label] = card
            cards.addWidget(card, stretch=1)
        lay.addLayout(cards, stretch=1)
        lay.setAlignment(cards, Qt.AlignmentFlag.AlignVCenter)

        # Right: clock + date + settings
        right = QHBoxLayout(); right.setSpacing(10)
        clock_col = QVBoxLayout(); clock_col.setSpacing(0)
        self._clock_lbl = QLabel("00:00")
        self._clock_lbl.setFont(_font(22, QFont.Weight.DemiBold))
        self._clock_lbl.setStyleSheet(f"color: {C.TEXT}; background: transparent; letter-spacing: 1px;")
        self._clock_lbl.setAlignment(Qt.AlignmentFlag.AlignRight)
        clock_col.addWidget(self._clock_lbl)
        self._date_lbl = QLabel("")
        self._date_lbl.setFont(_font(8))
        self._date_lbl.setStyleSheet(f"color: {C.MUTED}; background: transparent;")
        self._date_lbl.setAlignment(Qt.AlignmentFlag.AlignRight)
        clock_col.addWidget(self._date_lbl)
        right.addLayout(clock_col)
        right.setAlignment(clock_col, Qt.AlignmentFlag.AlignVCenter)
        settings_btn = _IconButton("", "settings", color=C.TEXT_DIM, fixed_h=30, square=True)
        settings_btn.clicked.connect(self._on_settings)
        self._settings_btn = settings_btn
        right.addWidget(settings_btn, alignment=Qt.AlignmentFlag.AlignVCenter)
        lay.addLayout(right)
        lay.setAlignment(right, Qt.AlignmentFlag.AlignVCenter)
        return w

    def _on_settings(self):
        self._open_settings()

    def _open_settings(self):
        if self._settings_overlay and self._settings_overlay.isVisible():
            self._settings_overlay._focus()
            return
        cw = self.centralWidget()

        dim = _Dim(cw)
        dim.setGeometry(cw.rect())
        dim.closed.connect(self._close_settings)
        dim.show()
        dim.raise_()
        self._settings_dim = dim

        ov = SettingsOverlay(parent=cw)
        ov.closed.connect(self._close_settings)
        ov.remoteRequested.connect(
            lambda: (self._close_settings(), self._open_remote())
        )
        ov.autostart_check = self._check_autostart
        ov.autostart_requested = self._toggle_autostart
        ov.reset_onboarding_requested = self.reset_onboarding
        ov.performance_changed = self._apply_performance
        ov.refresh_autostart()
        ow, oh = SettingsOverlay._OW, SettingsOverlay._OH
        ov.setGeometry(
            (cw.width()  - ow) // 2,
            (cw.height() - oh) // 2,
            ow, oh,
        )
        ov.load_current_values()
        ov.show()
        ov.raise_()
        ov._focus()
        self._settings_overlay = ov

    def _apply_performance(self, quality: str, fps: str, glow: bool):
        """Live-apply Settings › Performance to the HUD and background."""
        self.hud.apply_performance(quality, fps)
        self._ambient.set_enabled(glow)

    def _close_settings(self):
        if self._settings_dim:
            self._settings_dim.hide()
            self._settings_dim = None
        if self._settings_overlay:
            self._settings_overlay.hide()
            self._settings_overlay = None

    # ── Clipboard intelligence (Mark-L) ───────────────────────────────────────

    def _on_clipboard_changed(self):
        try:
            text = QApplication.clipboard().text().strip()
            if text:
                self._clipboard_sig.emit(text)
        except Exception:
            pass

    def _show_clipboard_panel(self, text: str):
        if self._clipboard_panel:
            self._clipboard_panel.show_clipboard(text)

    def _on_clipboard_action(self, cmd: str):
        self._log.append_log(f"CMD: {cmd[:80]}")
        if self.on_text_command:
            self._run_text(cmd)

    # ── Auto-start on boot (Mark-L) ───────────────────────────────────────────

    def _check_autostart(self) -> bool:
        """True if auto-start is registered in HKCU Run."""
        try:
            import winreg
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_READ)
            try:
                winreg.QueryValueEx(key, "IRA")
                return True
            except FileNotFoundError:
                return False
            finally:
                winreg.CloseKey(key)
        except Exception:
            return False

    def _toggle_autostart(self) -> bool:
        """Toggle auto-start-on-boot; returns the new state."""
        currently_on = self._check_autostart()
        try:
            import winreg
            reg = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_ALL_ACCESS)
            if currently_on:
                winreg.DeleteValue(reg, "IRA")
            else:
                # launch_ira.pyw sets the working folder and the log, like the Desktop icon.
                launcher = Path(__file__).resolve().parent.parent / "launch_ira.pyw"
                use_launcher = launcher.exists() and not getattr(sys, "frozen", False)
                script = str(launcher if use_launcher
                             else Path(__file__).resolve().parent / "main.py")
                pythonw = Path(sys.executable).parent / "pythonw.exe"
                exe = str(pythonw if pythonw.exists() else sys.executable)
                winreg.SetValueEx(reg, "IRA", 0, winreg.REG_SZ, f'"{exe}" "{script}"')
            winreg.CloseKey(reg)
            return not currently_on
        except Exception as e:
            print(f"[Autostart] toggle failed: {e}")
            return currently_on

    def _tick_clock(self):
        self._clock_lbl.setText(time.strftime("%H:%M"))
        self._date_lbl.setText(time.strftime("%a %d %b"))

    def _make_feature_btn(self, text: str, command: str,
                          color: str = None, bg: str = None) -> QPushButton:
        if color is None:
            color = C.BLUE
        btn = _IconButton(text, _BTN_ICON.get(text, "circle"), color=color, fixed_h=30)
        btn.setToolTip(command if not command.startswith("[") else text)
        btn.clicked.connect(lambda: self._on_feature_command(command))
        return btn

    def _run_text(self, command: str):
        """Run a text command on a worker thread; log failures instead of dying
        silently (thread exceptions would otherwise vanish into the void)."""

        def _work():
            try:
                self.on_text_command(command)
            except Exception as e:
                self._log.append_log(f"SYS: Command failed — {type(e).__name__}: {e}")

        threading.Thread(target=_work, daemon=True).start()

    def _on_feature_command(self, command: str):
        self._log.append_log(f"CMD: {command}")

        if command == "[STOP]":
            if self.on_interrupt:
                threading.Thread(target=self.on_interrupt, daemon=True).start()
            return
        elif command == "[TOGGLE_MUTE]":
            self._toggle_mute()
            return
        elif command == "[LIVE_SCREEN]":
            self._on_live_screen()
            return
        elif command == "[TOGGLE_GESTURE]":
            self._on_hand_gesture()
            return
        elif command == "[SCREEN_CAPTURE]":
            self._on_screen_capture()
            return
        elif command == "[HAND_CONTROL]":
            self._open_hand_control()
            return
        elif command == "[SMART_HOME]":
            self._open_smart_home()
            return

        if self.on_text_command:
            self._run_text(command)

    def _on_screen_capture(self):
        """Show the floating capture button; a click captures the screen."""
        from actions.screen_overlay import FloatingCaptureButton

        if getattr(self, "_snap_button", None):
            self._snap_button.hide_button()
            self._snap_button = None
            self._log.append_log("SYS: Screen capture closed")
            return
        self._snap_button = FloatingCaptureButton(on_capture=self._on_snap_captured)
        self._snap_button.show_button()
        self._log.append_log("SYS: Screen capture ready — click the crosshair to capture")

    def _on_snap_captured(self, image_bytes: bytes, mime: str):
        """Save a captured screenshot and log it."""
        import datetime as _dt
        from pathlib import Path

        try:
            out_dir = Path(__file__).resolve().parent.parent / "Data" / "screen_captures"
            out_dir.mkdir(parents=True, exist_ok=True)
            ext = "png" if "png" in (mime or "") else "jpg"
            path = out_dir / f"snap_{_dt.datetime.now().strftime('%Y%m%d_%H%M%S')}.{ext}"
            path.write_bytes(image_bytes)
            print(f"[Snap] saved {path}")
            self._log.append_log(f"SYS: Screen capture saved → {path.name}")
        except Exception as e:
            print(f"[Snap] save error: {e}")
        finally:
            if getattr(self, "_snap_button", None):
                self._snap_button.hide_button()
                self._snap_button = None

    def _add_btn_group(self, layout, title: str, color: str, buttons: list):
        hdr = QLabel(title.upper())
        hdr.setFont(_font(T.MICRO, QFont.Weight.DemiBold, 1.2))
        hdr.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;"
                          f" padding: {S.LG}px 10px {S.XS}px 10px;")
        layout.addWidget(hdr)
        for text, command in buttons:
            btn = self._make_feature_btn(text, command, C.SECONDARY)
            btn.set_icon_color(color)
            layout.addWidget(btn)

    def _build_left_panel(self) -> QWidget:
        w = QWidget()
        w.setFixedWidth(_LEFT_W)
        w.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        outer = QVBoxLayout(w)
        outer.setContentsMargins(10, 10, 10, 0)
        outer.setSpacing(8)

        # ── Feature controls only — system stats live in the center
        #    SysStatusCard, so no duplicate metric bars in the sidebar ───────
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }"
                             + _SCROLLBAR_QSS)

        btn_container = QWidget()
        btn_container.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        btn_lay = QVBoxLayout(btn_container)
        btn_lay.setContentsMargins(0, 0, 8, 4)
        btn_lay.setSpacing(1)

        # STOP lives once, pinned at the bottom of the sidebar.
        self._add_btn_group(btn_lay, "Controls", C.BLUE, [
            ("Mute", "[TOGGLE_MUTE]"),
            ("See Screen", "Use screen_process to look at my screen and tell me what you see"),
            ("Live Screen", "[LIVE_SCREEN]"),
            ("Gestures", "[TOGGLE_GESTURE]"),
            ("Snap", "[SCREEN_CAPTURE]"),
            ("Hand Control", "[HAND_CONTROL]"),
        ])

        self._add_btn_group(btn_lay, "System", C.BLUE, [
            ("System Status", "Check system status"),
            ("Settings", "Open computer settings"),
            ("Browser", "Open browser"),
            ("Files", "Open file manager"),
            ("Terminal", "Run a command"),
            ("Desktop", "Manage desktop"),
        ])

        self._add_btn_group(btn_lay, "Search", C.BLUE, [
            ("Web Search", "Search the web"),
            ("News", "Search the web for latest news"),
            ("Scrape", "Scrape a website"),
            ("RSS Feeds", "Collect RSS feeds"),
            ("YouTube", "Open YouTube"),
        ])

        self._add_btn_group(btn_lay, "Comms", C.BLUE, [
            ("Send Message", "Send a message"),
            ("Read Gmail", "Check my email"),
            ("Telegram", "Send a Telegram message"),
            ("Discord", "Send a Discord message"),
            ("Slack", "Send a Slack message"),
        ])

        self._add_btn_group(btn_lay, "Create", C.BLUE, [
            ("Write", "Write content"),
            ("Images", "Generate an image"),
            ("Word Doc", "Create a Word document"),
            ("PDF", "Create a PDF"),
            ("PPT", "Create a presentation"),
            ("Template PPT", "Build a PowerPoint with a premium design template"),
            ("Spreadsheet", "Create a spreadsheet"),
            ("Website", "Build a website"),
        ])

        self._add_btn_group(btn_lay, "Tasks", C.BLUE, [
            ("Task Manager", "Show my tasks"),
            ("Expenses", "Track expenses"),
            ("Reminder", "Set a reminder"),
            ("Scheduler", "Schedule an automation"),
            ("Briefing", "Give me the daily briefing"),
            ("Meeting", "Start meeting mode"),
        ])

        self._add_btn_group(btn_lay, "Dev", C.BLUE, [
            ("Code Helper", "Help me with code"),
            ("Dev Agent", "Build a project"),
            ("Code Engine", "Use Code Engine"),
        ])

        self._add_btn_group(btn_lay, "More", C.BLUE, [
            ("Flights", "Search for flights"),
            ("Games", "Update games"),
            ("Analyze", "Analyze a folder"),
            ("Smart Home", "[SMART_HOME]"),
            ("Self Check", "Run a self evaluation"),
            ("Provider Status", "Check AI provider status"),
        ])

        btn_lay.addStretch()
        scroll.setWidget(btn_container)
        outer.addWidget(scroll, stretch=1)

        # ── Bottom: STOP ────────────────────────────────────────────────────
        bottom = QWidget()
        bottom.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        btm_lay = QVBoxLayout(bottom)
        btm_lay.setContentsMargins(0, S.SM, 8, S.MD)
        btm_lay.setSpacing(0)

        self._interrupt_btn = _IconButton("Stop IRA", "stop", color=C.ERROR, fixed_h=34)
        self._interrupt_btn.setToolTip("Interrupt whatever IRA is saying or doing")
        self._interrupt_btn.clicked.connect(self._on_interrupt)
        btm_lay.addWidget(self._interrupt_btn)

        outer.addWidget(bottom)
        return w

    def _build_right_panel(self) -> QWidget:
        w = QWidget()
        w.setFixedWidth(_RIGHT_W)
        w.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)

        def _sec(txt, icon=None):
            h = QHBoxLayout(); h.setSpacing(S.SM)
            h.setContentsMargins(4, S.XS, 4, 0)
            if icon:
                pm = icon_pm(icon, C.TEXT_DIM, 12)
                _icon = QLabel(); _icon.setPixmap(pm); _icon.setFixedWidth(14)
                _icon.setStyleSheet("background: transparent;")
                h.addWidget(_icon)
            l = QLabel(txt.upper())
            l.setFont(_font(T.MICRO, QFont.Weight.DemiBold, 1.2))
            l.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent;")
            h.addWidget(l)
            h.addStretch()
            row_w = QWidget(); row_w.setLayout(h)
            row_w.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            row_w.setStyleSheet("background: transparent;")
            return row_w

        self._log = LogWidget()
        try:   # ACTIVITY LOG | SELF IMPROVE tabs (core/self_improve/panel.py)
            from core.self_improve.panel import build_log_tabs
            _tabs, _stack, self._self_improve = build_log_tabs(self._log)
            lay.addWidget(_tabs)
            lay.addWidget(_stack, stretch=1)
        except Exception as e:
            print(f"[UI] Self Improve panel unavailable: {e}")
            lay.addWidget(_sec("ACTIVITY LOG", "list"))
            lay.addWidget(self._log, stretch=1)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet("border: none; border-top: 1px solid rgba(255, 255, 255, 0.04); margin: 2px 0;")
        lay.addWidget(sep)

        lay.addWidget(_sec("FILE UPLOAD", "upload"))
        self._drop_zone = FileDropZone()
        self._drop_zone.file_selected.connect(self._on_file_selected)
        lay.addWidget(self._drop_zone)

        self._file_hint = QLabel("No file loaded")
        self._file_hint.setFont(_font(T.CAPTION))
        self._file_hint.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent; padding: 0 4px;")
        self._file_hint.setWordWrap(True)
        lay.addWidget(self._file_hint)

        sep2 = QFrame()
        sep2.setFrameShape(QFrame.Shape.HLine)
        sep2.setStyleSheet("border: none; border-top: 1px solid rgba(255, 255, 255, 0.04); margin: 2px 0;")
        lay.addWidget(sep2)

        lay.addWidget(_sec("COMMAND INPUT", "terminal"))
        lay.addLayout(self._build_input_row())

        lay.addSpacing(S.XS)
        self._mute_btn = _IconButton("Microphone", "mic",
                                     color=C.SECONDARY, fixed_h=32)
        self._mute_btn.clicked.connect(self._toggle_mute)
        self._style_mute_btn()
        lay.addWidget(self._mute_btn)

        screen_btn = _IconButton("See my screen", "eye", color=C.SECONDARY, fixed_h=32)
        screen_btn.set_icon_color(C.BLUE)
        screen_btn.setToolTip("Hide IRA, capture the screen and describe it")
        screen_btn.clicked.connect(self._on_see_screen)
        lay.addWidget(screen_btn)

        # Mouse control safety switch: off at every launch; Ctrl+Shift+M flips it.
        self._mouse_btn = _IconButton("Computer control", "mouse-pointer",
                                      color=C.SECONDARY, fixed_h=32)
        self._mouse_btn.setToolTip("Let IRA click, type and scroll on your PC (Ctrl+Shift+M). "
                                   "Esc stops a running task; slam the cursor into a screen "
                                   "corner to stop everything instantly.")
        self._mouse_btn.clicked.connect(self._toggle_mouse_control)
        lay.addWidget(self._mouse_btn)
        try:
            from core import mouse_control
            mouse_control.add_listener(
                lambda on: self._invoke_sig.emit(self._style_mouse_btn))
        except Exception as e:
            print(f"[UI] Mouse control unavailable: {e}")
        # While a task runs, the same button shows which step IRA is on.
        self._task_status = ""
        try:
            from core import task_agent

            def _on_task_status(text):
                def _apply():
                    self._task_status = text
                    self._style_mouse_btn()
                self._invoke_sig.emit(_apply)
            task_agent.add_status_listener(_on_task_status)
        except Exception as e:
            print(f"[UI] Task agent unavailable: {e}")
        self._style_mouse_btn()

        fs_btn = _IconButton("Fullscreen", "maximize", color=C.SECONDARY, fixed_h=32)
        fs_btn.set_icon_color(C.MUTED)
        fs_btn.set_badge("F11", C.MUTED)
        fs_btn.clicked.connect(self._toggle_fullscreen)
        lay.addWidget(fs_btn)

        return w

    def _on_see_screen(self):
        """
        'See Screen' button: HIDE IRA's own window, capture the screen, restore
        IRA, then send that exact shot to the vision module. Because the window
        is provably hidden at the moment of capture, IRA's own interface is
        excluded — it sees only the rest of the desktop.
        """
        try:
            from actions.screen_processor import _capture_screen
        except Exception as e:
            print(f"[UI] Cannot import screen capture: {e}")
            return

        self.hide()
        QApplication.processEvents()
        time.sleep(0.35)                 # let the OS actually remove the window
        QApplication.processEvents()

        image_bytes = mime = None
        try:
            image_bytes, mime = _capture_screen()
        except Exception as e:
            print(f"[UI] Screen capture failed: {e}")

        self.show()
        self.raise_()
        self.activateWindow()

        if image_bytes and self.on_screen_captured:
            threading.Thread(
                target=self.on_screen_captured,
                args=(image_bytes, mime),
                daemon=True,
            ).start()
        elif self.on_text_command:
            self._run_text(
                "Use screen_process to look at my screen and tell me what "
                "you see, in English, addressing me as Yuvan.")

    def _on_interrupt(self):
        self._log.append_log("SYS: Interrupt requested")
        if self.on_interrupt:
            threading.Thread(target=self.on_interrupt, daemon=True).start()

    def _on_live_screen(self):
        from actions.screen_overlay import FloatingCaptureButton

        def on_capture(image_bytes, mime):
            if image_bytes and self.on_live_screen:
                threading.Thread(
                    target=self.on_live_screen,
                    args=(image_bytes, mime),
                    daemon=True,
                ).start()

        FloatingCaptureButton.show_snap_button(on_capture=on_capture)
        self._log.append_log("SYS: Snap button shown — click it to capture full screen")
        self.showMinimized()

    def _on_hand_gesture(self):
        self._gesture_active = not self._gesture_active
        if self._gesture_active:
            self._log.append_log("SYS: Hand gesture control starting…")
        else:
            self._log.append_log("SYS: Hand gesture control stopped")
        if self.on_hand_gesture:
            threading.Thread(target=self.on_hand_gesture, daemon=True).start()

    def _build_input_row(self) -> QHBoxLayout:
        row = QHBoxLayout(); row.setSpacing(6)
        self._input = QLineEdit()
        self._input.setPlaceholderText("Type a command or question…")
        self._input.setFont(_font(T.BODY))
        self._input.setFixedHeight(36)
        self._input.setAccessibleName("Command input")
        ph = self._input.palette()
        ph.setColor(QPalette.ColorRole.PlaceholderText, qcol(C.MUTED, 200))
        self._input.setPalette(ph)
        self._input.setStyleSheet(f"""
            QLineEdit {{
                background: rgba(16, 18, 20, 0.55);
                color: {C.TEXT};
                border: 1px solid rgba(255, 255, 255, 0.08);
                border-radius: {R.MD}px;
                padding: 2px 12px;
                selection-background-color: rgba({C.BLUE_RGB}, 0.35);
            }}
            QLineEdit:hover {{ border: 1px solid rgba(255, 255, 255, 0.14); }}
            QLineEdit:focus {{
                background: rgba(16, 18, 20, 0.78);
                border: 1px solid rgba({C.BLUE_RGB}, 0.55);
            }}
        """)
        self._input.returnPressed.connect(self._send)
        row.addWidget(self._input)

        send = _IconButton("", "arrow-right", color=C.TEXT_MED, fixed_h=36, square=True)
        send.setAccessibleName("Send")
        send.setToolTip("Send (Enter)")
        send.clicked.connect(self._send)
        row.addWidget(send)
        return row

    def _build_content_panel(self) -> QWidget:
        """
        Collapsible panel below the HUD — shows search results, news, briefings.
        Hidden by default; appears when show_content() is called.
        """
        w = QWidget()
        w.setObjectName("ContentPanel")
        w.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        w.setStyleSheet(f"""
            QWidget#ContentPanel {{
                background: rgba(16, 18, 20, 0.40);
                border: 1px solid rgba({C.BLUE_RGB}, 0.10);
                border-radius: 16px;
            }}
        """)
        w.hide()

        lay = QVBoxLayout(w)
        lay.setContentsMargins(18, 12, 18, 14)
        lay.setSpacing(6)

        hdr = QHBoxLayout(); hdr.setSpacing(8)

        dot = QLabel()
        dot.setPixmap(icon_pm("sparkles", C.BLUE, 14))
        hdr.addWidget(dot)

        self._content_title_lbl = QLabel("BRIEFING")
        self._content_title_lbl.setFont(_font(10, QFont.Weight.DemiBold))
        self._content_title_lbl.setStyleSheet(
            f"color: {C.PRI}; background: transparent; letter-spacing: 1px;"
        )
        hdr.addWidget(self._content_title_lbl)
        hdr.addStretch()

        self._content_ts_lbl = QLabel("")
        self._content_ts_lbl.setFont(_font(8))
        self._content_ts_lbl.setStyleSheet(f"color: {C.MUTED}; background: transparent;")
        hdr.addWidget(self._content_ts_lbl)

        dismiss = QLabel()
        dismiss.setPixmap(icon_pm("x", C.MUTED, 12))
        dismiss.setCursor(Qt.CursorShape.PointingHandCursor)
        dismiss.mousePressEvent = lambda _e: w.hide()
        hdr.addWidget(dismiss)
        lay.addLayout(hdr)

        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"border: none; border-top: 1px solid rgba({C.BLUE_RGB}, 0.08);")
        lay.addWidget(sep)

        self._content_display = QTextEdit()
        self._content_display.setReadOnly(True)
        self._content_display.setFont(_font(9))
        self._content_display.setFixedHeight(140)
        self._content_display.setStyleSheet(f"""
            QTextEdit {{
                background: rgba(7, 7, 7, 0.35);
                color: {C.TEXT};
                border: 1px solid rgba({C.BLUE_RGB}, 0.06);
                border-radius: 12px;
                padding: 8px 12px;
                selection-background-color: {C.PRI_GHO};
            }}
            QScrollBar:vertical {{
                background: {C.BG}; width: 4px; border: none;
            }}
            QScrollBar::handle:vertical {{
                background: rgba({C.BLUE_RGB}, 0.15); border-radius: 2px; min-height: 16px;
            }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                height: 0; border: none;
            }}
        """)
        lay.addWidget(self._content_display)

        return w

    def _show_content(self, title: str, text: str):
        self._content_title_lbl.setText(title.upper()[:48])
        self._content_ts_lbl.setText(time.strftime("%H:%M:%S"))
        self._content_display.setPlainText(text)
        self._content_display.moveCursor(
            self._content_display.textCursor().MoveOperation.Start
        )
        self._content_panel.show()

    def _build_footer(self) -> QWidget:
        w = QWidget()
        w.setFixedHeight(28)
        w.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        lay = QHBoxLayout(w)
        lay.setContentsMargins(16, 0, 16, 0)
        lay.setSpacing(12)

        def _pill(txt, color=C.MUTED):
            l = QLabel(txt)
            l.setFont(_font(8))
            l.setStyleSheet(f"color: {color}; background: transparent; letter-spacing: 0.5px;")
            return l

        lay.addWidget(_pill("F4  MUTE"))
        lay.addWidget(_pill("F11  FULLSCREEN"))
        lay.addStretch()

        dot = QLabel()
        dot.setPixmap(icon_pm("circle", C.GREEN, 7))
        lay.addWidget(dot)
        lay.addWidget(_pill("ACTIVE", C.GREEN))
        lay.addWidget(_pill("12ms", C.BLUE))
        lay.addStretch()

        ver = QLabel("IRA  V1.0")
        ver.setFont(_font(8))
        ver.setStyleSheet(f"color: {C.MUTED}; background: transparent; letter-spacing: 1px;")
        lay.addWidget(ver)
        return w

    def _on_file_selected(self, path: str):
        self._current_file = path
        p    = Path(path)
        cat  = _file_category(p)
        icon_name, _ = _FILE_ICONS.get(cat, _FILE_ICONS["unknown"])
        try:
            size = _fmt_size(p.stat().st_size)
        except OSError:
            size = "--"              # file vanished — keep the UI alive, log below
        self._file_hint.setText(f"{icon_name}  {p.name}  ·  {size}  ·  Tell IRA what to do with it")
        self._log.append_log(f"FILE: {p.name} ({size}) loaded")
        if self.on_text_command:
            msg = (
                f"[FILE_UPLOADED] path={path} | name={p.name} | "
                f"type={p.suffix.lstrip('.')} | size={size} | "
                f"Briefly tell the user you can see the file '{p.name}' "
                f"({size}) has been uploaded and ask what they'd like to do with it."
            )
            self._run_text(msg)

    def notify_phone_connected(self) -> None:
        if self._remote_overlay and self._remote_overlay.isVisible():
            self._remote_overlay.mark_connected()

    def _open_smart_home(self):
        """Left-panel Smart Home button -> dedicated Smart Home overlay."""
        if getattr(self, "_smart_home_overlay", None):
            self._smart_home_overlay._do_close()
        cw = self.centralWidget()
        ow, oh = SmartHomeOverlay._OW, SmartHomeOverlay._OH
        ov = SmartHomeOverlay(parent=cw)
        ov.setGeometry(
            (cw.width()  - ow) // 2,
            (cw.height() - oh) // 2,
            ow, oh,
        )
        ov.closed.connect(lambda: setattr(self, "_smart_home_overlay", None))
        self._smart_home_overlay = ov
        ov.show()
        ov.raise_()
        self._log.append_log("SYS: Smart Home panel opened")

    def _open_hand_control(self):
        """Left-panel Hand Control button -> embedded barehands air-board."""
        if getattr(self, "_hand_control_overlay", None):
            self._hand_control_overlay._do_close()
        try:
            from core.settings_store import load_profile
            user = (load_profile().get("name") or "default").strip() or "default"
        except Exception:
            user = "default"
        cw = self.centralWidget()
        ow, oh = cw.width() - 48, cw.height() - 48
        ov = HandControlOverlay(user=user, parent=cw)
        ov.setGeometry(
            (cw.width() - ow) // 2,
            (cw.height() - oh) // 2,
            ow, oh,
        )
        ov.closed.connect(lambda: setattr(self, "_hand_control_overlay", None))
        self._hand_control_overlay = ov
        ov.show()
        ov.raise_()
        self._log.append_log(f"SYS: Hand Control opened for {user}")

    def _open_remote(self):
        if not self.on_remote_clicked:
            self._log.append_log("SYS: Dashboard not running — remote unavailable.")
            return
        result = self.on_remote_clicked()
        if not result:
            self._log.append_log("SYS: Could not generate remote key.")
            return
        url    = result[0]
        key    = result[1]
        auto   = result[2] if len(result) >= 3 else ""
        manual = result[3] if len(result) >= 4 else url
        if self._remote_overlay:
            self._remote_overlay._do_close()
        cw  = self.centralWidget()
        ow, oh = RemoteKeyOverlay._OW, RemoteKeyOverlay._OH
        ov  = RemoteKeyOverlay(url, key, auto_login_url=auto, manual_url=manual,
                               expiry_secs=600, parent=cw)
        ov.set_new_key_callback(self.on_remote_clicked)
        ov.setGeometry(
            (cw.width()  - ow) // 2,
            (cw.height() - oh) // 2,
            ow, oh,
        )
        ov.closed.connect(lambda: setattr(self, '_remote_overlay', None))
        ov.show()
        self._remote_overlay = ov
        self._log.append_log(f"SYS: Remote key generated — manual: {manual or url}")

    def _toggle_mute(self):
        self._muted = not self._muted
        self.hud.muted = self._muted
        self._style_mute_btn()
        if self._muted:
            self._apply_state("MUTED")
            self._log.append_log("SYS: Microphone muted.")
        else:
            self._apply_state("LISTENING")
            self._log.append_log("SYS: Microphone active.")

    def _toggle_mouse_control(self):
        try:
            from core import mouse_control
            on = mouse_control.toggle()
        except Exception as e:
            self._log.append_log(f"SYS: Mouse control unavailable: {e}")
            return
        self._style_mouse_btn()
        self._log.append_log("SYS: Computer control ON — say \"computer control off\" or press Ctrl+Shift+M to stop."
                             if on else "SYS: Computer control OFF.")

    def _style_mouse_btn(self):
        btn = getattr(self, "_mouse_btn", None)
        if btn is None:
            return
        try:
            from core import mouse_control
            on = mouse_control.is_enabled()
        except Exception:
            on = False
        task = getattr(self, "_task_status", "")
        if on and task:
            btn.set_text(task)          # elided to fit by the button
            btn.set_color(C.TEXT)
            btn.set_icon_color(C.WARN)
            btn.set_badge("Esc stops", C.WARN)
            btn.setToolTip(task)
        elif on:
            btn.set_text("Computer control")
            btn.set_color(C.TEXT)
            btn.set_icon_color(C.WARN)
            btn.set_badge("On", C.WARN)
        else:
            btn.set_text("Computer control")
            btn.set_color(C.SECONDARY)
            btn.set_icon_color(C.MUTED)
            btn.set_badge("Off", C.MUTED)

    def _style_mute_btn(self):
        if self._muted:
            self._mute_btn._icon = "mic-off"
            self._mute_btn.set_icon_color(C.ERROR)
            self._mute_btn.set_badge("Muted", C.ERROR)
        else:
            self._mute_btn._icon = "mic"
            self._mute_btn.set_icon_color(C.GREEN)
            self._mute_btn.set_badge("Listening", C.GREEN)
        self._mute_btn.setToolTip("Mute or unmute the microphone (F4)")

    def _send(self):
        txt = self._input.text().strip()
        if not txt: return
        self._input.clear()
        _si = getattr(self, "_self_improve", None)
        if _si is not None and _si.isVisible():   # Self Improve tab is open
            _si.handle(txt)
            return
        self._log.append_log(f"You: {txt}")
        if self.on_text_command:
            self._run_text(txt)

    def _apply_state(self, state: str):
        self.hud.state    = state
        self.hud.speaking = (state == "SPEAKING")

    def _apply_ai_provider(self, provider: str):
        name = (provider or "").strip().lower()
        if name in {"gemini", "google", "google gemini"}:
            value = "Gemini"
        elif name in {"xkiro", "xkıro"}:
            value = "Xkiro"
        elif name in {"local_gguf", "local", "llama", "llama.cpp"}:
            value = "Local model"
        elif name:
            value = name.replace("_", " ").title()
        else:
            value = "—"
        card = getattr(self, "_header_cards", {}).get("AI MODEL")
        if card:
            card.set_value(value)

    def _check_config(self) -> bool:
        if not API_FILE.exists(): return False
        try:
            d = json.loads(API_FILE.read_text(encoding="utf-8"))
            return bool(d.get("gemini_api_key")) and bool(d.get("os_system"))
        except Exception:
            return False

    def _show_face_lock(self):
        try:
            from core.face_lock_ui import FaceLockOverlay
        except Exception as e:
            # Never leave the owner locked out because of a missing dependency.
            print(f"[FaceLock] Disabled: {e}")
            self._on_face_unlocked("unavailable")
            return
        cw = self.centralWidget()
        ov = FaceLockOverlay(cw)
        ov.setGeometry(cw.rect())
        ov.unlocked.connect(self._on_face_unlocked)
        self._face_lock = ov
        ov.start()

    def _on_face_unlocked(self, how: str):
        if self._face_lock is not None:
            self._face_lock.hide()
        self._unlocked = True
        from core.user_profile import address_name as _user_name
        msg = {
            "enrolled": f"SYS: Face enrolled. Welcome, {_user_name()}.",
            "face": f"SYS: Face verified. Welcome back, {_user_name()}.",
            "password": "SYS: Unlocked with password.",
        }.get(how)
        if msg:
            self._log.append_log(msg)
        if not self._ready:
            self._show_setup()

    @staticmethod
    def _needs_onboarding() -> bool:
        try:
            from core.onboarding import needs_onboarding
            return needs_onboarding()
        except Exception as e:
            print(f"[Onboarding] check failed: {e}")
            return False

    def _show_onboarding(self):
        """First-run (or reset) onboarding: keys, Ollama, profile, personality."""
        try:
            from core.onboarding_ui import OnboardingOverlay
        except Exception as e:
            print(f"[Onboarding] unavailable, falling back to key setup: {e}")
            self._show_key_setup()
            return
        if self._overlay:
            self._overlay.hide()
        cw = self.centralWidget()
        dim = QWidget(cw)
        dim.setStyleSheet("background: rgba(0, 0, 0, 150);")
        dim.setGeometry(cw.rect())
        dim.show()
        self._onboard_dim = dim
        ov = OnboardingOverlay(cw)
        ow = min(OnboardingOverlay._OW, cw.width() - 32)
        oh = min(OnboardingOverlay._OH, cw.height() - 32)
        ov.setGeometry((cw.width() - ow) // 2, (cw.height() - oh) // 2, ow, oh)
        ov.finished.connect(self._on_onboarding_done)
        ov.show()
        ov.raise_()
        self._overlay = ov
        # Keep the dim + card centred whenever the window resizes (the first
        # run can open before the window reaches its final size).
        cw.installEventFilter(self)
        self._log.append_log("SYS: Welcome! Let's set IRA up for you.")

    def _on_onboarding_done(self, profile: dict):
        if self._overlay:
            self._overlay.hide()
            self._overlay.deleteLater()
            self._overlay = None
        if self._onboard_dim:
            self._onboard_dim.hide()
            self._onboard_dim.deleteLater()
            self._onboard_dim = None
        from core.user_profile import greeting
        text = greeting()
        self._log.append_log(f"IRA: {text}")
        if self._ready and self.on_onboarded:
            # IRA was already running (onboarding was reset from Settings).
            self.on_onboarded(text)
        else:
            self._pending_greeting = text
        self._ready = True
        self._apply_state("LISTENING")

    def eventFilter(self, obj, event):
        if (event.type() == event.Type.Resize and obj is self.centralWidget()
                and getattr(self, "_onboard_dim", None) is not None):
            self._layout_onboarding()
        return super().eventFilter(obj, event)

    def _layout_onboarding(self):
        cw = self.centralWidget()
        if self._onboard_dim is not None:
            self._onboard_dim.setGeometry(cw.rect())
        ov = self._overlay
        if ov is not None and type(ov).__name__ == "OnboardingOverlay":
            ow, oh = min(ov._OW, cw.width() - 32), min(ov._OH, cw.height() - 32)
            ov.setGeometry((cw.width() - ow) // 2, (cw.height() - oh) // 2, ow, oh)

    def reset_onboarding(self):
        """Settings -> Profile -> Reset onboarding."""
        from core.user_profile import reset_profile
        backup = reset_profile()
        if backup:
            self._log.append_log(f"SYS: Profile saved aside to {backup.name}; starting onboarding.")
        self._show_onboarding()

    def _show_setup(self):
        if self._needs_onboarding():
            self._show_onboarding()
            return
        self._show_key_setup()

    def _show_key_setup(self):
        ov = SetupOverlay(self.centralWidget())
        cw = self.centralWidget()
        ow, oh = 460, 420
        ov.setGeometry(
            (cw.width()  - ow) // 2,
            (cw.height() - oh) // 2,
            ow, oh,
        )
        ov.done.connect(self._on_setup_done)
        ov.show()
        self._overlay = ov

    def _on_setup_done(self, key: str, os_name: str):
        os.makedirs(CONFIG_DIR, exist_ok=True)
        API_FILE.write_text(
            json.dumps({"gemini_api_key": key, "os_system": os_name}, indent=4),
            encoding="utf-8",
        )
        self._ready = True
        if self._overlay:
            self._overlay.hide()
            self._overlay = None
        self._apply_state("LISTENING")
        self._log.append_log(f"SYS: Initialised. OS={os_name.upper()}. IRA online.")


class _RootShim:
    def __init__(self, app: QApplication):
        self._app = app
    def mainloop(self):
        self._app.exec()
    def protocol(self, *_):
        pass


class JarvisUI:
    def __init__(self, face_path: str, size=None):
        try:
            from core.branding import set_windows_app_id
            set_windows_app_id()
        except Exception:
            pass
        self._app = QApplication.instance() or QApplication(sys.argv)
        self._app.setStyle("Fusion")
        self._app.setApplicationName("IRA")
        try:
            from core.branding import app_icon
            self._app.setWindowIcon(app_icon())
        except Exception as e:
            print(f"[Branding] icon not loaded: {e}")
        self._win = MainWindow(face_path)
        self._win.setWindowIcon(self._app.windowIcon())
        self._win.show()
        self.root = _RootShim(self._app)
        # Self-updater: checks GitHub, downloads quietly, offers a restart.
        from core.update_toast import attach as _attach_updater
        self._updates = _attach_updater(self._win)
        self._win._update_toast = self._updates.toast if self._updates else None

    def check_for_updates(self) -> None:
        """Manual check (e.g. from a voice command); shows the result as a toast."""
        if self._updates:
            self._win._invoke_sig.emit(self._updates.check_now)

    @property
    def muted(self) -> bool:
        return self._win._muted

    @muted.setter
    def muted(self, v: bool):
        # Widgets may only be touched on the Qt thread; callers are often workers.
        def _apply():
            if v != self._win._muted:
                self._win._toggle_mute()
        self._win._invoke_sig.emit(_apply)

    @property
    def current_file(self) -> str | None:
        return self._win._drop_zone.current_file()

    @property
    def on_text_command(self):
        return self._win.on_text_command

    @on_text_command.setter
    def on_text_command(self, cb):
        self._win.on_text_command = cb

    @property
    def on_remote_clicked(self):
        return self._win.on_remote_clicked

    @on_remote_clicked.setter
    def on_remote_clicked(self, cb):
        self._win.on_remote_clicked = cb

    @property
    def on_screen_captured(self):
        return self._win.on_screen_captured

    @on_screen_captured.setter
    def on_screen_captured(self, cb):
        self._win.on_screen_captured = cb

    @property
    def on_interrupt(self):
        return self._win.on_interrupt

    @on_interrupt.setter
    def on_interrupt(self, cb):
        self._win.on_interrupt = cb

    @property
    def on_live_screen(self):
        return self._win.on_live_screen

    @on_live_screen.setter
    def on_live_screen(self, cb):
        self._win.on_live_screen = cb

    @property
    def on_hand_gesture(self):
        return self._win.on_hand_gesture

    @on_hand_gesture.setter
    def on_hand_gesture(self, cb):
        self._win.on_hand_gesture = cb

    def notify_phone_connected(self) -> None:
        self._win._invoke_sig.emit(self._win.notify_phone_connected)

    def set_state(self, state: str):
        self._win._state_sig.emit(state)

    def set_input_level(self, level: float):
        """Microphone loudness 0..1; makes the orb move fast while the user talks."""
        self._win.hud.set_mic_level(level)

    def set_output_level(self, level: float):
        """IRA's speech loudness 0..1; makes the orb pulse with the voice."""
        self._win.hud.set_voice_level(level)

    def set_ai_provider(self, provider: str):
        """Thread-safe update of the model badge in the IRA header."""
        self._win._provider_sig.emit(provider)

    def request_confirmation(self, title: str, detail: str):
        """Show a user-controlled confirmation dialog on the Qt thread."""
        self._win.request_confirmation(title, detail)

    def write_log(self, text: str):
        self._win._log_sig.emit(text)

    def wait_for_api_key(self):
        while not (self._win._ready and self._win._unlocked):
            time.sleep(0.1)

    def show_content(self, title: str, text: str):
        """Thread-safe: display content in the panel below the HUD."""
        self._win._content_sig.emit(title[:48], text[:50000])

    def start_speaking(self):
        self.set_state("SPEAKING")

    def stop_speaking(self):
        if not self.muted:
            self.set_state("LISTENING")
