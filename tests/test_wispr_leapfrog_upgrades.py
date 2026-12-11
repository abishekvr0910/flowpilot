"""
Suite 68: Wispr-Flow-Class Competitive Leapfrog Upgrades Verification.

Covers:
  1. Adaptive 0.85s speech-onset pre-roll vs. 0.35s quiet-room floor
  2. 95-tap Blackman-windowed sinc 48kHz -> 16kHz anti-aliasing attenuation (>50 dB stopband)
  3. Exact CTC prefix beam search path recombination over greedy argmax
  4. Pause-anchored streaming prefix checkpointing & fast tail finalization
  5. Active-window context symbol harvesting (with password/incognito privacy refusal)
     + spoken CamelCase symbol restoration + English/Polish self-correction with FactGuard
"""

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Stage isolated test environment before importing engine modules
_TMP_ENV = tempfile.TemporaryDirectory(prefix="flowpilot-leapfrog-test-")
os.environ.setdefault("FLOWPILOT_CONFIG_DIR", _TMP_ENV.name)
os.environ.setdefault("FLOWPILOT_CONFIG_FILE", str(Path(_TMP_ENV.name) / "config.json"))
os.environ.setdefault("FLOWPILOT_HEADLESS", "1")

import numpy as np

from engine.audio_recorder import AudioRecorder, resample_audio
from engine.context_processor import ContextProcessor
from engine.onnx_asr.harness import OnnxASRHarness
from engine.stt_engine import STTEngine
from engine.window_inspector import WindowInspector


class _DummyHotStream:
    active = True

    def abort(self):
        pass

    def close(self):
        pass


class TestWisprLeapfrogUpgrades(unittest.TestCase):
    def test_adaptive_preroll_quiet_vs_early_speech(self):
        chunk = 320  # 20ms @ 16kHz
        rng = np.random.default_rng(7)

        # Case A: 850ms of quiet room floor -> only trailing ~0.35s retained on start_recording()
        rec_quiet = AudioRecorder(sample_rate=16000, channels=1)
        rec_quiet.stream = _DummyHotStream()
        rec_quiet._last_callback_at = time.monotonic()
        quiet_idle = (rng.normal(0.0, 0.001, size=int(0.85 * 16000))).astype(np.float32)
        for pos in range(0, len(quiet_idle), chunk):
            frame = quiet_idle[pos : pos + chunk].reshape(-1, 1)
            rec_quiet._audio_callback(frame, len(frame), None, None)

        rec_quiet.start_recording()
        quiet_samples = sum(len(f) for f in rec_quiet.audio_frames)
        self.assertLessEqual(quiet_samples, int(0.42 * 16000))
        self.assertGreaterEqual(quiet_samples, int(0.30 * 16000))

        # Case B: 200ms quiet + 650ms early spoken words BEFORE hotkey -> full speech onset preserved
        rec_early = AudioRecorder(sample_rate=16000, channels=1)
        rec_early.stream = _DummyHotStream()
        rec_early._last_callback_at = time.monotonic()
        t = np.arange(int(0.65 * 16000), dtype=np.float32) / 16000.0
        early_voice = (0.12 * np.sin(2.0 * np.pi * 220.0 * t)).astype(np.float32)
        pre_stream = np.concatenate([quiet_idle[: int(0.20 * 16000)], early_voice])
        for pos in range(0, len(pre_stream), chunk):
            frame = pre_stream[pos : pos + chunk].reshape(-1, 1)
            rec_early._audio_callback(frame, len(frame), None, None)

        rec_early.start_recording()
        early_samples = sum(len(f) for f in rec_early.audio_frames)
        self.assertGreaterEqual(early_samples, int(0.75 * 16000))

        # Verify live non-destructive snapshot works while recording is active
        snap = rec_early.get_active_recording_snapshot()
        self.assertIsNotNone(snap)
        self.assertEqual(len(snap), early_samples)

    def test_windowed_sinc_48khz_antialiasing_attenuation(self):
        sr_in, sr_out = 48000, 16000
        t = np.arange(sr_in, dtype=np.float32) / float(sr_in)

        # In-band 1 kHz speech fundamental must pass unattenuated
        inband = np.sin(2.0 * np.pi * 1000.0 * t).astype(np.float32)
        out_inband = resample_audio(inband, sr_in, sr_out)
        # Skip 10ms filter group delay at edges when checking steady-state RMS
        rms_in = float(np.sqrt(np.mean(inband[1000:-1000] ** 2)))
        rms_out_inband = float(np.sqrt(np.mean(out_inband[400:-400] ** 2)))
        self.assertAlmostEqual(rms_out_inband / rms_in, 1.0, delta=0.03)

        # Out-of-band 14.2 kHz ultrasonic/HF preamp tone must NOT fold into 1.8 kHz (>50 dB suppression)
        outband = np.sin(2.0 * np.pi * 14200.0 * t).astype(np.float32)
        out_aliased = resample_audio(outband, sr_in, sr_out)
        rms_alias = float(np.sqrt(np.mean(out_aliased[400:-400] ** 2)))
        self.assertLess(rms_alias, 0.0025, f"Expected >50 dB stopband rejection, got RMS={rms_alias}")

    def test_ctc_prefix_beam_search_recombination_beats_greedy(self):
        # 2 frames, vocab: {0: 'க', 1: 'த', 2: '<blk>'}
        # Frame 0: P('க')=0.40, P('த')=0.15, P(<blk>)=0.45  -> Greedy picks <blk>
        # Frame 1: P('க')=0.40, P('த')=0.15, P(<blk>)=0.45  -> Greedy picks <blk> -> Greedy output: []
        # True CTC marginal P("க") = 0.40*0.40 + 0.40*0.45 + 0.45*0.40 = 0.52 > P("") = 0.45*0.45 = 0.2025!
        probs = np.array(
            [
                [0.40, 0.15, 0.45],
                [0.40, 0.15, 0.45],
            ],
            dtype=np.float32,
        )
        logprobs = np.log(probs)
        vocab = {0: "க", 1: "த", 2: "<blk>"}
        greedy = [int(x) for x in np.argmax(logprobs, axis=-1) if x != 2]
        self.assertEqual(greedy, [])

        beam_out = OnnxASRHarness._ctc_prefix_beam_search(logprobs, vocab=vocab, blank_id=2, beam_size=4)
        self.assertEqual(beam_out, [0])

    def test_pause_split_and_checkpoint_fast_tail(self):
        sr = 16000
        t1 = np.arange(int(2.6 * sr), dtype=np.float32) / sr
        clause1 = (0.10 * np.sin(2.0 * np.pi * 200.0 * t1)).astype(np.float32)
        pause = np.zeros(int(0.30 * sr), dtype=np.float32)
        t2 = np.arange(int(0.8 * sr), dtype=np.float32) / sr
        clause2 = (0.10 * np.sin(2.0 * np.pi * 260.0 * t2)).astype(np.float32)

        combined = np.concatenate([clause1, pause, clause2])
        split = STTEngine.find_pause_split_sample(combined)
        self.assertIsNotNone(split)
        # Split must fall squarely inside the silent pause [2.6s .. 2.9s]
        self.assertGreaterEqual(split, int(2.6 * sr))
        self.assertLessEqual(split, int(2.9 * sr))

        class _StubSTT(STTEngine):
            def __init__(self):
                self.config = {"language": "en"}
                self.calls = 0

            def transcribe(self, audio_data, **kwargs):
                self.calls += 1
                return {
                    "text": f"clause_{self.calls}",
                    "detected_language": "en",
                    "engine": "stub",
                }

        stub = _StubSTT()
        cp = stub.build_pause_prefix_checkpoint(combined, language="en")
        self.assertEqual(cp["prefix_text"], "clause_1")

        # Active tail decodes only clause 2 and joins cleanly
        res_active = stub.transcribe_with_checkpoint(combined, checkpoint=cp, language="en")
        self.assertEqual(res_active["text"], "clause_1 clause_2")
        self.assertTrue(res_active["used_prefix_checkpoint"])

        # Silent tail after checkpoint returns immediately with 0 extra STT calls
        calls_before = stub.calls
        silent_tail_audio = np.concatenate([combined[: cp["split_sample"]], np.zeros(1600, dtype=np.float32)])
        res_fast = stub.transcribe_with_checkpoint(silent_tail_audio, checkpoint=cp, language="en")
        self.assertEqual(res_fast["text"], "clause_1")
        self.assertEqual(stub.calls, calls_before)

        # A clipped-off word can reverse the meaning of the whole utterance.
        for ending in (clause2[:1600], clause2 * 0.06):
            recording = np.concatenate([combined[:cp["split_sample"]], ending])
            with patch.object(stub, "transcribe", return_value={"text": "do not"}) as decode:
                result = stub.transcribe_with_checkpoint(recording, cp, language="en")
                self.assertEqual(result["text"], "do not")
                self.assertIs(decode.call_args.args[0], recording)

        with patch.object(stub, "transcribe", return_value={"text": "whole sentence"}) as decode:
            result = stub.transcribe_with_checkpoint(combined, {**cp, "prefix_text": ""}, language="en")
            self.assertEqual(result["text"], "whole sentence")
            self.assertIs(decode.call_args.args[0], combined)

    def test_short_dictation_finalizes_with_a_full_decode(self):
        """Measured 2026-12-10 on the 10-clip EN corpus x 3 lead-ins (base, CPU):
        checkpoint + tail averaged 20.6% WER vs 13.8% for one full decode, at the
        same stop-time cost (702 vs 697 ms p50), because Whisper encodes a fixed
        30 s window either way. The checkpoint may only finalize longer audio.
        """
        from engine.orchestrator import SINGLE_WINDOW_SEC, should_finalize_with_checkpoint

        sr = 16000
        cp = {"split_sample": sr, "prefix_text": "hello", "task": "transcribe"}
        short = np.zeros(int(6 * sr), dtype=np.float32)
        at_window = np.zeros(int(SINGLE_WINDOW_SEC * sr), dtype=np.float32)
        long = np.zeros(int((SINGLE_WINDOW_SEC + 5) * sr), dtype=np.float32)

        self.assertFalse(should_finalize_with_checkpoint(cp, short))
        self.assertFalse(should_finalize_with_checkpoint(cp, at_window))
        self.assertTrue(should_finalize_with_checkpoint(cp, long))
        self.assertFalse(should_finalize_with_checkpoint(None, long))
        self.assertFalse(should_finalize_with_checkpoint(cp, b"RIFF....WAVE"))

    def test_short_dictation_is_never_predecoded(self):
        """A checkpoint only finalizes audio longer than one Whisper window, so pre-decoding
        a short dictation is wasted work. Measured 2026-12-11 with large-v3-turbo on the GPU:
        an in-flight pre-decode held the model when recording stopped and pushed the final
        decode from 443 ms to 477-1,071 ms. Pre-decoding starts only once a recording is
        long enough that its checkpoint can be ready before the window is exceeded.
        """
        from engine.orchestrator import PREFIX_PREDECODE_MIN_SEC, SINGLE_WINDOW_SEC, should_predecode

        self.assertLess(PREFIX_PREDECODE_MIN_SEC, SINGLE_WINDOW_SEC)
        self.assertFalse(should_predecode(5.0))
        self.assertFalse(should_predecode(PREFIX_PREDECODE_MIN_SEC - 0.1))
        self.assertTrue(should_predecode(PREFIX_PREDECODE_MIN_SEC))
        self.assertTrue(should_predecode(SINGLE_WINDOW_SEC + 10))

    def test_prompt_glossary_echo_is_removed(self):
        """large-v3-turbo sometimes continues the prompt instead of transcribing: with the
        default developer vocabulary it delivered "glossary, GraphQL, It's not a ghost..."
        (2 of 2 source runs on en-cv-009, 2026-12-11). Only an echo that starts with the
        prompt's own label is removed; dictation that starts with a term is kept."""
        from engine.stt_engine import strip_glossary_echo

        prompt = ("Standard English with proper capitalization, technical terminology, and clean "
                  "punctuation. Glossary: Kubernetes, GraphQL, FastAPI, Docker.")
        self.assertEqual(strip_glossary_echo("glossary, GraphQL, It's not a ghost, it was probably a hologram.", prompt),
                         "It's not a ghost, it was probably a hologram.")
        self.assertEqual(strip_glossary_echo("Glossary: Kubernetes, GraphQL. The deploy failed.", prompt),
                         "The deploy failed.")
        self.assertEqual(strip_glossary_echo("Glossary: Kubernetes, GraphQL, FastAPI, Docker.", prompt), "")
        technical = "Clean punctuation. Technical glossary & proper nouns: Kubernetes, GraphQL."
        self.assertEqual(strip_glossary_echo("Technical glossary, Kubernetes, ship it today.", technical),
                         "ship it today.")
        # Real dictation is never touched.
        for spoken in ("GraphQL is great.", "Kubernetes, GraphQL and Docker are in our stack.",
                       "The glossary needs a GraphQL entry.", "It's not a ghost."):
            self.assertEqual(strip_glossary_echo(spoken, prompt), spoken)
        # Without a glossary in the prompt there is nothing to echo.
        self.assertEqual(strip_glossary_echo("Glossary, GraphQL, hello.", "Standard English."),
                         "Glossary, GraphQL, hello.")

    def test_checkpoint_never_decodes_leading_silence(self):
        """A late start must not checkpoint silence: Whisper turns it into words.

        Measured on en-cv-007 with >= 1 s of leading silence: the pause split
        landed inside the silence, the 0%-voiced prefix decoded as "Okay." or
        "The", and that word was prepended to the delivered dictation.
        """
        sr = 16000
        t = np.arange(int(1.4 * sr), dtype=np.float32) / sr
        speech = (0.10 * np.sin(2.0 * np.pi * 220.0 * t)).astype(np.float32)
        click = np.zeros(int(0.10 * sr), dtype=np.float32) + 0.2

        class _RecordingSTT(STTEngine):
            def __init__(self):
                self.config = {"language": "en"}
                self.decoded = []

            def transcribe(self, audio_data, **kwargs):
                self.decoded.append(len(audio_data))
                return {"text": "Okay.", "detected_language": "en", "engine": "stub"}

        late_start = np.concatenate([np.zeros(int(2.6 * sr), dtype=np.float32), speech])
        clicked = np.concatenate([np.zeros(int(1.2 * sr), dtype=np.float32), click,
                                  np.zeros(int(1.3 * sr), dtype=np.float32), speech])
        for label, audio in (("leading silence", late_start), ("silence plus a click", clicked)):
            stub = _RecordingSTT()
            self.assertIsNotNone(STTEngine.find_pause_split_sample(audio), label)
            self.assertIsNone(stub.build_pause_prefix_checkpoint(audio, language="en"), label)
            self.assertEqual(stub.decoded, [], f"{label}: silence must not be decoded")

    def test_context_symbol_harvesting_privacy_and_multilingual_correction(self):
        # 1. Privacy refusal on password managers & private browsing
        pw_vocab = WindowInspector.extract_context_vocabulary(
            {"title": "Bitwarden - Master Password Vault", "process_name": "bitwarden.exe"},
            "SecretApiKeyToken = 123",
        )
        self.assertEqual(pw_vocab, [])
        incog_vocab = WindowInspector.extract_context_vocabulary(
            {"title": "Sign In - Google Chrome (Incognito)", "process_name": "chrome.exe"},
            "class OAuthSessionManager:",
        )
        self.assertEqual(incog_vocab, [])

        # 2. Developer window symbol harvesting + spoken CamelCase restoration
        win = {"title": "harness.py - flowpilot - Visual Studio Code", "process_name": "code.exe", "category": "developer"}
        surr = "from engine.onnx_asr.harness import OnnxASRHarness\nfrom engine.selection_rewriter import SelectionRewriter\n"
        vocab = WindowInspector.extract_context_vocabulary(win, surr)
        self.assertIn("OnnxASRHarness", vocab)
        self.assertIn("SelectionRewriter", vocab)

        proc = ContextProcessor({"active_tone_mode": "developer"})
        out_sym = proc.process(
            "update onnx asr harness and call selection rewriter",
            win,
            session_mode="developer",
            language="en",
            preceding_text=surr,
        )
        self.assertIn("OnnxASRHarness", out_sym)
        self.assertIn("SelectionRewriter", out_sym)

        # Prose noun phrases ("the access token") must NOT be mangled into snake_case
        out_prose = proc.process(
            "we must never expose the access token",
            {"title": "security.py - Visual Studio Code", "process_name": "code.exe", "category": "developer"},
            session_mode="developer",
            language="en",
            preceding_text="def verify_access_token(access_token: str):\n",
        )
        self.assertIn("never expose the access token", out_prose.lower())

        # 3. English "scratch that" value slot correction + FactGuard
        out_scratch = proc.process(
            "deploy on port 8080 scratch that port 8765",
            win,
            session_mode="developer",
            language="en",
        )
        self.assertNotIn("8080", out_scratch)
        self.assertIn("8765", out_scratch)

        # 4. Polish "nie czekaj" + "przepraszam" self-corrections + FactGuard
        out_pl_day = proc.process(
            "spotkajmy się we wtorek nie czekaj w środę",
            {"title": "Notatnik", "process_name": "notepad.exe"},
            session_mode="professional",
            language="pl",
        )
        self.assertNotIn("wtorek", out_pl_day.lower())
        self.assertIn("w środę", out_pl_day.lower())

        out_pl_num = proc.process(
            "wyślij 5 kopii przepraszam 10 kopii",
            {"title": "Outlook", "process_name": "outlook.exe"},
            session_mode="professional",
            language="pl",
        )
        self.assertNotIn("5 ", out_pl_num)
        self.assertIn("10 kopii", out_pl_num.lower())

    def test_user_transforms_and_clipboard_privacy(self):
        # 1. Option A default: user scripts stay off until explicitly enabled,
        # strictly isolated inside a dedicated disposable directory for this test.
        from engine.config import get_config_dir
        from engine.user_transforms import UserTransformManager

        script = (
            "def transform_jira_issue(text, context=None):\n"
            "    import re\n"
            "    return re.sub(r'\\bissue\\s+(\\d+)\\b', r'FLOW-\\1', text, flags=re.IGNORECASE)\n"
        )
        with tempfile.TemporaryDirectory(prefix="fp_leapfrog_hooks_") as hook_dir:
            hook_cfg_dir = Path(hook_dir)
            with patch.dict(
                os.environ,
                {
                    "FLOWPILOT_CONFIG_DIR": str(hook_cfg_dir),
                    "FLOWPILOT_CONFIG_FILE": str(hook_cfg_dir / "config.json"),
                },
            ):
                UserTransformManager._shutdown_singleton()
                UserTransformManager._instance = None
                transforms_file = get_config_dir() / "transforms.py"
                transforms_file.write_text(script, encoding="utf-8")
                try:
                    proc_default_off = ContextProcessor({"active_tone_mode": "general"})
                    res_off = proc_default_off.process(
                        "please review issue 4099 immediately",
                        {"title": "Slack", "process_name": "slack.exe"},
                    )
                    self.assertNotIn("FLOW-4099", res_off)

                    proc_opted_in = ContextProcessor({"active_tone_mode": "general", "user_transforms_enabled": True})
                    res_on = proc_opted_in.process(
                        "please review issue 4099 immediately",
                        {"title": "Slack", "process_name": "slack.exe"},
                    )
                    self.assertIn("FLOW-4099", res_on)
                finally:
                    transforms_file.unlink(missing_ok=True)
                    UserTransformManager._shutdown_singleton()
                    UserTransformManager._instance = None

        # 2. Windows clipboard exclusion flags for privacy (zero history/cloud retention).
        # The markers travel with every dictation write; checked without touching the clipboard.
        from engine.clipboard_snapshot import EXCLUSION_MARKERS
        self.assertEqual(dict(EXCLUSION_MARKERS), {
            "ExcludeClipboardContentFromMonitorProcessing": 1,
            "CanIncludeInClipboardHistory": 0,
            "CanUploadToCloudClipboard": 0,
        })

    def test_long_prompt_and_duration_sequence_overflow_resilience(self):
        # Verify that an oversized prompt (>200 tokens) combined with audio never triggers
        # faster-whisper ValueError: combined length exceeds max_length of the Whisper model (448)
        stt = STTEngine({"language": "en", "beam_size": 1, "vad_filter": False})
        sr = 16000
        t = np.arange(int(2.0 * sr), dtype=np.float32) / sr
        audio = (0.05 * np.sin(2.0 * np.pi * 300.0 * t)).astype(np.float32)
        massive_prompt = (
            "Kubernetes Docker Microservices PostgreSQL Cassandra Redis Apache Kafka Elasticsearch "
            "Grafana Prometheus Jaeger OpenTelemetry Terraform Ansible Helm ArgoCD Istio Envoy "
        ) * 5
        res = stt._transcribe_local(audio, massive_prompt, "en")
        self.assertIsInstance(res, dict)
        self.assertIn("text", res)


if __name__ == "__main__":
    unittest.main()
