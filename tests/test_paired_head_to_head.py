"""
Unit tests for benchmarks/run_paired_head_to_head.py (Feature 29).

Validates hotkey token parsing and safe release guarantees, VB-Cable device
selection by name, counterbalanced ABBA/interleaved scheduling, consent-gated
fixture hashing, text & FactGuard scoring, truthful failure accounting in
pairwise summaries, blinded review export, and multi-ledger CLI analysis.
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import soundfile as sf

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

os.environ.setdefault("FLOWPILOT_HEADLESS", "1")

from benchmarks.delivery_observer import DeliveryObserver, ObservedDeliveryStatus
from benchmarks.run_paired_head_to_head import (
    FixtureItem,
    HotkeyDriver,
    build_paired_schedule,
    export_blinded_review,
    find_audio_device_by_name,
    load_corpus_fixtures,
    main as cli_main,
    parse_hotkey_tokens,
    render_markdown_report,
    resolve_tool_profiles,
    score_observed_text,
    summarize_paired_ledger,
)


class TestPairedHeadToHead(unittest.TestCase):
    def test_parse_hotkey_tokens_and_invalid_rejected(self):
        self.assertEqual(parse_hotkey_tokens("f9"), [0x78])
        self.assertEqual(parse_hotkey_tokens("ctrl+win"), [0xA2, 0x5B])
        self.assertEqual(parse_hotkey_tokens("ctrl+space"), [0xA2, 0x20])
        self.assertEqual(parse_hotkey_tokens("manual"), [])
        with self.assertRaises(ValueError):
            parse_hotkey_tokens("ctrl+nonexistentkey")

    def test_hotkey_driver_releases_lifo_and_on_error(self):
        events = []

        def fake_sender(vk: int, key_up: bool):
            events.append((vk, key_up))
            if vk == 0x5B and not key_up:
                raise OSError("simulated SendInput failure")

        driver = HotkeyDriver(sender=fake_sender)
        with self.assertRaises(OSError):
            try:
                driver.press_down([0xA2, 0x5B], inter_key_delay_sec=0.0)
            finally:
                driver.release_all(inter_key_delay_sec=0.0)
        # 0xA2 pressed, 0x5B failed before appending, then 0xA2 cleanly released
        self.assertEqual(events, [(0xA2, False), (0x5B, False), (0xA2, True)])

        ok_events = []
        driver2 = HotkeyDriver(sender=lambda vk, up: ok_events.append((vk, up)))
        driver2.tap([0xA2, 0x20], hold_sec=0.0)
        self.assertEqual(
            ok_events,
            [(0xA2, False), (0x20, False), (0x20, True), (0xA2, True)],
        )

    def test_find_audio_device_prefers_wasapi_stereo_and_avoids_16ch_alias(self):
        hostapis = [
            {"name": "MME"},
            {"name": "Windows DirectSound"},
            {"name": "Windows WASAPI"},
        ]
        devices = [
            {"index": 5, "name": "CABLE Input (VB-Audio Virtual Cable)", "hostapi": 0, "max_input_channels": 0, "max_output_channels": 16},
            {"index": 13, "name": "CABLE Input (VB-Audio Virtual Cable)", "hostapi": 1, "max_input_channels": 0, "max_output_channels": 16},
            {"index": 16, "name": "CABLE Input (VB-Audio Virtual Cable)", "hostapi": 2, "max_input_channels": 0, "max_output_channels": 2},
            {"index": 17, "name": "CABLE In 16ch (VB-Audio Virtual Cable)", "hostapi": 2, "max_input_channels": 0, "max_output_channels": 2},
            {"index": 21, "name": "CABLE Output (VB-Audio Virtual Cable)", "hostapi": 2, "max_input_channels": 2, "max_output_channels": 0},
        ]
        out_dev = find_audio_device_by_name("CABLE Input", "output", devices=devices, hostapis=hostapis)
        in_dev = find_audio_device_by_name("CABLE Output", "input", devices=devices, hostapis=hostapis)
        self.assertIsNotNone(out_dev)
        self.assertEqual(out_dev["index"], 16)
        self.assertEqual(out_dev["hostapi_name"], "Windows WASAPI")
        self.assertIsNotNone(in_dev)
        self.assertEqual(in_dev["index"], 21)

    def test_build_paired_schedule_abba_and_interleaved_balanced(self):
        items = [f"clip-{i:02d}" for i in range(6)]
        abba = build_paired_schedule(["flowpilot", "wispr_flow"], items, schedule_mode="abba", seed=7)
        self.assertEqual(len(abba), 12)
        # Every item appears once per tool
        for iid in items:
            tools_for_item = {t.tool_id for t in abba if t.item_id == iid}
            self.assertEqual(tools_for_item, {"flowpilot", "wispr_flow"})
        # Counterbalanced: half the items start with flowpilot, half with wispr_flow
        first_runners = [t.tool_id for t in abba if t.order_within_pair == 0]
        self.assertEqual(first_runners.count("flowpilot"), 3)
        self.assertEqual(first_runners.count("wispr_flow"), 3)

        interleaved = build_paired_schedule(["flowpilot", "handy"], items, schedule_mode="interleaved", seed=7)
        self.assertEqual(len(interleaved), 12)
        # Deterministic with same seed
        interleaved_repeat = build_paired_schedule(["flowpilot", "handy"], items, schedule_mode="interleaved", seed=7)
        self.assertEqual(interleaved, interleaved_repeat)

    def test_load_corpus_fixtures_enforces_consent_and_hashes_wav(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            wav_ok = root / "ok.wav"
            wav_no_consent = root / "nocon.wav"
            tone = np.zeros(1600, dtype=np.float32)
            sf.write(str(wav_ok), tone, 16000)
            sf.write(str(wav_no_consent), tone, 16000)

            manifest = root / "manifest.json"
            manifest.write_text(
                json.dumps([
                    {
                        "item_id": "en-01",
                        "language": "en",
                        "group": "dev",
                        "spoken_reference": "Do not deploy on port 8080.",
                        "formatted_reference": "Do not deploy on port 8080.",
                        "speaker_id": "s1",
                        "consent_verified": True,
                        "audio_file": "ok.wav",
                        "expected_identifiers": ["8080"],
                    },
                    {
                        "item_id": "en-02",
                        "language": "en",
                        "group": "dev",
                        "spoken_reference": "Unconsented clip.",
                        "consent_verified": False,
                        "audio_file": "nocon.wav",
                    },
                ]),
                encoding="utf-8",
            )
            loaded = load_corpus_fixtures(manifest, languages=["en"])
            self.assertEqual(len(loaded), 1)
            self.assertEqual(loaded[0].item_id, "en-01")
            self.assertEqual(len(loaded[0].wav_sha256), 64)
            self.assertAlmostEqual(loaded[0].duration_sec, 0.1, places=2)

    def test_score_observed_text_catches_dropped_negation_and_identifiers(self):
        fx = FixtureItem(
            item_id="dev-1",
            language="en",
            group="developer",
            spoken_reference="Do not touch OnnxASRHarness on port 8765.",
            formatted_reference="Do not touch OnnxASRHarness on port 8765.",
            speaker_id="s1",
            audio_path=Path("dummy.wav"),
            audio_rel_path="dummy.wav",
            wav_sha256="0" * 64,
            duration_sec=2.0,
            expected_identifiers=["OnnxASRHarness"],
        )
        good = score_observed_text("Do not touch OnnxASRHarness on port 8765.", fx)
        self.assertEqual(good["written_wer"], 0.0)
        self.assertTrue(good["facts_preserved"])
        self.assertEqual(good["identifier_matched"], 1)

        bad = score_observed_text("Touch onnx asr harness on port 8765.", fx)
        self.assertFalse(bad["facts_preserved"])
        self.assertIn("not", bad["missing_critical"])
        self.assertEqual(bad["identifier_matched"], 0)

    def test_summarize_paired_ledger_preserves_failures_and_computes_pairwise(self):
        trials = [
            # Clip 1: both verified, flowpilot lower WER & faster
            {
                "tool_id": "flowpilot", "item_id": "c1", "language": "en",
                "formatted_reference": "Do not deploy 8080.",
                "observed_text_delta": "Do not deploy 8080.",
                "delivery_status": ObservedDeliveryStatus.VERIFIED_FIRST_DELIVERY.value,
                "stop_to_first_visible_ms": 400.0, "stop_to_settled_visible_ms": 420.0,
                "spoken_wer": 0.0, "written_wer": 0.0, "cer": 0.0,
                "facts_preserved": True, "foreground_preserved": True,
                "rss_mb_after": 280.0, "correction_time_sec": 0.0,
            },
            {
                "tool_id": "wispr_flow", "item_id": "c1", "language": "en",
                "formatted_reference": "Do not deploy 8080.",
                "observed_text_delta": "Deploy 8080.",
                "delivery_status": ObservedDeliveryStatus.VERIFIED_FIRST_DELIVERY.value,
                "stop_to_first_visible_ms": 620.0, "stop_to_settled_visible_ms": 650.0,
                "spoken_wer": 0.5, "written_wer": 0.5, "cer": 0.25,
                "facts_preserved": False, "foreground_preserved": True,
                "rss_mb_after": 500.0, "correction_time_sec": 4.5,
            },
            # Clip 2: flowpilot verified, wispr_flow timed out (must stay in denominator!)
            {
                "tool_id": "flowpilot", "item_id": "c2", "language": "en",
                "formatted_reference": "Hello world.",
                "observed_text_delta": "Hello world.",
                "delivery_status": ObservedDeliveryStatus.VERIFIED_FIRST_DELIVERY.value,
                "stop_to_first_visible_ms": 500.0, "stop_to_settled_visible_ms": 510.0,
                "spoken_wer": 0.0, "written_wer": 0.0, "cer": 0.0,
                "facts_preserved": True, "foreground_preserved": True,
                "rss_mb_after": 285.0, "correction_time_sec": 0.0,
            },
            {
                "tool_id": "wispr_flow", "item_id": "c2", "language": "en",
                "formatted_reference": "Hello world.",
                "observed_text_delta": "",
                "delivery_status": ObservedDeliveryStatus.TIMEOUT.value,
                "stop_to_first_visible_ms": None, "stop_to_settled_visible_ms": None,
                "spoken_wer": None, "written_wer": None, "cer": None,
                "facts_preserved": None, "foreground_preserved": True,
                "rss_mb_after": 510.0, "correction_time_sec": 12.0,
            },
        ]
        meta = {
            "flowpilot": {"display_name": "FlowPilot", "network_mode": "offline_local", "detected_version": "3.2.3"},
            "wispr_flow": {"display_name": "Wispr Flow", "network_mode": "cloud_connected", "detected_version": "1.6.1655"},
        }
        summary = summarize_paired_ledger(trials, meta)
        fp = summary["per_tool"]["flowpilot"]
        wf = summary["per_tool"]["wispr_flow"]
        self.assertEqual(fp["verified_first_delivery_rate"], 1.0)
        self.assertEqual(wf["total_trials"], 2)
        self.assertEqual(wf["verified_first_delivery_rate"], 0.5)
        self.assertEqual(wf["status_counts"][ObservedDeliveryStatus.TIMEOUT.value], 1)
        self.assertEqual(wf["critical_fact_failures"], 1)

        pair = summary["pairwise"][0]
        self.assertEqual(pair["tool_a"], "flowpilot")
        self.assertEqual(pair["tool_b"], "wispr_flow")
        self.assertEqual(pair["paired_items"], 2)
        self.assertEqual(pair["both_verified_count"], 1)
        self.assertEqual(pair["sample_grade"], "exploratory")
        self.assertEqual(pair["written_wer_comparison"]["a_wins"], 1)
        self.assertEqual(pair["settled_latency_comparison"]["a_wins"], 1)
        self.assertEqual(pair["fact_preservation_comparison"]["a_wins"], 1)

        md = render_markdown_report({"run_id": "test-run", "tools": meta, "trials": trials, "summary": summary})
        self.assertIn("FlowPilot", md)
        self.assertIn("Wispr Flow", md)
        self.assertIn("exploratory", md)
        self.assertIn("offline_local", md)
        self.assertIn("cloud_connected", md)

    def test_blinded_export_and_multi_ledger_analyze_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            l1 = root / "fp.json"
            l2 = root / "handy.json"
            l1.write_text(json.dumps({
                "run_id": "fp", "timestamp": "2026-11-30", "manifest": "m.json",
                "schedule_mode": "sequential", "seed": 1, "environment": {}, "audio_route": {},
                "tools": {"flowpilot": {"display_name": "FlowPilot", "network_mode": "offline_local"}},
                "trials": [{
                    "tool_id": "flowpilot", "item_id": "c1", "language": "en",
                    "formatted_reference": "Run pytest now.", "observed_text_delta": "Run pytest now.",
                    "delivery_status": ObservedDeliveryStatus.VERIFIED_FIRST_DELIVERY.value,
                    "stop_to_first_visible_ms": 410.0, "stop_to_settled_visible_ms": 430.0,
                    "spoken_wer": 0.0, "written_wer": 0.0, "cer": 0.0, "facts_preserved": True,
                }],
            }), encoding="utf-8")
            l2.write_text(json.dumps({
                "run_id": "handy", "timestamp": "2026-11-30", "manifest": "m.json",
                "schedule_mode": "sequential", "seed": 1, "environment": {}, "audio_route": {},
                "tools": {"handy": {"display_name": "Handy", "network_mode": "offline_local"}},
                "trials": [{
                    "tool_id": "handy", "item_id": "c1", "language": "en",
                    "formatted_reference": "Run pytest now.", "observed_text_delta": "Run pie test now.",
                    "delivery_status": ObservedDeliveryStatus.VERIFIED_FIRST_DELIVERY.value,
                    "stop_to_first_visible_ms": 390.0, "stop_to_settled_visible_ms": 410.0,
                    "spoken_wer": 0.6667, "written_wer": 0.6667, "cer": 0.15, "facts_preserved": True,
                }],
            }), encoding="utf-8")

            report_md = root / "combined.md"
            rc = cli_main([
                "--analyze", str(l1), str(l2),
                "--report-out", str(report_md),
                "--output-dir", str(root / "blind"),
                "--export-blind",
            ])
            self.assertEqual(rc, 0)
            self.assertTrue(report_md.is_file())
            text = report_md.read_text(encoding="utf-8")
            self.assertIn("`flowpilot` vs `handy`", text)

            blind_review = json.loads((root / "blind" / "fp+handy_blinded_review.json").read_text(encoding="utf-8"))
            blind_key = json.loads((root / "blind" / "fp+handy_unblinding_key.json").read_text(encoding="utf-8"))
            self.assertEqual(len(blind_review["items"]), 1)
            # Tool identities must not appear inside the blinded review file
            self.assertNotIn("flowpilot", json.dumps(blind_review).lower())
            self.assertNotIn("handy", json.dumps(blind_review).lower())
            self.assertEqual(set(blind_key["unblinding_key"]["c1"].values()), {"flowpilot", "handy"})

    def test_resolve_tool_profiles_overrides_and_non_interactive_refusal(self):
        profs = resolve_tool_profiles(
            ["flowpilot", "wispr_flow", "handy"],
            hotkey_overrides={"wispr_flow": "alt+space"},
            mode_overrides={"handy": "toggle"},
        )
        self.assertEqual(profs["wispr_flow"].hotkey, "alt+space")
        self.assertEqual(profs["handy"].mode, "toggle")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            wav = root / "clip.wav"
            sf.write(str(wav), np.zeros(1600, dtype=np.float32), 16000)
            manifest = root / "m.json"
            manifest.write_text(json.dumps([{
                "item_id": "x1", "language": "en", "spoken_reference": "hello",
                "consent_verified": True, "audio_file": "clip.wav",
            }]), encoding="utf-8")
            with patch("tests.notepad_harness.is_interactive_desktop", return_value=False):
                rc = cli_main(["--tools", "flowpilot", "wispr_flow", "--manifest", str(manifest), "--limit", "1"])
                self.assertEqual(rc, 3)

    def test_observer_ignore_whitespace_only_waits_for_real_words(self):
        import threading
        import time

        buf = ["[t001] | "]

        def reader():
            return buf[0]

        obs = DeliveryObserver(trial_id="t001", target_app="notepad")
        obs.capture_baseline(reader)
        # Simulate stray newline arriving before actual dictated words
        buf[0] = "[t001] | \n"
        t_stop = time.perf_counter()

        def deliver_words():
            time.sleep(0.06)
            buf[0] = "[t001] | \nNo one else could claim that."

        worker = threading.Thread(target=deliver_words)
        worker.start()
        rec = obs.observe_delivery(
            stop_timestamp=t_stop,
            buffer_reader=reader,
            timeout_sec=1.0,
            settle_window_sec=0.05,
            poll_interval_sec=0.005,
            ignore_whitespace_only=True,
        )
        worker.join()
        self.assertEqual(rec.status, ObservedDeliveryStatus.VERIFIED_FIRST_DELIVERY)
        self.assertEqual(rec.observed_text_delta.strip(), "No one else could claim that.")
        self.assertGreaterEqual(rec.stop_to_first_visible_ms, 50.0)

    def test_tool_memory_includes_child_processes(self):
        """A Tauri or Electron app's UI runs in child processes; they count toward its memory."""
        import subprocess
        import time

        from benchmarks.run_paired_head_to_head import sample_tool_processes

        hint = f"fp-tree-probe-{os.getpid()}"
        code = ("import subprocess, sys, time; "
                "c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)']); "
                "time.sleep(30)")
        parent = subprocess.Popen([sys.executable, "-c", code, hint])
        try:
            import psutil
            root = psutil.Process(parent.pid)

            def sleepers():  # the child running time.sleep, whose command line lacks the hint
                return [p for p in root.children(recursive=True) if hint not in " ".join(p.cmdline())]

            deadline = time.monotonic() + 10
            while not sleepers() and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertTrue(sleepers())
            tree = [root] + root.children(recursive=True)
            snap = sample_tool_processes(("no-such-tool.exe",), (hint,))
            # A venv python.exe is a launcher that starts the interpreter as its child,
            # so the hint can match two processes; the sleeping child matches nothing.
            self.assertLess(snap["process_count"], snap["tree_process_count"])
            self.assertEqual(snap["tree_process_count"], len(tree))
            expected = sum(p.memory_info().rss for p in tree) / 1048576.0
            self.assertAlmostEqual(snap["rss_mb"], expected, delta=5.0)
        finally:
            for proc in psutil.Process(parent.pid).children(recursive=True):
                proc.kill()
            parent.kill()
            parent.wait(timeout=5)


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(TestPairedHeadToHead)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(0 if result.wasSuccessful() else 1)
