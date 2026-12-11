"""Model-written meeting summaries from a local model server.

The notetaker always produces its built-in rules summary first. When the owner picks a
local model (Ollama, LM Studio or a llama.cpp server on this machine), this module asks
that model for an overview, decisions, next steps and key points, then keeps only the
statements the transcript supports. Anything that fails leaves the rules summary alone.
"""

from __future__ import annotations

import json
import time
import unicodedata
from typing import Any, Dict, Iterable, List, Optional

from engine.local_llm import extract_json_object

SUMMARY_FIELDS = ("decisions", "next_steps", "key_points")

SUMMARY_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "overview": {"type": "string"},
        "decisions": {"type": "array", "items": {"type": "string"}},
        "next_steps": {"type": "array", "items": {"type": "string"}},
        "key_points": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["overview", "decisions", "next_steps", "key_points"],
}

SYSTEM_PROMPT = (
    "You write meeting notes from a transcript. Use only what the transcript says.\n"
    "Speaker labels: 'Local' is the person recording; 'Remote' is everyone else on the call.\n"
    "- overview: two to four sentences on what the meeting covered.\n"
    "- decisions: only what the speakers clearly settled. Leave out ideas, open questions "
    "and agreement in principle.\n"
    "- next_steps: concrete tasks someone committed to, with the person's name when the "
    "transcript gives one.\n"
    "- key_points: up to six important facts or updates, with numbers exactly as spoken.\n"
    "Write in the language of the transcript. Never add names, numbers, dates or facts that "
    "are not in the transcript. Use an empty list when a field has nothing."
)

COMBINE_PROMPT = (
    "These are notes from consecutive parts of one meeting. Combine them into one set of "
    "notes with the same fields. Merge duplicates, keep every decision and next step that "
    "appears in the notes, and do not add anything new."
)

DEFAULT_CHUNK_CHARS = 8000
DEFAULT_DEADLINE_S = 180.0
MIN_CALL_BUDGET_S = 2.0
GROUNDED_SHARE = 0.5

_STOPWORDS = frozenset(
    "a an and are as at be been but by can could did do does for from get got had has have he her "
    "him his i if in into is it its let lets me more most my no not of off on or our out over she "
    "so some than that the their them then there these they this those to too until up us was we "
    "were what when where which while who will with would you your also just very about after "
    "before again all any each both".split()
)
# Words a summary uses to describe the meeting itself rather than its content.
_META_WORDS = frozenset(
    "team teams meeting meetings call discussed discussion agreed agreement reviewed review "
    "covered talked decided decision decisions participants group noted mentioned confirmed "
    "update updates summary".split()
)
_NUMBER_WORDS = {
    "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6",
    "seven": "7", "eight": "8", "nine": "9", "ten": "10", "eleven": "11", "twelve": "12",
    "thirteen": "13", "fourteen": "14", "fifteen": "15", "sixteen": "16", "seventeen": "17",
    "eighteen": "18", "nineteen": "19", "twenty": "20", "thirty": "30", "forty": "40",
    "fifty": "50", "sixty": "60", "seventy": "70", "eighty": "80", "ninety": "90",
    "hundred": "100", "thousand": "1000",
}
_STEM_CHARS = 5


# -- parsing -----------------------------------------------------------------

def parse_summary_json(raw: Any) -> Optional[Dict[str, Any]]:
    """Validate a model reply; return the four summary fields or None."""
    obj = raw if isinstance(raw, dict) else extract_json_object(raw)
    if not obj:
        return None
    overview = obj.get("overview")
    if not isinstance(overview, str) or not overview.strip():
        return None
    parsed: Dict[str, Any] = {"overview": overview.strip()}
    for field in SUMMARY_FIELDS:
        value = obj.get(field, [])
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            return None
        parsed[field] = [v.strip() for v in value if v.strip()]
    return parsed


# -- grounding ---------------------------------------------------------------

def _tokens(text: str) -> List[str]:
    out = []
    for raw in text.lower().replace("’", "'").split():
        token = "".join(ch for ch in raw if not unicodedata.category(ch).startswith(("P", "S")))
        if token.endswith("'s"):
            token = token[:-2]
        token = token.replace("'", "")
        if token:
            out.append(_NUMBER_WORDS.get(token, token))
    return out


def _is_number(token: str) -> bool:
    return any(ch.isdigit() for ch in token)


def _is_content(token: str) -> bool:
    if _is_number(token) or token in _STOPWORDS or token in _META_WORDS:
        return False
    return len(token) >= (3 if token.isascii() else 2)


def _vocabulary(transcript: str):
    words = set(_tokens(transcript))
    stems = {w[:_STEM_CHARS] for w in words if len(w) >= _STEM_CHARS}
    return words, stems


_INFLECTIONS = ("s", "es", "ed", "d", "ing", "er", "ers", "ly")


def _spoken_root(token: str, words) -> bool:
    """True when the token is an inflected form of a spoken word (parked -> park, planned -> plan)."""
    for suffix in _INFLECTIONS:
        if not token.endswith(suffix) or len(token) - len(suffix) < 3:
            continue
        root = token[:-len(suffix)]
        if root in words or root + "e" in words:
            return True
        if len(root) >= 4 and root[-1] == root[-2] and root[:-1] in words:  # planned -> plan
            return True
    return False


def _matches(token: str, words, stems) -> bool:
    return (token in words or (len(token) >= _STEM_CHARS and token[:_STEM_CHARS] in stems)
            or _spoken_root(token, words))


def _names(statement: str) -> List[str]:
    """Capitalised words that do not start a sentence: names of people, products, places."""
    names, sentence_start = [], True
    for raw in statement.split():
        token = _tokens(raw)
        if token and not sentence_start and raw[:1].isupper():
            name = token[0]
            if len(name) > 1 and name not in _STOPWORDS:
                names.append(name)
        sentence_start = raw.rstrip("\"')]").endswith((".", "!", "?", ":"))
    return names


def is_grounded(statement: str, transcript: str, vocabulary=None) -> bool:
    """True when every number and name, and at least half the content words, were spoken."""
    words, stems = vocabulary or _vocabulary(transcript)
    tokens = _tokens(statement)
    if any(_is_number(t) and t not in words for t in tokens):
        return False
    if any(not _matches(name, words, stems) for name in _names(statement)):
        return False
    content = [t for t in tokens if _is_content(t)]
    if not content:
        return False
    hits = sum(1 for t in content if _matches(t, words, stems))
    return hits / len(content) >= GROUNDED_SHARE


def _normalized(text: str) -> str:
    return " ".join(_tokens(text))


def ground_items(items: Iterable[str], transcript: str) -> List[str]:
    """Keep supported statements in order, without duplicates."""
    vocabulary = _vocabulary(transcript)
    kept, seen = [], set()
    for item in items:
        key = _normalized(item)
        if not key or key in seen:
            continue
        if is_grounded(item, transcript, vocabulary):
            seen.add(key)
            kept.append(item)
    return kept


# -- chunking ----------------------------------------------------------------

def _hard_split(line: str, max_chars: int) -> List[str]:
    pieces, current = [], ""
    for word in line.split(" "):
        while len(word) > max_chars:
            if current:
                pieces.append(current)
                current = ""
            pieces.append(word[:max_chars])
            word = word[max_chars:]
        candidate = f"{current} {word}" if current else word
        if len(candidate) <= max_chars:
            current = candidate
        else:
            pieces.append(current)
            current = word
    if current:
        pieces.append(current)
    return pieces


def chunk_transcript(text: str, max_chars: int = DEFAULT_CHUNK_CHARS) -> List[str]:
    """Split a transcript on line boundaries into parts of at most max_chars."""
    text = (text or "").strip()
    if not text:
        return []
    segments: List[str] = []
    for line in text.split("\n"):
        segments.extend(_hard_split(line, max_chars) if len(line) > max_chars else [line])
    parts, current = [], None
    for seg in segments:
        if current is None:
            current = seg
        elif len(current) + 1 + len(seg) <= max_chars:
            current = f"{current}\n{seg}"
        else:
            parts.append(current)
            current = seg
    if current is not None:
        parts.append(current)
    return parts


# -- merging -----------------------------------------------------------------

def merge_summary(rules: Dict[str, Any], model_notes: Dict[str, Any], transcript: str,
                  model: str) -> Dict[str, Any]:
    """Return a copy of the rules summary with the supported model notes in place."""
    merged = dict(rules)
    overview = model_notes.get("overview", "")
    if overview and is_grounded(overview, transcript):
        merged["summary"] = overview

    for field in ("decisions", "key_points"):
        proposed = model_notes.get(field, [])
        if field == "key_points":  # a key point that only repeats a decision or next step adds nothing
            repeated = {_normalized(x) for x in model_notes.get("decisions", []) + model_notes.get("next_steps", [])}
            proposed = [x for x in proposed if _normalized(x) not in repeated]
        kept = ground_items(proposed, transcript)
        if kept or not proposed:
            merged[field] = kept

    proposed_steps = model_notes.get("next_steps", [])
    kept_steps = ground_items(proposed_steps, transcript)
    if kept_steps or not proposed_steps:
        done_by_text = {
            _normalized(str(a.get("text", "") if hasattr(a, "get") else a)): bool(
                a.get("done", False) if hasattr(a, "get") else False)
            for a in rules.get("action_items", []) or []
        }
        merged["action_items"] = [
            {"id": f"act_{i + 1}", "text": text, "done": done_by_text.get(_normalized(text), False)}
            for i, text in enumerate(kept_steps)
        ]

    merged["summary_source"] = f"local_model:{model}"
    return merged


# -- the pipeline ------------------------------------------------------------

def _meeting_header(meeting: Dict[str, Any]) -> str:
    return (f"Meeting title: {meeting.get('title', 'Meeting')}\n"
            f"Meeting type: {meeting.get('template', 'general')}\n")


def summarize_with_local_model(
    meeting: Dict[str, Any],
    client: Any,
    model: str,
    max_chunk_chars: int = DEFAULT_CHUNK_CHARS,
    deadline_s: float = DEFAULT_DEADLINE_S,
    num_ctx: int = 8192,
) -> Optional[Dict[str, Any]]:
    """Summarize a saved meeting with a local model; None keeps the rules summary."""
    transcript = (meeting.get("transcript") or "").strip()
    parts = chunk_transcript(transcript, max_chunk_chars)
    if not parts:
        return None
    started = time.monotonic()

    def ask(system: str, user: str) -> Optional[Dict[str, Any]]:
        remaining = deadline_s - (time.monotonic() - started)
        if remaining < MIN_CALL_BUDGET_S:
            return None
        reply = client.complete_json(system, user, SUMMARY_SCHEMA, timeout=remaining,
                                     max_tokens=700, num_ctx=num_ctx)
        return parse_summary_json(reply)

    try:
        header = _meeting_header(meeting)
        if len(parts) == 1:
            notes = ask(SYSTEM_PROMPT, f"{header}\nTranscript:\n{parts[0]}")
        else:
            part_notes = []
            for i, part in enumerate(parts, start=1):
                note = ask(SYSTEM_PROMPT, f"{header}\nTranscript (part {i} of {len(parts)}):\n{part}")
                if note is None:
                    return None
                part_notes.append(note)
            joined = "\n\n".join(
                f"Notes from part {i}:\n{json.dumps(n, ensure_ascii=False)}"
                for i, n in enumerate(part_notes, start=1)
            )
            notes = ask(COMBINE_PROMPT, f"{header}\n{joined}")
    except Exception:
        return None
    if notes is None:
        return None
    return merge_summary(meeting, notes, transcript, model)
