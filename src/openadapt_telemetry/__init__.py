"""OpenAdapt Telemetry - Unified error tracking and telemetry for OpenAdapt packages.

This package provides a privacy-first telemetry system for all OpenAdapt packages,
using GlitchTip/Sentry SDK for error tracking and performance monitoring.

Features:
- Error reports to GlitchTip or Sentry, filtered before sending
- Usage events to PostHog
- One policy for both, with the effective setting available from telemetry_status()
- CI/dev mode detection for filtering internal usage
- Decorators for tracking errors, performance, and features

Quick Start:
    from openadapt_telemetry import get_telemetry

    # Initialize telemetry (typically in package __init__.py)
    get_telemetry().initialize(
        dsn="https://xxx@app.glitchtip.com/XXXX",
        package_name="openadapt-mypackage",
        package_version="0.1.0",
    )

    # Capture exceptions
    try:
        risky_operation()
    except Exception as e:
        get_telemetry().capture_exception(e)
        raise

Decorators:
    from openadapt_telemetry import track_errors, track_performance, track_feature

    @track_errors()
    def process_data(data):
        ...

    @track_performance("indexing.build_faiss")
    def build_index(vectors):
        ...

    @track_feature("retrieval.add_demo")
    def add_demo(demo_id, task):
        ...

Opt-out:
    # Environment variable opt-out
    export DO_NOT_TRACK=1
    # Or
    export OPENADAPT_TELEMETRY_ENABLED=false
"""

from openadapt_telemetry._schema import (
    AppCategory,
    CommonsAction,
    DesktopEvent,
    RecordingPhase,
    Surface,
    WorkflowPhase,
    WrapEvent,
)
from openadapt_telemetry.client import (
    TelemetryClient,
    get_telemetry,
    is_ci_environment,
    is_internal_user,
    is_running_from_executable,
)
from openadapt_telemetry.config import (
    CONFIG_DIR,
    CONFIG_FILE,
    DEFAULTS,
    TelemetryConfig,
    delete_install_id,
    is_telemetry_allowed,
    load_config,
    save_config,
    telemetry_status,
)
from openadapt_telemetry.decorators import (
    TelemetrySpan,
    trace_cli_command,
    track_errors,
    track_feature,
    track_performance,
)
from openadapt_telemetry.events import (
    EventCategory,
    EventSeverity,
    TelemetryEvent,
    track_cli_command,
    track_command,
    track_commons_event,
    track_desktop_event,
    track_error,
    track_operation,
    track_recording_event,
    track_shutdown,
    track_startup,
    track_workflow_event,
    track_wrap_event,
)
from openadapt_telemetry.failure_signals import (
    FAILURE_SIGNAL_EVENT,
    FAILURE_SIGNAL_SCHEMA,
    ActionKind,
    AutomationFailureSignal,
    DeliveryState,
    EffectTier,
    ExecutionOutcome,
    ExecutionProfile,
    FailureKind,
    IdentityState,
    ResolutionRung,
    RiskClass,
    Substrate,
    capture_automation_failure,
)
from openadapt_telemetry.posthog import (
    capture_event as capture_posthog_event,
)
from openadapt_telemetry.posthog import (
    capture_usage_event,
    inspect_recent_events,
    maybe_show_first_run_notice,
)
from openadapt_telemetry.privacy import (
    PII_DENYLIST,
    bucket_count,
    bucket_duration_sec,
    bucket_size_mb,
    classify_app_category,
    create_before_send_filter,
    is_sensitive_key,
    sanitize_path,
    sanitize_properties,
    scrub_dict,
    scrub_exception_data,
    scrub_list,
    scrub_string,
)

__version__ = "0.4.0"

__all__ = [
    # Version
    "__version__",
    # Client
    "TelemetryClient",
    "get_telemetry",
    "is_ci_environment",
    "is_internal_user",
    "is_running_from_executable",
    # Config
    "TelemetryConfig",
    "delete_install_id",
    "is_telemetry_allowed",
    "load_config",
    "save_config",
    "telemetry_status",
    "CONFIG_DIR",
    "CONFIG_FILE",
    "DEFAULTS",
    # Privacy
    "bucket_count",
    "bucket_duration_sec",
    "bucket_size_mb",
    "classify_app_category",
    "sanitize_properties",
    "sanitize_path",
    "scrub_dict",
    "scrub_list",
    "scrub_string",
    "scrub_exception_data",
    "is_sensitive_key",
    "create_before_send_filter",
    "PII_DENYLIST",
    # Decorators
    "track_errors",
    "track_performance",
    "track_feature",
    "TelemetrySpan",
    # Events
    "AppCategory",
    "CommonsAction",
    "DesktopEvent",
    "RecordingPhase",
    "Surface",
    "WorkflowPhase",
    "WrapEvent",
    "trace_cli_command",
    "track_cli_command",
    "track_commons_event",
    "track_desktop_event",
    "track_recording_event",
    "track_workflow_event",
    "track_wrap_event",
    "TelemetryEvent",
    "EventCategory",
    "EventSeverity",
    "track_startup",
    "track_shutdown",
    "track_command",
    "track_operation",
    "track_error",
    # Privacy-safe automation failure discovery
    "FAILURE_SIGNAL_EVENT",
    "FAILURE_SIGNAL_SCHEMA",
    "AutomationFailureSignal",
    "FailureKind",
    "Substrate",
    "ActionKind",
    "RiskClass",
    "ResolutionRung",
    "IdentityState",
    "EffectTier",
    "DeliveryState",
    "ExecutionProfile",
    "ExecutionOutcome",
    "capture_automation_failure",
    # PostHog usage events
    "capture_posthog_event",
    "capture_usage_event",
    "inspect_recent_events",
    "maybe_show_first_run_notice",
]
