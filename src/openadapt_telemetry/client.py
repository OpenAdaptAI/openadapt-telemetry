"""Telemetry client for OpenAdapt packages.

This module provides a unified telemetry interface using the Sentry SDK,
compatible with both Sentry and GlitchTip backends.
"""

from __future__ import annotations

import os
import platform
import sys
import time
import warnings
from pathlib import Path
from typing import Any, Callable, Dict, Literal, Optional, cast

import sentry_sdk
from sentry_sdk.integrations.stdlib import StdlibIntegration
from sentry_sdk.types import Event, Hint

from ._schema import Surface
from ._sentry import filtered_transport
from .config import TelemetryConfig, collection_allowed, is_telemetry_allowed, load_config
from .environment import PACKAGE_SURFACES
from .events import UsageEvents
from .privacy import anonymize_identifier, create_before_send_filter, sanitize_properties

_Level = Literal["fatal", "critical", "error", "warning", "info", "debug"]
BeforeSendFn = Callable[[Event, Hint], Optional[Event]]


def is_running_from_executable() -> bool:
    """Check if running from a frozen/bundled executable.

    Returns:
        True if running from PyInstaller, cx_Freeze, etc.
    """
    return getattr(sys, "frozen", False) or hasattr(sys, "_MEIPASS")


def is_ci_environment() -> bool:
    """Check if running in a CI/CD environment.

    Detects common CI platforms via environment variables.

    Returns:
        True if running in CI.
    """
    ci_env_vars = [
        "CI",
        "CONTINUOUS_INTEGRATION",
        "GITHUB_ACTIONS",
        "GITLAB_CI",
        "JENKINS_URL",
        "TRAVIS",
        "CIRCLECI",
        "BUILDKITE",
        "AZURE_PIPELINES",
        "TF_BUILD",  # Azure DevOps
        "CODEBUILD_BUILD_ID",  # AWS CodeBuild
        "TEAMCITY_VERSION",
        "BITBUCKET_BUILD_NUMBER",
    ]
    return any(os.getenv(var) for var in ci_env_vars)


def is_internal_user() -> bool:
    """Determine if current usage is from internal team.

    Uses multiple signals to detect internal/developer usage:
    1. Explicit OPENADAPT_INTERNAL environment variable
    2. OPENADAPT_DEV environment variable
    3. CI environment detected
    4. Optional git repository heuristic when OPENADAPT_INTERNAL_FROM_GIT=true

    Returns:
        True if this appears to be internal usage.
    """
    # Method 1: Explicit environment variable
    if os.getenv("OPENADAPT_INTERNAL", "").lower() in ("true", "1", "yes"):
        return True

    # Method 2: Development environment
    if os.getenv("OPENADAPT_DEV", "").lower() in ("true", "1", "yes"):
        return True

    # Method 3: CI/CD environment
    if is_ci_environment():
        return True

    # Method 4: optional git heuristic
    if os.getenv("OPENADAPT_INTERNAL_FROM_GIT", "").lower() in ("true", "1", "yes"):
        if Path(".git").exists() or Path("../.git").exists():
            return True

    return False


# Sentry options a caller may not override, with the reason given in the warning.
_ENFORCED_SENTRY_OPTIONS = {
    "send_default_pii": "OpenAdapt telemetry never sends default PII.",
    "data_collection": "OpenAdapt telemetry does not collect personal data.",
}


def _compose_before_send(base: BeforeSendFn, extra: BeforeSendFn) -> BeforeSendFn:
    """Compose custom before_send before final privacy filtering."""

    def composed(event: Event, hint: Hint) -> Optional[Event]:
        modified = extra(event, hint)
        if modified is None:
            return None
        return base(modified, hint)

    return composed


class TelemetryClient(UsageEvents):
    """Unified telemetry client for all OpenAdapt packages.

    This client wraps the Sentry SDK and provides:
    - Automatic opt-out detection (DO_NOT_TRACK, etc.)
    - Internal user tagging for filtering
    - Privacy-first data filtering
    - Easy integration with all OpenAdapt packages
    """

    _instance: Optional["TelemetryClient"] = None
    _lock: bool = False

    def __init__(self) -> None:
        """Initialize telemetry client."""
        self._initialized = False
        self._config: Optional[TelemetryConfig] = None
        self._enabled = self._check_enabled()
        self._internal = self._check_internal()

    @classmethod
    def get_instance(cls) -> "TelemetryClient":
        """Get singleton instance of the telemetry client.

        Returns:
            The singleton TelemetryClient instance.
        """
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    @classmethod
    def reset_instance(cls) -> None:
        """Reset the singleton instance (useful for testing)."""
        cls._instance = None

    def _check_enabled(self) -> bool:
        """Check if telemetry should be enabled.

        Uses merged config with defaults/env/file precedence.

        Returns:
            True if telemetry should be enabled.
        """
        self._config = load_config()
        return bool(self._config.enabled)

    def _check_internal(self) -> bool:
        """Return True for internal usage: env flags, CI, or ``"internal": true`` in the config file."""
        return is_internal_user() or bool(self._config is not None and self._config.internal)

    @property
    def enabled(self) -> bool:
        """Whether telemetry is enabled."""
        return self._enabled and is_telemetry_allowed()

    @property
    def internal(self) -> bool:
        """Whether this is internal/developer usage."""
        return self._internal

    @property
    def initialized(self) -> bool:
        """Whether the client has been initialized."""
        return self._initialized

    @property
    def config(self) -> Optional[TelemetryConfig]:
        """The current telemetry configuration."""
        return self._config

    def initialize(
        self,
        dsn: Optional[str] = None,
        package_name: str = "openadapt",
        package_version: str = "unknown",
        environment: Optional[str] = None,
        surface: Surface | None = None,
        **kwargs: Any,
    ) -> bool:
        """Initialize the telemetry client with Sentry SDK.

        This should be called once at package startup. Subsequent calls
        will be ignored unless force=True is passed.

        Args:
            dsn: The Sentry/GlitchTip DSN. If not provided, uses environment
                variable or config file.
            package_name: Name of the package initializing telemetry.
            package_version: Version of the package.
            environment: Environment name (production, staging, development).
            surface: Override the package-derived surface for multi-surface apps.
            **kwargs: Additional arguments passed to sentry_sdk.init().

        Returns:
            True if initialization succeeded, False if disabled or already initialized.
        """
        force = bool(kwargs.pop("force", False))
        if self._initialized and not force:
            return self.enabled
        self._package_name = package_name
        self._package_version = package_version
        self._surface = surface or PACKAGE_SURFACES.get(package_name.replace("_", "-"))
        if self._surface == "other" and surface is None:
            self._surface = None

        # Load configuration
        self._config = load_config()

        # Override with explicit parameters
        if dsn:
            self._config.dsn = dsn
        if environment:
            self._config.environment = environment
        self._enabled = bool(self._config.enabled)
        self._internal = self._check_internal()

        if not self._enabled:
            return False

        # Skip if no DSN configured
        if not self._config.dsn:
            return False

        # The privacy filter always runs last, on errors and on transactions.
        # A caller's own filter may run first.
        base_before_send = create_before_send_filter()
        hooks = {}
        for hook in ("before_send", "before_send_transaction"):
            custom = kwargs.pop(hook, None)
            if custom is None:
                hooks[hook] = base_before_send
                continue
            if not callable(custom):
                raise TypeError(f"{hook} must be callable")
            warnings.warn(
                f"Custom {hook} runs before OpenAdapt privacy filtering; final payload is always scrubbed.",
                stacklevel=2,
            )
            hooks[hook] = _compose_before_send(base_before_send, custom)

        for option, reason in _ENFORCED_SENTRY_OPTIONS.items():
            if option in kwargs:
                kwargs.pop(option)
                warnings.warn(
                    f"Ignoring sentry init override for {option}; {reason}",
                    stacklevel=2,
                )

        # Initialize Sentry SDK
        sentry_kwargs = {
            "dsn": self._config.dsn,
            "environment": self._config.environment,
            "sample_rate": self._config.sample_rate,
            "traces_sample_rate": self._config.traces_sample_rate,
            # Without a release, the SDK sends the commit hash of whatever git
            # checkout the process runs in. The package version names the code
            # that raised instead; a caller can still pass release=.
            "release": f"{package_name}@{package_version}",
            # send_default_pii is left at the SDK default (off) rather than
            # passed, because newer SDKs deprecate the option. Callers cannot
            # override it (see _ENFORCED_SENTRY_OPTIONS).
            **hooks,
        }

        # Transport filtering must run after the SDK has added attachments
        # and sampling headers. Disable other transmission paths.
        sentry_kwargs.update(kwargs)
        sentry_kwargs.update(
            transport=filtered_transport(
                kwargs.get("transport"), package_name, package_version, surface
            ),
            include_local_variables=False,
            include_source_context=False,
            auto_session_tracking=False,
            send_client_reports=False,
            disabled_integrations=[*(kwargs.get("disabled_integrations") or ()), StdlibIntegration],
            trace_propagation_targets=[],
            spotlight=False,
        )

        sentry_sdk.init(**sentry_kwargs)

        # Set default tags
        sentry_sdk.set_tag("internal", self._internal)
        sentry_sdk.set_tag("package", package_name)
        sentry_sdk.set_tag("package_version", package_version)
        sentry_sdk.set_tag("python_version", platform.python_version())
        sentry_sdk.set_tag("os", platform.system())
        sentry_sdk.set_tag("os_version", platform.release())
        sentry_sdk.set_tag("ci", is_ci_environment())

        self._initialized = True
        return True

    def capture_exception(
        self,
        exception: Optional[BaseException] = None,
        **kwargs: Any,
    ) -> Optional[str]:
        """Capture an exception and send to telemetry backend.

        Args:
            exception: The exception to capture. If None, captures the
                current exception from sys.exc_info().
            **kwargs: Additional context passed to Sentry.

        Returns:
            The event ID if sent, None if telemetry is disabled.
        """
        if not self._initialized or not self.enabled:
            return None
        if not collection_allowed("error_tracking"):
            return None
        return sentry_sdk.capture_exception(exception, **kwargs)

    def capture_message(
        self,
        message: str,
        level: str = "info",
        **kwargs: Any,
    ) -> Optional[str]:
        """Capture a message and send to telemetry backend.

        Args:
            message: The message to capture.
            level: Log level (debug, info, warning, error, fatal).
            **kwargs: Additional context passed to Sentry.

        Returns:
            The event ID if sent, None if telemetry is disabled.
        """
        if not self._initialized or not self.enabled:
            return None
        if not collection_allowed("error_tracking"):
            return None
        return sentry_sdk.capture_message(message, level=cast(_Level, level), **kwargs)

    def capture_event(
        self,
        event_name: str,
        properties: Optional[Dict[str, Any]] = None,
    ) -> Optional[str]:
        """Capture a custom event (feature usage tracking).

        Args:
            event_name: Name of the event (e.g., "feature:recording_started").
            properties: Additional properties for the event.

        Returns:
            The event ID if sent, None if telemetry is disabled.
        """
        if not self._initialized or not self.enabled:
            return None

        if not collection_allowed("feature_usage"):
            return None
        properties = sanitize_properties(properties)

        with sentry_sdk.new_scope() as scope:
            for key, value in properties.items():
                scope.set_extra(key, value)
            return sentry_sdk.capture_message(
                f"event:{event_name}",
                level="info",
            )

    def set_user(
        self,
        user_id: str,
        **kwargs: Any,
    ) -> None:
        """Set user context for telemetry events.

        Note: Only sets anonymous user ID. Never set email, name, or other PII.

        Args:
            user_id: User identifier to hash before sending.
            **kwargs: Ignored. Additional user fields are dropped.
        """
        if not self._initialized or not self.enabled:
            return
        _ = kwargs
        sentry_sdk.set_user({"id": anonymize_identifier(user_id)})

    def set_tag(self, key: str, value: str) -> None:
        """Set a custom tag for all subsequent events.

        Args:
            key: Tag name.
            value: Tag value.
        """
        if not self._initialized or not self.enabled:
            return
        sentry_sdk.set_tag(key, value)

    def set_context(self, name: str, context: Dict[str, Any]) -> None:
        """Set additional context for events.

        Args:
            name: Context name.
            context: Context data dictionary.
        """
        if not self._initialized or not self.enabled:
            return
        sentry_sdk.set_context(name, context)

    def add_breadcrumb(
        self,
        message: str,
        category: str = "default",
        level: str = "info",
        **kwargs: Any,
    ) -> None:
        """Add a breadcrumb for debugging context.

        Args:
            message: Breadcrumb message.
            category: Category for grouping breadcrumbs.
            level: Log level.
            **kwargs: Additional breadcrumb data.
        """
        if not self._initialized or not self.enabled:
            return
        sentry_sdk.add_breadcrumb(
            message=message,
            category=category,
            level=level,
            **kwargs,
        )

    def flush(self, timeout: float = 2.0) -> None:
        """Flush pending events to the backend.

        Args:
            timeout: Maximum time to wait in seconds.
        """
        from .posthog import flush as flush_usage

        start = time.monotonic()
        flush_usage(timeout)
        if self._initialized and self.enabled:
            sentry_sdk.flush(timeout=max(0.0, timeout - (time.monotonic() - start)))


# Convenience function for singleton access
def get_telemetry() -> TelemetryClient:
    """Get the singleton telemetry client instance.

    Returns:
        The TelemetryClient singleton.
    """
    return TelemetryClient.get_instance()
