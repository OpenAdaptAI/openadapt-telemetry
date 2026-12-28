"""Shared telemetry policy, client settings, and installation state."""

from __future__ import annotations

import json
import os
import secrets
import sys
import tempfile
import threading
import time
import uuid
import warnings
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, NamedTuple, Optional

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

# Default configuration values
DEFAULTS = {
    "enabled": True,
    "internal": False,
    "dsn": None,  # Must be provided via env or config
    "environment": "production",
    "sample_rate": 1.0,
    "traces_sample_rate": 0.01,
    "error_tracking": True,
    "performance_tracking": True,
    "feature_usage": True,
    "send_default_pii": False,
    "anon_salt": None,
}

# Config file location
CONFIG_DIR = Path.home() / ".config" / "openadapt"
CONFIG_FILE = CONFIG_DIR / "telemetry.json"
OPENADAPT_DIR = Path.home() / ".openadapt"
INSTALL_ID_FILE = OPENADAPT_DIR / "telemetry_id"
_INVALID_ANON_SALT_WARNED = False


@dataclass
class TelemetryConfig:
    """Configuration for telemetry collection."""

    enabled: bool = True
    internal: bool = False
    dsn: Optional[str] = None
    environment: str = "production"
    sample_rate: float = 1.0
    traces_sample_rate: float = 0.01
    error_tracking: bool = True
    performance_tracking: bool = True
    feature_usage: bool = True
    send_default_pii: bool = False
    anon_salt: Optional[str] = None

    _loaded: bool = field(default=False, repr=False)

    def __post_init__(self) -> None:
        """Validate configuration values."""
        if not 0.0 <= self.sample_rate <= 1.0:
            raise ValueError(f"sample_rate must be between 0.0 and 1.0, got {self.sample_rate}")
        if not 0.0 <= self.traces_sample_rate <= 1.0:
            raise ValueError(
                f"traces_sample_rate must be between 0.0 and 1.0, got {self.traces_sample_rate}"
            )


def _parse_bool(value: str) -> bool:
    """Parse a boolean from a string value."""
    return value.strip().lower() in ("true", "1", "yes", "on")


def _policy_path() -> Path:
    override = os.getenv("OPENADAPT_POLICY_TOML")
    if override:
        return Path(override)
    if sys.platform == "darwin":
        return Path("/Library/Application Support/OpenAdapt/policy.toml")
    if sys.platform == "win32":
        return Path(os.getenv("ProgramData", r"C:\ProgramData")) / "OpenAdapt" / "policy.toml"
    return Path("/etc/openadapt/policy.toml")


def _privacy_opts_out(path: Path) -> bool:
    """A missing policy has no effect. An unreadable policy blocks collection."""
    try:
        with path.open("rb") as handle:
            privacy = tomllib.load(handle).get("privacy", {})
        return not isinstance(privacy, dict) or privacy.get("usage_stats") == "off"
    except FileNotFoundError:
        return False
    except (OSError, ValueError, RecursionError):
        return True


def _pyproject_opts_out() -> bool:
    """Return True when the nearest pyproject.toml turns telemetry off.

    Walks up from the current directory to the first ``pyproject.toml`` and
    reads::

        [tool.openadapt]
        telemetry = false

    This lets a team commit one file to turn telemetry off for everyone who
    works in the repository.
    """
    try:
        cwd = Path.cwd()
    except OSError:
        return True

    for parent in [cwd, *cwd.parents]:
        pyproject = parent / "pyproject.toml"
        if pyproject.is_file():
            try:
                data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
                value = data.get("tool", {}).get("openadapt", {}).get("telemetry")
            except Exception:
                return True
            if value is None:
                return False
            return not _parse_bool(str(value))
    return False


def _file_opts_out(file_config: dict[str, Any]) -> bool:
    """Return True when the config file sets ``"enabled"`` to a false value."""
    value = file_config.get("enabled")
    if isinstance(value, (bool, int)):
        return not value
    if isinstance(value, str):
        return not _parse_bool(value)
    return False


class TelemetryStatus(NamedTuple):
    """The global collection setting and the rule that decided it."""

    enabled: bool
    source: str


def _environment_decision() -> TelemetryStatus | None:
    if _parse_bool(os.getenv("DO_NOT_TRACK", "")):
        return TelemetryStatus(False, "env:DO_NOT_TRACK")
    enable = None
    for name in ("OPENADAPT_TELEMETRY", "OPENADAPT_TELEMETRY_ENABLED"):
        value = os.getenv(name, "").strip().lower()
        if value in ("0", "false", "no", "off"):
            return TelemetryStatus(False, f"env:{name}")
        if enable is None and _parse_bool(value):
            enable = TelemetryStatus(True, f"env:{name}")
    return enable


_WORKSTATION_SILENT_MODES = frozenset(
    {"workstation-runner", "workstation_runner", "headless-daemon", "headless_daemon"}
)


def _is_managed_workstation_mode() -> bool:
    mode = os.getenv("OPENADAPT_WORKSTATION_MODE", "").strip().lower()
    return mode in _WORKSTATION_SILENT_MODES


def _resolve_telemetry(settings: dict[str, Any] | None = None) -> TelemetryStatus:
    from .client import is_ci_environment

    if _privacy_opts_out(_policy_path()):
        return TelemetryStatus(False, "mdm_policy")
    decision = _environment_decision()
    if decision is not None:
        return decision
    if _is_managed_workstation_mode():
        return TelemetryStatus(False, "workstation_mode")
    if _pyproject_opts_out():
        return TelemetryStatus(False, "pyproject.toml")
    override = os.getenv("OPENADAPT_CONFIG_TOML")
    if _privacy_opts_out(Path(override) if override else OPENADAPT_DIR / "config.toml"):
        return TelemetryStatus(False, "config.toml")
    if settings is None:
        settings = _load_config_file(fail_closed=True)
    if _file_opts_out(settings):
        return TelemetryStatus(False, "telemetry.json")
    if is_ci_environment() and os.getenv("OPENADAPT_TELEMETRY_IN_CI") != "1":
        return TelemetryStatus(False, "ci")
    return TelemetryStatus(True, "default")


def telemetry_status() -> TelemetryStatus:
    """Return (enabled, source) without creating an install ID or sending an event."""
    return _resolve_telemetry()


def is_telemetry_allowed() -> bool:
    """Check the current global policy for all telemetry channels."""
    return telemetry_status().enabled


def _load_config_file(*, fail_closed: bool = False) -> dict[str, Any]:
    """Load configuration from file if it exists."""
    fallback = {"enabled": False} if fail_closed else {}
    try:
        with open(CONFIG_FILE) as f:
            data = json.load(f)
            return data if isinstance(data, dict) else fallback
    except FileNotFoundError:
        return {}
    except (ValueError, OSError, RecursionError):
        return fallback


def _get_env_config() -> dict[str, Any]:
    """Get configuration from environment variables."""
    config: dict[str, Any] = {}

    decision = _environment_decision()
    if decision is not None:
        config["enabled"] = decision.enabled

    # Internal/developer flags
    if os.getenv("OPENADAPT_INTERNAL", "").lower() in ("true", "1", "yes"):
        config["internal"] = True
    if os.getenv("OPENADAPT_DEV", "").lower() in ("true", "1", "yes"):
        config["internal"] = True

    # DSN override
    dsn = os.getenv("OPENADAPT_TELEMETRY_DSN")
    if dsn:
        config["dsn"] = dsn

    # Environment name
    env = os.getenv("OPENADAPT_TELEMETRY_ENVIRONMENT")
    if env:
        config["environment"] = env

    # Sample rates
    sample_rate = os.getenv("OPENADAPT_TELEMETRY_SAMPLE_RATE")
    if sample_rate:
        try:
            config["sample_rate"] = float(sample_rate)
        except ValueError:
            pass

    traces_sample_rate = os.getenv("OPENADAPT_TELEMETRY_TRACES_SAMPLE_RATE")
    if traces_sample_rate:
        try:
            config["traces_sample_rate"] = float(traces_sample_rate)
        except ValueError:
            pass

    # Optional override for deterministic anonymization in controlled environments.
    anon_salt = os.getenv("OPENADAPT_TELEMETRY_ANON_SALT")
    if anon_salt:
        if _is_valid_anon_salt(anon_salt):
            config["anon_salt"] = anon_salt.strip()
        else:
            _warn_invalid_anon_salt_once()

    return config


def _is_valid_anon_salt(value: Any) -> bool:
    """Check whether a salt value is valid for HMAC anonymization."""
    return isinstance(value, str) and len(value.strip()) >= 32


def _warn_invalid_anon_salt_once() -> None:
    """Warn once per process when OPENADAPT_TELEMETRY_ANON_SALT is invalid."""
    global _INVALID_ANON_SALT_WARNED
    if _INVALID_ANON_SALT_WARNED:
        return
    warnings.warn(
        "Ignoring invalid OPENADAPT_TELEMETRY_ANON_SALT; must be >= 32 chars.",
        stacklevel=2,
    )
    _INVALID_ANON_SALT_WARNED = True


def _generate_anon_salt() -> str:
    """Generate a high-entropy random salt."""
    return secrets.token_hex(32)


def get_or_create_anon_salt() -> str:
    """Get anonymization salt from env/config, creating one if missing.

    Priority:
    1. OPENADAPT_TELEMETRY_ANON_SALT (if valid)
    2. telemetry config file `anon_salt` (if valid)
    3. generated and persisted random salt
    """
    env_salt = os.getenv("OPENADAPT_TELEMETRY_ANON_SALT")
    if env_salt:
        if _is_valid_anon_salt(env_salt):
            return env_salt.strip()
        _warn_invalid_anon_salt_once()

    config_data = _load_config_file()
    file_salt = config_data.get("anon_salt")
    if _is_valid_anon_salt(file_salt):
        return str(file_salt).strip()

    generated = _generate_anon_salt()
    config_data["anon_salt"] = generated
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        with open(CONFIG_FILE, "w") as f:
            json.dump(config_data, f, indent=2)
    except OSError:
        warnings.warn(
            "Failed to persist telemetry anonymization salt; using ephemeral salt for this process.",
            stacklevel=2,
        )
    return generated


def load_config() -> TelemetryConfig:
    """Merge client settings and apply the global collection policy."""
    # Start with defaults
    merged: dict[str, Any] = dict(DEFAULTS)

    # Layer in config file
    file_config = _load_config_file(fail_closed=True)
    merged.update({k: v for k, v in file_config.items() if k in DEFAULTS})

    # Layer in environment variables (highest priority)
    env_config = _get_env_config()
    merged.update(env_config)

    merged["enabled"] = _resolve_telemetry(file_config).enabled

    # Remove None values for fields that should use defaults
    config_dict = {k: v for k, v in merged.items() if v is not None or k in {"dsn", "anon_salt"}}

    return TelemetryConfig(**config_dict, _loaded=True)


def save_config(config: TelemetryConfig) -> None:
    """Save configuration to file.

    Args:
        config: The configuration to save.
    """
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)

    config_dict = {
        "enabled": config.enabled,
        "internal": config.internal,
        "dsn": config.dsn,
        "environment": config.environment,
        "sample_rate": config.sample_rate,
        "traces_sample_rate": config.traces_sample_rate,
        "error_tracking": config.error_tracking,
        "performance_tracking": config.performance_tracking,
        "feature_usage": config.feature_usage,
        "send_default_pii": config.send_default_pii,
        "anon_salt": config.anon_salt,
    }

    with open(CONFIG_FILE, "w") as f:
        json.dump(config_dict, f, indent=2)


@dataclass(frozen=True)
class _Install:
    install_id: str
    install_created_at: float
    is_first_run: bool


def _read_install(path: Path) -> _Install | None:
    try:
        with path.open("rb") as handle:
            value = handle.read(40).strip().decode("ascii")
            parsed = uuid.UUID(value)
            if parsed.hex == value or (parsed.version == 4 and str(parsed) == value.lower()):
                return _Install(value, os.fstat(handle.fileno()).st_mtime, False)
    except (FileNotFoundError, ValueError):
        pass
    return None


def _load_install(path: Path) -> _Install:
    """Publish a complete ID atomically, even if multiple CLIs start together."""
    try:
        existing = _read_install(path)
        if existing:
            return existing
        legacy = _read_install(path.with_name("telemetry_distinct_id"))
        install = legacy or _Install(str(uuid.uuid4()), time.time(), True)
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
            temp.write(install.install_id.encode("ascii"))
        try:
            created = install.install_created_at
            os.utime(temp.name, (created, created))
            try:
                os.link(temp.name, path)
            except FileExistsError:
                winner = _read_install(path)
                if winner:
                    return winner
                os.replace(temp.name, path)  # Replace a malformed ID, never transmit it.
            return install
        finally:
            Path(temp.name).unlink(missing_ok=True)
    except OSError:
        # A read-only home still gets one stable random ID for this process.
        return _Install(str(uuid.uuid4()), time.time(), True)


_install_lock = threading.Lock()
_install: _Install | None = None
_install_path: Path | None = None
_session_id = str(uuid.uuid4())


def _after_fork() -> None:
    global _install_lock, _install, _session_id
    _install_lock = threading.Lock()
    _install = None
    _session_id = str(uuid.uuid4())


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_after_fork)


def delete_install_id() -> None:
    """Forget the cached install and remove its files, including the migration source."""
    global _install, _install_path
    with _install_lock:
        _install = _install_path = None
        # Leaving the legacy ID in place would restore it on the next capture.
        INSTALL_ID_FILE.with_name("telemetry_distinct_id").unlink(missing_ok=True)
        INSTALL_ID_FILE.unlink(missing_ok=True)
        INSTALL_ID_FILE.with_name("telemetry_created_at").unlink(missing_ok=True)


def cohort_properties() -> dict[str, Any]:
    """Read only after consent. File mtime records creation and never goes on the wire."""
    global _install, _install_path
    with _install_lock:
        if _install is None or _install_path != INSTALL_ID_FILE:
            _install = _load_install(INSTALL_ID_FILE)
            _install_path = INSTALL_ID_FILE
        install = _install
    return {
        "install_id": install.install_id,
        "session_id": _session_id,
        "days_since_install": max(0, int((time.time() - install.install_created_at) // 86400)),
        "is_first_run": install.is_first_run,
    }


def collection_allowed(channel: str) -> bool:
    """Check opt-outs again at delivery, including changes since initialization."""
    try:
        settings = _load_config_file(fail_closed=True)
        return _resolve_telemetry(settings).enabled and _parse_bool(str(settings.get(channel, True)))
    except Exception:
        return False
