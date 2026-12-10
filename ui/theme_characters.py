"""Built-in theme characters.

Every character is painted from code: no sprite files, no downloaded assets, no
franchise silhouettes. A theme only names a renderer in ``character.renderer``;
the parser rejects names that are not in ``engine.theme_loader.BUILTIN_CHARACTERS``,
so adding a character is a code change here plus one entry in that set.

Two characters ship in this release:

- ``verdigris`` — the hooded Verdant Arcana warden.
- ``corner-cat`` — an original ginger cat that perches in the corner, sleeps
  while the room is quiet, wakes when the microphone hears speech, and hops as
  the words land.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QRadialGradient

#: Painted box per renderer, in logical pixels.
CHARACTER_SIZES: Dict[str, float] = {
    "verdigris": 46.0,
    "corner-cat": 56.0,
}

#: Renderers that can hold a small idle presence before an utterance arrives.
PERCHING_RENDERERS = frozenset({"corner-cat"})

#: Pixels a character occupies in the caption row.
CHARACTER_GAP = 12.0


@dataclass(frozen=True)
class CharacterState:
    """Everything a painter may react to. No widget, no engine objects."""

    progress: float = 0.0      # 0..1 across the reveal; 1.0 when settled.
    elapsed_ms: float = 0.0
    level: float = 0.0         # latest microphone level, 0..1
    sleeping: bool = False
    hop: float = 0.0           # 0..1 through the single completion hop; 0 = grounded
    reduced_motion: bool = False
    accent: QColor = field(default_factory=lambda: QColor("#36CE84"))


def character_size(renderer: str) -> float:
    return CHARACTER_SIZES.get(renderer, CHARACTER_SIZES["verdigris"])


def supports_perch(renderer: str) -> bool:
    return renderer in PERCHING_RENDERERS


def paint_character(
    painter: QPainter,
    renderer: str,
    box: QRectF,
    state: CharacterState,
) -> None:
    if renderer == "corner-cat":
        _paint_corner_cat(painter, box, state)
    elif renderer == "verdigris":
        _paint_verdigris(painter, box, state)
    else:
        # Loader rejects unknown renderers; this is only for hand-built manifests.
        _paint_verdigris(painter, box, state)


# --------------------------------------------------------------------------- #
# Verdant Arcana warden
# --------------------------------------------------------------------------- #

def _paint_verdigris(painter: QPainter, box: QRectF, state: CharacterState) -> None:
    """Hooded, masked warden in oxidised bronze with patina glow."""
    progress = 0.0 if state.reduced_motion else max(0.0, min(1.0, state.progress))
    cx = box.center().x()
    top = box.top()
    accent = state.accent
    bronze = QColor("#8A6E45")
    iron = QColor("#16231F")
    mantle = QColor("#0F3529")

    aura = QRadialGradient(QPointF(cx, box.center().y()), box.width() * 0.66)
    glow = QColor(accent)
    glow.setAlpha(int(40 + 70 * progress))
    aura.setColorAt(0.0, glow)
    edge = QColor(accent)
    edge.setAlpha(0)
    aura.setColorAt(1.0, edge)
    painter.setPen(Qt.NoPen)
    painter.setBrush(aura)
    painter.drawEllipse(box)

    def scaled(alpha: int) -> QColor:
        return QColor(accent.red(), accent.green(), accent.blue(), alpha)

    shoulders = QPainterPath()
    shoulders.moveTo(cx - 9, top + 30)
    shoulders.quadTo(cx - 20, top + 33, cx - 21, top + 45)
    shoulders.lineTo(cx + 21, top + 45)
    shoulders.quadTo(cx + 20, top + 33, cx + 9, top + 30)
    shoulders.closeSubpath()
    painter.setBrush(mantle)
    painter.setPen(QPen(bronze, 1.1))
    painter.drawPath(shoulders)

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

    plate = QPainterPath()
    plate.moveTo(cx - 8, top + 13)
    plate.quadTo(cx, top + 9, cx + 8, top + 13)
    plate.quadTo(cx + 7, top + 26, cx, top + 30)
    plate.quadTo(cx - 7, top + 26, cx - 8, top + 13)
    plate.closeSubpath()
    painter.setBrush(iron)
    painter.setPen(QPen(bronze, 1.2))
    painter.drawPath(plate)

    painter.setPen(QPen(QColor(bronze.red(), bronze.green(), bronze.blue(), 190), 1.1))
    painter.drawLine(QPointF(cx, top + 10), QPointF(cx, top + 29))
    painter.drawLine(QPointF(cx - 7, top + 16), QPointF(cx + 7, top + 16))

    eye = QColor(accent)
    eye.setAlpha(int(200 + 55 * progress))
    painter.setPen(QPen(eye, 2.2, Qt.SolidLine, Qt.RoundCap))
    painter.drawLine(QPointF(cx - 6, top + 19), QPointF(cx - 2.0, top + 20))
    painter.drawLine(QPointF(cx + 2.0, top + 20), QPointF(cx + 6, top + 19))

    sigil_h = 7.0 * max(0.15, progress)
    sigil_center_y = top + 38.5
    sigil = QPainterPath()
    sigil.moveTo(cx, sigil_center_y - sigil_h)
    sigil.lineTo(cx + 6.0, sigil_center_y)
    sigil.lineTo(cx, sigil_center_y + sigil_h)
    sigil.lineTo(cx - 6.0, sigil_center_y)
    sigil.closeSubpath()
    painter.setBrush(scaled(int(60 + 130 * progress)))
    painter.setPen(QPen(scaled(180), 1.0))
    painter.drawPath(sigil)


# --------------------------------------------------------------------------- #
# Reactive Corner Cat
# --------------------------------------------------------------------------- #

def _paint_corner_cat(painter: QPainter, box: QRectF, state: CharacterState) -> None:
    """Original ginger cat: sleeps in the corner, wakes for speech, hops on words.

    All geometry is derived from the box, so the same code paints the 56 px
    perch and the caption-row avatar at any DPI.
    """
    progress = 0.0 if state.reduced_motion else max(0.0, min(1.0, state.progress))
    level = 0.0 if state.reduced_motion else max(0.0, min(1.0, state.level))
    # Reduced motion freezes the clock: no tail sway, no drifting sleep dots.
    t = 0.0 if state.reduced_motion else state.elapsed_ms / 1000.0
    w = box.width()
    h = box.height()
    cx = box.center().x()
    base_y = box.top() + h * 0.86

    fur = QColor("#E8B778")
    fur_dark = QColor("#9C6A34")
    cream = QColor("#FBEBD2")
    accent = state.accent

    # Hop arc: exactly the one jump PerchBehavior granted, grounded otherwise.
    hop = 0.0
    if not state.reduced_motion and 0.0 < state.hop < 1.0:
        hop = math.sin(state.hop * math.pi) * h * 0.10
    squash = 1.0 - min(0.16, level * 0.14) - (0.08 if hop > 1.0 else 0.0)
    lift = hop + level * h * 0.03

    # Ground shadow shrinks as the cat lifts.
    shadow_w = w * (0.46 - min(0.12, hop / max(1.0, h)))
    painter.setPen(Qt.NoPen)
    shadow = QColor(0, 0, 0, 90)
    painter.setBrush(shadow)
    painter.drawEllipse(QRectF(cx - shadow_w / 2, base_y - h * 0.02, shadow_w, h * 0.08))

    body_w = w * 0.44
    body_h = h * 0.34 * squash
    body_rect = QRectF(cx - body_w / 2, base_y - body_h - lift, body_w, body_h)
    painter.setBrush(fur)
    painter.setPen(QPen(fur_dark, max(1.0, w * 0.02)))
    painter.drawEllipse(body_rect)

    # Tail: slow sway asleep, quick flick when awake or on a hop.
    sway_speed = 1.1 if state.sleeping else (3.4 + level * 5.0)
    sway = math.sin(t * sway_speed) * (w * 0.04 if state.sleeping else w * 0.09)
    tail = QPainterPath()
    tail.moveTo(cx + body_w * 0.38, base_y - body_h * 0.25 - lift)
    tail.quadTo(
        cx + w * 0.46 + sway, base_y - h * 0.30 - lift,
        cx + w * 0.36 + sway, base_y - h * 0.52 - lift,
    )
    painter.setBrush(Qt.NoBrush)
    painter.setPen(QPen(fur, max(1.6, w * 0.055), Qt.SolidLine, Qt.RoundCap))
    painter.drawPath(tail)

    # Head sits on the body; ears flatten while asleep.
    head_r = w * 0.20
    head_cx = cx - w * 0.02
    head_cy = body_rect.top() - head_r * 0.55
    ear_drop = head_r * (0.55 if state.sleeping else 0.9)
    ear_spread = head_r * (0.62 if state.sleeping else 0.78)

    painter.setBrush(fur)
    painter.setPen(QPen(fur_dark, max(1.0, w * 0.02)))
    for side in (-1, 1):
        ear = QPainterPath()
        ear.moveTo(head_cx + side * head_r * 0.62, head_cy - head_r * 0.30)
        ear.lineTo(head_cx + side * ear_spread, head_cy - ear_drop)
        ear.lineTo(head_cx + side * head_r * 0.10, head_cy - head_r * 0.78)
        ear.closeSubpath()
        painter.drawPath(ear)

    painter.setBrush(fur)
    painter.drawEllipse(QRectF(head_cx - head_r, head_cy - head_r, head_r * 2, head_r * 2))

    # Muzzle.
    painter.setBrush(cream)
    painter.setPen(Qt.NoPen)
    painter.drawEllipse(QRectF(
        head_cx - head_r * 0.42, head_cy + head_r * 0.20,
        head_r * 0.84, head_r * 0.52,
    ))
    nose = QPainterPath()
    nose.moveTo(head_cx, head_cy + head_r * 0.24)
    nose.lineTo(head_cx - head_r * 0.12, head_cy + head_r * 0.40)
    nose.lineTo(head_cx + head_r * 0.12, head_cy + head_r * 0.40)
    nose.closeSubpath()
    painter.setBrush(QColor("#C9705A"))
    painter.drawPath(nose)

    # Eyes: closed arcs asleep, bright almonds awake, pupils toward the words.
    eye_y = head_cy + head_r * 0.02
    eye_dx = head_r * 0.40
    if state.sleeping:
        painter.setPen(QPen(fur_dark, max(1.2, w * 0.024), Qt.SolidLine, Qt.RoundCap))
        for side in (-1, 1):
            painter.drawArc(
                QRectF(head_cx + side * eye_dx - head_r * 0.22, eye_y - head_r * 0.14,
                       head_r * 0.44, head_r * 0.28),
                200 * 16, 140 * 16,
            )
    else:
        eye_color = QColor("#2A2B2E")
        painter.setBrush(QColor("#FFF7E6"))
        painter.setPen(QPen(fur_dark, max(0.8, w * 0.014)))
        for side in (-1, 1):
            eye_rect = QRectF(
                head_cx + side * eye_dx - head_r * 0.19, eye_y - head_r * 0.20,
                head_r * 0.38, head_r * 0.34,
            )
            painter.drawEllipse(eye_rect)
        pupil_dx = head_r * (0.02 + 0.06 * progress)
        painter.setBrush(eye_color)
        painter.setPen(Qt.NoPen)
        for side in (-1, 1):
            painter.drawEllipse(QRectF(
                head_cx + side * eye_dx + pupil_dx - head_r * 0.07, eye_y - head_r * 0.10,
                head_r * 0.14, head_r * 0.22,
            ))

    # Whiskers.
    painter.setPen(QPen(QColor(fur_dark.red(), fur_dark.green(), fur_dark.blue(), 150), max(0.7, w * 0.012)))
    for side in (-1, 1):
        for dy in (-0.06, 0.04):
            painter.drawLine(
                QPointF(head_cx + side * head_r * 0.30, head_cy + head_r * (0.34 + dy)),
                QPointF(head_cx + side * head_r * 1.02, head_cy + head_r * (0.30 + dy * 2.2)),
            )

    if state.sleeping:
        # Three rising sleep dots instead of a glyph, so it is language neutral.
        painter.setPen(Qt.NoPen)
        for index, phase in enumerate((0.0, 0.45, 0.9)):
            rise = (t * 0.35 + phase) % 1.0
            alpha = int(150 * (1.0 - rise))
            dot = QColor(accent)
            dot.setAlpha(alpha)
            painter.setBrush(dot)
            radius = w * (0.028 + 0.012 * index)
            painter.drawEllipse(QRectF(
                head_cx + head_r * 0.7 + rise * w * 0.16,
                head_cy - head_r - w * 0.03 - rise * h * 0.14,
                radius * 2, radius * 2,
            ))
        return

    # Wake spark on the newest hop.
    if hop > h * 0.02:
        spark_alpha = int(210 * (hop / (h * 0.10)))
        spark = QColor(accent)
        spark.setAlpha(spark_alpha)
        painter.setPen(QPen(spark, max(1.0, w * 0.02), Qt.SolidLine, Qt.RoundCap))
        sx = cx + w * 0.34
        sy = body_rect.top() - w * 0.06
        arm = w * 0.05
        painter.drawLine(QPointF(sx - arm, sy), QPointF(sx + arm, sy))
        painter.drawLine(QPointF(sx, sy - arm), QPointF(sx, sy + arm))
