"""One opt-out rule covers error reports and usage events."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

import openadapt_telemetry.config as config
import openadapt_telemetry.posthog as posthog
from openadapt_telemetry import TelemetryClient, is_telemetry_allowed, telemetry_status


@pytest.fixture
def project(tmp_path, monkeypatch):
    """Run from an empty project directory with no telemetry variables set."""
    root = tmp_path / "project"
    root.mkdir()
    monkeypatch.chdir(root)
    return root


def _write_pyproject(root, telemetry):
    value = "true" if telemetry else "false"
    (root / "pyproject.toml").write_text(f"[tool.openadapt]\ntelemetry = {value}\n")


def _write_config_file(enabled):
    config.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    config.CONFIG_FILE.write_text(json.dumps({"enabled": enabled}))


def _paths_enabled() -> tuple[bool, bool]:
    """Return (error reports enabled, usage events enabled)."""
    TelemetryClient.reset_instance()
    return TelemetryClient.get_instance().enabled, posthog._can_send()


def test_enabled_by_default(project):
    assert telemetry_status() == (True, "default")
    assert is_telemetry_allowed() is True
    assert _paths_enabled() == (True, True)
    assert not config.OPENADAPT_DIR.exists()


def test_platform_policy_locations(monkeypatch, tmp_path):
    monkeypatch.delenv("OPENADAPT_POLICY_TOML")
    monkeypatch.setattr(config.sys, "platform", "linux")
    assert config._policy_path() == Path("/etc/openadapt/policy.toml")
    monkeypatch.setattr(config.sys, "platform", "darwin")
    assert config._policy_path() == Path("/Library/Application Support/OpenAdapt/policy.toml")
    monkeypatch.setattr(config.sys, "platform", "win32")
    monkeypatch.setenv("ProgramData", str(tmp_path))
    assert config._policy_path() == tmp_path / "OpenAdapt" / "policy.toml"


@pytest.mark.parametrize("locked", ["", "locked = true", "locked = false"])
def test_machine_policy_has_priority(project, monkeypatch, locked):
    policy = project / "managed.toml"
    monkeypatch.setenv("OPENADAPT_POLICY_TOML", str(policy))
    monkeypatch.setenv("OPENADAPT_TELEMETRY", "yes")
    monkeypatch.setenv("OPENADAPT_TELEMETRY_ENABLED", "true")
    policy.write_text(f'[privacy]\nusage_stats = "off"\n{locked}\n')
    assert telemetry_status() == (False, "mdm_policy")
    assert not is_telemetry_allowed()
    assert _paths_enabled() == (False, False)
    assert not config.collection_allowed("error_tracking")
    assert not posthog.capture_usage_event("agent_run")
    assert not config.INSTALL_ID_FILE.exists()
    monkeypatch.setenv("DO_NOT_TRACK", "1")
    assert telemetry_status().source == "mdm_policy"
    policy.write_text('[privacy]\nusage_stats = "share"\n')
    assert telemetry_status() == (False, "env:DO_NOT_TRACK")


@pytest.mark.parametrize("off", ["0", "false", "no", "off", " OFF "])
@pytest.mark.parametrize(
    "disable,enable",
    [
        ("OPENADAPT_TELEMETRY", "OPENADAPT_TELEMETRY_ENABLED"),
        ("OPENADAPT_TELEMETRY_ENABLED", "OPENADAPT_TELEMETRY"),
    ],
)
def test_disable_beats_either_enable(project, monkeypatch, off, disable, enable):
    monkeypatch.setenv(disable, off)
    monkeypatch.setenv(enable, "1")
    assert telemetry_status() == (False, f"env:{disable}")
    assert _paths_enabled() == (False, False)


@pytest.mark.parametrize("on", ["1", "true", "yes", "on", " On "])
@pytest.mark.parametrize("enable", ["OPENADAPT_TELEMETRY", "OPENADAPT_TELEMETRY_ENABLED"])
def test_explicit_enable_overrides_files_and_ci(project, monkeypatch, on, enable):
    _write_pyproject(project, telemetry=False)
    _write_config_file(False)
    config.OPENADAPT_DIR.mkdir()
    (config.OPENADAPT_DIR / "config.toml").write_text('[privacy]\nusage_stats = "off"\n')
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv(enable, on)
    assert telemetry_status() == (True, f"env:{enable}")
    assert _paths_enabled() == (True, True)
    assert config.collection_allowed("error_tracking")
    config.CONFIG_FILE.write_text('{"enabled": false, "feature_usage": false}')
    assert _paths_enabled() == (True, False)


def test_project_then_user_toml_then_json_then_ci(project, monkeypatch):
    monkeypatch.setenv("CI", "1")
    monkeypatch.setenv("OPENADAPT_TELEMETRY_IN_CI", "1")
    _write_pyproject(project, telemetry=False)
    _write_config_file(False)
    config.OPENADAPT_DIR.mkdir()
    user = config.OPENADAPT_DIR / "config.toml"
    user.write_text('[privacy]\nusage_stats = "off"\n')
    assert telemetry_status() == (False, "pyproject.toml")
    (project / "pyproject.toml").unlink()
    assert telemetry_status() == (False, "config.toml")
    assert _paths_enabled() == (False, False)
    user.write_text('[privacy]\nusage_stats = "share"\n')
    assert telemetry_status() == (False, "telemetry.json")
    assert _paths_enabled() == (False, False)
    _write_config_file(True)
    monkeypatch.delenv("OPENADAPT_TELEMETRY_IN_CI")
    assert telemetry_status() == (False, "ci")


def test_user_toml_override(project, monkeypatch):
    custom = project / "custom.toml"
    monkeypatch.setenv("OPENADAPT_CONFIG_TOML", str(custom))
    custom.write_text('[privacy]\nusage_stats = "off"\n')
    assert telemetry_status() == (False, "config.toml")
    assert _paths_enabled() == (False, False)
    custom.write_text('[privacy]\nusage_stats = "share"\n')
    assert telemetry_status() == (True, "default")
    assert _paths_enabled() == (True, True)


@pytest.mark.parametrize(
    "var,source", [("OPENADAPT_CONFIG_TOML", "config.toml"), ("OPENADAPT_POLICY_TOML", "mdm_policy")]
)
def test_broken_toml_blocks_delivery(project, monkeypatch, var, source):
    path = project / "broken.toml"
    monkeypatch.setenv(var, str(path))
    path.write_text("[privacy")
    assert telemetry_status() == (False, source)
    assert _paths_enabled() == (False, False)


@pytest.mark.parametrize("value", ["1", "true", "yes", "on", "TRUE"])
def test_do_not_track_turns_off_both_paths(project, monkeypatch, value):
    monkeypatch.setenv("DO_NOT_TRACK", value)
    assert telemetry_status() == (False, "env:DO_NOT_TRACK")
    assert _paths_enabled() == (False, False)


def test_do_not_track_beats_explicit_enable(project, monkeypatch):
    monkeypatch.setenv("DO_NOT_TRACK", "1")
    monkeypatch.setenv("OPENADAPT_TELEMETRY_ENABLED", "true")
    assert _paths_enabled() == (False, False)


def test_pyproject_opt_out_turns_off_both_paths(project):
    _write_pyproject(project, telemetry=False)
    assert _paths_enabled() == (False, False)


def test_pyproject_opt_out_found_from_subdirectory(project, monkeypatch):
    _write_pyproject(project, telemetry=False)
    sub = project / "src" / "pkg"
    sub.mkdir(parents=True)
    monkeypatch.chdir(sub)
    assert _paths_enabled() == (False, False)


def test_pyproject_telemetry_true_keeps_defaults(project):
    _write_pyproject(project, telemetry=True)
    assert _paths_enabled() == (True, True)


def test_config_file_opt_out_turns_off_both_paths(project):
    _write_config_file(False)
    assert _paths_enabled() == (False, False)


def test_config_file_string_false_is_an_opt_out(project):
    _write_config_file("false")
    assert _paths_enabled() == (False, False)


def test_both_paths_stay_off_in_ci_by_default(project, monkeypatch):
    monkeypatch.setenv("CI", "true")
    assert _paths_enabled() == (False, False)
    assert telemetry_status() == (False, "ci")
    monkeypatch.setenv("OPENADAPT_TELEMETRY_IN_CI", "true")
    assert telemetry_status() == (False, "ci")
    monkeypatch.setenv("OPENADAPT_TELEMETRY_IN_CI", "1")
    assert _paths_enabled() == (True, True)
    assert telemetry_status() == (True, "default")


def test_empty_explicit_variable_means_unset(project, monkeypatch):
    monkeypatch.setenv("OPENADAPT_TELEMETRY_ENABLED", "")
    assert _paths_enabled() == (True, True)


def test_opted_out_usage_event_is_not_queued(project):
    _write_pyproject(project, telemetry=False)
    with patch("openadapt_telemetry.posthog._ensure_worker") as worker:
        assert posthog.capture_usage_event("agent_run") is False
    worker.assert_not_called()


def test_config_file_internal_flag_tags_reports(project):
    config.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    config.CONFIG_FILE.write_text(json.dumps({"internal": True}))
    TelemetryClient.reset_instance()
    assert TelemetryClient.get_instance().internal is True


def test_python_310_installs_a_toml_parser():
    """Python 3.10 has no tomllib, so the package must depend on tomli there.

    Without it the pyproject.toml opt-out is silently ignored. pytest pulls in
    tomli on 3.10, so this checks the declared dependency instead of importing.
    """
    try:
        import tomllib
    except ImportError:  # Python 3.10, where pytest provides tomli
        import tomli as tomllib

    text = (Path(__file__).resolve().parent.parent / "pyproject.toml").read_text()
    dependencies = tomllib.loads(text)["project"]["dependencies"]
    assert any(
        d.startswith("tomli") and "python_version < '3.11'" in d for d in dependencies
    )


def test_workstation_runner_mode_disables_telemetry_by_default(project, monkeypatch):
    for mode in ("workstation-runner", "workstation_runner", "headless-daemon"):
        monkeypatch.setenv("OPENADAPT_WORKSTATION_MODE", mode)
        assert _paths_enabled() == (False, False)
        assert telemetry_status() == (False, "workstation_mode")

    monkeypatch.setenv("OPENADAPT_TELEMETRY_ENABLED", "true")
    assert _paths_enabled() == (True, True)
    assert telemetry_status() == (True, "env:OPENADAPT_TELEMETRY_ENABLED")
