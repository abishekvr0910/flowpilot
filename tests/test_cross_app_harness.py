"""Safety rules of the cross-app delivery harness (scripts/verify_cross_app_delivery.py).

The harness types into real windows on the owner's desktop. It must never press a key
while another application holds the foreground, must not count a trial disturbed by
someone using the desktop as a FlowPilot failure, and must still fail FlowPilot when its
own window takes the focus.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

pytest.importorskip("win32gui")
import scripts.verify_cross_app_delivery as harness  # noqa: E402

TARGET, OTHER_APP, FLOWPILOT_HUD = 1001, 2002, 3003
PIDS = {TARGET: 10, OTHER_APP: 20, FLOWPILOT_HUD: 30, 0: 0}


def classify(samples):
    return harness.classify_focus(samples, TARGET, flowpilot_pids={30}, pid_of=PIDS.get)


def test_focus_held_throughout_is_kept():
    assert classify([TARGET, TARGET, TARGET]) == "kept"


def test_another_application_in_front_means_the_desktop_was_in_use():
    assert classify([TARGET, OTHER_APP, TARGET]) == "desktop-in-use"


def test_flowpilot_taking_the_focus_is_a_product_failure():
    assert classify([TARGET, FLOWPILOT_HUD, TARGET]) == "lost-to-flowpilot"
    # Someone else's window as well does not excuse FlowPilot.
    assert classify([OTHER_APP, FLOWPILOT_HUD]) == "lost-to-flowpilot"


def test_an_unknown_foreground_is_not_counted_as_kept():
    assert classify([TARGET, 0, TARGET]) == "lost-to-flowpilot"


def test_a_blank_foreground_during_another_apps_takeover_is_desktop_in_use():
    # Windows reports no foreground window while focus moves to another app.
    assert classify([TARGET, 0, OTHER_APP, TARGET]) == "desktop-in-use"


def test_keys_are_never_sent_unless_the_target_holds_the_foreground(monkeypatch):
    sent = []
    monkeypatch.setattr(harness, "tap", sent.append)
    monkeypatch.setattr(harness, "focus", lambda hwnd: False)
    assert harness.tap_into(TARGET, [0x0D]) is False
    assert sent == []

    monkeypatch.setattr(harness, "focus", lambda hwnd: True)
    monkeypatch.setattr(harness.win32gui, "GetForegroundWindow", lambda: OTHER_APP)
    assert harness.tap_into(TARGET, [0x0D]) is False
    assert sent == []

    monkeypatch.setattr(harness.win32gui, "GetForegroundWindow", lambda: TARGET)
    assert harness.tap_into(TARGET, [0x0D]) is True
    assert sent == [[0x0D]]


def test_no_window_means_no_keys(monkeypatch):
    sent = []
    monkeypatch.setattr(harness, "tap", sent.append)
    assert harness.tap_into(None, [0x1B]) is False
    assert sent == []


if __name__ == "__main__":
    sys.exit(int(pytest.main([__file__, "-q"])))


def test_window_markers_are_unique_to_this_run():
    # A fixed title would match a window left over from an earlier run.
    marker = harness.run_marker("FPCAP_GITBASH")
    assert marker.startswith("FPCAP_GITBASH_") and harness.RUN_TOKEN in marker
    assert marker != "FPCAP_GITBASH"


@pytest.mark.parametrize("key", ["gitbash", "conhost-powershell", "conhost-cmd", "wt-powershell", "wt-cmd"])
def test_targets_look_for_this_runs_window_only(monkeypatch, tmp_path, key):
    launched, wanted = [], []

    class FakeProc:
        pid = 4242

    monkeypatch.setattr(harness.subprocess, "Popen", lambda cmd, *a, **k: launched.append(cmd) or FakeProc())
    monkeypatch.setattr(harness, "find_shell", lambda shell, marker, timeout=20.0: wanted.append(marker) or None)
    monkeypatch.setattr(harness, "wait_window", lambda pred, timeout=20.0: None)
    monkeypatch.setattr(harness.time, "sleep", lambda s: None)
    harness.TARGETS[key](tmp_path)
    titles = " ".join(" ".join(map(str, c)) for c in launched)
    assert harness.RUN_TOKEN in titles
    assert all(harness.RUN_TOKEN in m for m in wanted)
