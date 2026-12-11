"""
FlowPilot Local LLM Provider
Enables optional offline AI rewriting, tone transformations, and Command Mode
using locally running Ollama, llama.cpp, or LM Studio instances (strictly localhost only).

Zero external network egress invariant is strictly enforced:
Only connects to loopback addresses (127.0.0.1, localhost).
"""

import ipaddress
import re
import socket
import json
import logging
import time
import threading
import atexit
import concurrent.futures
import urllib.request
import urllib.error
from typing import Optional, Dict, Any, Tuple, List
from urllib.parse import urlparse

from engine.config import load_config

logger = logging.getLogger("FlowPilot.LocalLLM")

DEFAULT_ENDPOINTS = [
    "http://127.0.0.1:11434",  # Ollama default
    "http://127.0.0.1:1234",   # LM Studio default
    "http://127.0.0.1:8080",   # llama.cpp server default
]


def extract_json_object(text: str) -> Optional[Dict[str, Any]]:
    """Return the JSON object in a model reply, ignoring thinking blocks and code fences."""
    if not isinstance(text, str):
        return None
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE).strip()
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        obj = json.loads(cleaned[start:end + 1])
    except (ValueError, TypeError):
        return None
    return obj if isinstance(obj, dict) else None


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Prevents HTTP redirects to guarantee requests remain strictly on local endpoint."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        logger.warning(f"[LocalLLM] Redirect to '{newurl}' blocked to prevent egress.")
        return None


# Opener with ProxyHandler({}) ensures HTTP_PROXY / HTTPS_PROXY env vars cannot leak egress
_SECURE_LOCAL_OPENER = urllib.request.build_opener(
    urllib.request.ProxyHandler({}),
    _NoRedirectHandler()
)

# Dedicated worker pool for bounded LLM transformations to guarantee hard timeout cancellation
_TRANSFORM_EXECUTOR: Optional[concurrent.futures.ThreadPoolExecutor] = None

_IN_FLIGHT_TRANSFORMS_LOCK = threading.Lock()
_IN_FLIGHT_TRANSFORMS = 0
MAX_CONCURRENT_TRANSFORMS = 1


def _get_transform_executor() -> concurrent.futures.ThreadPoolExecutor:
    global _TRANSFORM_EXECUTOR
    if _TRANSFORM_EXECUTOR is None or getattr(_TRANSFORM_EXECUTOR, '_shutdown', False):
        _TRANSFORM_EXECUTOR = concurrent.futures.ThreadPoolExecutor(
            max_workers=4,
            thread_name_prefix="FlowPilot-LocalLLM"
        )
    return _TRANSFORM_EXECUTOR


def _release_concurrency_slot(executor_instance=None):
    """Releases the transform concurrency slot ONLY when the underlying worker actually finishes."""
    global _IN_FLIGHT_TRANSFORMS, _TRANSFORM_EXECUTOR
    with _IN_FLIGHT_TRANSFORMS_LOCK:
        if executor_instance is not None and _TRANSFORM_EXECUTOR is not None and executor_instance is not _TRANSFORM_EXECUTOR:
            return
        _IN_FLIGHT_TRANSFORMS = max(0, _IN_FLIGHT_TRANSFORMS - 1)


def get_in_flight_transforms() -> int:
    """Returns the current number of actively executing background transform workers."""
    with _IN_FLIGHT_TRANSFORMS_LOCK:
        return _IN_FLIGHT_TRANSFORMS


def shutdown_local_llm(wait: bool = False):
    """Terminates pending/abandoned background workers without indefinite blocking."""
    global _TRANSFORM_EXECUTOR, _IN_FLIGHT_TRANSFORMS
    if _TRANSFORM_EXECUTOR is not None:
        try:
            _TRANSFORM_EXECUTOR.shutdown(wait=wait, cancel_futures=True)
        except Exception:
            _TRANSFORM_EXECUTOR.shutdown(wait=wait)
        _TRANSFORM_EXECUTOR = None
    with _IN_FLIGHT_TRANSFORMS_LOCK:
        _IN_FLIGHT_TRANSFORMS = 0


atexit.register(lambda: shutdown_local_llm(wait=False))


class LocalLLMProvider:
    """
    Offline local LLM adapter for AI rewriting and Command Mode.
    Strictly restricted to localhost endpoints.
    Requires explicit opt-in (enable_local_llm: True) and explicit model configuration.
    """

    def __init__(
        self,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        timeout: Optional[float] = None,
        enabled: Optional[bool] = None
    ):
        try:
            cfg = load_config()
        except Exception:
            cfg = {}
        self.enabled = enabled if enabled is not None else cfg.get("enable_local_llm", False)
        self.base_url = (base_url or cfg.get("local_llm_endpoint", "http://127.0.0.1:11434")).rstrip("/")
        self.preferred_model = model if model is not None else cfg.get("local_llm_model", "")
        self.timeout = timeout if timeout is not None else float(cfg.get("local_llm_timeout", 3.0))
        self._cached_available: Optional[bool] = None
        self._cache_timestamp: float = 0.0
        self._active_model: Optional[str] = None
        self._cache_ttl = 15.0  # Check health every 15s

    def _is_loopback(self, url: str) -> bool:
        """
        Enforces zero external network egress invariant.
        Rejects any external host immediately without emitting outbound DNS requests.
        Only allows loopback IP literals (127.0.0.0/8, ::1) or 'localhost' / '*.localhost'.
        """
        try:
            parsed = urlparse(url)
            host = parsed.hostname
            if not host:
                return False
            host_clean = host.strip().lower()

            # 1. Standard localhost names (RFC 6761: guaranteed local, no external DNS needed)
            if host_clean == "localhost" or host_clean.endswith(".localhost"):
                return True

            # 2. IP address literal check (IPv4 / IPv6)
            try:
                ip = ipaddress.ip_address(host_clean)
                return ip.is_loopback
            except ValueError:
                # Host is not an IP literal and not localhost -> reject to prevent outbound DNS query
                return False
        except Exception:
            return False

    def is_available(self, force_refresh: bool = False, timeout: Optional[float] = None) -> bool:
        """
        Non-blocking health check against local LLM endpoint.
        Returns True if a local model server is reachable AND configured model is installed.
        Strictly contained within the specified timeout (e.g. 50ms).
        """
        if not self.enabled:
            self._cached_available = False
            self._active_model = None
            return False

        now = time.time()
        if not force_refresh and self._cached_available is not None:
            if now - self._cache_timestamp < self._cache_ttl:
                return self._cached_available

        if not self._is_loopback(self.base_url):
            logger.warning(f"[LocalLLM] Non-loopback URL rejected for security: {self.base_url}")
            self._cached_available = False
            self._cache_timestamp = now
            return False

        if not self.preferred_model or not self.preferred_model.strip():
            # Explicit model identity required per PR 5 specification; no silent guessing
            logger.info("[LocalLLM] No explicit local_llm_model configured; local writing model inactive.")
            self._cached_available = False
            self._cache_timestamp = now
            return False

        max_wait = min(timeout if timeout is not None else 0.6, 2.0)
        if max_wait <= 0.0:
            return False

        cancel_event = threading.Event()
        deadline = time.monotonic() + max_wait
        try:
            future = _get_transform_executor().submit(
                self._probe_endpoints,
                self.preferred_model.strip(),
                deadline,
                cancel_event
            )
            available, detected_model = future.result(timeout=max_wait)
            self._cached_available = available
            self._active_model = detected_model
            self._cache_timestamp = time.time()
            return available
        except (concurrent.futures.TimeoutError, Exception) as e:
            cancel_event.set()
            logger.debug(f"[LocalLLM] Availability check timed out or failed: {e}")
            return False

    def _probe_endpoints(self, target_model: str, deadline: float, cancel_event: threading.Event) -> Tuple[bool, Optional[str]]:
        if cancel_event.is_set() or time.monotonic() >= deadline:
            return False, None

        # 1. Try Ollama tags endpoint
        rem = deadline - time.monotonic()
        if rem > 0.005 and not cancel_event.is_set():
            try:
                req = urllib.request.Request(
                    f"{self.base_url}/api/tags",
                    headers={"User-Agent": "FlowPilot/LocalLLM"},
                    method="GET"
                )
                with _SECURE_LOCAL_OPENER.open(req, timeout=min(0.6, rem)) as resp:
                    if not cancel_event.is_set() and time.monotonic() <= deadline and resp.status == 200:
                        data = json.loads(resp.read().decode("utf-8"))
                        models = [m.get("name") for m in data.get("models", []) if m.get("name")]
                        matching = [m for m in models if m == target_model or m.startswith(target_model + ":") or target_model.startswith(m + ":")]
                        if matching:
                            return True, matching[0]
            except Exception:
                pass

        if cancel_event.is_set() or time.monotonic() >= deadline:
            return False, None

        # 2. Try standard OpenAI /v1/models endpoint (LM Studio / llama.cpp / Ollama)
        rem = deadline - time.monotonic()
        if rem > 0.005 and not cancel_event.is_set():
            try:
                req = urllib.request.Request(
                    f"{self.base_url}/v1/models",
                    headers={"User-Agent": "FlowPilot/LocalLLM"},
                    method="GET"
                )
                with _SECURE_LOCAL_OPENER.open(req, timeout=min(0.6, rem)) as resp:
                    if not cancel_event.is_set() and time.monotonic() <= deadline and resp.status == 200:
                        data = json.loads(resp.read().decode("utf-8"))
                        models = [m.get("id") for m in data.get("data", []) if m.get("id")]
                        matching = [m for m in models if m == target_model or m.startswith(target_model + ":") or target_model.startswith(m + ":")]
                        if matching:
                            return True, matching[0]
            except Exception:
                pass

        return False, None

    def get_active_model(self) -> Optional[str]:
        if not self._cached_available:
            self.is_available()
        return self._active_model

    def _get_json(self, path: str, timeout: float) -> Optional[Dict[str, Any]]:
        req = urllib.request.Request(f"{self.base_url}{path}", headers={"User-Agent": "FlowPilot/LocalLLM"},
                                     method="GET")
        try:
            with _SECURE_LOCAL_OPENER.open(req, timeout=timeout) as resp:
                if resp.status == 200:
                    return json.loads(resp.read().decode("utf-8"))
        except Exception as e:
            logger.debug(f"[LocalLLM] GET {path} failed: {e}")
        return None

    def _post_json(self, path: str, payload: Dict[str, Any], timeout: float) -> Optional[Dict[str, Any]]:
        req = urllib.request.Request(
            f"{self.base_url}{path}", data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "User-Agent": "FlowPilot/LocalLLM"}, method="POST")
        with _SECURE_LOCAL_OPENER.open(req, timeout=timeout) as resp:
            if resp.status != 200:
                return None
            return json.loads(resp.read().decode("utf-8"))

    def list_models(self, timeout: float = 1.0) -> List[str]:
        """Names of the models the local server has installed; empty when unreachable."""
        if not self._is_loopback(self.base_url):
            return []
        data = self._get_json("/api/tags", timeout)
        if data is not None:
            return sorted({m.get("name") for m in data.get("models", []) if m.get("name")})
        data = self._get_json("/v1/models", timeout)
        if data is not None:
            return sorted({m.get("id") for m in data.get("data", []) if m.get("id")})
        return []

    def complete_json(self, system: str, user: str, schema: Dict[str, Any], timeout: float = 90.0,
                      max_tokens: int = 700, num_ctx: int = 8192) -> Optional[Dict[str, Any]]:
        """Ask the configured local model for a JSON object that follows ``schema``.

        Used for long jobs such as meeting summaries, so the caller sets the time budget
        and runs it off the UI thread. Returns None on any failure.
        """
        model = (self.preferred_model or "").strip()
        if not model or not self._is_loopback(self.base_url):
            return None
        deadline = time.monotonic() + max(0.0, timeout)
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        ollama_payload: Dict[str, Any] = {
            "model": model, "messages": messages, "format": schema, "stream": False, "think": False,
            "options": {"temperature": 0.1, "num_predict": max_tokens, "num_ctx": num_ctx},
        }
        for attempt in range(2):
            remaining = deadline - time.monotonic()
            if remaining <= 0.05:
                return None
            try:
                data = self._post_json("/api/chat", ollama_payload, remaining)
                content = ((data or {}).get("message") or {}).get("content", "")
                return extract_json_object(content)
            except urllib.error.HTTPError as e:
                # Models without a thinking mode may reject the "think" switch.
                if e.code == 400 and attempt == 0 and "think" in ollama_payload:
                    ollama_payload = {k: v for k, v in ollama_payload.items() if k != "think"}
                    continue
                logger.debug(f"[LocalLLM] /api/chat failed: {e}")
                break
            except Exception as e:
                logger.debug(f"[LocalLLM] /api/chat failed: {e}")
                break

        remaining = deadline - time.monotonic()
        if remaining <= 0.05:
            return None
        try:
            data = self._post_json("/v1/chat/completions", {
                "model": model, "messages": messages, "temperature": 0.1, "max_tokens": max_tokens,
                "response_format": {"type": "json_schema", "json_schema": {"name": "result", "schema": schema}},
            }, remaining)
            choices = (data or {}).get("choices") or []
            content = (choices[0].get("message") or {}).get("content", "") if choices else ""
            return extract_json_object(content)
        except Exception as e:
            logger.debug(f"[LocalLLM] /v1/chat/completions failed: {e}")
            return None

    def transform(self, text: str, instruction: str, system_prompt: Optional[str] = None, timeout: Optional[float] = None) -> Optional[str]:
        """
        Executes a bounded local prompt transformation on text.
        Returns the transformed text, or None if unavailable, timed out, or failed.
        Enforces a strict total wall-clock deadline; leaves text unchanged on timeout.
        Health check and execution are strictly contained inside the deadline budget.
        """
        if not text or not text.strip():
            return text

        # Bounded wall-clock deadline across request
        wall_start = time.monotonic()
        max_duration = min(timeout if timeout is not None else self.timeout, 5.0)
        deadline = wall_start + max_duration

        if max_duration <= 0.0 or time.monotonic() >= deadline:
            return None

        # Health check MUST sit INSIDE the deadline budget!
        rem_health = deadline - time.monotonic()
        if rem_health <= 0.01:
            return None

        if not self.is_available(timeout=rem_health):
            return None

        if time.monotonic() >= deadline:
            return None

        model = self._active_model
        if not model:
            return None

        # Bounded input length to prevent resource lock
        text_bounded = text[:4000]
        instruction_bounded = instruction[:500]

        sys_msg = (
            system_prompt or
            "You are FlowPilot's local writing assistant. "
            "Rewrite the provided text according to the user instruction. "
            "Preserve all facts, numbers, dates, code identifiers, and negations exactly. "
            "Output ONLY the final rewritten text, without conversational prefixes, quotes, or explanations."
        )

        # Bound outstanding concurrent transform tasks
        global _IN_FLIGHT_TRANSFORMS
        with _IN_FLIGHT_TRANSFORMS_LOCK:
            if _IN_FLIGHT_TRANSFORMS >= MAX_CONCURRENT_TRANSFORMS:
                logger.warning("[LocalLLM] Concurrent transform dropped: outstanding request already active.")
                return None
            _IN_FLIGHT_TRANSFORMS += 1

        slot_submitted = False
        cancel_event = threading.Event()
        executor = _get_transform_executor()
        try:
            future = executor.submit(
                self._execute_transform_call,
                text_bounded,
                instruction_bounded,
                sys_msg,
                model,
                deadline,
                cancel_event
            )
            slot_submitted = True
            future.add_done_callback(lambda f, ex=executor: _release_concurrency_slot(ex))
            remaining = max(0.005, deadline - time.monotonic())
            result = future.result(timeout=remaining)
            if time.monotonic() > deadline:
                cancel_event.set()
                logger.warning(f"[LocalLLM] Request exceeded deadline ({time.monotonic() - wall_start:.2f}s > {max_duration}s); dropping late result.")
                return None
            return result
        except concurrent.futures.TimeoutError:
            cancel_event.set()
            try:
                future.cancel()
            except Exception:
                pass
            logger.warning(f"[LocalLLM] Wall-clock deadline reached ({max_duration}s); transform timed out.")
            return None
        except Exception as e:
            cancel_event.set()
            logger.debug(f"[LocalLLM] Transform execution failed: {e}")
            return None
        finally:
            if not slot_submitted:
                _release_concurrency_slot()

    def _execute_transform_call(
        self,
        text_bounded: str,
        instruction_bounded: str,
        sys_msg: str,
        model: str,
        deadline: float,
        cancel_event: Optional[threading.Event] = None
    ) -> Optional[str]:
        if cancel_event and cancel_event.is_set():
            return None
        if time.monotonic() >= deadline:
            return None

        user_content = f"Instruction: {instruction_bounded}\n\nText:\n{text_bounded}"

        # 1. Try Ollama native /api/generate
        try:
            remaining = deadline - time.monotonic()
            if remaining <= 0.01 or (cancel_event and cancel_event.is_set()):
                return None

            payload = json.dumps({
                "model": model,
                "prompt": f"{sys_msg}\n\n{user_content}\n\nRewritten text:",
                "stream": False,
                "options": {
                    "temperature": 0.2,
                    "top_p": 0.9,
                    "num_predict": max(64, min(512, len(text_bounded.split()) * 3))
                }
            }).encode("utf-8")

            req = urllib.request.Request(
                f"{self.base_url}/api/generate",
                data=payload,
                headers={"Content-Type": "application/json", "User-Agent": "FlowPilot/LocalLLM"},
                method="POST"
            )
            with _SECURE_LOCAL_OPENER.open(req, timeout=remaining) as resp:
                if (cancel_event and cancel_event.is_set()) or time.monotonic() > deadline:
                    return None
                if resp.status == 200:
                    res_data = json.loads(resp.read().decode("utf-8"))
                    out = res_data.get("response", "").strip()
                    if out and time.monotonic() <= deadline and not (cancel_event and cancel_event.is_set()):
                        logger.info(f"[LocalLLM] Generated transform via Ollama ({model})")
                        return self._clean_llm_output(out)
        except Exception:
            pass

        if (cancel_event and cancel_event.is_set()) or time.monotonic() >= deadline:
            return None

        # 2. Try OpenAI-compatible /v1/chat/completions (LM Studio, llama.cpp, Ollama)
        try:
            remaining = deadline - time.monotonic()
            if remaining <= 0.01 or (cancel_event and cancel_event.is_set()):
                return None

            payload = json.dumps({
                "model": model,
                "messages": [
                    {"role": "system", "content": sys_msg},
                    {"role": "user", "content": user_content}
                ],
                "temperature": 0.2,
                "max_tokens": max(64, min(512, len(text_bounded.split()) * 3))
            }).encode("utf-8")

            req = urllib.request.Request(
                f"{self.base_url}/v1/chat/completions",
                data=payload,
                headers={"Content-Type": "application/json", "User-Agent": "FlowPilot/LocalLLM"},
                method="POST"
            )
            with _SECURE_LOCAL_OPENER.open(req, timeout=remaining) as resp:
                if (cancel_event and cancel_event.is_set()) or time.monotonic() > deadline:
                    return None
                if resp.status == 200:
                    res_data = json.loads(resp.read().decode("utf-8"))
                    choices = res_data.get("choices", [])
                    if choices:
                        out = choices[0].get("message", {}).get("content", "").strip()
                        if out and time.monotonic() <= deadline and not (cancel_event and cancel_event.is_set()):
                            logger.info(f"[LocalLLM] Generated transform via OpenAI endpoint ({model})")
                            return self._clean_llm_output(out)
        except Exception as e:
            logger.debug(f"[LocalLLM] Request failed: {e}")

        return None

    def shutdown(self, wait: bool = False):
        shutdown_local_llm(wait=wait)

    def _clean_llm_output(self, text: str) -> str:
        """Strips conversational intro phrases and markdown fences from LLM responses."""
        cleaned = text.strip()

        # 1. Strip common AI preamble prefixes
        prefixes = [
            "Here is the rewritten text:",
            "Here is the revised text:",
            "Here's the rewritten version:",
            "Here is the translated text:",
            "Rewritten text:",
            "Revised text:",
            "Result:"
        ]
        for p in prefixes:
            if cleaned.lower().startswith(p.lower()):
                cleaned = cleaned[len(p):].strip()

        # 2. Strip wrapping markdown code blocks if model wrapped its output
        if cleaned.startswith('```') and cleaned.endswith('```'):
            lines = cleaned.splitlines()
            if len(lines) >= 3:
                cleaned = "\n".join(lines[1:-1]).strip()
            elif len(lines) == 2:
                cleaned = lines[0].replace('```', '').strip()
            elif len(lines) == 1:
                cleaned = cleaned.replace('```', '').strip()
        elif cleaned.startswith('"') and cleaned.endswith('"'):
            cleaned = cleaned[1:-1].strip()

        return cleaned

    def shutdown(self, wait: bool = False):
        """Terminates pending or abandoned background transforms for this provider."""
        shutdown_local_llm(wait=wait)


# Global singleton instance
_GLOBAL_LOCAL_LLM: Optional[LocalLLMProvider] = None

def get_local_llm() -> LocalLLMProvider:
    global _GLOBAL_LOCAL_LLM
    if _GLOBAL_LOCAL_LLM is None:
        _GLOBAL_LOCAL_LLM = LocalLLMProvider()
    return _GLOBAL_LOCAL_LLM
