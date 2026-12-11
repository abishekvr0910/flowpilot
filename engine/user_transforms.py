"""
FlowPilot User Scriptable Transforms Module.
Allows opted-in power users to run custom Python text hooks from
$FLOWPILOT_CONFIG_DIR/transforms.py (or ~/.flowpilot/transforms.py).

Execution invariants:
1. Bounded worker subprocess: both module loading (import/exec_module) and hook
   invocation execute inside a separate stdio JSON worker process.
2. Hard wall-clock deadline: loading + execution share a single monotonic deadline;
   exceeding it kills the worker, discards any late response, and restores text.
3. Callers must still gate execution behind explicit opt-in (`user_transforms_enabled`)
   and run strict post-hook FactGuard verification on returned text.
"""

import atexit
import importlib.util
import inspect
import json
import logging
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

_REPO_ROOT = Path(__file__).resolve().parent.parent
if not getattr(sys, "frozen", False) and str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from engine.config import get_config_dir

logger = logging.getLogger("FlowPilot.UserTransforms")


def _call_transform_func(func: Callable[..., Any], current_text: str, ctx: Dict[str, Any]) -> Any:
    """Invokes a transform callable using (text, context) or (text) based on its signature."""
    try:
        sig = inspect.signature(func)
        params = [
            p for p in sig.parameters.values()
            if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        ]
        has_varargs = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in sig.parameters.values())
    except (ValueError, TypeError):
        params = []
        has_varargs = True

    if has_varargs or len(params) >= 2:
        return func(current_text, ctx)
    return func(current_text)


def _load_transforms_from_source(source: bytes, transforms_path: Path) -> Dict[str, Callable[..., Any]]:
    """Loads TRANSFORMS dict and transform_* callables from the script's exact bytes."""
    spec = importlib.util.spec_from_file_location("flowpilot_user_transforms", str(transforms_path))
    if not spec or not spec.loader:
        raise ImportError(f"Could not create module spec for {transforms_path}")
    module = importlib.util.module_from_spec(spec)
    exec(compile(source, str(transforms_path), "exec"), module.__dict__)  # opted-in local script

    discovered: Dict[str, Callable[..., Any]] = {}
    if hasattr(module, "TRANSFORMS") and isinstance(module.TRANSFORMS, dict):
        discovered.update(module.TRANSFORMS)
    for attr in dir(module):
        if attr.startswith("transform_") and callable(getattr(module, attr)):
            discovered[attr[len("transform_"):]] = getattr(module, attr)
    return discovered


def _process_worker_request(payload: Dict[str, Any], cache: Dict[str, Any]) -> Dict[str, Any]:
    """Executes one transform request inside the isolated worker process."""
    req_id = payload.get("request_id")
    original_text = str(payload.get("text") or "")
    if not original_text:
        return {"request_id": req_id, "ok": True, "text": original_text, "changes": [], "warnings": [], "error": None}

    transforms_path = Path(str(payload.get("transforms_path") or ""))
    if not transforms_path.is_file():
        cache.clear()
        return {"request_id": req_id, "ok": True, "text": original_text, "changes": [], "warnings": [], "error": None}

    try:
        # Compare the contents: two saves within one clock tick share a timestamp, and
        # trusting it kept running the old (or half-written) script.
        source = transforms_path.read_bytes()
        if cache.get("path") != str(transforms_path) or cache.get("source") != source:
            discovered = _load_transforms_from_source(source, transforms_path)
            cache["path"] = str(transforms_path)
            cache["source"] = source
            cache["transforms"] = discovered
    except Exception as exc:
        cache.clear()
        return {
            "request_id": req_id,
            "ok": False,
            "text": original_text,
            "changes": [],
            "warnings": [],
            "error": f"Failed to load user transforms from {transforms_path}: {exc}",
        }

    transforms: Dict[str, Callable[..., Any]] = cache.get("transforms") or {}
    if not transforms:
        return {"request_id": req_id, "ok": True, "text": original_text, "changes": [], "warnings": [], "error": None}

    ctx = payload.get("context") if isinstance(payload.get("context"), dict) else {}
    active_names = payload.get("active_transform_names")
    targets = active_names if isinstance(active_names, list) else list(transforms.keys())

    changes: List[str] = []
    warnings: List[str] = []
    current_text = original_text
    for name in targets:
        func = transforms.get(name)
        if not callable(func):
            continue
        try:
            t0 = time.perf_counter()
            res = _call_transform_func(func, current_text, ctx)
            if isinstance(res, str) and res.strip():
                if res != current_text:
                    elapsed_ms = (time.perf_counter() - t0) * 1000.0
                    changes.append(f"UserTransform:{name} ({elapsed_ms:.1f}ms)")
                    current_text = res
            else:
                err = f"User transform '{name}' returned empty or non-string output; restoring pre-hook text."
                warnings.append(err)
                return {
                    "request_id": req_id,
                    "ok": False,
                    "text": original_text,
                    "changes": [],
                    "warnings": warnings,
                    "error": err,
                }
        except Exception as exc:
            err = f"User transform '{name}' raised exception: {exc}"
            warnings.append(err)
            return {
                "request_id": req_id,
                "ok": False,
                "text": original_text,
                "changes": [],
                "warnings": warnings,
                "error": err,
            }

    return {
        "request_id": req_id,
        "ok": True,
        "text": current_text,
        "changes": changes,
        "warnings": warnings,
        "error": None,
    }


def _run_worker_stdio() -> int:
    """Line-delimited JSON worker entrypoint (runs with -X utf8 in child subprocess)."""
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    cache: Dict[str, Any] = {}
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            payload = json.loads(line)
        except Exception as exc:
            resp = {"request_id": None, "ok": False, "text": "", "changes": [], "warnings": [], "error": f"Bad request: {exc}"}
        else:
            if payload.get("cmd") == "shutdown":
                break
            resp = _process_worker_request(payload, cache)
        sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
        sys.stdout.flush()
    return 0


class UserTransformManager:
    """
    Loads and executes user-defined text transformation hooks in a deadline-bounded
    worker subprocess and discards stale or late results before restoring pre-hook text.
    """

    DEFAULT_TIMEOUT_SEC: float = 3.0
    MIN_TIMEOUT_SEC: float = 0.05

    _instance: Optional["UserTransformManager"] = None
    _singleton_lock = threading.RLock()

    def __init__(self, transforms_path: Optional[Path] = None, default_timeout_sec: float = DEFAULT_TIMEOUT_SEC):
        self.transforms_path = Path(transforms_path) if transforms_path is not None else (get_config_dir() / "transforms.py")
        self.default_timeout_sec = max(self.MIN_TIMEOUT_SEC, float(default_timeout_sec))
        self._lock = threading.RLock()
        self._proc_lock = threading.Lock()
        self._worker_proc: Optional[subprocess.Popen] = None
        self._worker_generation: int = 0
        self._request_seq: int = 0
        self.last_status: str = "idle"
        self.last_error: Optional[str] = None

    @classmethod
    def get_instance(cls) -> "UserTransformManager":
        target_path = get_config_dir() / "transforms.py"
        with cls._singleton_lock:
            if cls._instance is None or cls._instance.transforms_path != target_path:
                if cls._instance is not None:
                    cls._instance.shutdown()
                cls._instance = cls(transforms_path=target_path)
            return cls._instance

    @classmethod
    def _shutdown_singleton(cls) -> None:
        with cls._singleton_lock:
            if cls._instance is not None:
                cls._instance.shutdown()

    def _build_worker_command(self) -> Tuple[List[str], Optional[str]]:
        if getattr(sys, "frozen", False):
            return [sys.executable, "--user-transform-worker"], None
        return [sys.executable, "-X", "utf8", str(Path(__file__).resolve()), "--worker"], str(_REPO_ROOT)

    @staticmethod
    def _terminate_proc(proc: Any, capture_stderr: bool = False, wait_timeout: float = 0.1) -> str:
        if proc is None:
            return ""
        try:
            poll_res = proc.poll() if hasattr(proc, "poll") else None
        except Exception:
            poll_res = None
        # Kill BEFORE touching any stdio handle so blocked pipe I/O or stderr.read cannot hang.
        # Treat anything other than an integer exit code (including None or unconfigured mocks) as alive.
        is_exited = isinstance(poll_res, int) and not isinstance(poll_res, bool)
        try:
            if not is_exited and hasattr(proc, "kill"):
                proc.kill()
            if hasattr(proc, "wait"):
                proc.wait(timeout=wait_timeout)
        except Exception:
            pass
        stderr_msg = ""
        if capture_stderr:
            try:
                finished = not hasattr(proc, "poll") or proc.poll() is not None
                stderr = getattr(proc, "stderr", None)
                if finished and stderr is not None:
                    stderr_msg = (stderr.read(2048) or "").strip()
            except Exception:
                stderr_msg = ""
        for attr in ("stdin", "stdout", "stderr"):
            stream = getattr(proc, attr, None)
            if stream is not None:
                try:
                    stream.close()
                except Exception:
                    pass
        return stderr_msg

    def _start_worker_unlocked(self, generation: int) -> Optional[subprocess.Popen]:
        with self._proc_lock:
            if self._worker_generation != generation:
                return None
            if self._worker_proc is not None and self._worker_proc.poll() is None:
                return self._worker_proc
            old_proc = self._worker_proc
            self._worker_proc = None
        if old_proc is not None:
            self._terminate_proc(old_proc, wait_timeout=0.05)

        cmd, cwd = self._build_worker_command()
        popen_kwargs: Dict[str, Any] = {
            "stdin": subprocess.PIPE,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "bufsize": 1,
        }
        if cwd is not None:
            popen_kwargs["cwd"] = cwd
        if sys.platform == "win32" and hasattr(subprocess, "CREATE_NO_WINDOW"):
            popen_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        spawned = subprocess.Popen(cmd, **popen_kwargs)
        with self._proc_lock:
            if self._worker_generation == generation:
                self._worker_proc = spawned
        return spawned

    def _terminate_worker_unlocked(self, capture_stderr: bool = False, wait_timeout: float = 0.1) -> str:
        with self._proc_lock:
            proc = self._worker_proc
            self._worker_proc = None
            self._worker_generation += 1
        return self._terminate_proc(proc, capture_stderr=capture_stderr, wait_timeout=wait_timeout)

    def shutdown(self) -> None:
        """Terminates any running transform worker process and invalidates in-flight requests."""
        with self._lock:
            self._request_seq += 1
            self._terminate_worker_unlocked()

    def _validate_response(
        self,
        raw_line: Optional[str],
        original_text: str,
        expected_req_id: int,
        deadline: float,
    ) -> Tuple[str, List[str]]:
        if time.perf_counter() > deadline:
            self._terminate_worker_unlocked()
            self.last_status = "late_discarded"
            self.last_error = "Discarded transform response received after deadline."
            logger.warning(self.last_error)
            return original_text, []

        if not raw_line:
            stderr_msg = self._terminate_worker_unlocked(capture_stderr=True)
            self.last_status = "error"
            self.last_error = f"User transform worker exited without output.{(' ' + stderr_msg) if stderr_msg else ''}"
            logger.warning(self.last_error)
            return original_text, []

        try:
            resp = json.loads(raw_line)
        except Exception as exc:
            self._terminate_worker_unlocked()
            self.last_status = "error"
            self.last_error = f"Malformed transform worker response: {exc}"
            logger.warning(self.last_error)
            return original_text, []

        if not isinstance(resp, dict) or resp.get("request_id") != expected_req_id:
            self._terminate_worker_unlocked()
            self.last_status = "late_discarded"
            self.last_error = (
                f"Discarded stale transform response (expected request_id={expected_req_id}, "
                f"got={resp.get('request_id') if isinstance(resp, dict) else None})."
            )
            logger.warning(self.last_error)
            return original_text, []

        for warn in resp.get("warnings") or []:
            logger.warning("%s", warn)

        if not resp.get("ok"):
            self.last_status = "error"
            self.last_error = str(resp.get("error") or "User transform failed.")
            logger.warning("%s", self.last_error)
            return original_text, []

        out_text = resp.get("text")
        if not isinstance(out_text, str) or not out_text.strip():
            self.last_status = "invalid_output"
            self.last_error = "User transform returned empty or non-string output."
            logger.warning("%s", self.last_error)
            return original_text, []

        self.last_status = "ok"
        self.last_error = None
        return out_text, list(resp.get("changes") or [])

    def apply_transforms(
        self,
        text: str,
        context: Optional[Dict[str, Any]] = None,
        active_transform_names: Optional[List[str]] = None,
        timeout_sec: Optional[float] = None,
    ) -> Tuple[str, List[str]]:
        """
        Executes user transforms inside a deadline-bounded worker subprocess.
        Enforces the deadline across both module loading and hook execution,
        discards late results, and falls back to the unmodified input text.
        """
        if not text:
            return text, []

        budget = max(self.MIN_TIMEOUT_SEC, float(timeout_sec if timeout_sec is not None else self.default_timeout_sec))
        deadline = time.perf_counter() + budget

        lock_wait = max(0.0, deadline - time.perf_counter())
        if not self._lock.acquire(blocking=True, timeout=lock_wait):
            self.last_status = "timeout"
            self.last_error = f"User transforms exceeded {budget:.2f}s queueing deadline; pre-hook text restored."
            logger.warning("%s", self.last_error)
            return text, []

        try:
            self._request_seq += 1
            req_id = self._request_seq
            if time.perf_counter() >= deadline:
                self.last_status = "timeout"
                self.last_error = f"User transforms exceeded {budget:.2f}s deadline; pre-hook text restored."
                logger.warning("%s", self.last_error)
                return text, []

            payload = {
                "request_id": req_id,
                "transforms_path": str(self.transforms_path),
                "text": text,
                "context": context or {},
                "active_transform_names": active_transform_names,
            }
            with self._proc_lock:
                generation = self._worker_generation

            done = threading.Event()
            attempt_lock = threading.Lock()
            attempt_state: Dict[str, Any] = {"abandoned": False, "proc": None}
            io_result: Dict[str, Any] = {"line": None, "error": None, "start_error": None, "no_script": False}

            def _io_roundtrip():
                proc = None
                try:
                    # A redirected profile can block on a filesystem stat too.
                    if not self.transforms_path.is_file():
                        io_result["no_script"] = True
                        return
                    with attempt_lock:
                        if attempt_state["abandoned"]:
                            return
                    try:
                        proc = self._start_worker_unlocked(generation)
                    except Exception as exc:
                        io_result["start_error"] = exc
                        return
                    with attempt_lock:
                        attempt_state["proc"] = proc
                        abandoned = attempt_state["abandoned"]
                    if abandoned:
                        self._terminate_proc(proc, capture_stderr=False, wait_timeout=0.02)
                        with self._proc_lock:
                            if self._worker_proc is proc:
                                self._worker_proc = None
                        return
                    if proc is None or proc.stdin is None or proc.stdout is None:
                        return
                    proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
                    proc.stdin.flush()
                    io_result["line"] = proc.stdout.readline()
                except Exception as exc:
                    io_result["error"] = exc
                finally:
                    done.set()

            io_thread = threading.Thread(target=_io_roundtrip, name="FlowPilot.TransformIO", daemon=True)
            io_thread.start()

            remaining = deadline - time.perf_counter()
            if remaining <= 0 or not done.wait(timeout=remaining):
                self._request_seq += 1
                with attempt_lock:
                    attempt_state["abandoned"] = True
                    attempt_proc = attempt_state["proc"]
                live_proc = None
                with self._proc_lock:
                    live_proc = self._worker_proc
                    self._worker_proc = None
                    self._worker_generation += 1
                if live_proc is not None:
                    self._terminate_proc(live_proc, wait_timeout=0.02)
                if attempt_proc is not None and attempt_proc is not live_proc:
                    self._terminate_proc(attempt_proc, wait_timeout=0.02)
                self.last_status = "timeout"
                self.last_error = f"User transforms exceeded {budget:.2f}s deadline; worker terminated and pre-hook text restored."
                logger.warning("%s", self.last_error)
                return text, []

            if io_result["no_script"]:
                self._terminate_worker_unlocked(wait_timeout=0.02)
                self.last_status = "no_script"
                self.last_error = None
                return text, []

            if io_result["start_error"] is not None:
                self._terminate_worker_unlocked(wait_timeout=0.02)
                self.last_status = "error"
                self.last_error = f"Could not start user transform worker: {io_result['start_error']}"
                logger.warning("%s", self.last_error)
                return text, []

            if io_result["error"] is not None and not io_result["line"]:
                stderr_msg = self._terminate_worker_unlocked(capture_stderr=True, wait_timeout=0.05)
                self.last_status = "error"
                self.last_error = f"User transform pipe I/O failed: {io_result['error']}{(' ' + stderr_msg) if stderr_msg else ''}"
                logger.warning("%s", self.last_error)
                return text, []

            return self._validate_response(io_result["line"], text, req_id, deadline)
        finally:
            self._lock.release()


atexit.register(UserTransformManager._shutdown_singleton)


def main() -> int:
    if "--worker" in sys.argv or "--user-transform-worker" in sys.argv:
        return _run_worker_stdio()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
