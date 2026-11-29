from PyQt6.QtCore import (Qt, QRectF, pyqtSignal, QTimer, QPointF)
from PyQt6.QtGui import (QPainter, QPen, QBrush, QColor, QFont, QPixmap, QFontMetrics)
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QFrame, QPushButton, QScrollArea, QComboBox, QLineEdit)
from pathlib import Path
from core.ui import C, qcol, icon_pm, _add_glass_shadow, _font, _brush, _pen
from memory.config_manager import get_plugin_enabled, save_plugin_enabled, get_plugin_config, get_input_device, get_output_device, save_input_device, save_output_device, AVAILABLE_VOICES, DEFAULT_VOICE, DEFAULT_UI_COLOR

# ── Ported Overlays from Mark-LIII ───────────────────────────────────────────

class _HudOverlay(QWidget):
    """Base for the floating panels placed by hand over the HUD."""
    def hideEvent(self, e):
        p = self.parentWidget()
        if p is not None:
            p.update(self.geometry())
        super().hideEvent(e)

    def closeEvent(self, e):
        p = self.parentWidget()
        if p is not None:
            p.update(self.geometry())
        super().closeEvent(e)

class MemoryOverlay(_HudOverlay):
    """Everything JARVIS has stored about you."""
    _OW = 520
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            MemoryOverlay {{
                background: rgba(0, 6, 10, 246);
                border: 1px solid {C.BORDER};
                border-radius: 6px;
            }}
        """)
        self.setFixedWidth(self._OW)
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(20, 16, 20, 16)
        self._lay.setSpacing(5)
        self._rebuild()

    def _clear_layout(self):
        while self._lay.count():
            item = self._lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide(); w.deleteLater()
            sub = item.layout()
            if sub is not None:
                while sub.count():
                    si = sub.takeAt(0)
                    sw = si.widget()
                    if sw is not None:
                        sw.hide(); sw.deleteLater()
                sub.deleteLater()

    def _rebuild(self):
        self._clear_layout()
        from memory.memory_manager import all_entries_for_ui
        hdr = QLabel("🧠  WHAT I REMEMBER")
        hdr.setFont(_font(12, QFont.Weight.Bold))
        hdr.setStyleSheet(f"color: {C.BLUE}; background: transparent;")
        self._lay.addWidget(hdr)
        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color: {C.BORDER}; margin: 2px 0;")
        self._lay.addWidget(sep)
        rows = all_entries_for_ui()
        if not rows:
            empty = QLabel("Nothing stored yet.")
            empty.setFont(_font(9))
            empty.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent;")
            self._lay.addWidget(empty)
        else:
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFixedHeight(min(420, 34 * len(rows) + 10))
            scroll.setStyleSheet(f"background: transparent; border: none;")
            inner = QWidget(); inner.setStyleSheet("background: transparent;")
            ilay = QVBoxLayout(inner); ilay.setContentsMargins(0,0,0,0); ilay.setSpacing(3)
            for r in rows:
                line = QHBoxLayout(); line.setSpacing(6)
                txt = QLabel(f"<b>{r['key'].replace('_', ' ')}</b> — {r['value']}")
                txt.setFont(_font(8))
                txt.setStyleSheet(f"color: {C.TEXT}; background: transparent;")
                line.addWidget(txt, 1)
                meta = QLabel(f"{r['category'][:4]} · {r['updated'] or '—'}")
                meta.setFont(_font(7))
                meta.setStyleSheet(f"color: {C.MUTED}; background: transparent;")
                line.addWidget(meta)
                ilay.addLayout(line)
            scroll.setWidget(inner)
            self._lay.addWidget(scroll)

        close_btn = QPushButton("CLOSE")
        close_btn.setFixedHeight(30)
        close_btn.setStyleSheet(f"color: {C.TEXT_MED}; border: 1px solid {C.BORDER};")
        close_btn.clicked.connect(self.hide)
        self._lay.addWidget(close_btn)
        self.adjustSize()

class PluginManagerOverlay(_HudOverlay):
    _OW = 420
    def __init__(self, plugins: list[dict], parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"background: rgba(0, 6, 10, 245); border: 1px solid {C.BORDER}; border-radius: 6px;")
        self.setFixedWidth(self._OW)
        lay = QVBoxLayout(self); lay.setContentsMargins(20, 16, 20, 16); lay.setSpacing(6)
        lay.addWidget(QLabel("🧩  PLUGIN MANAGER"))
        for p in plugins:
            row = QHBoxLayout(); row.setSpacing(6)
            lbl = QLabel(p["name"] if p["valid"] else f"{p['name']} (⚠)")
            lbl.setStyleSheet(f"color: {C.TEXT}; background: transparent;")
            row.addWidget(lbl, 1)
            btn = QPushButton("ON" if p["enabled"] else "OFF")
            btn.clicked.connect(lambda _, n=p["name"]: self._toggle(n))
            row.addWidget(btn)
            lay.addLayout(row)
        self.adjustSize()

    def _toggle(self, name: str):
        enabled = get_plugin_enabled(name)
        save_plugin_enabled(name, not enabled)
