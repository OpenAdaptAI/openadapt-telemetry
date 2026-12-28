"""Bounded, best-effort PostHog delivery. No network I/O on the caller's thread."""

from __future__ import annotations

import atexit
import json
import math
import os
import queue
import re
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

from ._schema import USAGE_EVENTS, Surface
from .client import is_ci_environment
from .config import cohort_properties, collection_allowed, is_telemetry_allowed
from .environment import environment_properties
from .privacy import sanitize_properties, scrub_string

DEFAULT_POSTHOG_HOST = "https://us.i.posthog.com"
DEFAULT_POSTHOG_PROJECT_API_KEY = "phc_935iWKc6O7u6DCp2eFAmK5WmCwv35QXMa6LulTJ3uqh"
DISTINCT_ID_FILE = Path.home() / ".openadapt" / "telemetry_distinct_id"
QUEUE_MAXSIZE = 2048
BATCH_SIZE = 50
BATCH_INTERVAL = 0.05
PRIVACY_DEFAULTS = {"$geoip_disable": True, "$process_person_profile": False}
_Queue = queue.Queue[dict[str, Any] | threading.Event]
_event_queue: _Queue | None = None
_worker_lock = threading.Lock()


def _is_truthy(raw: str | None) -> bool:
    return str(raw or "").strip().lower() in {"1", "true", "yes", "on"}


def _ci_allowed() -> bool:
    return (
        not is_ci_environment()
        or _is_truthy(os.getenv("OPENADAPT_TELEMETRY_IN_CI"))
        or _is_truthy(os.getenv("OPENADAPT_TELEMETRY_ENABLED"))
    )


def _usage_enabled() -> bool:
    """Legacy configuration probe. Capture and delivery also check file opt-outs."""
    return _ci_allowed() and is_telemetry_allowed()


def _can_send() -> bool:
    return _ci_allowed() and collection_allowed("feature_usage")


def _base_properties(package_name: str) -> dict[str, Any]:
    """The aggregate failure path deliberately excludes cohorts."""
    return environment_properties(package_name)


def _queue_capture_payload(*, event: str, distinct_id: str, properties: dict[str, Any]) -> bool:
    """Accept only SDK-built properties. Apply non-overridable routing settings last."""
    try:
        _ensure_worker().put_nowait(
            {
                "event": event,
                "distinct_id": distinct_id,
                "properties": {**properties, **PRIVACY_DEFAULTS},
            }
        )
        return True
    except Exception:
        # Queue full or interpreter shutdown (including late atexit handlers).
        return False


def _wire_event(payload: dict[str, Any]) -> dict[str, Any]:
    """Discard legacy local diagnostics and use only SDK-generated identifiers."""
    props = payload["properties"].copy()
    props.pop("source", None)
    if payload["event"] == "automation_failure_observed":
        distinct_id = "failure:" + props["failure_signature"]
    else:
        distinct_id = props["install_id"]
    return {
        "event": payload["event"],
        "distinct_id": distinct_id,
        "properties": {**props, **PRIVACY_DEFAULTS},
    }


def _timeout() -> float:
    try:
        value = float(os.getenv("OPENADAPT_TELEMETRY_TIMEOUT_SECONDS", "3"))
        if math.isfinite(value) and 0 < value <= 3:
            return value
    except ValueError:
        pass
    return 3.0


def _send_payload(batch: list[dict[str, Any]]) -> None:
    """Make one HTTPS request. Recheck opt-outs after queueing, including at exit."""
    host = os.getenv("OPENADAPT_POSTHOG_HOST", DEFAULT_POSTHOG_HOST).rstrip("/")
    token = os.getenv("OPENADAPT_POSTHOG_PROJECT_API_KEY", DEFAULT_POSTHOG_PROJECT_API_KEY)
    if not re.fullmatch(r"https://[a-zA-Z0-9.-]+[a-zA-Z](?::[0-9]{1,5})?", host):
        return
    if not re.fullmatch(r"phc_[a-zA-Z0-9_-]{1,124}", token):
        return
    body = {"api_key": token, "batch": [_wire_event(payload) for payload in batch]}
    req = urllib.request.Request(
        f"{host}/batch/",
        data=json.dumps(body, allow_nan=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": "openadapt-telemetry-posthog/2"},
        method="POST",
    )
    if _can_send():
        with urllib.request.urlopen(req, timeout=_timeout()):
            pass


def _worker_loop(pending: _Queue) -> None:
    while True:
        item = pending.get()
        if isinstance(item, threading.Event):
            item.set()
            pending.task_done()
            continue
        batch = [item]
        barrier = None
        deadline = time.monotonic() + BATCH_INTERVAL
        while len(batch) < BATCH_SIZE:
            try:
                item = pending.get(timeout=max(0.0, deadline - time.monotonic()))
            except queue.Empty:
                break
            if isinstance(item, threading.Event):
                barrier = item
                break
            batch.append(item)
        try:
            # A failure signature must never share a request with install IDs.
            usage: list[dict[str, Any]] = []
            aggregate: list[dict[str, Any]] = []
            for payload in batch:
                group = aggregate if payload["event"] == "automation_failure_observed" else usage
                group.append(payload)
            for group in (usage, aggregate):
                if group:
                    try:
                        _send_payload(group)
                    except Exception:
                        # Never retry a failing batch or kill the worker.
                        pass
        finally:
            for _ in batch:
                pending.task_done()
            if barrier is not None:
                barrier.set()
                pending.task_done()


def _ensure_worker() -> _Queue:
    global _event_queue
    with _worker_lock:
        if _event_queue is None:
            pending = _Queue(maxsize=QUEUE_MAXSIZE)
            thread = threading.Thread(
                target=_worker_loop, args=(pending,), daemon=True, name="oa-posthog"
            )
            thread.start()
            _event_queue = pending
        return _event_queue


def _after_fork() -> None:
    global _event_queue, _worker_lock
    _event_queue = None
    _worker_lock = threading.Lock()


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_after_fork)


@atexit.register
def flush(timeout: float = 2.0) -> None:
    """Wait for earlier batches, including in-flight requests, for at most two seconds."""
    pending = _event_queue
    if pending is None:
        return
    try:
        deadline = time.monotonic() + max(0.0, min(2.0, timeout))
        barrier = threading.Event()
        pending.put(barrier, timeout=max(0.0, deadline - time.monotonic()))
        barrier.wait(max(0.0, deadline - time.monotonic()))
    except Exception:
        pass


def capture_event(
    event: str,
    properties: dict[str, Any] | None = None,
    package_name: str = "openadapt",
    *,
    package_version: str | None = None,
    surface: Surface | None = None,
) -> bool:
    """Queue an allowlisted event. False means disabled, unsupported, or dropped."""
    try:
        if type(event) is not str or event not in USAGE_EVENTS or not _can_send():
            return False
        props = sanitize_properties(properties)
        cohort = cohort_properties()
        distinct_id = cohort["install_id"]
        if event in ("agent_run", "action_executed", "demo_recorded"):
            # Historical local queue consumers inspect these two fields. Neither
            # the legacy override nor a source path is used to build the request.
            legacy = os.getenv("OPENADAPT_TELEMETRY_DISTINCT_ID", "")
            if re.fullmatch(r"[a-z][a-z_-]{0,31}", legacy):
                distinct_id = legacy
            source = properties.get("source") if type(properties) is dict else None
            if type(source) is str and len(source) <= 128:
                local_path = scrub_string(source)
                if "<user>" in local_path and local_path != source:
                    props["source"] = local_path
        return _queue_capture_payload(
            event=event,
            distinct_id=distinct_id,
            properties={
                **props,
                **environment_properties(package_name, package_version, surface),
                **cohort,
            },
        )
    except Exception:
        return False


capture_usage_event = capture_event
