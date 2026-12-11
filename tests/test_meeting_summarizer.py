"""Model-written meeting summaries from a local model server.

Pins the rules for the optional summary writer: the built-in rules summary always
exists first; a local model may replace it only with statements the transcript
supports; numbers the speakers never said are dropped; any failure keeps the
rules summary; the client talks only to loopback servers; and long meetings are
summarized in parts and then combined.
"""

import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

os.environ.setdefault("FLOWPILOT_HEADLESS", "1")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

from engine.local_llm import LocalLLMProvider
from engine.meeting_summarizer import (
    SUMMARY_SCHEMA,
    chunk_transcript,
    ground_items,
    is_grounded,
    merge_summary,
    parse_summary_json,
    summarize_with_local_model,
)

TRANSCRIPT = (
    "[00:00:05] Local: Thanks for joining. The checkout page is still timing out for mobile users.\n"
    "[00:00:20] Remote: We decided to ship the payment retry fix on Friday.\n"
    "[00:00:41] Local: Priya will update the release notes before the Thursday review.\n"
    "[00:01:02] Remote: The error rate dropped to 2 percent after the cache change.\n"
    "[00:01:30] Local: Let's keep the old pricing page until marketing signs off.\n"
)

GOOD_MODEL_JSON = {
    "overview": "The team reviewed checkout timeouts for mobile users and agreed to ship the payment retry fix.",
    "decisions": ["Ship the payment retry fix on Friday.", "Keep the old pricing page until marketing signs off."],
    "next_steps": ["Priya will update the release notes before the Thursday review."],
    "key_points": ["The error rate dropped to 2 percent after the cache change."],
}


class FakeClient:
    """Stands in for LocalLLMProvider.complete_json; records every prompt."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def complete_json(self, system, user, schema, timeout=90.0, max_tokens=700, num_ctx=8192):
        self.calls.append({"system": system, "user": user, "schema": schema, "timeout": timeout})
        reply = self.replies.pop(0) if self.replies else None
        if isinstance(reply, Exception):
            raise reply
        return reply


def rules_summary():
    return {
        "meeting_id": "m1",
        "title": "Checkout sync",
        "template": "general",
        "date": "2026-12-11 09:00",
        "duration": "01:45",
        "total_words": 80,
        "action_items": [{"id": "act_1", "text": "Priya will update the release notes before the Thursday review.", "done": False}],
        "decisions": ["We decided to ship the payment retry fix on Friday."],
        "key_points": ["The checkout page is still timing out for mobile users."],
        "transcript": TRANSCRIPT,
        "notes": "",
    }


# -- parsing ---------------------------------------------------------------

def test_parses_plain_fenced_and_thinking_wrapped_json():
    raw = json.dumps(GOOD_MODEL_JSON)
    assert parse_summary_json(raw) == GOOD_MODEL_JSON
    assert parse_summary_json("```json\n" + raw + "\n```") == GOOD_MODEL_JSON
    assert parse_summary_json("<think>planning the answer</think>\n" + raw) == GOOD_MODEL_JSON
    assert parse_summary_json(GOOD_MODEL_JSON) == GOOD_MODEL_JSON


@pytest.mark.parametrize("raw", [
    None, "", "not json at all", "[1, 2, 3]",
    json.dumps({"overview": 5, "decisions": [], "next_steps": [], "key_points": []}),
    json.dumps({"overview": "x", "decisions": "ship it", "next_steps": [], "key_points": []}),
    json.dumps({"overview": "x", "decisions": [3], "next_steps": [], "key_points": []}),
])
def test_rejects_malformed_or_wrongly_typed_output(raw):
    assert parse_summary_json(raw) is None


def test_missing_lists_count_as_empty_but_overview_is_required():
    parsed = parse_summary_json(json.dumps({"overview": "Short sync."}))
    assert parsed == {"overview": "Short sync.", "decisions": [], "next_steps": [], "key_points": []}
    assert parse_summary_json(json.dumps({"decisions": ["a"]})) is None


# -- grounding -------------------------------------------------------------

def test_paraphrased_statements_are_kept():
    assert is_grounded("Ship the payment retry fix on Friday.", TRANSCRIPT)
    assert is_grounded("Priya updates the release notes before Thursday's review.", TRANSCRIPT)


def test_invented_statements_are_dropped():
    assert not is_grounded("Hire three backend engineers for the analytics migration.", TRANSCRIPT)
    assert not is_grounded("Move the launch to the Berlin data center.", TRANSCRIPT)


def test_numbers_nobody_said_are_dropped():
    assert is_grounded("The error rate dropped to 2 percent after the cache change.", TRANSCRIPT)
    assert not is_grounded("The error rate dropped to 12 percent after the cache change.", TRANSCRIPT)


def test_spoken_number_words_match_digits():
    transcript = "Remote: We need three more test devices before launch."
    assert is_grounded("Get 3 more test devices before launch.", transcript)


def test_ground_items_keeps_order_and_removes_duplicates():
    items = ["Ship the payment retry fix on Friday.", "Hire a designer.", "ship the payment retry fix on friday"]
    assert ground_items(items, TRANSCRIPT) == ["Ship the payment retry fix on Friday."]


def test_non_latin_transcripts_are_grounded_by_word():
    transcript = "Local: हम शुक्रवार को भुगतान सुधार जारी करेंगे।"
    assert is_grounded("शुक्रवार को भुगतान सुधार जारी करेंगे", transcript)
    assert not is_grounded("नए इंजीनियर भर्ती करेंगे", transcript)


# -- chunking --------------------------------------------------------------

def test_short_transcripts_stay_in_one_part():
    assert chunk_transcript(TRANSCRIPT, max_chars=8000) == [TRANSCRIPT.strip()]


def test_long_transcripts_split_on_line_boundaries_within_the_limit():
    lines = [f"[00:{i:02d}:00] Local: line number {i} about the release plan." for i in range(60)]
    text = "\n".join(lines)
    parts = chunk_transcript(text, max_chars=500)
    assert len(parts) > 1
    assert all(len(p) <= 500 for p in parts)
    assert "\n".join(parts) == text


def test_a_single_overlong_line_is_hard_split():
    text = "word " * 400
    parts = chunk_transcript(text, max_chars=300)
    assert all(len(p) <= 300 for p in parts)
    assert "".join(parts).replace(" ", "") == text.strip().replace(" ", "")


# -- merging ---------------------------------------------------------------

def test_merge_replaces_rules_fields_with_grounded_model_fields():
    merged = merge_summary(rules_summary(), GOOD_MODEL_JSON, TRANSCRIPT, model="qwen3.5:2b")
    assert merged["summary"].startswith("The team reviewed checkout timeouts")
    assert merged["decisions"] == GOOD_MODEL_JSON["decisions"]
    assert [a["text"] for a in merged["action_items"]] == GOOD_MODEL_JSON["next_steps"]
    assert merged["key_points"] == GOOD_MODEL_JSON["key_points"]
    assert merged["summary_source"] == "local_model:qwen3.5:2b"
    # Meeting metadata and the transcript are never touched.
    for key in ("meeting_id", "title", "date", "duration", "total_words", "transcript", "notes"):
        assert merged[key] == rules_summary()[key]


def test_merge_keeps_rules_list_when_the_model_invented_every_item():
    invented = dict(GOOD_MODEL_JSON, decisions=["Hire three backend engineers.", "Open a Berlin office."])
    merged = merge_summary(rules_summary(), invented, TRANSCRIPT, model="m")
    assert merged["decisions"] == rules_summary()["decisions"]


def test_merge_respects_an_empty_model_list():
    none_decided = dict(GOOD_MODEL_JSON, decisions=[])
    merged = merge_summary(rules_summary(), none_decided, TRANSCRIPT, model="m")
    assert merged["decisions"] == []


def test_merge_drops_an_invented_overview():
    invented = dict(GOOD_MODEL_JSON, overview="The board approved the Berlin expansion and new hiring budget.")
    merged = merge_summary(rules_summary(), invented, TRANSCRIPT, model="m")
    assert "summary" not in merged or not merged["summary"]


def test_merge_preserves_done_state_of_matching_action_items():
    rules = rules_summary()
    rules["action_items"][0]["done"] = True
    merged = merge_summary(rules, GOOD_MODEL_JSON, TRANSCRIPT, model="m")
    assert merged["action_items"][0]["done"] is True


# -- the summarize pipeline -------------------------------------------------

def test_summarize_returns_merged_summary_from_one_call():
    client = FakeClient([GOOD_MODEL_JSON])
    out = summarize_with_local_model(rules_summary(), client, model="qwen3.5:2b")
    assert out is not None and out["summary_source"] == "local_model:qwen3.5:2b"
    assert len(client.calls) == 1
    assert client.calls[0]["schema"] == SUMMARY_SCHEMA
    assert "Priya will update the release notes" in client.calls[0]["user"]


@pytest.mark.parametrize("reply", [None, "garbage", RuntimeError("server went away")])
def test_any_model_failure_returns_none_so_the_rules_summary_stays(reply):
    client = FakeClient([reply])
    assert summarize_with_local_model(rules_summary(), client, model="m") is None


def test_empty_transcript_never_calls_the_model():
    client = FakeClient([GOOD_MODEL_JSON])
    empty = dict(rules_summary(), transcript="   ")
    assert summarize_with_local_model(empty, client, model="m") is None
    assert client.calls == []


def test_long_meetings_are_summarized_in_parts_then_combined():
    long_text = "\n".join(
        f"[00:{i:02d}:00] Local: We decided to ship the payment retry fix on Friday, part {i}." for i in range(40)
    )
    meeting = dict(rules_summary(), transcript=long_text)
    part_reply = {"overview": "We decided to ship the payment retry fix on Friday.",
                  "decisions": ["Ship the payment retry fix on Friday."], "next_steps": [], "key_points": []}
    client = FakeClient([part_reply] * 10)
    out = summarize_with_local_model(meeting, client, model="m", max_chunk_chars=900)
    assert out is not None
    n_parts = len(chunk_transcript(long_text, max_chars=900))
    assert n_parts > 1
    assert len(client.calls) == n_parts + 1  # one per part, then one to combine
    assert "Notes from part 1" in client.calls[-1]["user"]
    assert out["decisions"] == ["Ship the payment retry fix on Friday."]


def test_the_overall_deadline_is_shared_across_calls():
    long_text = "\n".join(f"[00:{i:02d}:00] Local: status update number {i} on the release." for i in range(40))
    meeting = dict(rules_summary(), transcript=long_text)
    client = FakeClient([{"overview": "Status updates on the release.", "decisions": [], "next_steps": [], "key_points": []}] * 10)
    summarize_with_local_model(meeting, client, model="m", max_chunk_chars=900, deadline_s=100.0)
    assert all(c["timeout"] <= 100.0 for c in client.calls)


# -- the local model client --------------------------------------------------

class _FakeOllama(BaseHTTPRequestHandler):
    received = []

    def log_message(self, *args):
        pass

    def _send(self, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/api/tags":
            self._send({"models": [{"name": "qwen3.5:2b-q4_K_M"}, {"name": "hermes3:latest"}]})
        else:
            self.send_error(404)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        payload = json.loads(self.rfile.read(length).decode("utf-8"))
        type(self).received.append((self.path, payload))
        if self.path == "/api/chat":
            self._send({"message": {"role": "assistant", "content": json.dumps(GOOD_MODEL_JSON)}})
        else:
            self.send_error(404)


@pytest.fixture()
def fake_ollama():
    _FakeOllama.received = []
    server = HTTPServer(("127.0.0.1", 0), _FakeOllama)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def test_client_lists_installed_models(fake_ollama):
    client = LocalLLMProvider(base_url=fake_ollama, model="", enabled=True)
    assert client.list_models(timeout=2.0) == ["hermes3:latest", "qwen3.5:2b-q4_K_M"]


def test_client_requests_schema_constrained_json_without_thinking(fake_ollama):
    client = LocalLLMProvider(base_url=fake_ollama, model="qwen3.5:2b-q4_K_M", enabled=True)
    out = client.complete_json("system text", "user text", SUMMARY_SCHEMA, timeout=5.0, max_tokens=300, num_ctx=4096)
    assert out == GOOD_MODEL_JSON
    path, payload = _FakeOllama.received[-1]
    assert path == "/api/chat"
    assert payload["model"] == "qwen3.5:2b-q4_K_M"
    assert payload["format"] == SUMMARY_SCHEMA
    assert payload["stream"] is False and payload["think"] is False
    assert payload["options"]["num_predict"] == 300 and payload["options"]["num_ctx"] == 4096
    assert payload["messages"][0] == {"role": "system", "content": "system text"}


def test_client_never_contacts_a_non_loopback_server(monkeypatch):
    import engine.local_llm as local_llm

    def refuse(*args, **kwargs):
        raise AssertionError("network call attempted")

    monkeypatch.setattr(local_llm._SECURE_LOCAL_OPENER, "open", refuse)
    client = LocalLLMProvider(base_url="http://example.com:11434", model="m", enabled=True)
    assert client.list_models(timeout=1.0) == []
    assert client.complete_json("s", "u", SUMMARY_SCHEMA, timeout=1.0) is None


def test_client_needs_an_explicit_model(fake_ollama):
    client = LocalLLMProvider(base_url=fake_ollama, model="", enabled=True)
    assert client.complete_json("s", "u", SUMMARY_SCHEMA, timeout=2.0) is None
    assert _FakeOllama.received == []


def test_client_returns_none_when_no_server_is_listening():
    client = LocalLLMProvider(base_url="http://127.0.0.1:9", model="m", enabled=True)
    assert client.complete_json("s", "u", SUMMARY_SCHEMA, timeout=1.0) is None
    assert client.list_models(timeout=0.5) == []


# -- the notetaker engine ----------------------------------------------------

def test_engine_rewrites_a_saved_meeting_and_keeps_it_on_failure(tmp_path):
    from engine.meeting_notetaker import MeetingNotetakerEngine

    engine = MeetingNotetakerEngine(storage_dir=tmp_path)
    engine._save_session_dict(rules_summary())
    before = engine.load_meeting("m1")

    failed = engine.rewrite_summary_with_local_model("m1", client=FakeClient([None]), model="m")
    assert failed is None
    assert engine.load_meeting("m1")["decisions"] == before["decisions"]

    done = engine.rewrite_summary_with_local_model("m1", client=FakeClient([GOOD_MODEL_JSON]), model="qwen3.5:2b")
    assert done is not None and done["summary_source"] == "local_model:qwen3.5:2b"
    saved = engine.load_meeting("m1")
    assert saved["summary"] == GOOD_MODEL_JSON["overview"]
    assert saved["decisions"] == GOOD_MODEL_JSON["decisions"]
    assert [str(a) for a in saved["action_items"]] == GOOD_MODEL_JSON["next_steps"]
    assert saved["transcript"] == TRANSCRIPT


def test_engine_rewrite_of_unknown_meeting_returns_none(tmp_path):
    from engine.meeting_notetaker import MeetingNotetakerEngine

    engine = MeetingNotetakerEngine(storage_dir=tmp_path)
    assert engine.rewrite_summary_with_local_model("missing", client=FakeClient([GOOD_MODEL_JSON]), model="m") is None


# -- the notetaker screen ----------------------------------------------------

@pytest.fixture()
def view(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication
    from engine.meeting_notetaker import MeetingNotetakerEngine
    import ui.notetaker_view as nv

    QApplication.instance() or QApplication([])
    monkeypatch.setattr(nv, "_list_local_models", lambda: [])
    engine = MeetingNotetakerEngine(storage_dir=tmp_path)
    engine._save_session_dict(rules_summary())
    v = nv.NotetakerView(notetaker_engine=engine)
    yield v
    v.deleteLater()


def _wait_for(predicate, seconds=5.0):
    import time as _time
    from PySide6.QtWidgets import QApplication
    end = _time.monotonic() + seconds
    while _time.monotonic() < end:
        QApplication.processEvents()
        if predicate():
            return True
        _time.sleep(0.01)
    return False


def test_overview_is_shown_above_the_decisions(view):
    view._render_meeting_data(dict(rules_summary(), summary=GOOD_MODEL_JSON["overview"],
                                   summary_source="local_model:qwen3.5:2b"))
    text = view.summary_edit.toPlainText()
    assert "## Overview" in text and GOOD_MODEL_JSON["overview"] in text
    assert text.index("## Overview") < text.index("Key Decisions")
    assert "qwen3.5:2b" in text


def test_rules_summary_has_no_overview_section(view):
    view._render_meeting_data(rules_summary())
    assert "## Overview" not in view.summary_edit.toPlainText()


def test_model_picker_lists_installed_models_after_the_built_in_choice(view):
    view._on_summary_models_listed(["hermes3:latest", "qwen3.5:2b-q4_K_M"])
    items = [view.combo_summary_model.itemData(i) for i in range(view.combo_summary_model.count())]
    assert items == ["", "hermes3:latest", "qwen3.5:2b-q4_K_M"]


def test_choosing_a_model_is_saved_with_the_meetings(view):
    view._on_summary_models_listed(["qwen3.5:2b-q4_K_M"])
    view.combo_summary_model.setCurrentIndex(1)
    view._on_summary_model_chosen(1)
    assert view.engine.summary_model == "qwen3.5:2b-q4_K_M"
    # The choice is not a meeting.
    assert [m["meeting_id"] for m in view.engine.list_saved_meetings()] == ["m1"]
    view.combo_summary_model.setCurrentIndex(0)
    view._on_summary_model_chosen(0)
    assert view.engine.summary_model == ""


def test_saved_choice_is_selected_when_the_screen_opens(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication
    from engine.meeting_notetaker import MeetingNotetakerEngine
    import ui.notetaker_view as nv

    QApplication.instance() or QApplication([])
    monkeypatch.setattr(nv, "_list_local_models", lambda: [])
    engine = MeetingNotetakerEngine(storage_dir=tmp_path)
    engine.set_summary_model("qwen3.5:2b-q4_K_M")
    v = nv.NotetakerView(notetaker_engine=engine)
    assert v.combo_summary_model.currentData() == "qwen3.5:2b-q4_K_M"
    v._on_summary_models_listed([])  # server down: the choice stays, with a hint
    assert v.combo_summary_model.currentData() == "qwen3.5:2b-q4_K_M"
    assert "not available" in v.lbl_summary_status.text()
    v.deleteLater()


def test_engine_uses_the_saved_choice_when_no_model_is_given(tmp_path):
    from engine.meeting_notetaker import MeetingNotetakerEngine
    engine = MeetingNotetakerEngine(storage_dir=tmp_path)
    engine._save_session_dict(rules_summary())
    assert engine.rewrite_summary_with_local_model("m1") is None  # nothing chosen
    assert engine.load_meeting("m1")["decisions"] == rules_summary()["decisions"]


def test_rewrite_runs_off_the_ui_thread_and_shows_the_result(view, monkeypatch):
    import threading as _threading
    seen_threads = []

    def fake_rewrite(meeting_id, model=None, **kwargs):
        seen_threads.append(_threading.current_thread() is _threading.main_thread())
        return merge_summary(rules_summary(), GOOD_MODEL_JSON, TRANSCRIPT, model=model)

    monkeypatch.setattr(view.engine, "rewrite_summary_with_local_model", fake_rewrite)
    view._current_meeting_id = "m1"
    view._start_summary_rewrite("m1", "qwen3.5:2b")
    assert not view.btn_rewrite_summary.isEnabled()
    assert _wait_for(lambda: view.btn_rewrite_summary.isEnabled())
    assert seen_threads == [False]
    assert GOOD_MODEL_JSON["overview"] in view.summary_edit.toPlainText()
    assert "qwen3.5:2b" in view.lbl_summary_status.text()


def test_failed_rewrite_keeps_the_built_in_summary(view, monkeypatch):
    monkeypatch.setattr(view.engine, "rewrite_summary_with_local_model", lambda *a, **k: None)
    view._current_meeting_id = "m1"
    view._render_meeting_data(rules_summary())
    before = view.summary_edit.toPlainText()
    view._start_summary_rewrite("m1", "qwen3.5:2b")
    assert _wait_for(lambda: view.btn_rewrite_summary.isEnabled())
    assert view.summary_edit.toPlainText() == before
    assert "built-in summary" in view.lbl_summary_status.text().lower()


def test_rewrite_result_for_another_meeting_is_not_shown(view, monkeypatch):
    monkeypatch.setattr(view.engine, "rewrite_summary_with_local_model",
                        lambda mid, model=None, **k: merge_summary(rules_summary(), GOOD_MODEL_JSON, TRANSCRIPT, model))
    view._current_meeting_id = "m1"
    view._render_meeting_data(rules_summary())
    view._start_summary_rewrite("m1", "qwen3.5:2b")
    view._current_meeting_id = "other"
    before = view.summary_edit.toPlainText()
    assert _wait_for(lambda: view.btn_rewrite_summary.isEnabled())
    assert view.summary_edit.toPlainText() == before


def test_rewrite_button_needs_a_model_and_a_meeting(view):
    view._current_meeting_id = None
    view._on_rewrite_clicked()
    assert "open a meeting" in view.lbl_summary_status.text().lower()
    view._current_meeting_id = "m1"
    view.combo_summary_model.setCurrentIndex(0)
    view._on_rewrite_clicked()
    assert "choose a local model" in view.lbl_summary_status.text().lower()


def test_inflected_forms_of_spoken_words_are_grounded():
    transcript = "Local: Agreed, we'll park the Hindi interface for now. We plan to ship."
    assert is_grounded("Hindi parked.", transcript)
    assert is_grounded("Shipping planned.", transcript)
    # A spoken word is not a prefix licence for unrelated longer words.
    assert not is_grounded("Partnership budget approved.", "Local: we need a part and approval.")


def test_terse_paraphrases_of_a_decision_are_kept():
    transcript = "Local: Then we're going with Stripe for payments. Decided."
    assert is_grounded("Stripe is selected as the payment provider.", transcript)


def test_names_nobody_said_are_dropped():
    # Most words match, but Marcus was never mentioned.
    assert not is_grounded("Priya will update the release notes with Marcus.", TRANSCRIPT)
    assert is_grounded("Priya will update the release notes.", TRANSCRIPT)


def test_sentence_starts_are_not_treated_as_names():
    assert is_grounded("Ship the retry fix on Friday. Keep the old pricing page.", TRANSCRIPT)


def test_key_points_do_not_repeat_decisions_or_next_steps():
    notes = dict(GOOD_MODEL_JSON, key_points=[
        "Priya will update the release notes before the Thursday review.",
        "Ship the payment retry fix on Friday.",
        "The error rate dropped to 2 percent after the cache change.",
    ])
    merged = merge_summary(rules_summary(), notes, TRANSCRIPT, model="m")
    assert merged["key_points"] == ["The error rate dropped to 2 percent after the cache change."]


if __name__ == "__main__":
    sys.exit(int(pytest.main([__file__, "-q"])))
