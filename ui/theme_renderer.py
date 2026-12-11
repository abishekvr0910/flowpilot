"""Theme-aware word reveal rendering.

``RevealText`` is deliberately independent of any widget: it owns layout, the
reveal timeline, and the word effects, so it can be unit-tested and reused by a
future host adapter. The widget that owns the paint surface is
``ui/theme_overlay.py``.

Timing contract (owner decision, 2026-12-09): the reveal runs on the
*already delivered* final utterance. It therefore cannot delay insertion, and
its total duration is bounded so a long paragraph never turns into a slideshow.
"""

from __future__ import annotations

import logging
from typing import List, Optional, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen

from engine.theme_loader import ThemeManifest, WordStyle, preview_text

logger = logging.getLogger("FlowPilot.ThemeRenderer")

#: Bounds for a whole-utterance reveal. A typical 12-word sentence lands near 700 ms.
MIN_TOTAL_REVEAL_MS = 220
MAX_TOTAL_REVEAL_MS = 1200
#: Narrowest useful caption column, and the widest we will ever paint.
MIN_TEXT_WIDTH = 140.0
MAX_TEXT_WIDTH = 460.0
#: Vertical padding so an arcane bloom is not clipped by the panel edge.
GLOW_PAD = 3.0


class _Line:
    __slots__ = ("words", "width")

    def __init__(self) -> None:
        self.words: List[Tuple[str, float, float]] = []  # (text, x offset, advance)
        self.width: float = 0.0


class RevealText:
    """Word-by-word emergence for one utterance."""

    def __init__(self, text: str, theme: ThemeManifest, max_width: float = MAX_TEXT_WIDTH):
        self.theme = theme
        self.style: WordStyle = theme.words
        self.raw_text = text
        self.text = preview_text(text)
        self.words: List[str] = self.text.split() if self.text else []
        self.max_width = max(MIN_TEXT_WIDTH, min(MAX_TEXT_WIDTH, float(max_width)))

        count = max(1, len(self.words))
        base = max(10, int(theme.reveal_word_ms))
        total = count * base
        self.total_ms = max(MIN_TOTAL_REVEAL_MS, min(MAX_TOTAL_REVEAL_MS, total))
        self.per_word_ms = max(1, self.total_ms // count)

        self._lines: Optional[List[_Line]] = None
        self._line_height: float = 0.0
        self._font_key: Optional[Tuple[str, float, bool]] = None

    # -- timeline ---------------------------------------------------------- #

    def visible_count(self, elapsed_ms: float, reduced_motion: bool = False) -> int:
        if reduced_motion or not self.words:
            return len(self.words)
        if elapsed_ms >= self.total_ms:
            return len(self.words)
        return max(0, min(len(self.words), int(elapsed_ms // self.per_word_ms)))

    def is_complete(self, elapsed_ms: float, reduced_motion: bool = False) -> bool:
        if reduced_motion or not self.words:
            return True
        return elapsed_ms >= self.total_ms

    # -- layout ------------------------------------------------------------ #

    def _ensure_layout(self, font: QFont) -> List[_Line]:
        key = (font.family(), round(font.pointSizeF(), 2), font.bold())
        if self._lines is not None and self._font_key == key:
            return self._lines

        metrics = QFontMetricsF(font)
        space = metrics.horizontalAdvance(" ")
        lines: List[_Line] = []
        current = _Line()

        for word in self.words:
            advance = metrics.horizontalAdvance(word)
            extra = advance if not current.words else advance + space
            if current.words and current.width + extra > self.max_width:
                lines.append(current)
                current = _Line()
                extra = advance
            x = 0.0 if not current.words else current.width + space
            current.words.append((word, x, advance))
            current.width = x + advance
        if current.words:
            lines.append(current)

        self._lines = lines or [_Line()]
        self._line_height = metrics.height()
        self._font_key = key
        return self._lines

    def measure(self, font: QFont) -> Tuple[float, float]:
        """Full-size content box (width, height) for the whole utterance."""
        lines = self._ensure_layout(font)
        width = max((line.width for line in lines), default=0.0)
        height = self._line_height * max(1, len(lines))
        return width + GLOW_PAD * 2, height + GLOW_PAD * 2

    def line_count(self, font: QFont) -> int:
        return max(1, len(self._ensure_layout(font)))

    # -- paint ------------------------------------------------------------- #

    def draw(
        self,
        painter: QPainter,
        origin: QPointF,
        elapsed_ms: float,
        font: QFont,
        reduced_motion: bool = False,
    ) -> None:
        if not self.words:
            return

        lines = self._ensure_layout(font)
        painter.setFont(font)
        visible = self.visible_count(elapsed_ms, reduced_motion)
        newest_index = visible - 1

        base_color = QColor(self.style.color)
        accent = QColor(self.style.accent)
        glow_alpha = max(0, min(255, int(self.style.glow_alpha)))

        index = 0
        for row, line in enumerate(lines):
            baseline_y = origin.y() + GLOW_PAD + self._line_height * (row + 0.8)
            for word, x_offset, _advance in line.words:
                if index >= visible:
                    return
                self._draw_word(
                    painter,
                    word,
                    QPointF(origin.x() + GLOW_PAD + x_offset, baseline_y),
                    base_color,
                    accent,
                    glow_alpha,
                    elapsed_ms,
                    index == newest_index and not reduced_motion,
                    reduced_motion=reduced_motion,
                )
                index += 1

    def _draw_word(
        self,
        painter: QPainter,
        word: str,
        position: QPointF,
        color: QColor,
        accent: QColor,
        glow_alpha: int,
        elapsed_ms: float,
        is_newest: bool,
        reduced_motion: bool = False,
    ) -> None:
        effect = self.style.effect
        if effect not in ("glow", "arcane_pulse", "plain"):
            logger.warning("Unknown word effect %r; drawing plain", effect)
            effect = "plain"

        # Age of this word in its own slot, used for the fade-in and the pulse.
        word_age = elapsed_ms - (self.visible_count(elapsed_ms, reduced_motion) - 1) * self.per_word_ms
        fade = 1.0 if reduced_motion else max(0.0, min(1.0, word_age / max(1.0, self.per_word_ms * 0.8)))

        if effect in ("glow", "arcane_pulse"):
            self._paint_bloom(
                painter, word, position, accent, glow_alpha, fade,
                full=is_newest or fade < 1.0, newest=is_newest, effect=effect,
            )

        text_color = QColor(color)
        text_color.setAlphaF(max(0.0, min(1.0, fade)))
        painter.setPen(QPen(text_color))
        painter.drawText(position, word)

    def _paint_bloom(
        self,
        painter: QPainter,
        word: str,
        position: QPointF,
        accent: QColor,
        glow_alpha: int,
        fade: float,
        full: bool,
        newest: bool,
        effect: str,
    ) -> None:
        metrics = painter.fontMetrics()
        advance = metrics.horizontalAdvance(word)
        height = metrics.height()

        # Soft multi-pass halo. A settling word gets one cheap pass: the extra
        # passes only matter while it is emerging, and a full paragraph of
        # three-pass bloom costs ~22 ms/frame instead of ~8 ms.
        passes = ((2.0, 0.30), (1.4, 0.45), (0.8, 0.65)) if full else ((1.1, 0.45),)
        for spread, weight in passes:
            halo = QColor(accent)
            alpha = int(glow_alpha * weight * fade)
            if alpha <= 0:
                continue
            halo.setAlpha(alpha)
            painter.setPen(QPen(halo))
            for dx, dy in ((-spread, 0.0), (spread, 0.0), (0.0, -spread), (0.0, spread),
                           (-spread, -spread), (spread, spread), (-spread, spread), (spread, -spread)):
                painter.drawText(QPointF(position.x() + dx, position.y() + dy), word)

        if effect != "arcane_pulse" or not newest:
            return

        # Expanding arcane ring behind the newest word: grows across the word slot.
        progress = max(0.0, min(1.0, fade))
        ring = QColor(accent)
        ring.setAlpha(int(120 * (1.0 - progress) + 20))
        radius_x = (advance * 0.62) * (0.55 + 0.75 * progress)
        radius_y = (height * 0.62) * (0.55 + 0.75 * progress)
        center = QPointF(position.x() + advance / 2.0, position.y() - height * 0.32)
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(ring, 1.6))
        painter.drawEllipse(
            QRectF(center.x() - radius_x, center.y() - radius_y, radius_x * 2.0, radius_y * 2.0)
        )
