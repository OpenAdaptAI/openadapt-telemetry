"""Event types and helpers for OpenAdapt telemetry.

This module provides structured event types for consistent telemetry
across all OpenAdapt packages.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, Literal, Optional, get_args

from ._schema import (
    AgentFramework,
    AppCategory,
    Backend,
    CommonsAction,
    DesktopEvent,
    FpsBucket,
    HardwareClass,
    MaturityTier,
    Outcome,
    Permission,
    PermissionResult,
    RecordingPhase,
    Setting,
    SizeBucket,
    StopReason,
    Surface,
    Track,
    View,
    WorkflowKind,
    WorkflowPhase,
    WrapEvent,
)
from .privacy import classify_app_category


class EventCategory(str, Enum):
    """Categories of telemetry events."""

    # Error events
    ERROR = "error"
    EXCEPTION = "exception"

    # Feature usage events
    FEATURE = "feature"
    OPERATION = "operation"

    # Performance events
    PERFORMANCE = "performance"
    TIMING = "timing"

    # Lifecycle events
    STARTUP = "startup"
    SHUTDOWN = "shutdown"

    # User interaction events
    COMMAND = "command"
    ACTION = "action"


class EventSeverity(str, Enum):
    """Severity levels for events."""

    DEBUG = "debug"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    FATAL = "fatal"


@dataclass
class TelemetryEvent:
    """Structured telemetry event.

    Provides a consistent format for all telemetry events across packages.
    """

    name: str
    category: EventCategory
    severity: EventSeverity = EventSeverity.INFO
    properties: Dict[str, Any] = field(default_factory=dict)
    tags: Dict[str, str] = field(default_factory=dict)
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def send(self) -> Optional[str]:
        """Send this event to the telemetry backend.

        Returns:
            Event ID if sent, None if telemetry is disabled.
        """
        from .client import get_telemetry

        telemetry = get_telemetry()

        # Merge properties
        all_properties = {
            "category": self.category.value,
            "timestamp": self.timestamp.isoformat(),
            **self.properties,
        }

        return telemetry.capture_event(
            event_name=self.name,
            properties=all_properties,
        )


def track_startup(
    package_name: str,
    package_version: str,
    **extra: Any,
) -> Optional[str]:
    """Track package startup event.

    Args:
        package_name: Name of the package starting up.
        package_version: Version of the package.
        **extra: Additional properties to track.

    Returns:
        Event ID if sent.
    """
    event = TelemetryEvent(
        name=f"{package_name}:startup",
        category=EventCategory.STARTUP,
        severity=EventSeverity.INFO,
        properties={
            "package_name": package_name,
            "package_version": package_version,
            **extra,
        },
    )
    return event.send()


def track_shutdown(
    package_name: str,
    uptime_seconds: Optional[float] = None,
    **extra: Any,
) -> Optional[str]:
    """Track package shutdown event.

    Args:
        package_name: Name of the package shutting down.
        uptime_seconds: How long the package was running.
        **extra: Additional properties to track.

    Returns:
        Event ID if sent.
    """
    properties = {"package_name": package_name, **extra}
    if uptime_seconds is not None:
        properties["uptime_seconds"] = uptime_seconds

    event = TelemetryEvent(
        name=f"{package_name}:shutdown",
        category=EventCategory.SHUTDOWN,
        severity=EventSeverity.INFO,
        properties=properties,
    )
    return event.send()


def track_command(
    command_name: str,
    package_name: str,
    success: bool = True,
    duration_ms: Optional[float] = None,
    **extra: Any,
) -> Optional[str]:
    """Track CLI command execution.

    Args:
        command_name: Name of the command executed.
        package_name: Package the command belongs to.
        success: Whether the command succeeded.
        duration_ms: Execution time in milliseconds.
        **extra: Additional properties to track.

    Returns:
        Event ID if sent.
    """
    properties = {
        "command": command_name,
        "package_name": package_name,
        "success": success,
        **extra,
    }
    if duration_ms is not None:
        properties["duration_ms"] = duration_ms

    event = TelemetryEvent(
        name=f"command:{command_name}",
        category=EventCategory.COMMAND,
        severity=EventSeverity.INFO if success else EventSeverity.ERROR,
        properties=properties,
    )
    return event.send()


def track_operation(
    operation_name: str,
    package_name: str,
    success: bool = True,
    duration_ms: Optional[float] = None,
    item_count: Optional[int] = None,
    **extra: Any,
) -> Optional[str]:
    """Track a significant operation.

    Args:
        operation_name: Name of the operation.
        package_name: Package performing the operation.
        success: Whether the operation succeeded.
        duration_ms: Execution time in milliseconds.
        item_count: Number of items processed (if applicable).
        **extra: Additional properties to track.

    Returns:
        Event ID if sent.
    """
    properties = {
        "operation": operation_name,
        "package_name": package_name,
        "success": success,
        **extra,
    }
    if duration_ms is not None:
        properties["duration_ms"] = duration_ms
    if item_count is not None:
        properties["item_count"] = item_count

    event = TelemetryEvent(
        name=f"operation:{operation_name}",
        category=EventCategory.OPERATION,
        severity=EventSeverity.INFO if success else EventSeverity.ERROR,
        properties=properties,
    )
    return event.send()


def track_error(
    error_type: str,
    error_message: str,
    package_name: str,
    recoverable: bool = True,
    **extra: Any,
) -> Optional[str]:
    """Track an error that occurred.

    Use capture_exception() for exceptions. Both APIs omit free text and
    stack frames from outgoing reports.

    Args:
        error_type: Type/category of the error.
        error_message: Local diagnostic text. The transport drops it.
        package_name: Package where the error occurred.
        recoverable: Whether the error is recoverable.
        **extra: Additional properties to track.

    Returns:
        Event ID if sent.
    """
    event = TelemetryEvent(
        name=f"error:{error_type}",
        category=EventCategory.ERROR,
        severity=EventSeverity.ERROR if recoverable else EventSeverity.FATAL,
        properties={
            "error_type": error_type,
            "error_message": error_message,
            "package_name": package_name,
            "recoverable": recoverable,
            **extra,
        },
    )
    return event.send()


class UsageEvents:
    """Typed usage helpers shared by standalone calls and configured clients."""

    _package_name: str | None = None
    _package_version: str | None = None
    _surface: Surface | None = None

    def _emit(
        self,
        name: str,
        default_surface: Surface,
        *,
        surface: Surface | None = None,
        package_name: str | None = None,
        package_version: str | None = None,
        **properties: Any,
    ) -> bool:
        from .posthog import capture_usage_event

        selected = surface or self._surface or default_surface
        if type(selected) is not str or selected not in get_args(Surface):
            return False
        package = package_name or self._package_name or "openadapt-" + selected.replace("_", "-")
        version = package_version or (
            self._package_version if package == self._package_name else None
        )
        return capture_usage_event(
            name, properties, package, package_version=version, surface=selected
        )

    def track_cli_command(
        self,
        command: str,
        subcommand: str | None = None,
        flag_names: list[str] | tuple[str, ...] | None = None,
        duration_ms: float | None = None,
        exit_code: int | None = None,
        error_class: str | None = None,
        *,
        package_name: str | None = None,
        package_version: str | None = None,
    ) -> bool:
        """Report the command result without arguments, option values, or output."""
        return self._emit(
            "cli_command",
            "cli",
            command=command,
            subcommand=subcommand,
            flag_names=flag_names,
            duration_ms=duration_ms,
            exit_code=exit_code,
            error_class=error_class,
            package_name=package_name,
            package_version=package_version,
        )

    def track_recording_event(
        self,
        phase: RecordingPhase,
        *,
        duration_sec: float | None = None,
        action_count: int | None = None,
        click_count: int | None = None,
        key_event_count: int | None = None,
        scroll_count: int | None = None,
        screenshot_count: int | None = None,
        app_category: AppCategory | None = None,
        os_backend: Backend | None = None,
        privacy_scrub_enabled: bool | None = None,
        redaction_count: int | None = None,
        capture_fps_bucket: FpsBucket | None = None,
        drop_frame_pct: float | None = None,
        file_size_mb_bucket: SizeBucket | None = None,
        stop_reason: StopReason | None = None,
        error_class: str | None = None,
    ) -> bool:
        """Report a recorder transition and aggregate counts only."""
        if type(phase) is not str or phase not in get_args(RecordingPhase):
            return False
        return self._emit(
            "recording_" + phase,
            "recorder",
            phase=phase,
            duration_sec=duration_sec,
            action_count=action_count,
            click_count=click_count,
            key_event_count=key_event_count,
            scroll_count=scroll_count,
            screenshot_count=screenshot_count,
            app_category=classify_app_category(app_category) if app_category is not None else None,
            os_backend=os_backend,
            privacy_scrub_enabled=privacy_scrub_enabled,
            redaction_count=redaction_count,
            capture_fps_bucket=capture_fps_bucket,
            drop_frame_pct=drop_frame_pct,
            file_size_mb_bucket=file_size_mb_bucket,
            stop_reason=stop_reason,
            error_class=error_class,
        )

    def track_desktop_event(
        self,
        event: DesktopEvent,
        *,
        surface: Literal["desktop", "tray"] | None = None,
        view: View | None = None,
        onboarding_step: View | None = None,
        step_index: int | None = None,
        permission: Permission | None = None,
        permission_result: PermissionResult | None = None,
        setting: Setting | None = None,
        update_available: bool | None = None,
        duration_sec: float | None = None,
        duration_ms: float | None = None,
        outcome: Outcome | None = None,
        error_class: str | None = None,
    ) -> bool:
        """Report navigation, permission, onboarding, update, or lifecycle state."""
        if type(event) is not str or event not in get_args(DesktopEvent):
            return False
        if surface not in (None, "desktop", "tray"):
            return False
        return self._emit(
            event,
            "desktop",
            surface=surface,
            view=view,
            onboarding_step=onboarding_step,
            step_index=step_index,
            permission=permission,
            permission_result=permission_result,
            setting=setting,
            update_available=update_available,
            duration_sec=duration_sec,
            duration_ms=duration_ms,
            outcome=outcome,
            error_class=error_class,
        )

    def track_workflow_event(
        self,
        phase: WorkflowPhase,
        workflow_kind: WorkflowKind | None = None,
        step_count: int | None = None,
        duration_ms: float | None = None,
        outcome: Outcome | None = None,
        error_class: str | None = None,
    ) -> bool:
        """Count workflow authoring and execution transitions."""
        if type(phase) is not str or phase not in get_args(WorkflowPhase):
            return False
        return self._emit(
            "workflow_" + phase,
            "flow",
            phase=phase,
            workflow_kind=workflow_kind,
            step_count=step_count,
            duration_ms=duration_ms,
            outcome=outcome,
            error_class=error_class,
        )

    def track_wrap_event(
        self,
        event: WrapEvent,
        agent_framework: AgentFramework | None = None,
        step_count: int | None = None,
        outcome: Outcome | None = None,
        reopen_checked: bool | None = None,
        latency_ms: float | None = None,
        error_class: str | None = None,
    ) -> bool:
        """Count verification outcomes without evidence, tool names, or step IDs."""
        if type(event) is not str or event not in get_args(WrapEvent):
            return False
        return self._emit(
            event,
            "wrap_sdk",
            agent_framework=agent_framework,
            step_count=step_count,
            outcome=outcome,
            reopen_checked=reopen_checked,
            latency_ms=latency_ms,
            error_class=error_class,
        )

    def track_commons_event(
        self,
        action: CommonsAction,
        track: Track | None = None,
        maturity_tier: MaturityTier | None = None,
        outcome: Outcome | None = None,
        duration_ms: float | None = None,
        hardware_class: HardwareClass | None = None,
        *,
        surface: Literal["commons", "evals", "ml", "cloud"] | None = None,
    ) -> bool:
        """Report a Commons, evaluation, or ML action without dataset or model names."""
        if type(action) is not str or action not in get_args(CommonsAction):
            return False
        if surface not in (None, "commons", "evals", "ml", "cloud"):
            return False
        return self._emit(
            "commons_event",
            "commons",
            surface=surface,
            action=action,
            track=track,
            maturity_tier=maturity_tier,
            outcome=outcome,
            duration_ms=duration_ms,
            hardware_class=hardware_class,
        )


# Standalone helpers use the surface's package without requiring Sentry initialization.
_defaults = UsageEvents()
track_cli_command = _defaults.track_cli_command
track_recording_event = _defaults.track_recording_event
track_desktop_event = _defaults.track_desktop_event
track_workflow_event = _defaults.track_workflow_event
track_wrap_event = _defaults.track_wrap_event
track_commons_event = _defaults.track_commons_event
