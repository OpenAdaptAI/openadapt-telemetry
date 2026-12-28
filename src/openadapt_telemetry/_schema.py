"""The vocabulary shared by typed callers and the runtime property filter."""

from typing import Literal, get_args

Surface = Literal[
    "cli",
    "recorder",
    "desktop",
    "tray",
    "wrap_sdk",
    "flow",
    "commons",
    "evals",
    "ml",
    "cloud",
    "other",
]
AppCategory = Literal[
    "spreadsheet",
    "browser",
    "ide",
    "document",
    "design",
    "erp_crm",
    "terminal",
    "communication",
    "database",
    "file_manager",
    "other",
]
RecordingPhase = Literal[
    "started", "paused", "resumed", "stopped", "failed", "exported", "uploaded"
]
DesktopEvent = Literal[
    "app_opened",
    "app_closed",
    "session_heartbeat",
    "onboarding_step_viewed",
    "onboarding_step_completed",
    "onboarding_completed",
    "permission_check_result",
    "view_navigated",
    "settings_changed",
    "cloud_signin_started",
    "cloud_signin_completed",
    "cloud_signin_failed",
    "update_check",
    "update_clicked",
    "crash_recovered",
]
WorkflowPhase = Literal[
    "created",
    "edited",
    "compiled",
    "run_started",
    "run_succeeded",
    "run_failed",
    "run_cancelled",
]
WrapEvent = Literal[
    "wrap_initialized",
    "wrap_step_verified",
    "wrap_run_completed",
    "wrap_reopen_check_result",
    "seal_verified",
]
CommonsAction = Literal[
    "list",
    "search",
    "view",
    "download",
    "upload",
    "publish",
    "submit",
    "validate",
    "install",
    "load",
    "run",
    "evaluate",
    "benchmark",
    "score",
    "train",
    "predict",
    "run_started",
    "run_completed",
    "run_failed",
    "other",
]
Outcome = Literal[
    "success",
    "succeeded",
    "failure",
    "failed",
    "error",
    "cancelled",
    "timeout",
    "skipped",
    "verified",
    "unverified",
    "passed",
    "halted",
    "ok",
    "unknown",
]
WorkflowKind = Literal[
    "replay", "recording", "workflow", "flow", "agent", "script", "hybrid", "other"
]
AgentFramework = Literal[
    "openadapt",
    "openai",
    "openai_agents",
    "anthropic",
    "claude",
    "langchain",
    "langgraph",
    "crewai",
    "autogen",
    "playwright",
    "browser_use",
    "custom",
    "other",
    "unknown",
]
HardwareClass = Literal[
    "cpu", "gpu", "cuda", "mps", "rocm", "tpu", "apple_silicon", "other", "unknown"
]
Track = Literal[
    "commons",
    "evals",
    "ml",
    "desktop",
    "web",
    "browser",
    "osworld",
    "windows_agent_arena",
    "grounding",
    "navigation",
    "replay",
    "workflow",
    "agent",
    "other",
    "unknown",
]
MaturityTier = Literal[
    "draft",
    "experimental",
    "alpha",
    "beta",
    "stable",
    "verified",
    "production",
    "community",
    "tier_1",
    "tier_2",
    "tier_3",
    "tier_4",
    "unknown",
]
Backend = Literal[
    "macos",
    "quartz",
    "screencapturekit",
    "windows",
    "win32",
    "dxgi",
    "linux",
    "x11",
    "wayland",
    "pipewire",
    "mss",
    "other",
    "unknown",
]
StopReason = Literal[
    "user",
    "user_requested",
    "timeout",
    "limit",
    "error",
    "cancelled",
    "shutdown",
    "other",
    "unknown",
]
View = Literal[
    "welcome",
    "home",
    "onboarding",
    "permissions",
    "recorder",
    "recordings",
    "record",
    "replay",
    "workflows",
    "settings",
    "privacy",
    "cloud",
    "signin",
    "finish",
    "other",
]
Permission = Literal["screen_recording", "accessibility", "input_monitoring", "microphone", "other"]
PermissionResult = Literal["granted", "denied", "restricted", "not_determined", "unknown"]
Setting = Literal[
    "privacy", "redaction", "capture", "updates", "theme", "startup", "cloud", "other"
]
FpsBucket = Literal["0-5", "6-15", "16-30", "31-60", "61+"]
SizeBucket = Literal["<1", "1-9", "10-99", "100-999", "1000+", "unknown"]

COMMANDS = frozenset(
    """
    oa openadapt cli agent agent-run capture record recorder replay start pause resume stop
    export import upload download list show inspect run create edit compile verify wrap flow
    workflow workflows demo demos recordings desktop tray commons evals eval evaluate benchmark
    ml train predict test cloud login logout status config init install update doctor version
    help search publish submit telemetry validate other
""".split()
)
FLAGS = frozenset(
    """
    --json --dry-run --help --version --verbose --quiet --debug --yes --force --no-color
    --headless --offline --local --cloud --no-cache --redact --scrub --no-upload --watch
""".split()
)
ERROR_CLASSES = frozenset(
    """
    Exception BaseException AssertionError AttributeError EOFError ImportError IndexError
    KeyError LookupError MemoryError ModuleNotFoundError NotImplementedError OSError IOError
    FileNotFoundError PermissionError RuntimeError TimeoutError ConnectionError BrokenPipeError
    ConnectionRefusedError ConnectionResetError ValueError TypeError UnicodeError ZeroDivisionError
    KeyboardInterrupt SystemExit CancelledError HTTPError URLError ValidationError
    JSONDecodeError CalledProcessError TimeoutExpired UsageError ClickException OtherError
""".split()
)

ENUMS = {
    "app_category": get_args(AppCategory),
    "command": COMMANDS,
    "subcommand": COMMANDS,
    "error_class": ERROR_CLASSES,
    "error_type": ERROR_CLASSES,
    "phase": get_args(RecordingPhase) + get_args(WorkflowPhase),
    "action": get_args(CommonsAction),
    "outcome": get_args(Outcome),
    "workflow_kind": get_args(WorkflowKind),
    "agent_framework": get_args(AgentFramework),
    "hardware_class": get_args(HardwareClass),
    "track": get_args(Track),
    "maturity_tier": get_args(MaturityTier),
    "os_backend": get_args(Backend),
    "stop_reason": get_args(StopReason),
    "view": get_args(View),
    "onboarding_step": get_args(View),
    "permission": get_args(Permission),
    "permission_result": get_args(PermissionResult),
    "setting": get_args(Setting),
    "capture_fps_bucket": get_args(FpsBucket),
    "file_size_mb_bucket": get_args(SizeBucket),
    "mode": ("live", "demo", "test", "offline", "local", "cloud"),
    "entrypoint": ("oa evals run", "oa record", "oa replay", "oa run"),
    "status": ("ok", "success", "error", "failed", "cancelled"),
    "category": (
        "error",
        "exception",
        "feature",
        "operation",
        "performance",
        "timing",
        "startup",
        "shutdown",
        "command",
        "action",
    ),
}
BOOL_FIELDS = frozenset(
    {
        "privacy_scrub_enabled",
        "reopen_checked",
        "update_available",
        "success",
        "recoverable",
    }
)
COUNT_FIELDS = frozenset(
    {
        "action_count",
        "click_count",
        "key_event_count",
        "scroll_count",
        "screenshot_count",
        "redaction_count",
        "step_count",
        "step_index",
        "steps",
        "count",
        "item_count",
        "result_length",
    }
)
# Each group maps to a fixed event name or a finite set of event names.
USAGE_EVENTS = frozenset(
    {
        "agent_run",
        "action_executed",
        "demo_recorded",
        "cli_command",
        "commons_event",
        *("recording_" + phase for phase in get_args(RecordingPhase)),
        *("workflow_" + phase for phase in get_args(WorkflowPhase)),
        *get_args(DesktopEvent),
        *get_args(WrapEvent),
    }
)
