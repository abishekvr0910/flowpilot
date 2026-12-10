"""The shareable theme overlay: a passive caption surface that never takes focus.

This is a separate window from ``FloatingHUD`` on purpose. The HUD is a fixed
size, click-to-dictate widget with its own drag/position logic; growing it into
a text surface would put the dictation hot path and the 13 companions at risk.
A second, click-through, ``WS_EX_NOACTIVATE`` window keeps both simple.

Two modes share the window:

- **caption** — an already-delivered utterance revealed word by word, with the
  theme's character beside it, then a fade.
- **perch** — only for characters that declare one (``corner-cat``): a small
  idle character beside the companion between utterances. It sleeps, wakes on
  speech-level audio, and hops once per genuine completion (``PerchBehavior``).

Hard invariants (see ui/AGENTS.md):
- Never acquires keyboard focus, never calls ``activateWindow()``.
- Never inserts text. It only paints a transcript that was already delivered.
- The perch hides while its companion anchor is hidden.
"""

from __future__ import annotations

import sys
from typing import Optional

from PySide6.QtCore import QElapsedTimer, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QApplication, QWidget

from engine.theme_loader import ThemeManifest
from ui.perch_behavior import PerchBehavior
from ui.theme_characters import (
    CHARACTER_GAP,
    CharacterState,
    character_size,
    paint_character,
    supports_perch,
)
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
#: Caption-row box of the default character; kept for callers and tests.
CHARACTER_BOX = character_size("verdigris")
PERCH_PAD = 8.0
PERCH_MARGIN = 14
FADE_OUT_MS = 260
MIN_PANEL_WIDTH = 220.0
MIN_PANEL_HEIGHT = 64.0

#: Animation cadence. A sleeping perch only needs a few frames per second; an
#: awake character or a running reveal gets the HUD's 30 FPS.
SLEEP_TICK_MS = 120
AWAKE_TICK_MS = 33


class ThemeOverlay(QWidget):
    """Word-emergence caption and optional perch for the active theme."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._theme: Optional[ThemeManifest] = None
        self._reveal: Optional[RevealText] = None
        self._reduced_motion = False
        self._elapsed = QElapsedTimer()
        self._fade_started: Optional[QElapsedTimer] = None
        self._anchor: Optional[QWidget] = None
        self._perched = False
        self._text_height = 0.0
        self._behavior = PerchBehavior()
        self._clock = QElapsedTimer()
        self._clock.start()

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
        self._anim_timer.setInterval(AWAKE_TICK_MS)
        self._anim_timer.timeout.connect(self._on_tick)

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self._begin_fade_out)

    # -- public API -------------------------------------------------------- #

    def apply_theme(self, theme: Optional[ThemeManifest]) -> None:
        """Switch theme. A perching character appears at once; others wait for words."""
        self.dismiss()
        self._theme = theme
        if self._has_perch():
            self._enter_perch()

    def set_anchor(self, anchor: Optional[QWidget]) -> None:
        """The companion window the overlay sits beside."""
        self._anchor = anchor
        if self._perched:
            self._sync_perch_visibility()

    def set_reduced_motion(self, reduced: bool) -> None:
        self._reduced_motion = bool(reduced)
        self.update()

    @property
    def theme_id(self) -> str:
        return self._theme.id if self._theme else ""

    @property
    def is_revealing(self) -> bool:
        return self.isVisible() and self._reveal is not None

    @property
    def is_perching(self) -> bool:
        return self._perched and self.isVisible() and self._reveal is None

    @property
    def behavior(self) -> PerchBehavior:
        return self._behavior

    def now_ms(self) -> float:
        return float(self._clock.elapsed())

    def begin_session(self, session_id: str) -> None:
        self._behavior.begin_session(session_id)

    def end_session(self, session_id: str = "") -> None:
        self._behavior.end_session(session_id)

    def set_level(self, level: float) -> None:
        """Normalized microphone level. Only a perching character reacts to it."""
        if not self._has_perch():
            return
        self._behavior.on_level(level, self.now_ms())
        if self.isVisible():
            self._sync_tick_interval()

    def show_utterance(
        self,
        text: str,
        anchor: Optional[QWidget] = None,
        session_id: str = "",
    ) -> bool:
        """Reveal an already-delivered utterance. Returns False when nothing was shown."""
        if self._theme is None or not str(text or "").strip():
            return False
        if anchor is not None:
            self._anchor = anchor
        if self._has_perch():
            self._behavior.on_final(session_id, self.now_ms())

        self._perched = False
        self._reveal = RevealText(text, self._theme, max_width=self._available_text_width())
        width, height = self._content_size(self._reveal)
        self.setFixedSize(int(width), int(height))
        self._position_caption(self._anchor)

        self._set_window_opacity(1.0)
        self._fade_started = None
        self._elapsed.restart()

        self.show()
        self._raise_without_activation()
        self._sync_tick_interval(force_awake=True)

        hold = max(0, int(self._theme.hold_ms))
        self._hide_timer.start(self._reveal.total_ms + hold)
        self.update()
        return True

    def clear_words(self) -> None:
        """Drop any caption. A perching character goes back to its perch."""
        if self._has_perch():
            self._enter_perch()
        else:
            self.dismiss()

    def dismiss(self) -> None:
        """Hide everything: theme off, or the app is shutting the overlay down."""
        self._anim_timer.stop()
        self._hide_timer.stop()
        self._fade_started = None
        self._perched = False
        self._reveal = None
        self._behavior.reset()
        self._set_window_opacity(1.0)
        if self.isVisible():
            self.hide()

    # -- perch ------------------------------------------------------------- #

    def _has_perch(self) -> bool:
        return self._theme is not None and supports_perch(self._theme.character)

    def _enter_perch(self) -> None:
        self._hide_timer.stop()
        self._fade_started = None
        self._reveal = None
        self._perched = True
        side = int(character_size(self._theme.character) + PERCH_PAD * 2)
        self.setFixedSize(side, side)
        self._set_window_opacity(1.0)
        self._sync_perch_visibility()
        self._sync_tick_interval()
        self.update()

    def _anchor_hidden(self) -> bool:
        return self._anchor is not None and not self._anchor.isVisible()

    def _sync_perch_visibility(self) -> None:
        """Follow the companion: hidden with it, beside it when it moves."""
        if self._anchor_hidden():
            if self.isVisible():
                self.hide()
            return
        self._position_perch(self._anchor)
        if not self.isVisible():
            self.show()
            self._raise_without_activation()

    # -- geometry ---------------------------------------------------------- #

    def _available_text_width(self) -> float:
        screen = self.screen() or QApplication.primaryScreen()
        limit = 460.0
        if screen is not None:
            geom = screen.availableGeometry()
            limit = min(limit, max(200.0, geom.width() * 0.34))
        return limit

    def _character_box_size(self) -> float:
        if self._theme is None or not self._theme.character:
            return 0.0
        return character_size(self._theme.character)

    def _content_size(self, reveal: RevealText) -> tuple[float, float]:
        text_w, text_h = reveal.measure(self._font)
        self._text_height = float(text_h)
        char_size = self._character_box_size()
        char_w = (char_size + CHARACTER_GAP) if char_size else 0.0
        width = max(MIN_PANEL_WIDTH, text_w + char_w + PANEL_PAD * 2)
        height = max(
            MIN_PANEL_HEIGHT,
            text_h + PANEL_PAD * 2,
            (char_size + PANEL_PAD * 2) if char_size else 0.0,
        )
        return width, height

    def _screen_geometry(self, anchor: Optional[QWidget]):
        screen = (anchor.screen() if anchor is not None else None) or self.screen() or QApplication.primaryScreen()
        return screen.availableGeometry() if screen is not None else None

    def _clamped_move(self, geom, x: float, y: float) -> None:
        width, height = self.width(), self.height()
        x = max(geom.left() + 8, min(x, geom.right() - width - 8))
        y = max(geom.top() + 8, min(y, geom.bottom() - height - 8))
        if (int(x), int(y)) != (self.x(), self.y()):
            self.move(int(x), int(y))

    def _position_caption(self, anchor: Optional[QWidget]) -> None:
        geom = self._screen_geometry(anchor)
        if geom is None:
            return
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
        self._clamped_move(geom, x, y)

    def _position_perch(self, anchor: Optional[QWidget]) -> None:
        """Sit beside the companion's lower corner, or in the screen corner."""
        geom = self._screen_geometry(anchor)
        if geom is None:
            return
        width, height = self.width(), self.height()
        if anchor is not None and anchor.isVisible():
            anchor_geom = anchor.frameGeometry()
            x = anchor_geom.left() - width - PERCH_MARGIN
            y = anchor_geom.bottom() - height
            if x < geom.left() + 8:
                x = anchor_geom.right() + PERCH_MARGIN
        else:
            x = geom.right() - width - 24
            y = geom.bottom() - height - 24
        self._clamped_move(geom, x, y)

    # -- painting ---------------------------------------------------------- #

    def _character_state(self, progress: float) -> CharacterState:
        now = self.now_ms()
        accent = QColor(self._theme.words.accent) if self._theme else QColor("#36CE84")
        return CharacterState(
            progress=progress,
            elapsed_ms=now,
            level=self._behavior.level,
            sleeping=self._behavior.is_sleeping(now),
            hop=self._behavior.hop_phase(now),
            reduced_motion=self._reduced_motion,
            accent=accent,
        )

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        theme = self._theme
        if theme is None:
            return
        if self._reveal is not None:
            self._paint_caption(theme, self._reveal)
        elif self._perched and theme.character:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.Antialiasing, True)
            box = QRectF(PERCH_PAD, PERCH_PAD, self.width() - PERCH_PAD * 2, self.height() - PERCH_PAD * 2)
            paint_character(painter, theme.character, box, self._character_state(1.0))
            painter.end()

    def _paint_caption(self, theme: ThemeManifest, reveal: RevealText) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)

        accent = QColor(theme.words.accent)
        panel = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        painter.setBrush(QColor(9, 15, 13, 236))
        border = QColor(accent)
        border.setAlpha(150)
        painter.setPen(QPen(border, 1.3))
        painter.drawRoundedRect(panel, PANEL_RADIUS, PANEL_RADIUS)

        elapsed = float(self._elapsed.elapsed()) if self._elapsed.isValid() else 0.0
        text_origin = QPointF(PANEL_PAD, PANEL_PAD)

        char_size = self._character_box_size()
        if char_size:
            if self._reduced_motion or reveal.total_ms <= 0:
                progress = 1.0
            else:
                progress = min(1.0, elapsed / reveal.total_ms)
            box = QRectF(PANEL_PAD, PANEL_PAD, char_size, char_size)
            paint_character(painter, theme.character, box, self._character_state(progress))
            # Centre a short caption against a taller character.
            text_top = PANEL_PAD + max(0.0, (char_size - self._text_height) / 2.0)
            text_origin = QPointF(PANEL_PAD + char_size + CHARACTER_GAP, text_top)

        reveal.draw(painter, text_origin, elapsed, self._font, reduced_motion=self._reduced_motion)
        painter.end()

    # -- lifecycle --------------------------------------------------------- #

    def _sync_tick_interval(self, force_awake: bool = False) -> None:
        now = self.now_ms()
        awake = force_awake or self._behavior.is_awake(now)
        interval = AWAKE_TICK_MS if awake else SLEEP_TICK_MS
        if not self._anim_timer.isActive() or self._anim_timer.interval() != interval:
            self._anim_timer.start(interval)

    def _on_tick(self) -> None:
        if self._fade_started is not None:
            ratio = min(1.0, float(self._fade_started.elapsed()) / FADE_OUT_MS)
            self._set_window_opacity(1.0 - ratio)
            if ratio >= 1.0:
                self._finish_caption()
                return
            self.update()
            return

        if self._reveal is not None:
            elapsed = float(self._elapsed.elapsed())
            done = self._reduced_motion or self._reveal.is_complete(elapsed)
            if done and not self._has_perch():
                # Nothing left to animate; stop burning a 30 FPS timer.
                self._anim_timer.stop()
            elif done:
                self._sync_tick_interval()
            self.update()
            return

        if self._perched:
            self._sync_perch_visibility()
            self._sync_tick_interval()
            if self.isVisible():
                self.update()
            return

        self._anim_timer.stop()

    def _begin_fade_out(self) -> None:
        if not self.isVisible():
            self._finish_caption()
            return
        self._fade_started = QElapsedTimer()
        self._fade_started.start()
        self._anim_timer.start(AWAKE_TICK_MS)

    def _finish_caption(self) -> None:
        """Words are done: back to the perch, or gone."""
        self._fade_started = None
        if self._has_perch():
            self._enter_perch()
            return
        self._anim_timer.stop()
        self._reveal = None
        self._set_window_opacity(1.0)
        if self.isVisible():
            self.hide()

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
