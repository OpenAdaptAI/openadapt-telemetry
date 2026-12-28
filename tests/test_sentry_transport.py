"""Exercise the SDK's configured transport, including data added after before_send."""

import pytest
import sentry_sdk
from sentry_sdk.transport import Transport

from openadapt_telemetry import TelemetrySpan, config, get_telemetry, track_performance


@pytest.fixture
def delivered(clean_env):
    envelopes = []

    class LocalDestination(Transport):
        def capture_envelope(self, envelope):
            envelopes.append(envelope)

    def custom(event, hint):
        event["request"] = {"url": "https://private.example/?query=private"}
        event["tags"] = {"package": "private", "private": "private"}
        event.setdefault("contexts", {}).setdefault("trace", {})["dynamic_sampling_context"] = {
            "sample_rand": "private"
        }
        return event

    with pytest.warns(UserWarning, match="Custom before_send"):
        assert get_telemetry().initialize(
            dsn="https://public@example.invalid/1",
            package_name="openadapt-recorder",
            package_version="1.2.3",
            traces_sample_rate=1.0,
            transport=LocalDestination,
            release="private",
            before_send=custom,
            environment="private",
        )
    try:
        yield envelopes
    finally:
        sentry_sdk.flush()
        sentry_sdk.init()


def test_ancillary_data_and_free_text_never_reach_destination(delivered):
    client = get_telemetry()
    with sentry_sdk.new_scope() as scope:
        scope.add_attachment(bytes=b"private image", filename="private.png")
        client.set_user("private@example.com")
        client.add_breadcrumb("/Users/alice/clinical/file.txt")
        client.set_context("document", {"title": "private", "ip": "192.0.2.1"})
        client.capture_message("private message")
        client.capture_event("private", {"step_count": 3, "data": "private"})
        try:
            raise ValueError("clinical notes /Users/alice/private")
        except ValueError as error:
            client.capture_exception(error)

    assert len(delivered) == 3
    for envelope in delivered:
        assert len(envelope.items) == 1
        assert set(envelope.headers) == {"event_id"}
        wire = envelope.serialize()
        for forbidden in (
            b"private",
            b"alice",
            b"/Users",
            b"clinical",
            b"192.0.2.1",
            b"example.com",
        ):
            assert forbidden not in wire
        event = envelope.get_event()
        assert event["tags"]["surface"] == "recorder"
        assert event["tags"]["package"] == "openadapt-recorder"
        assert "install_id" in event["tags"] and "session_id" in event["tags"]
        assert event["release"] == "openadapt-recorder@1.2.3"
    assert delivered[1].get_event()["extra"] == {"step_count": 3}
    assert delivered[-1].get_event()["exception"]["values"] == [
        {"type": "ValueError", "value": "[REDACTED]"}
    ]


def test_transaction_is_rebuilt(delivered):
    @track_performance("private transaction")
    def run():
        with TelemetrySpan("private", "private") as span:
            span.set_data("source", "/Users/alice/visit.txt")

    run()
    (envelope,) = delivered
    assert b"private" not in envelope.serialize()
    assert b"visit" not in envelope.serialize()
    transaction = envelope.get_transaction_event()
    assert transaction["transaction"] == "operation"
    assert transaction["start_timestamp"] <= transaction["timestamp"]
    (span,) = transaction["spans"]
    assert span["data"]["duration_ms"] >= 0
    assert "source" not in span["data"]


def test_dnt_after_sentry_initialization(delivered, monkeypatch):
    monkeypatch.setenv("DO_NOT_TRACK", "1")
    assert not get_telemetry().capture_message("private")
    sentry_sdk.capture_exception(ValueError("secret"))
    assert not delivered
    assert not config.INSTALL_ID_FILE.exists()


@pytest.mark.parametrize("setting", ["feature_usage", "error_tracking", "performance_tracking"])
def test_per_channel_opt_out(delivered, setting):
    config.CONFIG_DIR.mkdir(exist_ok=True, parents=True)
    config.CONFIG_FILE.write_text('{"' + setting + '": false}')
    if setting == "feature_usage":
        get_telemetry().capture_event("feature:private")
    elif setting == "error_tracking":
        sentry_sdk.capture_message("private")
    else:
        with sentry_sdk.start_transaction(name="private", sampled=True):
            pass
    assert not delivered


def test_existing_event_helpers_keep_categories_and_counts(delivered):
    import openadapt_telemetry as oa

    ids = [
        oa.track_startup("private", "1.2.3"),
        oa.track_command("run", "private", duration_ms=7.5),
        oa.track_operation("private", "private", item_count=4),
        oa.track_error("ValueError", "private", "private"),
        oa.track_shutdown("private", 15),
    ]
    events = [envelope.get_event() for envelope in delivered]
    assert [e["event_id"] for e in events] == ids
    assert [e["message"] for e in events] == [
        "event:startup",
        "event:command",
        "event:operation",
        "event:error",
        "event:shutdown",
    ]
    assert events[1]["extra"]["duration_ms"] == 7.5
    assert events[2]["extra"]["item_count"] == 4
    assert events[3]["extra"]["error_type"] == "ValueError"
    assert all(b"private" not in e.serialize() for e in delivered)


def test_default_http_worker_filters_before_network(clean_env, monkeypatch):
    from unittest.mock import Mock

    from sentry_sdk.transport import HttpTransport

    send = Mock()
    monkeypatch.setattr(HttpTransport, "_send_request", send)
    client = get_telemetry()
    try:
        assert client.initialize(dsn="https://public@example.invalid/1")
        client.capture_exception(RuntimeError("Private medical record /Users/name/a.txt"))
        client.flush()
        send.assert_called_once()
        outgoing = send.call_args.kwargs["envelope"]
        assert b"Private" not in outgoing.serialize()
        assert b"/Users" not in outgoing.serialize()
        assert outgoing.get_event()["exception"]["values"][0]["type"] == "RuntimeError"
        monkeypatch.setenv("DO_NOT_TRACK", "1")
        sentry_sdk.get_client().transport.delegate.capture_envelope(outgoing)
        sentry_sdk.flush()
        send.assert_called_once()
    finally:
        sentry_sdk.init()
