# openadapt-telemetry

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)](https://www.python.org/downloads/)
[![PyPI version](https://img.shields.io/pypi/v/openadapt-telemetry.svg)](https://pypi.org/project/openadapt-telemetry/)
[![Downloads](https://img.shields.io/pypi/dm/openadapt-telemetry.svg)](https://pypi.org/project/openadapt-telemetry/)

OpenAdapt Python packages use this SDK to count usage and report errors.
Anonymous usage counts are on by default outside CI. Error reports require
a DSN. Set `DO_NOT_TRACK=1` or `OPENADAPT_TELEMETRY=0` to turn off both.
See [what leaves the device](#what-leaves-the-device) or the
[event dictionary](docs/EVENTS.md) for the exact fields.

## Send a usage event

Install with `pip install openadapt-telemetry`. The typed helpers work without
a Sentry account. For example, report the end of a recording with counts and
an app category.

```python
from openadapt_telemetry import classify_app_category, track_recording_event

track_recording_event(
    "stopped",
    duration_sec=42,
    action_count=12,
    app_category=classify_app_category("Microsoft Excel"),
    privacy_scrub_enabled=True,
    stop_reason="user",
)
```

The event carries `spreadsheet`. The app name stays on the device. For a CLI,
decorate the entry point with a fixed command name.

```python
from openadapt_telemetry import trace_cli_command

@trace_cli_command("evals", "run")
def main():
    return 0
```

The decorator measures elapsed time and records the exit code. It recognizes
switches such as `--json` and `--dry-run`. It discards option values and
positional arguments.

| Surface | Helper |
| --- | --- |
| CLI | `track_cli_command`, `trace_cli_command` |
| Recorder | `track_recording_event` |
| Desktop and Tray | `track_desktop_event` |
| Replay and Flow | `track_workflow_event` |
| Wrap SDK | `track_wrap_event` |
| Commons, Evals, ML, and Cloud | `track_commons_event` |

Call these helpers directly or as methods of `get_telemetry()`. The methods
use the package, version, and surface you supply to `initialize()`, even if
you omit the DSN. The standalone functions use their own surface defaults.

The existing counter API also accepts the event names and properties in the
dictionary.

```python
from openadapt_telemetry import capture_usage_event

capture_usage_event("demo_recorded", properties={"steps": 12}, package_name="openadapt-capture")
```

`True` means the event entered a local queue. `False` means the SDK skipped
it. A daemon thread sends batches of up to 50 to PostHog with a network
timeout of at most three seconds. The process waits up to two seconds at
normal exit. A full queue, a network error, or a forced exit can lose events.

## Turn it off

For a persistent opt-out, add this setting to `~/.openadapt/config.toml`.

```toml
[privacy]
usage_stats = "off"
```

The SDK checks these rules in order before sending. The first match wins.

| Priority | Rule | Result |
| --- | --- | --- |
| 1 | A [machine policy](docs/COMPLIANCE.md#opt-outs) sets `usage_stats = "off"` | Off |
| 2 | `DO_NOT_TRACK=1`, `OPENADAPT_TELEMETRY=0`, or `OPENADAPT_TELEMETRY_ENABLED=false` | Off |
| 3 | `OPENADAPT_TELEMETRY=1` or `OPENADAPT_TELEMETRY_ENABLED=true` | On |
| 4 | The nearest `pyproject.toml` at or above the working directory sets `telemetry = false` under `[tool.openadapt]` | Off |
| 5 | `~/.openadapt/config.toml` sets the opt-out above or `~/.config/openadapt/telemetry.json` sets `"enabled": false` | Off |
| 6 | The process runs in CI without `OPENADAPT_TELEMETRY_IN_CI=1` | Off |
| 7 | No rule matches | On |

The switches in rules 2 and 3 accept `1`, `true`, `yes`, or `on` and `0`,
`false`, `no`, or `off`, in any case. The CI override requires `1`.
The JSON file also lets you disable
`feature_usage`, `error_tracking`, or `performance_tracking` separately.

## Check the setting and inspect events

```python
from openadapt_telemetry import inspect_recent_events, telemetry_status

enabled, source = telemetry_status()
print(enabled, source)
for event in inspect_recent_events(limit=10):
    print(event)
```

Both calls work offline and leave the install ID alone. The SDK keeps the
last 20 PostHog events in `~/.openadapt/telemetry_recent.jsonl` without the
project key. The file includes install and session IDs for usage events.
Call `delete_install_id()` to reset the local ID. Delete the history file
separately to clear those copies.

CLI authors can call `maybe_show_first_run_notice(quiet=quiet)` after parsing
options. The notice appears once on interactive stderr when usage counts
are on. Skip the call for JSON output and `openadapt telemetry` commands.

## What leaves the device

- **PostHog** receives fixed event names, categories, booleans, bounded
  measurements, and environment details. The SDK asks PostHog to skip
  person profiles and IP geolocation.
- **GlitchTip or Sentry** receives error classes, fixed message labels, and
  sampled timings only after you configure a DSN. The outgoing transport
  drops message text, stack frames, URLs, request data, logs, and attachments.
- **Both** receive a random install ID from `~/.openadapt/telemetry_id`, a
  random process session ID, install age in days, and a first-run flag.
  Automation failure signals use a separate request and a failure signature
  without these identifiers.

Screenshots, keystrokes, file paths, window titles, email addresses, IP
addresses, and free text have no fields in the outgoing event schema.
The receiving server can still see the source IP of a network connection.
Install IDs let the receiver link events from the same installation.
See the [data handling reference](docs/COMPLIANCE.md) for how the filters work.

## Report errors

Set the DSN from your GlitchTip or Sentry project settings.

```bash
export OPENADAPT_TELEMETRY_DSN="https://<key>@app.glitchtip.com/<project-id>"
```

```python
from openadapt_telemetry import get_telemetry

telemetry = get_telemetry()
telemetry.initialize(package_name="openadapt-cli", package_version="0.1.0")

try:
    raise ValueError("alice@example.org")
except ValueError as exc:
    telemetry.capture_exception(exc)
```

GlitchTip receives `ValueError: [REDACTED]`. The transport replaces the
entire exception message, including messages without a recognizable email
address. Without a DSN, `initialize()` returns `False` and skips error reporting.

You can inspect the property filter locally.

```python
>>> from openadapt_telemetry import sanitize_properties
>>> sanitize_properties({"steps": 12, "source": "/home/alice/notes.txt"})
{'steps': 12}
```

## Decorators and spans

```python
from openadapt_telemetry import TelemetrySpan, track_errors, track_feature, track_performance

@track_errors()  # report exceptions, then re-raise
def process(data): ...

@track_performance("indexing.build")  # send a timed transaction (1% by default)
def build_index(vectors): ...

@track_feature("retrieval.add_demo")  # send a message event on each call
def add_demo(demo_id): ...

with TelemetrySpan("indexing", "load_vectors") as span:  # a timed step
    span.set_data("count", 1000)
```

These send to the same GlitchTip or Sentry project as error reports, and do
nothing until `initialize()` succeeds. A `TelemetrySpan` is sent as a step of
the `track_performance` transaction it runs in. Outside one, it sends nothing.

## Configuration

Environment variables override the JSON settings for the DSN, environment,
and sample rates. For collection settings, see [Turn it off](#turn-it-off).

| Variable | Default | Effect |
|----------|---------|--------|
| `DO_NOT_TRACK` | unset | `1`, `true`, `yes` or `on` turns off all telemetry |
| `OPENADAPT_TELEMETRY`, `OPENADAPT_TELEMETRY_ENABLED` | unset | Override project and user settings |
| `OPENADAPT_POLICY_TOML`, `OPENADAPT_CONFIG_TOML` | platform paths | Override the machine and user TOML paths for testing |
| `OPENADAPT_TELEMETRY_DSN` | none | GlitchTip or Sentry DSN for error reports |
| `OPENADAPT_TELEMETRY_ENVIRONMENT` | `production` | Environment name on error reports |
| `OPENADAPT_TELEMETRY_SAMPLE_RATE` | `1.0` | Share of errors sent (0.0 to 1.0) |
| `OPENADAPT_TELEMETRY_TRACES_SAMPLE_RATE` | `0.01` | Share of performance transactions sent |
| `OPENADAPT_TELEMETRY_IN_CI` | `0` | Set to `1` to skip the CI rule |
| `OPENADAPT_POSTHOG_PROJECT_API_KEY`, `OPENADAPT_POSTHOG_KEY` | OpenAdapt's project | PostHog project token (`phc_...`). The first variable takes priority. |
| `OPENADAPT_POSTHOG_HOST` | `https://us.i.posthog.com` | PostHog ingestion host |
| `OPENADAPT_TELEMETRY_TIMEOUT_SECONDS` | `3.0` | Shorten the PostHog timeout in seconds |
| `OPENADAPT_INTERNAL`, `OPENADAPT_DEV` | `false` | Tag error reports as internal |
| `OPENADAPT_INTERNAL_FROM_GIT` | `false` | Tag error reports as internal when run from a git checkout |
| `OPENADAPT_TELEMETRY_ANON_SALT` | random, saved in the config file | Key for hashing user IDs passed to `set_user` (32 characters or more) |

For example, this JSON file enables usage and errors and disables timing reports.

```json
{
  "enabled": true,
  "internal": false,
  "dsn": "https://<key>@app.glitchtip.com/<project-id>",
  "environment": "production",
  "sample_rate": 1.0,
  "traces_sample_rate": 0.01,
  "performance_tracking": false
}
```

## Development

```bash
git clone https://github.com/OpenAdaptAI/openadapt-telemetry
cd openadapt-telemetry
pip install -e ".[dev]"
pytest
ruff check .
```

## License

MIT. See [LICENSE](https://github.com/OpenAdaptAI/openadapt-telemetry/blob/main/LICENSE).
