# Event dictionary

Use the typed helpers to report an action after it happens. Each call queues
at most one event. For example, a successful replay sends
`workflow_run_succeeded` with `workflow_kind="replay"`. To count unique
installations that complete a replay, count distinct `install_id` values for
that event. Exclude `is_internal=true` and `is_ci=true` for external usage.
A reinstall can create a new ID, and multiple people can share an install.

## Common fields

The SDK sets these fields. A property dictionary cannot override them.
PostHog receives JSON properties. Sentry receives string tags and a
top-level timestamp. Failure signals omit the four cohort fields.

| Field | Meaning |
| --- | --- |
| `install_id` | Shared ID from `~/.openadapt/telemetry_id`. The SDK preserves the stored form, either a hyphenated UUID4 or 32 lowercase hexadecimal digits. |
| `session_id` | Random UUID4 for this process. A fork starts a new session. |
| `days_since_install` | Whole 24-hour periods since ID creation, floored at zero. The file modification time supplies the local `install_created_at` and stays on the device. |
| `is_first_run` | True for every event in the process that created the ID. On a read-only home each process starts fresh. |
| `surface` | `cli`, `recorder`, `desktop`, `tray`, `wrap_sdk`, `flow`, `commons`, `evals`, `ml`, `cloud`, or `other`. |
| `package` | `openadapt`, `openadapt-<surface>` with hyphens in place of underscores, `openadapt-telemetry`, `openadapt-capture`, `openadapt-wrap`, `openadapt-replay`, `openadapt-workflows`, `openadapt-retrieval`, `openadapt-agent`, or `other`. |
| `package_version`, `version` | Same package release. Two or three numeric components of up to three digits, optionally followed by a numbered alpha, beta, release candidate, dev, or post release. Other formats become `unknown`. |
| `python_version` | Interpreter version in the same format. |
| `os`, `platform` | Same OS family. One of `linux`, `darwin`, `windows`, `freebsd`, or `other`. Sentry also sets its own top-level `platform` to `python`. |
| `os_version` | Numeric release before any hyphen, or `unknown`. |
| `arch` | `x86_64`, `amd64`, `arm64`, `aarch64`, `x86`, `i386`, `i686`, `armv7l`, `ppc64le`, or `other`. |
| `install_method` | Best estimate from package and runtime hints. One of `uvx`, `uv`, `pip`, `dmg`, `msi`, `appimage`, `docker`, `source`, or `unknown`. |
| `is_ci`, `is_container` | Booleans from CI variables and container markers. |
| `is_internal` | True for CI, a configured internal or development run, or an explicitly enabled Git checkout check. |
| `has_gpu`, `gpu_vendor` | Whether local checks detected a GPU and the vendor hint. One of `nvidia`, `amd`, `apple`, `intel`, `none`, or `unknown`. A negative result can mean the device was undetectable. |
| `timestamp` | Unix seconds at capture. The failure signal also has an hour for the original incident. |

## PostHog events

All helpers return a boolean indicating whether the queue accepted the
event. Only the selector is required. An unknown phase, event, or action
returns `False`. Unknown optional labels are omitted. The CLI can report an
exit code even when it omits an unknown command name.

### CLI

`track_cli_command(command, ...)` sends `cli_command`. It accepts
`command`, `subcommand`, `flag_names`, `duration_ms`, `exit_code`, and
`error_class`. The default surface is `cli`. You can specify `package_name`
and `package_version` for the calling package.

`@trace_cli_command("record")` works on sync and async entry points. The
bare decorator uses the function name if recognized. It keeps the first
occurrence of each known switch before `--`, strips everything after `=`,
and ignores positional arguments. It records an integer return code or
zero, preserves `SystemExit` codes, uses 130 for a keyboard interrupt, and
uses 1 for other exceptions. It returns the original result or re-raises
the original exception.

### Recorder

`track_recording_event(phase, ...)` reports these transitions on `recorder`.

| Event | When |
| --- | --- |
| `recording_started` | Capture begins |
| `recording_paused` | Capture pauses |
| `recording_resumed` | Capture resumes |
| `recording_stopped` | Capture ends |
| `recording_failed` | Capture fails |
| `recording_exported` | Export finishes |
| `recording_uploaded` | Upload finishes |

`phase` is the suffix after `recording_`. Use `duration_sec` for elapsed
time and `action_count`, `click_count`, `key_event_count`, `scroll_count`,
and `screenshot_count` for totals. The SDK accepts counts only.
`classify_app_category(raw_app_name)` returns a fixed `app_category` or
`other`. It never returns an unrecognized name.

Report the capture system with `os_backend`, `capture_fps_bucket`, and
`drop_frame_pct`. Use `privacy_scrub_enabled` and `redaction_count` for
scrubbing status, `file_size_mb_bucket` for output size, and `stop_reason`
or `error_class` for the end of capture.

### Desktop and Tray

`track_desktop_event(event, ...)` uses the event name directly. The default
surface is `desktop`. Use `surface="tray"` for the menu bar or system tray.

| Events | Suggested fields |
| --- | --- |
| `app_opened`, `app_closed`, `session_heartbeat` | `duration_sec` since launch |
| `onboarding_step_viewed`, `onboarding_step_completed`, `onboarding_completed` | `onboarding_step`, `step_index`, `duration_sec` |
| `permission_check_result` | `permission`, `permission_result` |
| `view_navigated` | `view` |
| `settings_changed` | `setting` names a group. The value stays local. |
| `cloud_signin_started`, `cloud_signin_completed`, `cloud_signin_failed` | `outcome`, `duration_ms`, `error_class` |
| `update_check`, `update_clicked` | `update_available`, `duration_ms`, `outcome` |
| `crash_recovered` | `error_class`, `outcome` |

### Flow and replay

`track_workflow_event(phase, ...)` sends `workflow_created`,
`workflow_edited`, `workflow_compiled`, `workflow_run_started`,
`workflow_run_succeeded`, `workflow_run_failed`, or `workflow_run_cancelled`.
`phase` is the suffix after `workflow_`. Include `workflow_kind`,
`step_count`, `duration_ms`, `outcome`, and `error_class` as appropriate.
The default surface is `flow`.

### Wrap SDK

`track_wrap_event(event, ...)` sends `wrap_initialized`, `wrap_step_verified`,
`wrap_run_completed`, `wrap_reopen_check_result`, or `seal_verified` on
`wrap_sdk`. It accepts `agent_framework`, `step_count`, `outcome`,
`reopen_checked`, `latency_ms`, and `error_class`. Verification evidence and
seal contents stay local.

### Commons, Evals, ML, and Cloud

`track_commons_event(action, ...)` sends `commons_event`. Set `surface` to
`commons` (default), `evals`, `ml`, or `cloud`. Report the operation in
`action`, the task family in `track`, and the release stage in `maturity_tier`.
The other fields are `outcome`, `duration_ms`, and `hardware_class`. Dataset,
model, and experiment names stay local.

### Existing counters

`capture_usage_event` and `capture_posthog_event` accept `agent_run`,
`action_executed`, `demo_recorded`, and the regular event names above.
The same property filter applies to every counter. Additional fields for
existing callers include `steps`, `item_count`, `count`, `success`, `mode`,
`entrypoint`, and `status`. An unrecognized event name returns `False`.
Only `capture_automation_failure` can queue a failure signal.

## Allowed property values

- Counts and indexes are integers from 0 through 1,000,000. This includes
  `result_length`. The `exit_code` range is −255 through 255.
- `duration_sec` and `uptime_seconds` accept 0 through 86,400 seconds.
  `duration_ms` and `latency_ms` accept 0 through 86,400,000 milliseconds.
  `drop_frame_pct` accepts 0 through 100. The SDK rounds these values to
  two decimal places.
- `privacy_scrub_enabled`, `reopen_checked`, `update_available`, `success`,
  and `recoverable` are booleans.
- `bucket_duration_sec` returns `<1`, `1-9`, `10-59`, `60-299`, `300-1799`,
  or `1800+`. `bucket_count` returns `0`, `1-9`, `10-99`, `100-999`, or
  `1000+`. `bucket_size_mb` returns the size labels below. Each range ends
  where the next starts. Invalid input returns `unknown`. The helpers do
  not automatically replace numeric event fields with buckets.

The following list gives every accepted label. `flag_names` is the only
list field. Keys and strings longer than 128 characters, unsupported
objects, nested data, and unrecognized strings are discarded.

- `app_category` accepts `browser`, `communication`, `database`, `design`,
  `document`, `erp_crm`, `file_manager`, `ide`, `other`, `spreadsheet`,
  `terminal`.
- `command` or `subcommand` accepts `agent`, `agent-run`, `benchmark`, `capture`,
  `cli`, `cloud`, `commons`, `compile`, `config`, `create`, `demo`, `demos`,
  `desktop`, `doctor`, `download`, `edit`, `eval`, `evals`, `evaluate`, `export`,
  `flow`, `help`, `import`, `init`, `inspect`, `install`, `list`, `login`,
  `logout`, `ml`, `oa`, `openadapt`, `other`, `pause`, `predict`, `publish`,
  `record`, `recorder`, `recordings`, `replay`, `resume`, `run`, `search`, `show`,
  `start`, `status`, `stop`, `submit`, `telemetry`, `test`, `train`, `tray`, `update`,
  `upload`, `validate`, `verify`, `version`, `workflow`, `workflows`, `wrap`.
- `error_class` or `error_type` accepts `AssertionError`, `AttributeError`,
  `BaseException`, `BrokenPipeError`, `CalledProcessError`, `CancelledError`,
  `ClickException`, `ConnectionError`, `ConnectionRefusedError`,
  `ConnectionResetError`, `EOFError`, `Exception`, `FileNotFoundError`,
  `HTTPError`, `IOError`, `ImportError`, `IndexError`, `JSONDecodeError`,
  `KeyError`, `KeyboardInterrupt`, `LookupError`, `MemoryError`,
  `ModuleNotFoundError`, `NotImplementedError`, `OSError`, `OtherError`,
  `PermissionError`, `RuntimeError`, `SystemExit`, `TimeoutError`,
  `TimeoutExpired`, `TypeError`, `URLError`, `UnicodeError`, `UsageError`,
  `ValidationError`, `ValueError`, `ZeroDivisionError`.
- `phase` accepts `compiled`, `created`, `edited`, `exported`, `failed`, `paused`,
  `resumed`, `run_cancelled`, `run_failed`, `run_started`, `run_succeeded`,
  `started`, `stopped`, `uploaded`.
- `action` accepts `benchmark`, `download`, `evaluate`, `install`, `list`, `load`,
  `other`, `predict`, `publish`, `run`, `run_completed`, `run_failed`,
  `run_started`, `score`, `search`, `submit`, `train`, `upload`, `validate`,
  `view`.
- `outcome` accepts `cancelled`, `error`, `failed`, `failure`, `halted`, `ok`,
  `passed`, `skipped`, `succeeded`, `success`, `timeout`, `unknown`, `unverified`,
  `verified`.
- `workflow_kind` accepts `agent`, `flow`, `hybrid`, `other`, `recording`,
  `replay`, `script`, `workflow`.
- `agent_framework` accepts `anthropic`, `autogen`, `browser_use`, `claude`,
  `crewai`, `custom`, `langchain`, `langgraph`, `openadapt`, `openai`,
  `openai_agents`, `other`, `playwright`, `unknown`.
- `hardware_class` accepts `apple_silicon`, `cpu`, `cuda`, `gpu`, `mps`, `other`,
  `rocm`, `tpu`, `unknown`.
- `track` accepts `agent`, `browser`, `commons`, `desktop`, `evals`, `grounding`,
  `ml`, `navigation`, `osworld`, `other`, `replay`, `unknown`, `web`,
  `windows_agent_arena`, `workflow`.
- `maturity_tier` accepts `alpha`, `beta`, `community`, `draft`, `experimental`,
  `production`, `stable`, `tier_1`, `tier_2`, `tier_3`, `tier_4`, `unknown`,
  `verified`.
- `os_backend` accepts `dxgi`, `linux`, `macos`, `mss`, `other`, `pipewire`,
  `quartz`, `screencapturekit`, `unknown`, `wayland`, `win32`, `windows`, `x11`.
- `stop_reason` accepts `cancelled`, `error`, `limit`, `other`, `shutdown`,
  `timeout`, `unknown`, `user`, `user_requested`.
- `view` or `onboarding_step` accepts `cloud`, `finish`, `home`, `onboarding`,
  `other`, `permissions`, `privacy`, `record`, `recorder`, `recordings`, `replay`,
  `settings`, `signin`, `welcome`, `workflows`.
- `permission` accepts `accessibility`, `input_monitoring`, `microphone`, `other`,
  `screen_recording`.
- `permission_result` accepts `denied`, `granted`, `not_determined`, `restricted`,
  `unknown`.
- `setting` accepts `capture`, `cloud`, `other`, `privacy`, `redaction`,
  `startup`, `theme`, `updates`.
- `capture_fps_bucket` accepts `0-5`, `6-15`, `16-30`, `31-60`, `61+`.
- `file_size_mb_bucket` accepts `<1`, `1-9`, `10-99`, `100-999`, `1000+`, or `unknown`.
- `mode` accepts `cloud`, `demo`, `live`, `local`, `offline`, `test`.
- `entrypoint` accepts `oa evals run`, `oa record`, `oa replay`, `oa run`.
- `status` accepts `cancelled`, `error`, `failed`, `ok`, `success`.
- `category` accepts `action`, `command`, `error`, `exception`, `feature`,
  `operation`, `performance`, `shutdown`, `startup`, `timing`.
- `flag_names` accepts `--cloud`, `--debug`, `--dry-run`, `--force`, `--headless`,
  `--help`, `--json`, `--local`, `--no-cache`, `--no-color`, `--no-upload`,
  `--offline`, `--quiet`, `--redact`, `--scrub`, `--verbose`, `--version`,
  `--watch`, `--yes`.

## Automation failure signal

`capture_automation_failure(AutomationFailureSignal(...))` sends
`automation_failure_observed` in a separate request. Its `schema` is
`openadapt.automation-failure-signal/v1`. The `failure_signature` is the
SHA-256 digest of the schema and the following categorical fields. The
constructor requires the corresponding Python enum members.

- `failure_kind` accepts `runtime_bug`, `resolution_ambiguous`,
  `target_not_found`, `stale_state`, `identity_refuted`, `identity_unverifiable`,
  `delivery_uncertain`, `effect_refuted`, `effect_unverifiable`,
  `authorization_refused`, `infrastructure_failure`, `operator_over_halt`,
  `wrong_effect_detected`.
- `substrate` accepts `web`, `windows`, `macos`, `linux`, `rdp`, `citrix`,
  `mixed`, `unknown`.
- `action_kind` accepts `click`, `double_click`, `right_click`, `drag`, `type`,
  `key`, `hotkey`, `wait`, `scroll`, `navigate`, `api`, `mcp`, `tool`, `file`,
  `clipboard`, `unknown`.
- `risk_class` accepts `read_only`, `state_changing`, `consequential`,
  `irreversible`, `unknown`.
- `resolution_rung` accepts `structural`, `template`, `ocr`, `geometry`,
  `grounder`, `none`, `unknown`.
- `identity_state` accepts `verified`, `refuted`, `unverifiable`, `not_required`,
  `unknown`.
- `effect_tier` accepts `tier_1`, `tier_2`, `tier_3`, `tier_4`, `none`, `unknown`.
- `delivery_state` accepts `not_attempted`, `confirmed`, `uncertain`, `unknown`.
- `execution_profile` accepts `demo`, `standard`, `regulated`, `unknown`.
- `outcome` accepts `VERIFIED`, `COMPLETED_UNVERIFIED`, `HALTED`, `FAILED`,
  `ROLLED_BACK`.

The SDK derives `severity` from the failure kind. It is `critical` for
uncertain delivery or a detected wrong effect, `info` for an operator
over-halt, `warning` for ambiguous resolution, a missing target, or stale
state, and `error` otherwise. The remaining fields are `runtime_version`
(a safe version or `unknown`), `model_calls` (a count),
`external_network_calls` (`none`, `observed`, or `unknown`), and
`occurred_at` (UTC, rounded down to the hour). The SDK uses
`failure:<failure_signature>` as `distinct_id`. It omits install and
session IDs and does not create an ID file for this signal.

## Sentry and GlitchTip

The outbound envelope has an `event_id` and a single event or transaction.
Both carry the common tags, legacy `ci` and `internal` aliases, `release`
(package and version), `platform`, `timestamp`, and a `level` of `debug`,
`info`, `warning`, `error`, or `fatal`. The optional `environment` is
`production`, `development`, `staging`, or `test`. The `extra` dictionary
uses the allowed property values above.

| API or trigger | Fields sent |
| --- | --- |
| `capture_exception`, `track_errors`, uncaught errors | Up to five `exception.values` with a known `type` or `OtherError` and the fixed `value` `[REDACTED]`. `capture_args` is ignored. |
| `capture_message`, error logs | The fixed `message` label `message`. A log with an exception can produce an exception report. |
| `capture_event`, `TelemetryEvent.send`, `track_feature` | A fixed `event:<category>` label, defaulting to `event:feature`. Result tracking can include `result_length`. |
| `track_startup`, `track_shutdown` | `event:startup` or `event:shutdown`, optionally `uptime_seconds` |
| `track_command`, `track_operation` | `event:command` or `event:operation`, with `command` when recognized, `success`, `duration_ms`, or `item_count` |
| `track_error` | `event:error`, `error_type`, and `recoverable`. The error message stays local. |
| `track_performance` | `type=transaction`, `transaction` of `indexing.build`, `retrieval.build_index`, or `operation`, and `start_timestamp`. The `contexts.trace` object contains fresh `trace_id` and `span_id`, `op=function`, and `status` of `ok` or `internal_error`. |
| `TelemetrySpan` | Up to 100 timed `spans` per transaction with `trace_id`, `parent_span_id`, `span_id`, `op=function`, `start_timestamp`, `timestamp`, and filtered `data` including `duration_ms`. |

## Delivery and controls

PostHog receives an HTTPS POST to `/batch/` with a project `api_key` and
a `batch` of up to 50 entries. Each entry has `event`, `distinct_id`, and
`properties`. Ordinary events use the install UUID as `distinct_id`.
The SDK forces `$geoip_disable=true` and `$process_person_profile=false`.
It queues up to 2,048 events in memory, waits up to 50 ms to collect a
batch, and makes one attempt with a three-second network timeout.
`get_telemetry().flush()` and the PostHog exit hook wait up to two seconds
by default. The daemon can exit with unsent events.

`inspect_recent_events(limit=10)` returns the most recent PostHog entries
in send order, up to 20. It reads `~/.openadapt/telemetry_recent.jsonl`
without making a request. Each entry matches one item in `batch`. The
project key stays out of the file. An entry records an attempt even if the
network request failed.

`telemetry_status()` returns `(enabled, source)` for the global setting.
The [first matching rule](../README.md#turn-it-off) supplies the source.

| Source | Decision |
| --- | --- |
| `mdm_policy` | Machine policy disables collection. |
| `env:DO_NOT_TRACK` | The environment disables collection. |
| `env:OPENADAPT_TELEMETRY`, `env:OPENADAPT_TELEMETRY_ENABLED` | The named variable enables or disables collection. A disable wins. |
| `pyproject.toml` | The nearest project file disables collection. |
| `config.toml`, `telemetry.json` | The named user file disables collection. |
| `ci` | CI disables both transports. |
| `default` | Collection is on. |

Set `feature_usage` to false in `~/.config/openadapt/telemetry.json` to
disable PostHog, failure signals, and Sentry feature events. Set
`error_tracking` or `performance_tracking` to false to disable error reports
or transactions. Sentry needs a DSN. Its default error and transaction
sampling rates are 100% and 1%.

The SDK never includes screenshots, key values, raw paths, window titles,
IP addresses, emails, URLs, tokens from application data, or free text in
outgoing event fields. The network endpoint can see the connection IP.
See [configuration](../README.md#configuration) for routing and sampling
and [data handling](COMPLIANCE.md) for the local filters.
