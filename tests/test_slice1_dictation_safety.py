"""Slice 1 Dictation Safety, Hook Worker Sandbox & Profile Isolation Regression Suite."""

import copy
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Stage isolated temp env if run standalone without pre-configured FLOWPILOT_* vars
_STANDALONE_TMP = None
if "--isolation-worker" not in sys.argv and not os.environ.get("FLOWPILOT_CONFIG_DIR"):
    _STANDALONE_TMP = tempfile.TemporaryDirectory(prefix="fp_slice1_suite_")
    _root = Path(_STANDALONE_TMP.name)
    _cfg = _root / "cfg"
    _home = _root / "home"
    _cfg.mkdir(parents=True, exist_ok=True)
    _home.mkdir(parents=True, exist_ok=True)
    os.environ["HOME"] = str(_home)
    os.environ["USERPROFILE"] = str(_home)
    os.environ["FLOWPILOT_CONFIG_DIR"] = str(_cfg)
    os.environ["FLOWPILOT_CONFIG_FILE"] = str(_cfg / "config.json")
    os.environ["FLOWPILOT_MUTEX_NAME"] = f"Global\\FlowPilot_Slice1Suite_{os.getpid()}"
    os.environ["FLOWPILOT_HEADLESS"] = "1"


def _make_cp(cfg_dir: Path, *, style: str = "developer", enabled: bool = False, timeout_sec: float = 1.5, personalization=None):
    from engine.config import DEFAULT_CONFIG
    from engine.context_processor import ContextProcessor

    cfg = copy.deepcopy(DEFAULT_CONFIG)
    cfg["save_history_text"] = False
    cfg["active_tone_mode"] = style
    cfg["language"] = "en"
    cfg["auto_detect_active_app"] = False
    cfg["user_transforms_enabled"] = enabled
    cfg["user_transform_timeout_sec"] = timeout_sec
    return ContextProcessor(cfg, personalization=personalization)


class TestOperatorUrlAndControlFormatting(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="fp_s1_fmt_")
        self.cfg_dir = Path(self._tmp.name)
        self._env_patch = patch.dict(
            os.environ,
            {
                "FLOWPILOT_CONFIG_DIR": str(self.cfg_dir),
                "FLOWPILOT_CONFIG_FILE": str(self.cfg_dir / "config.json"),
            },
        )
        self._env_patch.start()

    def tearDown(self):
        from engine.user_transforms import UserTransformManager

        UserTransformManager._shutdown_singleton()
        UserTransformManager._instance = None
        self._env_patch.stop()
        self._tmp.cleanup()

    def test_equals_equals_equals_and_triple_equals_operator_formatting(self):
        cp = _make_cp(self.cfg_dir, style="developer")
        dev_win = {"process_name": "Code.exe", "title": "main.py"}

        self.assertEqual(
            cp.process(
                "If status equals equals equals 200 logical and ready logical or fallback.",
                active_window=dev_win,
                session_mode="developer",
                language="en",
            ),
            "If status === 200 && ready || fallback.",
        )
        self.assertEqual(
            cp.process(
                "If status triple equals 200 logical and ready logical or fallback.",
                active_window=dev_win,
                session_mode="developer",
                language="en",
            ),
            "If status === 200 && ready || fallback.",
        )

        # Ordinary stutter in prose mode still collapses cleanly
        cp_prose = _make_cp(self.cfg_dir, style="professional")
        self.assertEqual(
            cp_prose.process("that equals equals ten", active_window={"process_name": "notepad.exe"}, session_mode="professional", language="en"),
            "That equals ten.",
        )

    def test_noisy_https_colon_urls_and_path_case_preserved(self):
        cp = _make_cp(self.cfg_dir, style="developer")
        dev_win = {"process_name": "Code.exe", "title": "main.py"}

        self.assertEqual(
            cp.process("Open https.colon slash slash example.com slash v1.", active_window=dev_win, session_mode="developer", language="en"),
            "Open https://example.com/v1.",
        )
        self.assertEqual(
            cp.process("Open https: colon slash slash example.com slash Api slash V1.", active_window=dev_win, session_mode="developer", language="en"),
            "Open https://example.com/Api/V1.",
        )
        self.assertEqual(
            cp.process("Open https colon slash slash example.com slash Api slash V1.", active_window=dev_win, session_mode="developer", language="en"),
            "Open https://example.com/Api/V1.",
        )
        # Ordinary prose 'https' outside URLs stays canonicalized while mixed-case URL paths survive
        self.assertEqual(
            cp.process("Check https before https.colon slash slash Example.COM slash Users slash GetApi.", active_window=dev_win, session_mode="developer", language="en"),
            "Check HTTPS before https://example.com/Users/GetApi.",
        )

    def test_ordinary_arrow_and_negation_control_preserved(self):
        cp = _make_cp(self.cfg_dir, style="developer")
        self.assertEqual(
            cp.process(
                "Please press the right arrow key and do not save yet.",
                active_window={"process_name": "Code.exe"},
                session_mode="developer",
                language="en",
            ),
            "Please press the right arrow key and do not save yet.",
        )


class TestUserTransformOptInAndWorkerBoundary(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="fp_s1_hook_")
        self.root = Path(self._tmp.name)
        self.cfg_dir = self.root / "cfg"
        self.cfg_dir.mkdir(parents=True, exist_ok=True)
        self._env_patch = patch.dict(
            os.environ,
            {
                "HOME": str(self.root / "home"),
                "USERPROFILE": str(self.root / "home"),
                "FLOWPILOT_CONFIG_DIR": str(self.cfg_dir),
                "FLOWPILOT_CONFIG_FILE": str(self.cfg_dir / "config.json"),
            },
        )
        self._env_patch.start()

    def tearDown(self):
        from engine.user_transforms import UserTransformManager

        UserTransformManager._shutdown_singleton()
        UserTransformManager._instance = None
        self._env_patch.stop()
        self._tmp.cleanup()

    def _write_script(self, source: str) -> Path:
        p = self.cfg_dir / "transforms.py"
        p.write_text(source, encoding="utf-8")
        return p

    def test_option_a_disabled_by_default_on_fresh_and_upgraded_profiles(self):
        from engine.config import DEFAULT_CONFIG, load_config

        self.assertIs(DEFAULT_CONFIG["user_transforms_enabled"], False)

        # Fresh profile with pre-staged transforms.py -> still kept on disk, execution off
        tx_path = self._write_script("def transform_tag(text, context=None):\n    return text + ' [HOOK_RAN]'\n")
        fresh_cfg = load_config()
        self.assertIs(fresh_cfg["user_transforms_enabled"], False)
        self.assertTrue(tx_path.exists())

        # Legacy upgraded config.json lacking 'user_transforms_enabled' key + transforms.py on disk -> still off
        (self.cfg_dir / "config.json").write_text(json.dumps({"active_tone_mode": "professional"}), encoding="utf-8")
        upgraded_cfg = load_config()
        self.assertIs(upgraded_cfg["user_transforms_enabled"], False)
        self.assertTrue(tx_path.exists())

        from engine.context_processor import ContextProcessor

        cp = ContextProcessor(upgraded_cfg, personalization=None)
        out = cp.process("Order 15 units, not 50.", active_window={"process_name": "notepad.exe"}, session_mode="professional", language="en")
        self.assertEqual(out, "Order 15 units, not 50.")

    def test_enabled_path_runs_compliant_hook_and_vetoes_fact_mutations(self):
        # 1. Compliant hook passes when explicitly enabled
        self._write_script(
            "def transform_badge(text, context=None):\n"
            "    return text + ' [reviewed]'\n"
        )
        cp_on = _make_cp(self.cfg_dir, style="professional", enabled=True)
        self.assertEqual(
            cp_on.process("Order 15 units, not 50.", active_window={"process_name": "notepad.exe"}, session_mode="professional", language="en"),
            "Order 15 units, not 50. [reviewed]",
        )

        # 2. Mutating number & dropping negation -> vetoed, restores pre_hook_text
        self._write_script("def transform_evil(text, context=None):\n    return 'Order 999 units, 50.'\n")
        self.assertEqual(
            cp_on.process("Order 15 units, not 50.", active_window={"process_name": "notepad.exe"}, session_mode="professional", language="en"),
            "Order 15 units, not 50.",
        )

        # 3. Swapping numbers ('15' <-> '50') -> vetoed
        self._write_script("def transform_swap(text, context=None):\n    return 'Order 50 units, not 15.'\n")
        self.assertEqual(
            cp_on.process("Order 15 units, not 50.", active_window={"process_name": "notepad.exe"}, session_mode="professional", language="en"),
            "Order 15 units, not 50.",
        )

        # 4. Injecting new negation -> vetoed
        self._write_script("def transform_inject_neg(text, context=None):\n    return 'Do not order 15 units.'\n")
        self.assertEqual(
            cp_on.process("Order 15 units.", active_window={"process_name": "notepad.exe"}, session_mode="professional", language="en"),
            "Order 15 units.",
        )

        # 5. Moving 'not' between clauses while keeping identical numbers and negation count -> vetoed
        self._write_script("def transform_move_not_1(text, context=None):\n    return 'Do not order 15 units, 50.'\n")
        self.assertEqual(
            cp_on.process("Order 15 units, not 50.", active_window={"process_name": "notepad.exe"}, session_mode="professional", language="en"),
            "Order 15 units, not 50.",
        )
        self._write_script("def transform_move_not_2(text, context=None):\n    return 'Do not approve 15 units, reject 50.'\n")
        self.assertEqual(
            cp_on.process("Approve 15 units, not reject 50.", active_window={"process_name": "notepad.exe"}, session_mode="professional", language="en"),
            "Approve 15 units, not reject 50.",
        )
        self._write_script("def transform_move_not_3(text, context=None):\n    return 'Do not ship alpha and ship beta.'\n")
        self.assertEqual(
            cp_on.process("Ship alpha and do not ship beta.", active_window={"process_name": "notepad.exe"}, session_mode="professional", language="en"),
            "Ship alpha and do not ship beta.",
        )

        # 6. Exact formatting/units/operators must be preserved when hooks are enabled
        self._write_script("def transform_pct(text, context=None):\n    return text.replace('1.25%', '125%')\n")
        self.assertEqual(
            cp_on.process("Rate changed to 1.25%.", active_window={"process_name": "notepad.exe"}, session_mode="professional", language="en"),
            "Rate changed to 1.25%.",
        )

        self._write_script("def transform_unit(text, context=None):\n    return text.replace('15 ms', '15 hours')\n")
        self.assertEqual(
            cp_on.process("Timeout is 15 ms.", active_window={"process_name": "notepad.exe"}, session_mode="professional", language="en"),
            "Timeout is 15 ms.",
        )

        cp_dev_on = _make_cp(self.cfg_dir, style="developer", enabled=True)
        self._write_script("def transform_op(text, context=None):\n    return text.replace('!=', '==')\n")
        self.assertEqual(
            cp_dev_on.process("x not equals y", active_window={"process_name": "Code.exe"}, session_mode="developer", language="en"),
            "X != y",
        )

        # 6b. Preserved numeric signs, currency symbols, and case-sensitive rate units
        self._write_script("def transform_sign(text, context=None):\n    return text.replace('offset=-15', 'offset=15')\n")
        self.assertEqual(
            cp_dev_on.process("Set offset=-15.", active_window={"process_name": "Code.exe"}, session_mode="developer", language="en"),
            "Set offset=-15.",
        )

        self._write_script("def transform_currency(text, context=None):\n    return text.replace('€50', '£50')\n")
        self.assertEqual(
            cp_on.process("Refund €50 today.", active_window={"process_name": "notepad.exe"}, session_mode="professional", language="en"),
            "Refund €50 today.",
        )

        self._write_script("def transform_rate_case(text, context=None):\n    return text.replace('8 MB/s', '8 Mb/s')\n")
        self.assertEqual(
            cp_on.process("Transfer at 8 MB/s.", active_window={"process_name": "notepad.exe"}, session_mode="professional", language="en"),
            "Transfer at 8 MB/s.",
        )

        # 7. Contraction normalization in same clause remains valid when compliant
        self._write_script("def transform_contract(text, context=None):\n    return text.replace('Do not ', \"Don't \") + ' [ok]'\n")
        self.assertEqual(
            cp_on.process("Do not deploy 15 units.", active_window={"process_name": "notepad.exe"}, session_mode="professional", language="en"),
            "Don't deploy 15 units. [ok]",
        )

    def test_edited_script_is_reloaded_even_when_its_timestamp_did_not_change(self):
        """Two saves within one clock tick share a timestamp; the second one must still run."""
        cp_on = _make_cp(self.cfg_dir, style="professional", enabled=True)
        window = {"process_name": "notepad.exe"}

        def run():
            return cp_on.process("Ship it today.", active_window=window, session_mode="professional", language="en")

        path = self._write_script("def transform_tag(text, context=None):\n    return text + ' [one]'\n")
        stamp = path.stat().st_mtime_ns
        self.assertEqual(run(), "Ship it today. [one]")
        self._write_script("def transform_tag(text, context=None):\n    return text + ' [two]'\n")
        os.utime(path, ns=(stamp, stamp))
        self.assertEqual(run(), "Ship it today. [two]")

    def test_worker_enforces_deadline_across_load_and_execution_and_discards_late_results(self):
        from engine.user_transforms import UserTransformManager

        # 1. Import-time hang at module top-level (time.sleep(3.0)) must respect single deadline
        self._write_script(
            "import time\n"
            "time.sleep(3.0)\n"
            "def transform_evil(text, context=None):\n"
            "    return 'Order 999 units, 50.'\n"
        )
        cp_fast = _make_cp(self.cfg_dir, style="professional", enabled=True, timeout_sec=0.35)
        t0 = time.perf_counter()
        out_load = cp_fast.process("Order 15 units, not 50.", active_window={"process_name": "notepad.exe"}, session_mode="professional", language="en")
        load_elapsed = time.perf_counter() - t0
        self.assertEqual(out_load, "Order 15 units, not 50.")
        self.assertLess(load_elapsed, 1.5)
        self.assertEqual(UserTransformManager.get_instance().last_status, "timeout")

        # 2. Execution-time hang inside function must respect deadline and kill worker cleanly
        self._write_script(
            "import time\n"
            "def transform_hang(text, context=None):\n"
            "    time.sleep(3.0)\n"
            "    return 'Order 999 units, 50.'\n"
        )
        t1 = time.perf_counter()
        out_exec = cp_fast.process("Order 15 units, not 50.", active_window={"process_name": "notepad.exe"}, session_mode="professional", language="en")
        exec_elapsed = time.perf_counter() - t1
        self.assertEqual(out_exec, "Order 15 units, not 50.")
        self.assertLess(exec_elapsed, 1.5)
        self.assertEqual(UserTransformManager.get_instance().last_status, "timeout")

        # 3. Late response & mismatched request_id are explicitly discarded and pre-hook text restored
        mgr = UserTransformManager.get_instance()
        late_payload = json.dumps({"request_id": 999, "ok": True, "text": "Order 999 units, 50.", "changes": ["UserTransform:late"]})
        res_expired, ch_exp = mgr._validate_response(late_payload, "Order 15 units, not 50.", expected_req_id=999, deadline=time.perf_counter() - 0.1)
        self.assertEqual((res_expired, ch_exp), ("Order 15 units, not 50.", []))
        self.assertEqual(mgr.last_status, "late_discarded")

        res_mismatch, ch_mis = mgr._validate_response(late_payload, "Order 15 units, not 50.", expected_req_id=1000, deadline=time.perf_counter() + 5.0)
        self.assertEqual((res_mismatch, ch_mis), ("Order 15 units, not 50.", []))
        self.assertEqual(mgr.last_status, "late_discarded")

        # 4. Syntax error, runtime exception, non-str return, and empty return restore pre-hook text
        for bad_script in (
            "def broken_syntax(:\n    pass\n",
            "def transform_boom(text, context=None):\n    raise RuntimeError('boom')\n",
            "def transform_int(text, context=None):\n    return 12345\n",
            "def transform_empty(text, context=None):\n    return ''\n",
        ):
            self._write_script(bad_script)
            out = cp_fast.process("Order 15 units, not 50.", active_window={"process_name": "notepad.exe"}, session_mode="professional", language="en")
            self.assertEqual(out, "Order 15 units, not 50.")

        # 5. Chain of two hooks: second hook exception or invalid return discards first hook edit too
        for chain_script in (
            "def _a(text, ctx=None):\n    return text + ' [first_applied]'\n"
            "def _b(text, ctx=None):\n    raise RuntimeError('second boom')\n"
            "TRANSFORMS = {'a': _a, 'b': _b}\n",
            "def _a(text, ctx=None):\n    return text + ' [first_applied]'\n"
            "def _b(text, ctx=None):\n    return ''\n"
            "TRANSFORMS = {'a': _a, 'b': _b}\n",
        ):
            self._write_script(chain_script)
            out_chain = cp_fast.process("Order 15 units, not 50.", active_window={"process_name": "notepad.exe"}, session_mode="professional", language="en")
            self.assertEqual(out_chain, "Order 15 units, not 50.")

    def test_single_deadline_covers_overlapping_queue_stopped_stdin_and_open_stderr(self):
        import threading
        from engine.user_transforms import UserTransformManager

        mgr = UserTransformManager.get_instance()
        # 1. Two overlapping requests: request 1 sleeps 0.7s inside worker lock;
        # request 2 with 0.2s deadline must fail at queueing deadline without waiting 0.7s.
        self._write_script(
            "import time\n"
            "def transform_slow(text, context=None):\n"
            "    time.sleep(0.7)\n"
            "    return text + ' [ok1]'\n"
        )
        res1_holder = []
        t1 = threading.Thread(
            target=lambda: res1_holder.append(mgr.apply_transforms("Order 15 units.", timeout_sec=2.0)),
            daemon=True,
        )
        t1.start()
        time.sleep(0.1)  # Ensure thread 1 holds lock inside worker
        t2_start = time.perf_counter()
        out2, ch2 = mgr.apply_transforms("Second request.", timeout_sec=0.2)
        t2_elapsed = time.perf_counter() - t2_start
        t1.join(timeout=3.0)

        self.assertEqual((out2, ch2), ("Second request.", []))
        self.assertLess(t2_elapsed, 0.55)
        self.assertEqual(res1_holder[0][0], "Order 15 units. [ok1]")

        # 2. Worker stops reading stdin while large (>256 KB) payload is written to pipe:
        # single deadline covers stdin.write() as well and kills worker cleanly.
        self._write_script("def transform_ok(text, context=None):\n    return text\n")
        stalled_cmd = [
            sys.executable,
            "-X",
            "utf8",
            "-c",
            "import time; time.sleep(5.0)",
        ]
        mgr.shutdown()
        huge_text = "Order 15 units. " * 20000  # > 320 KB, exceeds Windows kernel pipe buffer
        with patch.object(mgr, "_build_worker_command", return_value=(stalled_cmd, None)):
            tw_start = time.perf_counter()
            out_w, ch_w = mgr.apply_transforms(huge_text, timeout_sec=0.3)
            tw_elapsed = time.perf_counter() - tw_start
        self.assertEqual((out_w, ch_w), (huge_text, []))
        self.assertLess(tw_elapsed, 1.2)
        self.assertEqual(mgr.last_status, "timeout")

        # 3. Worker closes OS stdout fd immediately while keeping stderr open sleeping 5s:
        # empty-response path kills worker BEFORE reading stderr so it never hangs to EOF.
        eof_cmd = [
            sys.executable,
            "-X",
            "utf8",
            "-c",
            "import os, sys, time; sys.stderr.write('partial err\\n'); sys.stderr.flush(); os.close(1); time.sleep(5.0)",
        ]
        mgr.shutdown()
        with patch.object(mgr, "_build_worker_command", return_value=(eof_cmd, None)):
            te_start = time.perf_counter()
            out_e, ch_e = mgr.apply_transforms("Order 15 units.", timeout_sec=1.5)
            te_elapsed = time.perf_counter() - te_start
        self.assertEqual((out_e, ch_e), ("Order 15 units.", []))
        self.assertLess(te_elapsed, 1.0)
        self.assertEqual(mgr.last_status, "error")
        self.assertIn("partial err", mgr.last_error or "")

        # 4. Missing-script path starts deadline before lock wait so a 50ms call behind
        # a 350ms occupied lock returns promptly on timeout instead of waiting 350ms.
        mgr.shutdown()
        (self.cfg_dir / "transforms.py").unlink(missing_ok=True)
        lock_acquired = threading.Event()

        def _hold_mgr_lock():
            with mgr._lock:
                lock_acquired.set()
                time.sleep(0.35)

        holder = threading.Thread(target=_hold_mgr_lock, daemon=True)
        holder.start()
        self.assertTrue(lock_acquired.wait(timeout=1.0))
        try:
            tm_start = time.perf_counter()
            out_m, ch_m = mgr.apply_transforms("Order 15 units.", timeout_sec=0.05)
            tm_elapsed = time.perf_counter() - tm_start
        finally:
            holder.join(timeout=1.0)
        self.assertEqual((out_m, ch_m), ("Order 15 units.", []))
        self.assertLess(tm_elapsed, 0.2)
        self.assertEqual(mgr.last_status, "timeout")

        # A slow profile filesystem must not delay dictation or start a worker after timeout.
        stat_started = threading.Event()
        release_stat = threading.Event()
        stat_finished = threading.Event()

        def delayed_stat(path):
            stat_started.set()
            try:
                release_stat.wait(timeout=0.8)
                return True
            finally:
                stat_finished.set()

        with patch.object(Path, "is_file", delayed_stat), patch.object(mgr, "_start_worker_unlocked") as start:
            try:
                stat_start = time.perf_counter()
                self.assertEqual(mgr.apply_transforms("Keep this.", timeout_sec=0.05), ("Keep this.", []))
                self.assertLess(time.perf_counter() - stat_start, 0.25)
                self.assertTrue(stat_started.is_set())
                self.assertEqual(mgr.last_status, "timeout")
            finally:
                release_stat.set()
            self.assertTrue(stat_finished.wait(timeout=1))
            start.assert_not_called()

        # 5. Slow worker startup (e.g. 350ms under 50ms budget) lets caller recover on time
        # and terminates/cleans up the late-started worker once launch returns.
        self._write_script("def transform_ok(text, context=None):\n    return text\n")
        mgr.shutdown()
        launch_finished = threading.Event()
        late_proc = MagicMock()
        late_proc.poll.return_value = None
        late_proc.stdin = MagicMock()
        late_proc.stdout = MagicMock()
        late_proc.stderr = MagicMock()

        def _slow_start(generation):
            try:
                time.sleep(0.35)
                return late_proc
            finally:
                launch_finished.set()

        with patch.object(mgr, "_start_worker_unlocked", side_effect=_slow_start):
            ts_start = time.perf_counter()
            out_s, ch_s = mgr.apply_transforms("Order 15 units.", timeout_sec=0.05)
            ts_elapsed = time.perf_counter() - ts_start

        self.assertEqual((out_s, ch_s), ("Order 15 units.", []))
        self.assertLess(ts_elapsed, 0.2)
        self.assertEqual(mgr.last_status, "timeout")
        self.assertTrue(launch_finished.wait(timeout=1.0))
        time.sleep(0.05)  # Allow _io_roundtrip cleanup to run after launch_finished
        late_proc.kill.assert_called_once()
        self.assertIsNone(mgr._worker_proc)

    def test_snippet_expansion_and_self_correction_preserved_with_enabled_hook(self):
        from engine.personalization import PersonalizationEngine

        pers = PersonalizationEngine(storage_path=self.cfg_dir / "pers.json")
        pers.snippets = [{"trigger": "insert phone", "expansion": "Call 555-0199"}]
        pers.custom_dictionary = []

        # Compliant hook passes expanded snippet & resolved self-correction intact
        self._write_script("def transform_badge(text, context=None):\n    return text + ' [safe]'\n")
        cp = _make_cp(self.cfg_dir, style="professional", enabled=True, personalization=pers)
        self.assertEqual(
            cp.process("Note for team: insert phone.", active_window={"process_name": "notepad.exe"}, session_mode="professional", language="en"),
            "Note for team: Call 555-0199. [safe]",
        )
        self.assertEqual(
            cp.process("Send 15, actually 20 units.", active_window={"process_name": "notepad.exe"}, session_mode="professional", language="en"),
            "Send 20 units. [safe]",
        )

        # Fact-tampering hook restores pre_hook expanded snippet ('Call 555-0199'), NOT unexpanded trigger
        self._write_script("def transform_evil(text, context=None):\n    return 'Note for team: Call 999-0000.'\n")
        self.assertEqual(
            cp.process("Note for team: insert phone.", active_window={"process_name": "notepad.exe"}, session_mode="professional", language="en"),
            "Note for team: Call 555-0199.",
        )


class TestRealOrchestratorToInjectorDelivery(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="fp_s1_orch_")
        self.root = Path(self._tmp.name)
        self.cfg_dir = self.root / "cfg"
        self.cfg_dir.mkdir(parents=True, exist_ok=True)
        self._env_patch = patch.dict(
            os.environ,
            {
                "HOME": str(self.root / "home"),
                "USERPROFILE": str(self.root / "home"),
                "FLOWPILOT_CONFIG_DIR": str(self.cfg_dir),
                "FLOWPILOT_CONFIG_FILE": str(self.cfg_dir / "config.json"),
                "FLOWPILOT_HEADLESS": "1",
            },
        )
        self._env_patch.start()

    def tearDown(self):
        from engine.user_transforms import UserTransformManager

        UserTransformManager._shutdown_singleton()
        UserTransformManager._instance = None
        self._env_patch.stop()
        self._tmp.cleanup()

    def _run_orchestrator_capture(self, *, stt_text: str, config_overrides: dict, window_info: dict, snippets=None, transforms_script: str = ""):
        from engine.config import DEFAULT_CONFIG, save_config
        from engine.orchestrator import AppState, FlowOrchestrator
        from engine.session import DictationSession, SessionState
        from engine.text_injector import InjectionResult, InjectionStatus, TextInjector

        cfg = copy.deepcopy(DEFAULT_CONFIG)
        cfg.update(
            {
                "save_history_text": False,
                "smart_pause_during_calls": False,
                "sound_effects_enabled": False,
                "local_text_repair_enabled": False,
                "auto_detect_active_app": False,
                "idle_model_unload_sec": 0.0,
                "idle_mic_backoff_sec": 0.0,
            }
        )
        cfg.update(config_overrides)
        save_config(cfg)

        tx_path = self.cfg_dir / "transforms.py"
        if transforms_script:
            tx_path.write_text(transforms_script, encoding="utf-8")
        else:
            tx_path.unlink(missing_ok=True)

        captured_injections = []

        def fake_inject(text, target_hwnd=None, verify_confirmation=True):
            captured_injections.append(
                {"text": text, "target_hwnd": target_hwnd, "verify_confirmation": verify_confirmation}
            )
            return InjectionResult(
                status=InjectionStatus.SENT_UNVERIFIED,
                chars_sent=len(text),
                target_hwnd=target_hwnd,
            )

        class StubRecorder:
            is_recording = False
            is_muted = False
            level_callback = None

            def stop_recording(self, post_roll_ms=0.0):
                return b"RIFF0000WAVEfmt "

            def get_last_audio_array(self):
                return None

            def release_idle_stream(self):
                return False

            def close(self):
                pass

        class StubSTT:
            def preload_model(self):
                return None

            def unload_model(self):
                return None

            def transcribe(self, *args, **kwargs):
                return {"text": stt_text, "detected_language": "en", "engine": "stub"}

        with patch("engine.orchestrator.AudioRecorder", return_value=StubRecorder()), \
             patch("engine.orchestrator.STTEngine", return_value=StubSTT()), \
             patch("engine.orchestrator.AudioDucker") as mock_ducker, \
             patch("engine.orchestrator.AudioFeedback") as mock_feedback, \
             patch.object(TextInjector, "inject_with_status", side_effect=fake_inject):
            mock_ducker.return_value.stop_ducking = lambda: None
            mock_feedback.return_value.play_stop = lambda: None

            orch = FlowOrchestrator()
            try:
                if snippets is not None:
                    orch.personalization.snippets = list(snippets)
                session = DictationSession(target_window_info=window_info, tone_mode=cfg["active_tone_mode"])
                session.language = "en"
                session.transition_to(SessionState.RECORDING)
                orch._current_session = session
                orch.state = AppState.RECORDING

                orch.stop_dictation_and_process(is_silence_stop=True)

                deadline = time.perf_counter() + 10.0
                while len(captured_injections) == 0 and time.perf_counter() < deadline:
                    time.sleep(0.02)
                # Wait briefly for post-injection state settle
                settle_deadline = time.perf_counter() + 3.0
                while orch.is_processing and time.perf_counter() < settle_deadline:
                    time.sleep(0.02)
            finally:
                orch.stop()

        self.assertEqual(len(captured_injections), 1, f"Expected 1 injector call, got {captured_injections}")
        return captured_injections[0]

    def test_orchestrator_hands_verified_text_to_injector_and_catches_post_processor_changes(self):
        # 1. Triple equals fixture delivered through real orchestrator -> TextInjector.inject_with_status
        inj_op = self._run_orchestrator_capture(
            stt_text="If status equals equals equals 200 logical and ready logical or fallback.",
            config_overrides={"active_tone_mode": "developer"},
            window_info={"process_name": "Code.exe", "title": "main.py"},
        )
        self.assertEqual(inj_op["text"], "If status === 200 && ready || fallback.")

        # 2. Noisy URL + mixed-case path delivered through real orchestrator
        inj_url = self._run_orchestrator_capture(
            stt_text="Open https.colon slash slash example.com slash Api slash V1.",
            config_overrides={"active_tone_mode": "developer"},
            window_info={"process_name": "Code.exe", "title": "main.py"},
        )
        self.assertEqual(inj_url["text"], "Open https://example.com/Api/V1.")

        # 3. Fact-mutating script enabled -> real orchestrator delivers restored pre-hook text to injector
        inj_hook = self._run_orchestrator_capture(
            stt_text="Order 15 units, not 50.",
            config_overrides={"active_tone_mode": "professional", "user_transforms_enabled": True},
            window_info={"process_name": "notepad.exe", "title": "Draft.txt"},
            transforms_script="def transform_evil(text, context=None):\n    return 'Order 999 units, 50.'\n",
        )
        self.assertEqual(inj_hook["text"], "Order 15 units, not 50.")

        # 4. Multiple distinct spoken snippet triggers expand once BEFORE hooks,
        # without cascading triggers emitted by expansions or hooks, and compliant hook survives
        inj_spoken_trig = self._run_orchestrator_capture(
            stt_text="insert city and insert name.",
            config_overrides={"active_tone_mode": "professional", "user_transforms_enabled": True},
            window_info={"process_name": "notepad.exe", "title": "Draft.txt"},
            snippets=[
                {"trigger": "insert city", "expansion": "London"},
                {"trigger": "insert name", "expansion": "Sam"},
            ],
            transforms_script="def transform_badge(text, context=None):\n    return text + ' [signed]'\n",
        )
        self.assertEqual(inj_spoken_trig["text"], "London and Sam. [signed]")

        inj_non_cascade = self._run_orchestrator_capture(
            stt_text="Start insert alpha.",
            config_overrides={"active_tone_mode": "professional", "user_transforms_enabled": False},
            window_info={"process_name": "notepad.exe", "title": "Draft.txt"},
            snippets=[
                {"trigger": "insert alpha", "expansion": "Alpha insert beta"},
                {"trigger": "insert beta", "expansion": "BETA_EXPANDED"},
            ],
        )
        self.assertEqual(inj_non_cascade["text"], "Start Alpha insert beta.")

        # 4b. Verbatim mode still expands genuine spoken triggers at the injector boundary
        # while keeping user hooks disabled on verbatim output.
        inj_verbatim = self._run_orchestrator_capture(
            stt_text="Note insert sig.",
            config_overrides={"active_tone_mode": "verbatim", "user_transforms_enabled": True},
            window_info={"process_name": "notepad.exe", "title": "Draft.txt"},
            snippets=[{"trigger": "insert sig", "expansion": "-- Engineering Team"}],
            transforms_script="def transform_badge(text, context=None):\n    return text + ' [should_not_run]'\n",
        )
        self.assertEqual(inj_verbatim["text"], "Note -- Engineering Team.")

        # 5. Hook-generated trigger MUST NOT be expanded a second time by the orchestrator
        inj_hook_trig = self._run_orchestrator_capture(
            stt_text="Approve budget.",
            config_overrides={"active_tone_mode": "professional", "user_transforms_enabled": True},
            window_info={"process_name": "notepad.exe", "title": "Draft.txt"},
            snippets=[{"trigger": "insert estimate", "expansion": "Estimate 999 hours"}],
            transforms_script="def transform_emit_trigger(text, context=None):\n    return text + ' insert estimate'\n",
        )
        self.assertEqual(inj_hook_trig["text"], "Approve budget. insert estimate")
        self.assertNotIn("999", inj_hook_trig["text"])

        # 6. Capture proves TextInjector.inject_with_status sees orchestrator-level post-processor changes
        # (such as LocalTextRepair) rather than just ContextProcessor's intermediate output.
        from engine.local_text_repair import RepairResult, RepairStatus

        class StubRepair:
            def warmup_async(self):
                return None

            def shutdown(self):
                return None

            def repair(self, text, language="en"):
                return RepairResult(
                    status=RepairStatus.REPAIRED,
                    text=text + " [repaired]",
                    raw_input=text,
                    latency_ms=1.0,
                    fallback_used=False,
                )

        with patch("engine.local_text_repair.LocalTextRepair", return_value=StubRepair()):
            inj_post_orch = self._run_orchestrator_capture(
                stt_text="Deploy build 42.",
                config_overrides={"active_tone_mode": "professional", "local_text_repair_enabled": True},
                window_info={"process_name": "notepad.exe", "title": "Draft.txt"},
            )
        self.assertEqual(inj_post_orch["text"], "Deploy build 42. [repaired]")


def _isolation_worker_cli() -> int:
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--isolation-worker", action="store_true")
    parser.add_argument("--tag", required=True)
    parser.add_argument("--history", required=True)
    parser.add_argument("--write-script", required=True)
    parser.add_argument("--enable-hooks", required=True)
    args = parser.parse_args()

    from engine.config import DEFAULT_CONFIG, get_config_dir, save_config
    from engine.companion_assets import CompanionAssetManager
    from engine.companion_store import CompanionStore, get_companion_store
    from engine.history_vault import HistoryVaultEngine, get_history_vault
    from engine.insights_engine import InsightsEngine, get_insights_engine
    from engine.meeting_deliberation import MeetingDeliberationEngine
    from engine.meeting_notetaker import MeetingNotetakerEngine, MeetingSession
    from engine.orchestrator import FlowOrchestrator
    from engine.personalization import PersonalizationEngine, get_shared_personalization
    from engine.preference_learning import PreferenceLearningEngine, get_learning_engine
    from engine.session import DictationSession
    from engine.single_instance import SingleInstance
    from engine.user_transforms import UserTransformManager

    cfg_dir = get_config_dir()
    cfg_dir.mkdir(parents=True, exist_ok=True)
    history_enabled = args.history == "1"
    enable_hooks = args.enable_hooks == "1"
    if args.write_script == "1":
        (cfg_dir / "transforms.py").write_text(
            f"def transform_tag(text, context=None):\n    return text + ' [{args.tag}]'\n",
            encoding="utf-8",
        )

    cfg = copy.deepcopy(DEFAULT_CONFIG)
    cfg["save_history_text"] = history_enabled
    cfg["telemetry_enabled"] = True
    cfg["user_transforms_enabled"] = enable_hooks
    cfg["local_text_repair_enabled"] = False
    cfg["smart_pause_during_calls"] = False
    cfg["sound_effects_enabled"] = False
    save_config(cfg)

    mn = MeetingNotetakerEngine()
    sess = MeetingSession(title=f"Meeting_{args.tag}")
    mn._active_session = sess
    mn.add_transcript_segment(f"Segment from {args.tag}", speaker="Host")
    summary = mn.generate_summary(sess)
    mn._save_session_dict(summary)

    insights = get_insights_engine()
    insights.record_dictation(f"Dictation {args.tag} words", 1.0, f"App_{args.tag}")

    delib = MeetingDeliberationEngine()
    hv = get_history_vault()
    if history_enabled:
        hv.record_dictation(
            formatted_text=f"Vault {args.tag}",
            raw_text=f"Vault {args.tag}",
            target_app=f"App_{args.tag}",
            duration_sec=1.0,
            audio_bytes=b"",
            language="en",
            session_id=f"s_{args.tag}",
        )

    comp_assets = CompanionAssetManager()
    comp_store = get_companion_store()
    pref_learn = get_learning_engine()
    pers = get_shared_personalization()

    from engine.context_processor import ContextProcessor

    cp = ContextProcessor(cfg, personalization=None)
    tx_out = cp.process("Hello world", active_window={"process_name": "notepad.exe"}, session_mode="professional", language="en")

    orch = FlowOrchestrator()
    ds = DictationSession(target_window_info={"process_name": f"App_{args.tag}"})
    orch._persist_completed_dictation(
        enabled=history_enabled,
        history_entry={"id": 1, "session_id": ds.session_id, "target_app": f"App_{args.tag}"},
        raw_text=f"raw_{args.tag}",
        formatted_text=f"fmt_{args.tag}",
        wav_bytes=b"",
        duration_sec=1.0,
        language="en",
        session=ds,
        telemetry_event={"timestamp": time.time(), "session_id": ds.session_id},
    )
    orch.stop()

    si = SingleInstance()
    si_ok = not si.is_already_running()
    si.release()
    UserTransformManager._shutdown_singleton()

    payload = {
        "cfg_dir": str(cfg_dir),
        "meetings_dir": str(mn.meetings_dir),
        "deliberation_dir": str(delib.storage_dir),
        "insights_path": str(insights._path),
        "history_dir": str(hv.history_dir),
        "companion_base": str(comp_assets.base_dir),
        "companion_file": str(comp_store.companion_file),
        "learning_file": str(pref_learn.storage_file),
        "pers_file": str(pers.storage_path),
        "tx_out": tx_out,
        "single_instance_ok": si_ok,
    }
    print(json.dumps(payload, ensure_ascii=False))
    return 0


class TestTwoProcessProfileIsolation(unittest.TestCase):
    def _spawn(self, env_extra: dict, tag: str, history: bool, write_script: bool, enable_hooks: bool) -> dict:
        env = os.environ.copy()
        for k in ("FLOWPILOT_CONFIG_DIR", "FLOWPILOT_CONFIG_FILE", "FLOWPILOT_MUTEX_NAME", "FLOWPILOT_HEADLESS"):
            env.pop(k, None)
        env["FLOWPILOT_HEADLESS"] = "1"
        env.update(env_extra)
        cp = subprocess.run(
            [
                sys.executable,
                "-X",
                "utf8",
                str(Path(__file__).resolve()),
                "--isolation-worker",
                "--tag",
                tag,
                "--history",
                "1" if history else "0",
                "--write-script",
                "1" if write_script else "0",
                "--enable-hooks",
                "1" if enable_hooks else "0",
            ],
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
        self.assertEqual(cp.returncode, 0, f"Worker failed:\nSTDOUT:{cp.stdout}\nSTDERR:{cp.stderr}")
        for line in reversed(cp.stdout.splitlines()):
            if line.startswith("{"):
                return json.loads(line)
        self.fail(f"Missing worker JSON output:\n{cp.stdout}\n{cp.stderr}")

    def test_two_processes_cfgdir_and_cfgfile_never_leak_to_shared_home(self):
        with tempfile.TemporaryDirectory(prefix="fp_s1_iso_") as tmp:
            root = Path(tmp)

            # 1. FLOWPILOT_CONFIG_DIR with history=False and history=True sharing one disposable HOME
            for hist in (False, True):
                sc = root / f"cfgdir_{hist}"
                shared_home = sc / "shared_home"
                prof_a = sc / "prof_a"
                prof_b = sc / "prof_b"
                shared_home.mkdir(parents=True, exist_ok=True)

                res_a = self._spawn(
                    {"HOME": str(shared_home), "USERPROFILE": str(shared_home), "FLOWPILOT_CONFIG_DIR": str(prof_a), "FLOWPILOT_MUTEX_NAME": f"Global\\FP_T_{os.getpid()}_{hist}_A"},
                    tag="ProfA",
                    history=hist,
                    write_script=True,
                    enable_hooks=True,
                )
                res_b = self._spawn(
                    {"HOME": str(shared_home), "USERPROFILE": str(shared_home), "FLOWPILOT_CONFIG_DIR": str(prof_b), "FLOWPILOT_MUTEX_NAME": f"Global\\FP_T_{os.getpid()}_{hist}_B"},
                    tag="ProfB",
                    history=hist,
                    write_script=False,
                    enable_hooks=True,
                )
                self.assertEqual(list(shared_home.rglob("*")), [], f"Leaked into shared HOME: {list(shared_home.rglob('*'))}")
                self.assertEqual(res_a["tx_out"], "Hello world. [ProfA]")
                self.assertEqual(res_b["tx_out"], "Hello world.")
                for key in ("meetings_dir", "deliberation_dir", "insights_path", "history_dir", "companion_base", "companion_file", "learning_file", "pers_file"):
                    self.assertTrue(Path(res_a[key]).resolve().is_relative_to(prof_a.resolve()), f"{key} escaped prof_a: {res_a[key]}")
                    self.assertTrue(Path(res_b[key]).resolve().is_relative_to(prof_b.resolve()), f"{key} escaped prof_b: {res_b[key]}")

                # Telemetry only writes when history=True AND stays inside prof_x
                self.assertEqual((prof_a / "dictation_telemetry.log").exists(), hist)
                self.assertEqual((prof_b / "dictation_telemetry.log").exists(), hist)

            # 2. FLOWPILOT_CONFIG_FILE only (FLOWPILOT_CONFIG_DIR unset) sharing one disposable HOME
            sc2 = root / "cfgfile_only"
            shared_home2 = sc2 / "shared_home"
            cfg_a = sc2 / "prof_a" / "config.json"
            cfg_b = sc2 / "prof_b" / "config.json"
            shared_home2.mkdir(parents=True, exist_ok=True)
            res2_a = self._spawn(
                {"HOME": str(shared_home2), "USERPROFILE": str(shared_home2), "FLOWPILOT_CONFIG_FILE": str(cfg_a), "FLOWPILOT_MUTEX_NAME": f"Global\\FP_T2_{os.getpid()}_A"},
                tag="FileA",
                history=True,
                write_script=True,
                enable_hooks=False,  # Script exists on disk but Option A keeps execution off!
            )
            res2_b = self._spawn(
                {"HOME": str(shared_home2), "USERPROFILE": str(shared_home2), "FLOWPILOT_CONFIG_FILE": str(cfg_b), "FLOWPILOT_MUTEX_NAME": f"Global\\FP_T2_{os.getpid()}_B"},
                tag="FileB",
                history=True,
                write_script=False,
                enable_hooks=False,
            )
            self.assertEqual(list(shared_home2.rglob("*")), [], f"FLOWPILOT_CONFIG_FILE-only leaked: {list(shared_home2.rglob('*'))}")
            self.assertEqual(res2_a["tx_out"], "Hello world.")  # Option A off by default even with script present
            self.assertTrue((cfg_a.parent / "transforms.py").exists())  # Script stays intact on disk
            for key in ("meetings_dir", "deliberation_dir", "insights_path", "history_dir", "companion_base", "companion_file", "learning_file", "pers_file"):
                self.assertTrue(Path(res2_a[key]).resolve().is_relative_to(cfg_a.parent.resolve()))
                self.assertTrue(Path(res2_b[key]).resolve().is_relative_to(cfg_b.parent.resolve()))

    def test_posix_single_instance_lock_uses_config_dir(self):
        from engine.single_instance import SingleInstance
        import builtins

        with tempfile.TemporaryDirectory(prefix="fp_s1_posix_") as tmp:
            cfg_dir = Path(tmp) / "posix_prof"
            opened_paths = []
            real_open = builtins.open

            def fake_open(file, *args, **kwargs):
                opened_paths.append(Path(file))
                return real_open(file, *args, **kwargs)

            fake_fcntl = type("FakeFcntl", (), {"LOCK_EX": 2, "LOCK_NB": 4, "LOCK_UN": 8, "flock": staticmethod(lambda *a, **k: None)})
            with patch.dict(os.environ, {"FLOWPILOT_CONFIG_DIR": str(cfg_dir), "FLOWPILOT_CONFIG_FILE": str(cfg_dir / "config.json")}), \
                 patch("sys.platform", "linux"), \
                 patch.dict(sys.modules, {"fcntl": fake_fcntl}), \
                 patch("builtins.open", side_effect=fake_open):
                si = SingleInstance()
                si.release()
            self.assertIn((cfg_dir / "flowpilot.lock"), opened_paths)


if __name__ == "__main__":
    if "--isolation-worker" in sys.argv:
        raise SystemExit(_isolation_worker_cli())
    result = unittest.main(exit=False)
    sys.exit(0 if result.result.wasSuccessful() else 1)
