"""Exercise the public helpers with a local queue, including every supported phase."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import uuid
from pathlib import Path
from typing import get_args
from unittest.mock import Mock

import pytest

import openadapt_telemetry as oa
from openadapt_telemetry import _schema, config, posthog


@pytest.fixture
def queued(clean_env, monkeypatch):
    monkeypatch.delenv("OPENADAPT_TELEMETRY_DISTINCT_ID", raising=False)
    events = []
    worker = Mock()
    worker.put_nowait.side_effect = events.append
    monkeypatch.setattr(posthog, "_ensure_worker", lambda: worker)
    return events


@pytest.mark.parametrize("phase", get_args(_schema.RecordingPhase))
def test_recording(queued, phase):
    props = dict(
        phase=phase,
        duration_sec=1.25,
        action_count=9,
        click_count=2,
        key_event_count=4,
        scroll_count=3,
        screenshot_count=1,
        app_category="spreadsheet",
        os_backend="quartz",
        privacy_scrub_enabled=True,
        redaction_count=2,
        capture_fps_bucket="6-15",
        drop_frame_pct=0.5,
        file_size_mb_bucket=oa.bucket_size_mb(14),
        stop_reason="user",
        error_class="ValueError",
    )
    assert oa.track_recording_event(**props)
    (event,) = queued
    assert event["event"] == f"recording_{phase}"
    assert event["properties"].items() >= props.items()
    assert event["properties"]["surface"] == "recorder"


@pytest.mark.parametrize("event", get_args(_schema.DesktopEvent))
def test_desktop(queued, event):
    props = dict(
        surface="tray",
        view="settings",
        onboarding_step="permissions",
        step_index=1,
        permission="accessibility",
        permission_result="granted",
        setting="privacy",
        update_available=True,
        outcome="success",
        duration_sec=30,
        duration_ms=500,
    )
    assert oa.track_desktop_event(event, **props)
    assert queued[0]["event"] == event
    assert queued[0]["properties"].items() >= props.items()
    assert queued[0]["properties"]["package"] == "openadapt-tray"


@pytest.mark.parametrize("phase", get_args(_schema.WorkflowPhase))
def test_workflow(queued, phase):
    assert oa.track_workflow_event(phase, "replay", 14, 40, "failed", "TimeoutError")
    assert queued[0]["event"] == "workflow_" + phase
    assert (
        queued[0]["properties"].items()
        >= dict(
            surface="flow",
            phase=phase,
            workflow_kind="replay",
            step_count=14,
            duration_ms=40,
            outcome="failed",
            error_class="TimeoutError",
        ).items()
    )


@pytest.mark.parametrize("event", get_args(_schema.WrapEvent))
def test_wrap(queued, event):
    assert oa.track_wrap_event(event, "langgraph", 2, "verified", True, 42)
    assert queued[0]["event"] == event
    assert (
        queued[0]["properties"].items()
        >= dict(
            surface="wrap_sdk",
            agent_framework="langgraph",
            step_count=2,
            outcome="verified",
            reopen_checked=True,
            latency_ms=42,
        ).items()
    )


@pytest.mark.parametrize("surface", ("commons", "evals", "ml", "cloud"))
def test_commons(queued, surface):
    assert oa.track_commons_event("run", "web", "beta", "passed", 4500, "cpu", surface=surface)
    assert queued[0]["event"] == "commons_event"
    assert (
        queued[0]["properties"].items()
        >= dict(
            surface=surface,
            action="run",
            track="web",
            maturity_tier="beta",
            outcome="passed",
            duration_ms=4500,
            hardware_class="cpu",
        ).items()
    )


def test_cli_never_forwards_values_or_unrecognized_flags(queued, monkeypatch):
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "oa",
            "record",
            "--json=private",
            "--label",
            "Alice",
            "--json",
            "--dry-run",
            "--user@example.com",
            "--custom-name",
            "--",
            "--help",
        ],
    )

    @oa.trace_cli_command("record", "start")
    def run(note):
        return 3

    assert run("clinical text") == 3
    assert run.__name__ == "run"
    assert queued[0]["event"] == "cli_command"
    props = queued[0]["properties"]
    assert props["flag_names"] == ["--json", "--dry-run"]
    assert props["exit_code"] == 3
    assert props["command"] == "record" and props["subcommand"] == "start"
    assert props["duration_ms"] >= 0
    assert props["surface"] == "cli"
    for text in ("private", "Alice", "example.com", "custom-name", "clinical", "--help"):
        assert text not in json.dumps(queued)


@pytest.mark.parametrize(
    "error, code",
    [
        (SystemExit(0), 0),
        (SystemExit(2), 2),
        (KeyboardInterrupt(), 130),
        (ValueError("private"), 1),
    ],
)
def test_cli_reraises_original_exception(queued, error, code):
    @oa.trace_cli_command
    def record():
        raise error

    with pytest.raises(type(error)) as caught:
        record()
    assert caught.value is error
    props = queued[0]["properties"]
    assert props["exit_code"] == code
    assert props.get("error_class") == (type(error).__name__ if code else None)
    assert "private" not in json.dumps(queued)


def test_async_cli_and_worker_failure(queued, monkeypatch):
    @oa.trace_cli_command()
    async def run():
        return "local output"

    assert asyncio.run(run()) == "local output"
    assert queued[0]["properties"]["command"] == "run"
    monkeypatch.setattr(posthog, "_ensure_worker", Mock(side_effect=RuntimeError))
    assert asyncio.run(run()) == "local output"
    assert not oa.track_cli_command("record")


def test_invalid_user_data_does_not_define_event_or_property_names(queued):
    for track in (
        oa.track_desktop_event,
        oa.track_recording_event,
        oa.track_workflow_event,
        oa.track_wrap_event,
        oa.track_commons_event,
        oa.capture_usage_event,
    ):
        assert not track("patient-alice")
        assert not track(["private"])
    assert oa.track_recording_event("failed", app_category="private title", error_class="JaneError")
    assert queued[0]["properties"]["app_category"] == "other"
    assert "error_class" not in queued[0]["properties"]
    assert oa.track_cli_command("name", "patient", ["--private", "--json=secret"])
    assert queued[1]["properties"]["flag_names"] == ["--json"]
    assert "command" not in queued[1]["properties"]
    assert "subcommand" not in queued[1]["properties"]


def test_configured_client_without_dsn(queued):
    client = oa.TelemetryClient()
    assert not client.initialize(package_name="openadapt-ml", package_version="1.2.3")
    assert client.track_commons_event("train", hardware_class="gpu")
    assert (
        queued[0]["properties"].items()
        >= dict(package="openadapt-ml", package_version="1.2.3", surface="ml").items()
    )


def test_authoritative_environment_and_cohort(queued, monkeypatch):
    monkeypatch.setenv("OPENADAPT_INTERNAL", "1")
    monkeypatch.setenv("OPENADAPT_TELEMETRY_DISTINCT_ID", "alice@example.com")
    monkeypatch.setenv("APPIMAGE", "/Users/alice/private")
    monkeypatch.setenv("container", "private")
    monkeypatch.setattr("platform.machine", lambda: "alice")
    monkeypatch.setattr("platform.release", lambda: "6.2.1-alice")
    monkeypatch.setattr("platform.system", lambda: "Linux")
    monkeypatch.setattr("openadapt_telemetry.environment._gpu", lambda *_: (True, "amd"))
    assert oa.capture_usage_event(
        "agent_run",
        {
            "package": "secret",
            "surface": "cli",
            "is_internal": False,
            "install_id": "secret",
            "session_id": "secret",
            "timestamp": "secret",
            "$geoip_disable": False,
            "$process_person_profile": True,
            "has_gpu": False,
            "gpu_vendor": "nvidia",
        },
        package_name="openadapt-evals",
        package_version="1.2.3+alice",
    )
    props = queued[0]["properties"]
    assert (
        props.items()
        >= dict(
            surface="evals",
            package="openadapt-evals",
            package_version="unknown",
            os="linux",
            os_version="6.2.1",
            arch="other",
            install_method="appimage",
            is_container=True,
            is_internal=True,
            has_gpu=True,
            gpu_vendor="amd",
            days_since_install=0,
            is_first_run=True,
        ).items()
    )
    assert type(props["is_ci"]) is bool
    assert props["python_version"] != "unknown"
    assert props["$geoip_disable"] is True and props["$process_person_profile"] is False
    assert queued[0]["distinct_id"] == props["install_id"] == config.INSTALL_ID_FILE.read_text()
    for key in ("install_id", "session_id"):
        assert uuid.UUID(props[key]).version == 4
    assert "alice" not in json.dumps(queued) and "secret" not in json.dumps(queued)
    assert oa.track_desktop_event("session_heartbeat")
    for key in ("install_id", "session_id", "is_first_run"):
        assert queued[1]["properties"][key] == props[key]


def test_install_age_and_new_process(queued, monkeypatch):
    assert oa.track_cli_command("record")
    first = queued[0]["properties"]
    created = config.INSTALL_ID_FILE.stat().st_mtime
    monkeypatch.setattr(config.time, "time", lambda: created + 3.5 * 86400)
    config._after_fork()
    assert oa.track_cli_command("record")
    second = queued[1]["properties"]
    assert second["install_id"] == first["install_id"]
    assert second["session_id"] != first["session_id"]
    assert second["days_since_install"] == 3
    assert second["is_first_run"] is False
    monkeypatch.setattr(config.time, "time", lambda: created - 1)
    assert config.cohort_properties()["days_since_install"] == 0


@pytest.mark.parametrize(
    "value",
    [
        "0123456789abcdef0123456789abcdef",
        "a7eb352b84cc4f20ad6a5a722f6ee019",
        "a7eb352b-84cc-4f20-ad6a-5a722f6ee019",
    ],
)
def test_reuse_install_id_verbatim_across_processes(queued, value):
    path = config.INSTALL_ID_FILE
    path.parent.mkdir()
    original = value.encode("ascii") + b"\r\n"
    path.write_bytes(original)
    os.utime(path, (1, 1))
    for _ in range(2):
        assert oa.track_cli_command("telemetry", subcommand="inspect")
        event = queued[-1]
        assert event["properties"]["command"] == "telemetry"
        assert event["distinct_id"] == event["properties"]["install_id"] == value
        assert event["properties"]["days_since_install"] > 1
        assert not event["properties"]["is_first_run"]
        assert path.read_bytes() == original
        assert path.stat().st_mtime == 1
        config._after_fork()


def test_delete_install_id_clears_files_and_cache(queued):
    oa.delete_install_id()
    assert not config.OPENADAPT_DIR.exists()
    legacy = posthog.DISTINCT_ID_FILE
    legacy.parent.mkdir()
    previous = str(uuid.uuid4())
    legacy.write_text(previous)
    created = legacy.with_name("telemetry_created_at")
    created.write_text("123")
    assert oa.track_cli_command("run")
    assert queued[0]["distinct_id"] == previous
    oa.delete_install_id()
    assert not config.INSTALL_ID_FILE.exists()
    assert not created.exists()
    assert not legacy.exists()
    oa.delete_install_id()
    assert oa.track_cli_command("run")
    assert queued[1]["distinct_id"] != previous
    assert queued[1]["properties"]["is_first_run"]


def test_migrate_legacy_uuid_and_reject_corrupt_id(queued):
    path = posthog.DISTINCT_ID_FILE
    path.parent.mkdir(parents=True)
    path.write_text(str(uuid.uuid4()))
    os.utime(path, (1, 1))
    assert oa.track_cli_command("run")
    assert queued[0]["properties"]["install_id"] == path.read_text()
    assert queued[0]["properties"]["days_since_install"] > 1
    assert queued[0]["properties"]["is_first_run"] is False
    path.unlink()
    config.INSTALL_ID_FILE.write_text("name@example.com")
    config._after_fork()
    assert oa.track_cli_command("run")
    assert uuid.UUID(config.INSTALL_ID_FILE.read_text()).version == 4
    assert "example.com" not in json.dumps(queued)


def test_ephemeral_install_when_home_unwritable(queued, tmp_path, monkeypatch):
    blocked = tmp_path / "file"
    blocked.touch()
    monkeypatch.setattr(config, "INSTALL_ID_FILE", blocked / "id")
    assert oa.track_cli_command("run") and oa.track_cli_command("run")
    assert queued[0]["distinct_id"] == queued[1]["distinct_id"]


@pytest.mark.parametrize(
    "control",
    [
        "DO_NOT_TRACK",
        "OPENADAPT_TELEMETRY",
        "OPENADAPT_TELEMETRY_ENABLED",
        "enabled",
        "feature_usage",
        "pyproject",
    ],
)
def test_runtime_opt_out_before_creating_install(queued, tmp_path, monkeypatch, control):
    client = oa.TelemetryClient()
    if control == "pyproject":
        monkeypatch.chdir(tmp_path)
        Path("pyproject.toml").write_text("[tool.openadapt]\ntelemetry=false\n")
    elif control in ("enabled", "feature_usage"):
        config.CONFIG_DIR.mkdir(parents=True)
        config.CONFIG_FILE.write_text(json.dumps({control: False}))
    else:
        monkeypatch.setenv(control, "1" if control == "DO_NOT_TRACK" else "false")
    for track, value in (
        (client.track_cli_command, "run"),
        (oa.track_desktop_event, "app_opened"),
        (oa.track_recording_event, "started"),
        (oa.track_workflow_event, "edited"),
        (oa.track_wrap_event, "seal_verified"),
        (oa.track_commons_event, "run"),
    ):
        assert not track(value)
    assert not queued
    assert not config.INSTALL_ID_FILE.exists()


def test_event_dictionary_covers_all_helpers_and_vocabulary():
    import inspect

    dictionary = (Path(__file__).parents[1] / "docs" / "EVENTS.md").read_text()
    names = set(_schema.USAGE_EVENTS) | _schema.FLAGS | _schema.COUNT_FIELDS | _schema.BOOL_FIELDS
    names.update(_schema.ENUMS)
    for labels in _schema.ENUMS.values():
        names.update(labels)
    for helper in (
        oa.track_cli_command,
        oa.track_commons_event,
        oa.track_desktop_event,
        oa.track_recording_event,
        oa.track_workflow_event,
        oa.track_wrap_event,
    ):
        names.update(inspect.signature(helper).parameters)
    missing = sorted(name for name in names if f"`{name}`" not in dictionary)
    assert missing == []


def test_bad_config_prevents_egress(queued):
    config.CONFIG_DIR.mkdir(parents=True)
    config.CONFIG_FILE.write_text('{"enabled": fal')
    assert not oa.track_cli_command("run")
    assert not queued and not config.INSTALL_ID_FILE.exists()


@pytest.mark.parametrize("method", ["dmg", "msi", "uv", "uvx", "docker", "appimage", "pip"])
def test_install_method_only_reports_a_label(method, monkeypatch):
    from openadapt_telemetry.environment import _install_method

    for key in ("APPIMAGE", "UV", "UV_TOOL_DIR", "UV_RUN_RECURSION_DEPTH"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(sys, "prefix", "/Users/alice/test")
    if method in ("dmg", "msi"):
        monkeypatch.setattr(sys, "frozen", True, raising=False)
    for kind, key in (("appimage", "APPIMAGE"), ("uv", "UV"), ("uvx", "UV_TOOL_DIR")):
        if method == kind:
            monkeypatch.setenv(key, "/Users/alice/apps")
    dist = Mock()
    dist.read_text.return_value = "pip\n"
    system = {"msi": "windows", "dmg": "darwin"}.get(method, "linux")
    assert _install_method(dist, system, method == "docker") == method
