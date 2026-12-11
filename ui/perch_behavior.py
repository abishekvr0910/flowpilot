"""When a perching theme character sleeps, wakes, and hops.

Pure Python, no Qt: the overlay feeds it engine signals plus a millisecond
clock and asks it what to draw. Keeping the rules here means they can be
tested without a window, and a third-party host could reuse them.

Rules (from the shareable overlay handoff, phase 2):
- The character wakes on actual speech activity: a microphone level at or above
  ``SPEECH_LEVEL``. Opening the microphone alone does not wake it.
- It hops exactly once per genuinely completed utterance: a delivered final for
  the session that is currently open, in which speech was actually heard.
- Silence, a cancelled or failed session, a repeated final, a final for a
  session that is no longer current, and a final with no session id never hop.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

#: Normalized microphone level (0..1) that counts as speech. The recorder maps
#: RMS * 10 to 0..1, so 0.06 is roughly an RMS of 0.006: above room noise on a
#: typical headset, below a spoken syllable.
SPEECH_LEVEL = 0.06
#: How long the character stays awake after the last speech-level sample.
AWAKE_HOLD_MS = 1200.0
#: Duration of the single completion hop.
HOP_MS = 650.0


@dataclass
class _Session:
    session_id: str
    heard_speech: bool = False
    hopped: bool = False


class PerchBehavior:
    """Sleep / wake / hop decisions for one perching character."""

    def __init__(self) -> None:
        self._session: Optional[_Session] = None
        self._awake_until_ms = float("-inf")
        self._hop_started_ms: Optional[float] = None
        self._level = 0.0

    def reset(self) -> None:
        """Theme switched or overlay dismissed: forget everything."""
        self._session = None
        self._awake_until_ms = float("-inf")
        self._hop_started_ms = None
        self._level = 0.0

    # -- engine signals ---------------------------------------------------- #

    def begin_session(self, session_id: str) -> None:
        """A dictation session opened. Does not wake the character by itself."""
        sid = str(session_id or "").strip()
        if not sid:
            return
        if self._session is not None and self._session.session_id == sid:
            return  # repeated "starting"/"listening" for the same session
        self._session = _Session(session_id=sid)

    def end_session(self, session_id: str = "") -> None:
        """A session was cancelled or failed. A late final for it must not hop."""
        sid = str(session_id or "").strip()
        if self._session is None:
            return
        if not sid or sid == self._session.session_id:
            self._session = None

    def on_level(self, level: float, now_ms: float) -> None:
        try:
            value = float(level)
        except (TypeError, ValueError):
            return
        value = max(0.0, min(1.0, value))
        # Fast attack, slow release: the tail reacts to syllables, not to clicks.
        self._level = max(value, self._level * 0.55)
        if value >= SPEECH_LEVEL:
            self._awake_until_ms = float(now_ms) + AWAKE_HOLD_MS
            if self._session is not None:
                self._session.heard_speech = True

    def on_final(self, session_id: str, now_ms: float) -> bool:
        """A delivered utterance arrived. Returns True only if this starts a hop."""
        sid = str(session_id or "").strip()
        session = self._session
        if not sid or session is None or session.session_id != sid:
            return False
        if session.hopped or not session.heard_speech:
            return False
        session.hopped = True
        self._hop_started_ms = float(now_ms)
        self._awake_until_ms = max(self._awake_until_ms, float(now_ms) + HOP_MS + AWAKE_HOLD_MS)
        return True

    # -- queries for the painter ------------------------------------------ #

    @property
    def level(self) -> float:
        return self._level

    def hop_phase(self, now_ms: float) -> float:
        """0..1 through the current hop, or 0.0 when not hopping."""
        if self._hop_started_ms is None:
            return 0.0
        phase = (float(now_ms) - self._hop_started_ms) / HOP_MS
        if phase < 0.0 or phase >= 1.0:
            return 0.0
        return phase

    def is_hopping(self, now_ms: float) -> bool:
        if self._hop_started_ms is None:
            return False
        return 0.0 <= float(now_ms) - self._hop_started_ms < HOP_MS

    def is_awake(self, now_ms: float) -> bool:
        return float(now_ms) < self._awake_until_ms or self.is_hopping(now_ms)

    def is_sleeping(self, now_ms: float) -> bool:
        return not self.is_awake(now_ms)
