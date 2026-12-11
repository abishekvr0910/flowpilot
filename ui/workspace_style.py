"""Feature 19: Native workspace themes and safe page scrolling."""

import logging
import re
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QObject, QEvent, QPointF
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QLabel, QFrame, QVBoxLayout, QApplication, QComboBox, QAbstractScrollArea

logger = logging.getLogger("FlowPilot.WorkspaceStyle")


_DARK_STYLE = """
QMainWindow, QDialog, QWidget#WorkspacePage { background: #101715; color: #edf3ee; }
QWidget { font-family: 'Segoe UI'; font-size: 13px; }
QLabel { color: #edf3ee; background: transparent; border: none; }
QLabel[role="muted"] { color: #a5b5ac; }
QLabel[role="eyebrow"] { color: #a5b5ac; font-size: 11px; font-weight: 600; }
QLabel[role="title"] { font-size: 28px; font-weight: 600; }
QLabel[role="hero"] { font-size: 34px; font-weight: 600; }
QLabel[role="section"] { font-size: 17px; font-weight: 600; }
QLabel[role="shortcut"] { color: #c4efd0; font-size: 25px; font-weight: 600; }
QLabel[role="metric"] { font-family: 'Georgia'; font-size: 32px; font-weight: 600; }
QFrame[role="surface"] { background: #19241f; border: 1px solid #304139; border-radius: 16px; }
QFrame[role="heroSurface"] { background: #203129; border: 1px solid #3c5446; border-radius: 18px; }
QWidget#Sidebar { background: #141e19; border-right: 1px solid #304139; }
QPushButton, QToolButton {
    color: #edf3ee; background: #24332b; border: 1px solid #405449;
    border-radius: 8px; padding: 9px 14px; font-weight: 600;
}
QPushButton:hover, QToolButton:hover { background: #30473a; border-color: #8cae98; }
QPushButton:focus, QToolButton:focus, QComboBox:focus, QLineEdit:focus { border: 2px solid #b8eac6; }
QPushButton:disabled, QToolButton:disabled { color: #84958b; background: #1b2720; border-color: #304139; }
QPushButton#primaryBtn { background: #c4efd0; color: #122319; border-color: #c4efd0; }
QPushButton#primaryBtn:hover { background: #dbf8e2; }
QPushButton[role="nav"] { text-align: left; background: transparent; border: 1px solid transparent; padding: 9px 12px; color: #a5b5ac; }
QPushButton[role="nav"]:hover { background: #24332b; color: #edf3ee; }
QPushButton[role="nav"]:checked { background: #2a4033; color: #d2f6dc; border-color: #405449; }
QPushButton[role="nav"]:focus { border-color: #b8eac6; }
QToolButton[role="companionTile"] { background: #19241f; padding: 10px; }
QToolButton[role="companionTile"]:checked { background: #2a4033; border: 2px solid #b8eac6; }
QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QTableWidget {
    background: #111b16; color: #edf3ee; border: 1px solid #405449;
    border-radius: 7px; padding: 8px; selection-background-color: #405f4c; selection-color: #ffffff;
}
QComboBox::drop-down { subcontrol-origin: border; subcontrol-position: center right; width: 30px; border: none; background: transparent; }
QComboBox::down-arrow { image: url("@CHEVRON@"); width: 12px; height: 12px; }
QComboBox QAbstractItemView { background: #19241f; color: #edf3ee; selection-background-color: #405f4c; }
QProgressBar { background: #24332b; border: 1px solid #405449; border-radius: 6px; }
QProgressBar::chunk { background: #8cae98; border-radius: 5px; }
QCheckBox, QRadioButton { color: #edf3ee; spacing: 9px; padding: 3px; }
QCheckBox::indicator, QRadioButton::indicator { width: 14px; height: 14px; border: 1px solid #84958b; background: #111b16; }
QCheckBox::indicator { border-radius: 4px; }
QRadioButton::indicator { border-radius: 8px; }
QCheckBox::indicator:hover, QRadioButton::indicator:hover { border-color: #b8eac6; }
QCheckBox::indicator:checked { background: #c4efd0; border-color: #c4efd0; image: url("@CHECK@"); }
QRadioButton::indicator:checked { background: #111b16; border: 5px solid #c4efd0; width: 6px; height: 6px; }
QTabWidget::pane { border: none; background: #101715; }
QTabBar::tab { color: #a5b5ac; background: #141e19; padding: 10px 14px; border-bottom: 2px solid transparent; }
QTabBar::tab:selected { color: #c4efd0; border-bottom-color: #c4efd0; }
QTabBar::tab:hover { background: #24332b; }
QScrollArea { background: transparent; border: none; }
QScrollBar:vertical { background: #141e19; width: 10px; margin: 0; }
QScrollBar::handle:vertical { background: #52695b; min-height: 28px; border-radius: 5px; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: none; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QTableCornerButton::section { background: #24332b; border: none; }
QHeaderView::section { background: #24332b; color: #a5b5ac; border: none; padding: 8px; }
QToolTip { background: #edf3ee; color: #101715; border: 1px solid #405449; padding: 6px; }
"""


_SAND_COLORS = {
    "#101715": "#f5f4f0", "#edf3ee": "#252923", "#a5b5ac": "#656a62",
    "#c4efd0": "#d98925", "#19241f": "#ffffff", "#304139": "#e8e6df",
    "#203129": "#fffaf2", "#3c5446": "#e7dfd2", "#141e19": "#faf9f5",
    "#24332b": "#ffffff", "#405449": "#dedbd2", "#30473a": "#fff1dc",
    "#8cae98": "#d98925", "#b8eac6": "#bd6a08", "#84958b": "#898d86",
    "#1b2720": "#f0efea", "#122319": "#30210e", "#dbf8e2": "#ffbc6c",
    "#2a4033": "#fff0d6", "#d2f6dc": "#614017", "#111b16": "#ffffff",
    "#405f4c": "#ffdcaa", "#52695b": "#c7c4ba",
}


_ASSETS = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent)) / "assets" / "ui"
_DARK_STYLE = (_DARK_STYLE.replace("@CHEVRON@", (_ASSETS / "chevron-down.png").as_posix())
               .replace("@CHECK@", (_ASSETS / "check.png").as_posix()))


def _replace_colors(css, colors):
    return re.sub(
        r"#[0-9a-fA-F]{6}\b",
        lambda match: colors.get(match.group(0).lower(), match.group(0)),
        css,
    )


def _luminance(color):
    channels = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(first, second):
    """WCAG contrast ratio of two #rrggbb colors."""
    light, dark = sorted((_luminance(first), _luminance(second)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


_INK, _PAPER = "#252923", "#ffffff"
_BACKGROUND_RE = re.compile(r"background(?:-color)?\s*:[^;}]*?(#[0-9a-fA-F]{6})")
_TEXT_RE = re.compile(r"(?<![-\w])(color\s*:\s*)(#ffffff|white)\b", re.IGNORECASE)


def _readable_text(css):
    """On a light theme white text turns dark, unless its own background needs white."""
    def block(match):
        rule = match.group(0)
        background = _BACKGROUND_RE.search(rule)
        keep_white = background and contrast(_PAPER, background.group(1)) > contrast(_INK, background.group(1))
        text = _PAPER if keep_white else _INK
        has_text = re.search(r"(?<![-\w])color\s*:", rule)
        if keep_white and not has_text and "{" not in rule:
            return rule.rstrip().rstrip(";") + f"; color: {text};"  # an inline colored button
        return _TEXT_RE.sub(rf"\g<1>{text}", rule)

    if "{" not in css:
        return block(re.match(r"(?s).*", css))
    return re.sub(r"[^{}]*\{[^{}]*\}", block, css)


def workspace_style(theme="sand"):
    """Return the shared QSS for the selected local appearance."""
    if theme == "obsidian":
        return _DARK_STYLE
    return _replace_colors(_DARK_STYLE, _SAND_COLORS)


WORKSPACE_STYLE = workspace_style()


def shortcut_text(hotkey, default="Ctrl+Shift+Space"):
    """A stored shortcut ("<ctrl>+<shift>+<space>") as people write it ("Ctrl+Shift+Space")."""
    keys = str(hotkey or default).replace("<", "").replace(">", "").split("+")
    return "+".join(key.strip()[:1].upper() + key.strip()[1:] for key in keys if key.strip())


def label(text, role="muted", parent=None):
    widget = QLabel(text, parent)
    widget.setProperty("role", role)
    widget.setTextFormat(Qt.PlainText)
    widget.setWordWrap(True)
    return widget


def surface(role="surface"):
    frame = QFrame()
    frame.setProperty("role", role)
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(22, 20, 22, 20)
    layout.setSpacing(12)
    return frame, layout


def harmonize_legacy_styles(root, theme="sand", *, include_root=True):
    """Recolor existing widget-local QSS without changing semantic warning colors.

    Original declarations are retained so switching themes never recolors an already
    recolored value or loses a widget's own control-specific styling.
    """
    from PySide6.QtWidgets import QWidget
    legacy_to_dark = {
        "#0b0f19": "#101715", "#0f172a": "#111b16", "#1e293b": "#19241f",
        "#334155": "#304139", "#475569": "#405449", "#94a3b8": "#a5b5ac",
        "#64748b": "#a5b5ac", "#cbd5e1": "#edf3ee", "#e2e8f0": "#edf3ee",
        "#f8fafc": "#edf3ee", "#38bdf8": "#c4efd0", "#0284c7": "#405f4c",
        "#0369a1": "#405f4c", "#243247": "#24332b", "#131e33": "#141e19",
        "#172554": "#203129", "#1e40af": "#3c5446", "#1e1b4b": "#203129",
        "#4338ca": "#3c5446", "#a5b4fc": "#a5b5ac",
    }
    colors = {key: (_SAND_COLORS.get(value, value) if theme != "obsidian" else value)
              for key, value in legacy_to_dark.items()}
    if theme != "obsidian":
        colors.update(_SAND_COLORS)
    widgets = ([root] if include_root else []) + root.findChildren(QWidget)
    for widget in widgets:
        original = widget.property("_fp_original_qss")
        if original is None:
            original = widget.styleSheet()
            widget.setProperty("_fp_original_qss", original)
        if original:
            recolored = _replace_colors(original, colors)
            if theme != "obsidian":
                recolored = _readable_text(recolored)
            if recolored != widget.styleSheet():
                widget.setStyleSheet(recolored)


class WheelGuardEventFilter(QObject):
    """One application wide guard: the wheel over a closed combo never changes
    its selected value. Wheel intent is retargeted to the enclosing scroll area
    so page scrolling keeps working. Combos with an open popup are untouched."""

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Wheel:
            from PySide6.QtWidgets import QSlider, QTabBar
            is_closed_combo = isinstance(obj, QComboBox) and not obj.view().isVisible()
            is_slider = isinstance(obj, QSlider)
            is_tab_bar = isinstance(obj, QTabBar)
            if is_closed_combo or is_slider or is_tab_bar:
                viewport = self._scroll_target(obj)
                if viewport is not None:
                    local = QPointF(viewport.mapFromGlobal(event.globalPosition().toPoint()))
                    phase = getattr(event, "phase", None)
                    forward = QWheelEvent(
                        local, event.globalPosition(),
                        event.pixelDelta(), event.angleDelta(),
                        event.buttons(), event.modifiers(),
                        phase() if callable(phase) else Qt.NoScrollPhase,
                        event.inverted()
                    )
                    QApplication.sendEvent(viewport, forward)
                event.accept()
                return True
        return False

    def _scroll_target(self, combo: QComboBox):
        parent = combo.parentWidget()
        while parent is not None:
            if isinstance(parent, QAbstractScrollArea):
                return parent.viewport()
            parent = parent.parentWidget()
        return None


def ensure_wheel_guard(app):
    """One application owned filter covers present and future dialog controls."""
    guard = getattr(app, "_fp_wheel_guard", None)
    if guard is None:
        guard = WheelGuardEventFilter(app)
        app._fp_wheel_guard = guard
        app.installEventFilter(guard)
    return guard


def guard_wheel_events(root_widget):
    """Enable the shared wheel policy for a standalone dialog."""
    return ensure_wheel_guard(QApplication.instance())
