# Data handling reference

This page is for operators, security reviewers and maintainers. The
[README](../README.md) lists what is sent and how to turn it off. This page
gives the rules the code applies, so a reviewer can check them against
`src/openadapt_telemetry/`.

## Opt-outs

To disable telemetry for a machine, set `usage_stats = "off"` under
`[privacy]` in the policy file. The setting applies even if `locked` is
absent. An explicit enable in the environment cannot override it.

| Platform | Machine policy file |
| --- | --- |
| macOS | `/Library/Application Support/OpenAdapt/policy.toml` |
| Linux | `/etc/openadapt/policy.toml` |
| Windows | `%ProgramData%\OpenAdapt\policy.toml` |

For tests, `OPENADAPT_POLICY_TOML` replaces the machine policy path and
`OPENADAPT_CONFIG_TOML` replaces the user path, `~/.openadapt/config.toml`.
The SDK skips missing files. An unreadable or malformed TOML file blocks
collection when the SDK reaches that rule.

`telemetry_status()`, `is_telemetry_allowed()`, and `collection_allowed()`
use the same [priority order](../README.md#turn-it-off). When environment
variables conflict, a disable wins. An explicit enable overrides project
and user opt-outs and the CI default. Separate JSON settings can still
disable individual channels. The SDK rechecks policy before delivery.
Turning telemetry off cannot recall a request already in progress.

## Error reports

The SDK uses Sentry 2.x when the application supplies a DSN. Initialization
disables local variable and source collection, session reports, client
reports, Spotlight, and trace propagation. The SDK refuses overrides for
`send_default_pii` and `data_collection`.

Two filters run at different points.

1. Sentry runs the caller’s hook, then `privacy.create_before_send_filter()`.
   This local filter removes host names, argument lists, source lines, and
   local variables. It masks home directory names and common secret patterns.
   The public `scrub_*` helpers and this callback can retain path components
   and free text. Never use their output as a network payload.
2. Sentry adds envelope headers and attachments. The transport in
   `_sentry.py` builds a fresh envelope from the allowed fields and hands
   only that envelope to the destination, including a custom transport.
   It drops request data, breadcrumbs, users, stack frames, arbitrary tags,
   original messages, attachment bytes, profile items, and sampling headers.
   If projection fails, it drops the event. The default HTTP worker checks
   opt-outs again before sending.

`set_user()` still stores an HMAC-based ID in the local Sentry scope. The
transport omits the entire user record. Application hooks run locally and
can see unfiltered data. Code that sends data independently of this SDK
needs its own controls.

## Usage events

`posthog.capture_event()` accepts the event names in `_schema.py`.
`privacy.sanitize_properties()` builds a fresh dictionary from exact keys,
finite string vocabularies, and bounded measurements. The SDK supplies
environment fields and identifiers separately. The local queue retains
limited legacy diagnostics for the three older counters. The HTTP serializer
drops `source` and derives `distinct_id` from the install UUID or the failure
signature. It never uses a caller’s ID or `OPENADAPT_TELEMETRY_DISTINCT_ID`.

The worker sends separate batches for regular events and failure signals.
It uses HTTPS and drops failed batches without retries. See
[delivery and controls](EVENTS.md#delivery-and-controls) for queue and timeout limits.

### Local inspection

The worker saves the last 20 PostHog events it attempted to send in
`~/.openadapt/telemetry_recent.jsonl`. Each line contains one filtered event.
The request's `api_key` stays out of the file. The history can include
install and session IDs and remains readable after an opt-out. It excludes
Sentry reports. To clear it, delete the file.

An interactive CLI can call `maybe_show_first_run_notice()` to explain
collection and how to opt out. The SDK creates an empty marker at
`~/.openadapt/telemetry_notice_shown` so later runs stay quiet. Both the
marker and history file use mode `0600` on POSIX systems. Importing the SDK
creates neither file.

## Automation failure signals

`capture_automation_failure()` sends a closed-schema description of an
automation failure, for counting how often the same kind of failure recurs
across installs.

```python
from openadapt_telemetry import (
    ActionKind, AutomationFailureSignal, DeliveryState, ExecutionOutcome,
    FailureKind, RiskClass, Substrate, capture_automation_failure,
)

capture_automation_failure(AutomationFailureSignal(
    failure_kind=FailureKind.DELIVERY_UNCERTAIN,
    substrate=Substrate.CITRIX,
    action_kind=ActionKind.CLICK,
    risk_class=RiskClass.CONSEQUENTIAL,
    delivery_state=DeliveryState.UNCERTAIN,
    outcome=ExecutionOutcome.HALTED,
))
```

The `automation_failure_observed` event carries a signature derived from
fixed categories. It also includes the runtime version, a bounded model
call count, network activity category, and incident hour. The
[event dictionary](EVENTS.md#automation-failure-signal) lists every field.
The SDK groups reports by signature across installations. Screenshots,
application names, and other evidence stay on the device.

## Internal usage

Error reports carry an `internal` tag (`True` or `False`) so dashboards can
separate OpenAdapt's own use from outside use. The SDK checks for these signals.
Any one marks the run as internal.

- `OPENADAPT_INTERNAL` or `OPENADAPT_DEV` is true
- a CI variable is set
- `OPENADAPT_INTERNAL_FROM_GIT` is true and `.git` exists in the current or
  parent directory
- `"internal": true` is in the config file

## Identifiers

When an enabled event first needs an ID, the SDK reads
`~/.openadapt/telemetry_id`. It preserves both hyphenated UUID4 values and
32-character lowercase hexadecimal IDs, including the file's modification
time. If the ID is missing, the SDK can reuse `telemetry_distinct_id` or
create a new UUID4. A read-only home gets an in-memory ID.

To reset the ID, stop other OpenAdapt processes and call
`openadapt_telemetry.delete_install_id()`. It clears the current process's
cached install ID and removes `telemetry_id`, `telemetry_created_at`, and
the legacy `telemetry_distinct_id` from `~/.openadapt/`. It leaves the
collection setting, local event history, and previously sent reports intact.

The install UUID links activity across runs. Each process has its own
session UUID. Failure signals carry neither ID. Servers see the source IP
of a connection even though events omit IP addresses. Disable telemetry
where policy precludes such connections.
