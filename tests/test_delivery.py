"""Exercise the real worker, JSON serialization, and exit hook without network access."""

import json
import os
import queue
import stat
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock

import pytest

import openadapt_telemetry as oa
from openadapt_telemetry import config, posthog


@pytest.fixture
def requests(clean_env, monkeypatch):
    records = []

    def send(req, timeout):
        assert threading.current_thread().daemon
        records.append((req.full_url, timeout, json.loads(req.data)))
        return nullcontext()

    monkeypatch.setenv("OPENADAPT_TELEMETRY_IN_CI", "1")
    monkeypatch.setenv("OPENADAPT_POSTHOG_HOST", "https://example.invalid")
    monkeypatch.setenv("OPENADAPT_POSTHOG_PROJECT_API_KEY", "phc_unit_test")
    monkeypatch.setattr(posthog.urllib.request, "urlopen", send)
    monkeypatch.delenv("OPENADAPT_TELEMETRY_TIMEOUT_SECONDS", raising=False)
    yield records
    posthog.flush()


def test_batch_privacy_at_http_boundary(requests, monkeypatch):
    monkeypatch.setenv("OPENADAPT_TELEMETRY_DISTINCT_ID", "private-name")
    monkeypatch.setattr(posthog, "BATCH_INTERVAL", 1.0)
    assert oa.capture_usage_event(
        "demo_recorded",
        {
            "source": "/Users/alice/private/record.json",
            "steps": 12,
            "data": "private",
            "screenshot": b"private",
            "url": "https://example.org/?patient=private",
            "ip": "::1",
            "$ip": "192.0.2.1",
            "$geoip_disable": False,
            "$process_person_profile": True,
        },
        package_name="private-name",
    )
    assert oa.track_wrap_event("wrap_run_completed", agent_framework="private")
    assert oa.capture_automation_failure(
        oa.AutomationFailureSignal(
            failure_kind=oa.FailureKind.STALE_STATE,
            substrate=oa.Substrate.WEB,
            runtime_version="1.2.3+private",
        )
    )
    posthog.flush()
    record, aggregate = requests
    url, timeout, body = record
    assert url == "https://example.invalid/batch/" and timeout == 3
    assert body["api_key"] == "phc_unit_test"
    demo, wrap = body["batch"]
    (signal,) = aggregate[2]["batch"]
    assert demo["properties"]["steps"] == 12
    assert uuid.UUID(demo["distinct_id"]).version == 4
    assert demo["distinct_id"] == wrap["distinct_id"] == demo["properties"]["install_id"]
    assert signal["distinct_id"] == "failure:" + signal["properties"]["failure_signature"]
    assert (
        not {"session_id", "install_id", "is_first_run", "days_since_install"}
        & signal["properties"].keys()
    )
    for event in (demo, wrap, signal):
        assert "source" not in event["properties"]
        assert event["properties"]["$geoip_disable"] is True
        assert event["properties"]["$process_person_profile"] is False
    for token in ("private", "alice", "Users", "192.0.2.1", "::1", "patient", "https://"):
        assert token not in json.dumps([body, aggregate[2]])
    assert oa.inspect_recent_events() == [demo, wrap, signal]


def test_recent_events_are_bounded_private_and_redacted(requests, monkeypatch):
    path = config.OPENADAPT_DIR / "telemetry_recent.jsonl"
    assert oa.inspect_recent_events() == []
    assert not path.exists()
    monkeypatch.setattr(posthog, "BATCH_SIZE", 23)
    monkeypatch.setattr(posthog, "BATCH_INTERVAL", 1.0)
    for number in range(26):
        assert oa.track_cli_command("run", exit_code=number)
    posthog.flush()
    sent = [event for _, _, body in requests for event in body["batch"]]
    assert len(sent) == 26
    contents = path.read_text()
    assert "phc_unit_test" not in contents and "api_key" not in contents
    assert [json.loads(line) for line in contents.splitlines()] == sent[-20:]
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    monkeypatch.setenv("OPENADAPT_TELEMETRY", "0")
    assert oa.inspect_recent_events() == sent[-10:]
    assert oa.inspect_recent_events(1) == sent[-1:]
    assert oa.inspect_recent_events(100) == sent[-20:]
    assert oa.inspect_recent_events(0) == oa.inspect_recent_events(-1) == []


def test_posthog_key_alias_and_priority(requests, monkeypatch):
    monkeypatch.setenv("OPENADAPT_POSTHOG_KEY", "phc_alias")
    assert oa.track_cli_command("run")
    posthog.flush()
    monkeypatch.delenv("OPENADAPT_POSTHOG_PROJECT_API_KEY")
    assert oa.track_cli_command("record")
    posthog.flush()
    assert [body["api_key"] for _, _, body in requests] == ["phc_unit_test", "phc_alias"]
    assert "phc_" not in (config.OPENADAPT_DIR / "telemetry_recent.jsonl").read_text()


def test_inspection_skips_invalid_lines_and_recovers(requests):
    config.OPENADAPT_DIR.mkdir()
    path = config.OPENADAPT_DIR / "telemetry_recent.jsonl"
    path.write_bytes(b'{"event":"agent_run","api_key":"phc_old"}\n{\n\xff\n[]\n')
    path.chmod(0o644)
    assert oa.inspect_recent_events() == [{"event": "agent_run"}]
    assert oa.track_cli_command("run")
    posthog.flush()
    assert len(path.read_text().splitlines()) == 2
    assert "phc_old" not in path.read_text()
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_unwritable_history_does_not_break_delivery(requests):
    (config.OPENADAPT_DIR / "telemetry_recent.jsonl").mkdir(parents=True)
    assert oa.track_cli_command("run")
    posthog.flush()
    assert len(requests) == 1
    assert oa.inspect_recent_events() == []


def test_concurrent_writers_preserve_each_others_events():
    start = threading.Barrier(4, timeout=5)

    def record(number):
        start.wait()
        posthog._record_recent_events([{"event": "cli_command", "properties": {"exit_code": number}}])

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(record, range(4)))
    assert sorted(e["properties"]["exit_code"] for e in oa.inspect_recent_events()) == [0, 1, 2, 3]


def test_batch_limit_and_recovery_from_network_error(requests, monkeypatch):
    monkeypatch.setattr(posthog, "BATCH_SIZE", 2)
    monkeypatch.setattr(posthog, "BATCH_INTERVAL", 1.0)
    send = Mock(side_effect=[RuntimeError("no route"), nullcontext(), nullcontext()])
    monkeypatch.setattr(posthog.urllib.request, "urlopen", send)
    for i in range(5):
        assert oa.track_cli_command("run", exit_code=i)
    oa.get_telemetry().flush()
    assert [len(json.loads(call.args[0].data)["batch"]) for call in send.call_args_list] == [
        2,
        2,
        1,
    ]
    assert [e["properties"]["exit_code"] for e in oa.inspect_recent_events()] == list(range(5))


def test_nonblocking_capture_and_bounded_flush(requests, monkeypatch):
    entered, release = threading.Event(), threading.Event()

    def blocked(req, timeout):
        entered.set()
        release.wait(5)
        return nullcontext()

    monkeypatch.setattr(posthog.urllib.request, "urlopen", blocked)
    try:
        assert oa.track_cli_command("record")
        assert entered.wait(1)
        start = time.monotonic()
        assert oa.track_cli_command("run")
        posthog.flush(0.02)
        assert time.monotonic() - start < 0.5
    finally:
        release.set()
        posthog.flush()


def test_shutdown_timeout_is_capped(monkeypatch):
    queue_mock = Mock()
    monkeypatch.setattr(posthog, "_event_queue", queue_mock)
    barrier = Mock()
    monkeypatch.setattr(posthog.threading, "Event", lambda: barrier)
    posthog.flush(60)
    assert 0 < queue_mock.put.call_args.kwargs["timeout"] <= 2
    assert 0 < barrier.wait.call_args.args[0] <= 2


@pytest.mark.parametrize("block", ["dnt", "policy"])
def test_opt_out_after_enqueue(requests, monkeypatch, block):
    ready, release = threading.Event(), threading.Event()
    original = posthog._send_payload

    def waiting(batch):
        ready.set()
        release.wait(2)
        original(batch)

    monkeypatch.setattr(posthog, "_send_payload", waiting)
    assert oa.track_cli_command("run")
    assert ready.wait(1)
    if block == "policy":
        monkeypatch.setenv("OPENADAPT_TELEMETRY", "1")
        Path(os.environ["OPENADAPT_POLICY_TOML"]).write_text('[privacy]\nusage_stats = "off"')
    else:
        monkeypatch.setenv("DO_NOT_TRACK", "1")
    release.set()
    posthog.flush()
    assert requests == []
    assert not (config.OPENADAPT_DIR / "telemetry_recent.jsonl").exists()


@pytest.mark.parametrize("value,expected", [("100", 3), ("bad", 3), ("nan", 3), ("0.2", 0.2)])
def test_timeout(requests, monkeypatch, value, expected):
    monkeypatch.setenv("OPENADAPT_TELEMETRY_TIMEOUT_SECONDS", value)
    assert oa.track_cli_command("run")
    posthog.flush()
    assert requests[0][1] == expected


def test_full_queue_drops_event(requests, monkeypatch):
    pending = queue.Queue(maxsize=1)
    pending.put_nowait({})
    monkeypatch.setattr(posthog, "_ensure_worker", lambda: pending)
    assert not oa.track_cli_command("run")


def test_malformed_ingestion_host_is_never_used(requests, monkeypatch):
    monkeypatch.setenv("OPENADAPT_POSTHOG_HOST", "https://user@example.org/?id=secret")
    assert oa.track_cli_command("run")
    posthog.flush()
    assert requests == []


def test_short_lived_process_flushes_without_explicit_call(requests, tmp_path):
    program = """
from contextlib import nullcontext
import json
import sys
sys.stderr.isatty = lambda: True
from openadapt_telemetry import posthog, track_cli_command
def send(request, timeout):
    print(json.loads(request.data)["batch"][0]["event"], flush=True)
    return nullcontext()
posthog.urllib.request.urlopen = send
posthog.BATCH_INTERVAL = 10
assert track_cli_command("record")
"""
    env = dict(os.environ, HOME=str(tmp_path), PYTHONPATH=str(Path(oa.__file__).parents[1]))
    result = subprocess.run(
        [sys.executable, "-c", program],
        env=env,
        capture_output=True,
        text=True,
        timeout=6,
        check=True,
    )
    assert result.stdout.strip() == "cli_command"
    assert not result.stderr
    assert not (tmp_path / ".openadapt" / "telemetry_notice_shown").exists()
