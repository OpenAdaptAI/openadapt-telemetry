"""Tests for PostHog usage-event helpers."""

from __future__ import annotations

import os
import stat
import sys
from unittest.mock import patch

import pytest

import openadapt_telemetry.posthog as posthog
from openadapt_telemetry import config, maybe_show_first_run_notice


class _CaptureQueue:
    def __init__(self) -> None:
        self.payload = None

    def put_nowait(self, payload):  # noqa: ANN001
        self.payload = payload


def test_first_run_notice_exactly_once(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["openadapt", "run"])
    monkeypatch.setattr(sys.stderr, "isatty", lambda: True)
    maybe_show_first_run_notice()
    maybe_show_first_run_notice()
    output = capsys.readouterr()
    assert output.out == ""
    assert output.err == (
        "OpenAdapt collects anonymous usage counts (command names, OS, Python version, "
        "exit code) to fix bugs and guide development.\n"
        "No screenshots, typed text, file paths, window titles, or arguments are ever collected.\n"
        "Inspect payloads: openadapt telemetry inspect | Disable: openadapt telemetry off "
        "(or DO_NOT_TRACK=1)\n"
        "Details: https://openadapt.ai/telemetry\n"
    )
    marker = config.OPENADAPT_DIR / "telemetry_notice_shown"
    assert marker.is_file()
    if os.name == "posix":
        assert stat.S_IMODE(marker.stat().st_mode) == 0o600
    assert not config.INSTALL_ID_FILE.exists()


@pytest.mark.parametrize(
    "reason", ["quiet", "pipe", "opt_out", "feature_usage", "--quiet", "--json", "telemetry"]
)
def test_suppressed_notice_leaves_first_run_available(monkeypatch, capsys, reason):
    monkeypatch.setattr(sys, "argv", ["openadapt", reason])
    monkeypatch.setattr(sys.stderr, "isatty", lambda: reason != "pipe")
    if reason == "opt_out":
        monkeypatch.setenv("OPENADAPT_TELEMETRY", "0")
    if reason == "feature_usage":
        config.CONFIG_DIR.mkdir(parents=True)
        config.CONFIG_FILE.write_text('{"feature_usage": false}')
    maybe_show_first_run_notice(quiet=reason == "quiet")
    assert capsys.readouterr() == ("", "")
    assert not config.OPENADAPT_DIR.exists()


def test_capture_event_respects_do_not_track() -> None:
    with patch.dict(os.environ, {"DO_NOT_TRACK": "1"}, clear=False):
        assert posthog.capture_event("agent_run") is False


def test_capture_event_disabled_in_ci_by_default() -> None:
    with patch.dict(os.environ, {"CI": "1"}, clear=False):
        with patch("openadapt_telemetry.posthog._ensure_worker") as mock_worker:
            assert posthog.capture_event("agent_run") is False
            mock_worker.assert_not_called()


def test_capture_event_enabled_in_ci_with_override() -> None:
    queue = _CaptureQueue()
    with patch.dict(
        os.environ,
        {
            "CI": "1",
            "OPENADAPT_TELEMETRY_IN_CI": "1",
            "OPENADAPT_TELEMETRY_DISTINCT_ID": "test-id",
        },
        clear=False,
    ):
        with patch("openadapt_telemetry.posthog._ensure_worker", return_value=queue):
            assert posthog.capture_event("agent_run", {"mode": "live"}) is True
            assert queue.payload is not None
            assert queue.payload["event"] == "agent_run"
            assert queue.payload["distinct_id"] == "test-id"
            assert queue.payload["properties"]["$geoip_disable"] is True


def test_capture_event_scrubs_sensitive_properties() -> None:
    queue = _CaptureQueue()
    with patch.dict(
        os.environ,
        {
            "OPENADAPT_TELEMETRY_ENABLED": "true",
            "OPENADAPT_TELEMETRY_DISTINCT_ID": "test-id",
        },
        clear=False,
    ):
        with patch("openadapt_telemetry.posthog._ensure_worker", return_value=queue):
            ok = posthog.capture_event(
                "agent_run",
                {
                    "entrypoint": "oa evals run",
                    "api_key": "should-not-send",
                    "password": "secret",
                },
                package_name="openadapt-evals",
            )
            assert ok is True
            props = queue.payload["properties"]
            assert props["package"] == "openadapt-evals"
            assert props["entrypoint"] == "oa evals run"
            assert "api_key" not in props
            assert "password" not in props


def test_capture_event_scrubs_property_values() -> None:
    queue = _CaptureQueue()
    with patch.dict(
        os.environ,
        {
            "OPENADAPT_TELEMETRY_ENABLED": "true",
            "OPENADAPT_TELEMETRY_DISTINCT_ID": "test-id",
        },
        clear=False,
    ):
        with patch("openadapt_telemetry.posthog._ensure_worker", return_value=queue):
            assert posthog.capture_event(
                "demo_recorded",
                {
                    "steps": 12,
                    "owner": "alice@example.com",
                    "source": "/Users/alice/demos/intake.json",
                },
            )
    props = queue.payload["properties"]
    assert props["steps"] == 12
    assert "owner" not in props
    assert props["source"] == "/Users/<user>/demos/intake.json"
