"""The shareable theme overlay: a passive caption surface that never takes focus.

This is a separate window from ``FloatingHUD`` on purpose. The HUD is a fixed
size, click-to-dictate widget with its own drag/position logic; growing it into
a text surface would put the dictation hot path and the 13 companions at risk.
A second, click-through, ``WS_EX_NOACTIVATE`` window keeps both simple.

Hard invariants (see ui/AGENTS.md):
- Never acquires keyboard focus, never calls ``activateWindow()``.
- Never inserts text. It only paints a transcript that was already delivered.
- Never appears when the companion is hidden or the theme is off.
"""

from __future__ import annotations

import sys
from typing import Optional

from PySide6.QtCore import QElapsedTimer, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import QApplication, QWidget

from engine.theme_loader import ThemeManifest
from ui.theme_renderer import RevealText

GWL_EXSTYLE = -20
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_TRANSPARENT = 0x00000020
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SWP_NOACTIVATE = 0x0010

PANEL_PAD = 14.0
PANEL_RADIUS = 14.0
CHARACTER_BOX = 46.0
CHARACTER_GAP = 12.0
FADE_OUT_MS = 260
MIN_PANEL_WIDTH = 220.0
MIN_PANEL_HEIGHT = 64.0


class ThemeOverlay(QWidget):
    """Word-emergence caption for the active theme."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._theme: Optional[ThemeManifest] = None
        self._reveal: Optional[RevealText] = None
        self._reduced_motion = False
        self._elapsed = QElapsedTimer()
        self._fade_started: Optional[QElapsedTimer] = None

        self.setWindowFlags(
            Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.Tool
            | Qt.WindowDoesNotAcceptFocus
            | Qt.WindowTransparentForInput
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setAccessibleName("FlowPilot theme overlay")
        self.setFixedSize(int(MIN_PANEL_WIDTH), int(MIN_PANEL_HEIGHT))

        self._font = QFont("Segoe UI", 15)
        self._font.setWeight(QFont.DemiBold)

        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(33)  # 30 FPS, matches the HUD
        self._anim_timer.timeout.connect(self._on_tick)

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self._begin_fade_out)

    # -- public API -------------------------------------------------------- #

    def apply_theme(self, theme: Optional[ThemeManifest]) -> None:
        self._theme = theme
        if theme is None:
            self.dismiss()

    def set_reduced_motion(self, reduced: bool) -> None:
        self._reduced_motion = bool(reduced)

    @property
    def theme_id(self) -> str:
        return self._theme.id if self._theme else ""

    def show_utterance(self, text: str, anchor: Optional[QWidget] = None) -> bool:
        """Reveal an already-delivered utterance. Returns False when nothing was shown."""
        if self._theme is None or not str(text or "").strip():
            return False

        self._reveal = RevealText(text, self._theme, max_width=self._available_text_width())
        width, height = self._content_size(self._reveal)
        self.setFixedSize(int(width), int(height))
        self._position(anchor)

        self._set_window_opacity(1.0)
        self._fade_started = None
        self._elapsed.restart()

        self.show()
        self._raise_without_activation()
        self._anim_timer.start()

        hold = max(0, int(self._theme.hold_ms))
        self._hide_timer.start(self._reveal.total_ms + hold)
        self.update()
        return True

    def dismiss(self) -> None:
        self._anim_timer.stop()
        self._hide_timer.stop()
        self._fade_started = None
        self._set_window_opacity(1.0)
        if self.isVisible():
            self.hide()

    @property
    def is_revealing(self) -> bool:
        return self.isVisible() and self._reveal is not None

    # -- geometry ---------------------------------------------------------- #

    def _available_text_width(self) -> float:
        screen = self.screen() or QApplication.primaryScreen()
        limit = 460.0
        if screen is not None:
            geom = screen.availableGeometry()
            limit = min(limit, max(200.0, geom.width() * 0.34))
        return limit

    def _content_size(self, reveal: RevealText) -> tuple[float, float]:
        text_w, text_h = reveal.measure(self._font)
        char_w = (CHARACTER_BOX + CHARACTER_GAP) if self._theme and self._theme.character else 0.0
        width = max(MIN_PANEL_WIDTH, text_w + char_w + PANEL_PAD * 2)
        height = max(MIN_PANEL_HEIGHT, text_h + PANEL_PAD * 2)
        return width, height

    def _position(self, anchor: Optional[QWidget]) -> None:
        screen = (anchor.screen() if anchor is not None else None) or self.screen() or QApplication.primaryScreen()
        if screen is None:
            return
        geom = screen.availableGeometry()
        width, height = self.width(), self.height()

        if anchor is not None and anchor.isVisible():
            anchor_geom = anchor.frameGeometry()
            x = anchor_geom.right() - width
            y = anchor_geom.top() - height - 10
            if y < geom.top() + 8:
                y = anchor_geom.bottom() + 10
        else:
            x = geom.center().x() - width // 2
            y = geom.bottom() - height - 90

        x = max(geom.left() + 8, min(x, geom.right() - width - 8))
        y = max(geom.top() + 8, min(y, geom.bottom() - height - 8))
        self.move(int(x), int(y))

    # -- painting ---------------------------------------------------------- #

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        reveal = self._reveal
        theme = self._theme
        if reveal is None or theme is None:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)

        accent = QColor(theme.words.accent)
        panel = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)

        background = QColor(9, 15, 13, 236)
        painter.setBrush(background)
        border = QColor(accent)
        border.setAlpha(150)
        painter.setPen(QPen(border, 1.3))
        painter.drawRoundedRect(panel, PANEL_RADIUS, PANEL_RADIUS)

        elapsed = float(self._elapsed.elapsed()) if self._elapsed.isValid() else 0.0
        text_origin = QPointF(PANEL_PAD, PANEL_PAD)

        if theme.character:
            self._paint_character(painter, elapsed, reveal)
            text_origin = QPointF(PANEL_PAD + CHARACTER_BOX + CHARACTER_GAP, PANEL_PAD)

        reveal.draw(painter, text_origin, elapsed, self._font, reduced_motion=self._reduced_motion)
        painter.end()

    def _paint_character(self, painter: QPainter, elapsed: float, reveal: RevealText) -> None:
        """Verdigris: an original hooded, masked arcane warden.

        Original geometry only — no franchise silhouette, no scripted assets.
        Bronze rim, patina accents, and a hood/shoulder silhouette keep it
        readable at 46 px. The eyes brighten and the chest sigil fills as words
        land, so the character reacts to the reveal instead of sitting idle.
        """
        progress = 0.0 if self._reduced_motion or reveal.total_ms <= 0 else min(1.0, elapsed / reveal.total_ms)
        box = QRectF(PANEL_PAD, PANEL_PAD, CHARACTER_BOX, CHARACTER_BOX)
        cx = box.center().x()
        top = box.top()
        accent = QColor(self._theme.words.accent) if self._theme else QColor("#36CE84")
        bronze = QColor("#8A6E45")
        iron = QColor("#16231F")
        mantle = QColor("#0F3529")

        # Aura behind the figure.
        aura = QRadialGradient(QPointF(cx, box.center().y()), CHARACTER_BOX * 0.66)
        glow = QColor(accent)
        glow.setAlpha(int(40 + 70 * progress))
        aura.setColorAt(0.0, glow)
        glow_edge = QColor(accent)
        glow_edge.setAlpha(0)
        aura.setColorAt(1.0, glow_edge)
        painter.setPen(Qt.NoPen)
        painter.setBrush(aura)
        painter.drawEllipse(QRectF(box.left(), box.top(), CHARACTER_BOX, CHARACTER_BOX))

        def scaled(alpha: int) -> QColor:
            return QColor(accent.red(), accent.green(), accent.blue(), alpha)

        # Shoulders: a cloak that widens toward the panel's lower edge.
        shoulders = QPainterPath()
        shoulders.moveTo(cx - 9, top + 30)
        shoulders.quadTo(cx - 20, top + 33, cx - 21, top + 45)
        shoulders.lineTo(cx + 21, top + 45)
        shoulders.quadTo(cx + 20, top + 33, cx + 9, top + 30)
        shoulders.closeSubpath()
        painter.setBrush(mantle)
        painter.setPen(QPen(bronze, 1.1))
        painter.drawPath(shoulders)

        # Hood: a cowl peak that frames the mask.
        hood = QPainterPath()
        hood.moveTo(cx, top + 2)
        hood.quadTo(cx - 16, top + 8, cx - 15, top + 26)
        hood.quadTo(cx - 14, top + 33, cx - 8, top + 34)
        hood.lineTo(cx + 8, top + 34)
        hood.quadTo(cx + 14, top + 33, cx + 15, top + 26)
        hood.quadTo(cx + 16, top + 8, cx, top + 2)
        hood.closeSubpath()
        painter.setBrush(QColor("#0B1A16"))
        painter.setPen(QPen(bronze, 1.3))
        painter.drawPath(hood)

        # Face plate: tapered oval, iron with a bronze rim.
        plate = QPainterPath()
        plate.moveTo(cx - 8, top + 13)
        plate.quadTo(cx, top + 9, cx + 8, top + 13)
        plate.quadTo(cx + 7, top + 26, cx, top + 30)
        plate.quadTo(cx - 7, top + 26, cx - 8, top + 13)
        plate.closeSubpath()
        painter.setBrush(iron)
        painter.setPen(QPen(bronze, 1.2))
        painter.drawPath(plate)

        # Centre ridge and brow line.
        painter.setPen(QPen(QColor(bronze.red(), bronze.green(), bronze.blue(), 190), 1.1))
        painter.drawLine(QPointF(cx, top + 10), QPointF(cx, top + 29))
        painter.drawLine(QPointF(cx - 7, top + 16), QPointF(cx + 7, top + 16))

        # Eye slits: brightness tracks reveal progress.
        eye = QColor(accent)
        eye.setAlpha(int(200 + 55 * progress))
        painter.setPen(QPen(eye, 2.2, Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(QPointF(cx - 6, top + 19), QPointF(cx - 2.0, top + 20))
        painter.drawLine(QPointF(cx + 2.0, top + 20), QPointF(cx + 6, top + 19))

        # Chest sigil: fills upward as words land.
        sigil_w = 6.0
        sigil_h = 7.0 * max(0.15, progress)
        sigil_center_y = top + 38.5
        sigil = QPainterPath()
        sigil.moveTo(cx, sigil_center_y - sigil_h)
        sigil.lineTo(cx + sigil_w, sigil_center_y)
        sigil.lineTo(cx, sigil_center_y + sigil_h)
        sigil.lineTo(cx - sigil_w, sigil_center_y)
        sigil.closeSubpath()
        painter.setBrush(scaled(int(60 + 130 * progress)))
        painter.setPen(QPen(scaled(180), 1.0))
        painter.drawPath(sigil)


    # -- lifecycle --------------------------------------------------------- #

    def _on_tick(self) -> None:
        reveal = self._reveal
        if reveal is None:
            self._anim_timer.stop()
            return
        elapsed = float(self._elapsed.elapsed())
        if self._reduced_motion or reveal.is_complete(elapsed):
            # Nothing left to animate; stop burning a 30 FPS timer.
            self._anim_timer.stop()
        if self._fade_started is not None:
            fade_elapsed = float(self._fade_started.elapsed())
            ratio = min(1.0, fade_elapsed / FADE_OUT_MS)
            self._set_window_opacity(1.0 - ratio)
            if ratio >= 1.0:
                self.dismiss()
                return
        self.update()

    def _begin_fade_out(self) -> None:
        if not self.isVisible():
            return
        self._fade_started = QElapsedTimer()
        self._fade_started.start()
        self._anim_timer.start()

    def showEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        super().showEvent(event)
        self._apply_no_activate_style()

    def closeEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        self._anim_timer.stop()
        self._hide_timer.stop()
        super().closeEvent(event)

    # -- Win32 helpers ----------------------------------------------------- #

    def _apply_no_activate_style(self) -> None:
        if sys.platform != "win32":
            return
        try:
            import ctypes

            user32 = ctypes.windll.user32
            hwnd = int(self.winId())
            ex_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            user32.SetWindowLongW(
                hwnd,
                GWL_EXSTYLE,
                ex_style | WS_EX_NOACTIVATE | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT,
            )
            user32.SetWindowPos(
                hwnd, -1, 0, 0, 0, 0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
            )
        except Exception as exc:  # pragma: no cover - native failure path
            print(f"[ThemeOverlay Warning] Could not apply WS_EX_NOACTIVATE: {exc}")

    def _raise_without_activation(self) -> None:
        if sys.platform != "win32":
            self.raise_()
            return
        try:
            import ctypes

            ctypes.windll.user32.SetWindowPos(
                int(self.winId()), -1, 0, 0, 0, 0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
            )
        except Exception:
            self.raise_()

    def _set_window_opacity(self, value: float) -> None:
        try:
            self.setWindowOpacity(max(0.0, min(1.0, value)))
        except Exception:
            pass
