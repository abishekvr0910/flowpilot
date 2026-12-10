"""Versioned speech event surface.

This module is the contract between the dictation engine and anything that
wants to *observe* dictation without parsing engine internals: the HUD text
surface, theme renderers, and (later) third-party hosts.

Rules:
- Events are frozen, additive-only, and carry ``schema_version``.
- ``text`` is present only on ``partial_text`` and ``utterance_final``.
  Nothing in this module reads the clipboard, the screen, or the network.
- Renderers must never insert text, start a recognizer, or delay delivery.
  Delivery has already happened by the time ``utterance_final`` is emitted.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional

SCHEMA_VERSION = 1

KIND_SESSION_STARTED = "session_started"
KIND_SPEECH_ONSET = "speech_onset"
KIND_PARTIAL_TEXT = "partial_text"
KIND_UTTERANCE_FINAL = "utterance_final"
KIND_DELIVERY_CONFIRMED = "delivery_confirmed"
KIND_SESSION_ENDED = "session_ended"

ALL_KINDS = frozenset({
    KIND_SESSION_STARTED,
    KIND_SPEECH_ONSET,
    KIND_PARTIAL_TEXT,
    KIND_UTTERANCE_FINAL,
    KIND_DELIVERY_CONFIRMED,
    KIND_SESSION_ENDED,
})

# Engine states that mean "the utterance is over and the text is already in the
# target application". SUCCESS and PASTED are the delivered variants; the
# unverified variant is still a completed utterance, just an unproven one.
_FINAL_STATES = frozenset({"pasted", "success", "unverified", "sent_unverified"})
_CANCELLED_STATES = frozenset({"cancelled", "error"})


@dataclass(frozen=True)
class SpeechEvent:
    """One observable step in a dictation session."""

    kind: str
    session_id: str = ""
    text: str = ""
    revision: int = 0
    confidence: float = 0.0
    #: True only when the target window buffer was physically verified.
    confirmed: bool = False
    schema_version: int = SCHEMA_VERSION

    def __post_init__(self) -> None:
        if self.kind not in ALL_KINDS:
            raise ValueError(f"Unknown speech event kind: {self.kind!r}")

    @property
    def carries_text(self) -> bool:
        """Text is legal only on the two text-bearing kinds."""
        return self.kind in (KIND_PARTIAL_TEXT, KIND_UTTERANCE_FINAL)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "kind": self.kind,
            "session_id": self.session_id,
            "text": self.text if self.carries_text else "",
            "revision": self.revision,
            "confidence": self.confidence,
            "confirmed": self.confirmed,
        }


def _clean_text(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return value.strip()


def final_event_from_state(payload: Dict[str, Any]) -> Optional[SpeechEvent]:
    """Return the delivered utterance for a finished dictation payload.

    Returns ``None`` when the payload is not a finished utterance, carries no
    text, or is a recovery/clipboard replay (those must not re-animate speech
    the user did not just speak).
    """
    if not isinstance(payload, dict):
        return None

    state = str(payload.get("state", "")).lower()
    if state not in _FINAL_STATES:
        return None
    if payload.get("recovery_action", False):
        return None

    text = _clean_text(payload.get("text") or payload.get("formatted_text"))
    if not text:
        return None

    return SpeechEvent(
        kind=KIND_UTTERANCE_FINAL,
        session_id=str(payload.get("session_id", "") or ""),
        text=text,
        revision=0,
        confidence=1.0,
        confirmed=bool(payload.get("injection_confirmed", False)),
    )


def is_session_ended(payload: Dict[str, Any]) -> bool:
    """True for cancelled or failed sessions, which must dismiss any preview."""
    if not isinstance(payload, dict):
        return False
    return str(payload.get("state", "")).lower() in _CANCELLED_STATES


def events_from_state(payload: Dict[str, Any]) -> List[SpeechEvent]:
    """Map one engine state payload onto zero or more speech events.

    Host adapters that are not FlowPilot's orchestrator can call this with a
    payload they construct themselves, or build ``SpeechEvent`` directly.
    """
    events: List[SpeechEvent] = []
    final = final_event_from_state(payload)
    if final is not None:
        events.append(final)
    if is_session_ended(payload):
        events.append(SpeechEvent(
            kind=KIND_SESSION_ENDED,
            session_id=str(payload.get("session_id", "") or ""),
        ))
    return events
