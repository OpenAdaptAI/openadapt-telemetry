"""Apply a closed schema after Sentry adds headers, profiles and attachments."""

from __future__ import annotations

import re
import time
import uuid
from datetime import datetime
from typing import Any, Mapping, cast

from sentry_sdk.envelope import Envelope
from sentry_sdk.transport import HttpTransport, Transport, make_transport
from sentry_sdk.types import Event

from ._schema import ERROR_CLASSES, Surface
from .config import cohort_properties, collection_allowed
from .environment import environment_properties
from .privacy import sanitize_properties


def _channel(event: Mapping[str, Any]) -> str:
    if event.get("type") == "transaction":
        return "performance_tracking"
    if str(event.get("message", "")).startswith("event:"):
        return "feature_usage"
    return "error_tracking"


def _timestamp(value: object) -> float:
    if type(value) is str:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    if type(value) is float or type(value) is int:
        return float(value)
    raise ValueError("Invalid timing")


def _transaction(event: Mapping[str, Any], now: float) -> dict[str, Any]:
    """Retain elapsed times and counts without any span labels or incoming trace data."""
    trace = event.get("contexts", {}).get("trace", {})
    start = _timestamp(event["start_timestamp"])
    elapsed = _timestamp(event["timestamp"]) - start
    if not 0 <= elapsed <= 86400:
        raise ValueError("Out-of-range transaction duration")
    trace_id, parent_id = uuid.uuid4().hex, uuid.uuid4().hex[:16]
    spans = []
    for span in event.get("spans", [])[:100]:
        # TelemetrySpan sets duration_ms. Ignore automatically instrumented HTTP,
        # database, and filesystem activity.
        data = sanitize_properties(span.get("data"))
        if "duration_ms" not in data:
            continue
        begin = _timestamp(span["start_timestamp"]) - start
        end = _timestamp(span["timestamp"]) - start
        if 0 <= begin <= end <= elapsed:
            spans.append(
                {
                    "trace_id": trace_id,
                    "parent_span_id": parent_id,
                    "span_id": uuid.uuid4().hex[:16],
                    "op": "function",
                    "start_timestamp": now - elapsed + begin,
                    "timestamp": now - elapsed + end,
                    "data": data,
                }
            )
    name = event.get("transaction")
    return {
        "type": "transaction",
        "transaction": name
        if type(name) is str and name in ("indexing.build", "retrieval.build_index")
        else "operation",
        "start_timestamp": now - elapsed,
        "contexts": {
            "trace": {
                "trace_id": trace_id,
                "span_id": parent_id,
                "op": "function",
                "status": "ok" if trace.get("status") == "ok" else "internal_error",
            }
        },
        "spans": spans,
    }


def _project(event: Mapping[str, Any], context: dict[str, Any]) -> Event:
    """Construct a new event. Do not forward SDK or hook-provided fields by default."""
    level = event.get("level")
    now = time.time()
    event_id = event.get("event_id")
    if type(event_id) is not str or not re.fullmatch(
        "[0-9a-f]{12}4[0-9a-f]{3}[89ab][0-9a-f]{15}", event_id
    ):
        event_id = uuid.uuid4().hex
    safe: dict[str, Any] = {
        "event_id": event_id,
        "platform": "python",
        "timestamp": now,
        "release": f"{context['package']}@{context['package_version']}",
        "level": level
        if type(level) is str and level in ("debug", "info", "warning", "error", "fatal")
        else "info",
        "tags": {key: str(value) for key, value in context.items() if key != "timestamp"},
        "extra": sanitize_properties(event.get("extra")),
    }
    safe["tags"].update(internal=str(context["is_internal"]), ci=str(context["is_ci"]))
    environment = event.get("environment")
    if type(environment) is str and environment in ("production", "development", "staging", "test"):
        safe["environment"] = environment
    if event.get("type") == "transaction":
        safe.update(_transaction(event, now))
    elif event.get("exception", {}).get("values"):
        errors = []
        for exc in event["exception"]["values"][-5:]:
            name = exc.get("type")
            errors.append(
                {
                    "type": name if type(name) is str and name in ERROR_CLASSES else "OtherError",
                    "value": "[REDACTED]",
                }
            )
        safe["exception"] = {"values": errors}
    else:
        if _channel(event) == "feature_usage":
            safe["message"] = "event:" + safe["extra"].get("category", "feature")
        else:
            safe["message"] = "message"
    return cast(Event, safe)


class _HttpTransport(HttpTransport):
    """Check consent once more on the SDK's worker thread, just before delivery."""

    def _send_envelope(self, envelope: Envelope) -> None:
        event = envelope.get_event() or envelope.get_transaction_event()
        if event and collection_allowed(_channel(event)):
            super()._send_envelope(envelope)


def filtered_transport(
    destination: Any, package: str, version: str, surface: Surface | None
) -> type[Transport]:
    """Wrap both default and caller-supplied transports with the same final projection."""

    class FilteredTransport(Transport):
        def __init__(self, options: dict[str, Any]) -> None:
            super().__init__(options)
            self.delegate = make_transport({**options, "transport": destination or _HttpTransport})

        def capture_envelope(self, envelope: Envelope) -> None:
            try:
                event = envelope.get_event() or envelope.get_transaction_event()
                if not event or not self.delegate or not collection_allowed(_channel(event)):
                    return
                context = {
                    **environment_properties(package, version, surface),
                    **cohort_properties(),
                }
                safe = _project(event, context)
                # Never copy envelope headers (dynamic sampling data) or ancillary items.
                outgoing = Envelope(headers={"event_id": safe["event_id"]})
                if safe.get("type") == "transaction":
                    outgoing.add_transaction(safe)
                else:
                    outgoing.add_event(safe)
                self.delegate.capture_envelope(outgoing)
            except Exception:
                return

        def flush(self, timeout: float, callback: Any = None) -> None:
            if self.delegate:
                self.delegate.flush(timeout=timeout, callback=callback)

        def kill(self) -> None:
            if self.delegate:
                self.delegate.kill()

    return FilteredTransport
