# CHANGELOG


## v0.4.0 (2026-12-28)

### Chores

- Gitignore .private/ ([#8](https://github.com/OpenAdaptAI/openadapt-telemetry/pull/8),
  [`4e2c5b9`](https://github.com/OpenAdaptAI/openadapt-telemetry/commit/4e2c5b9bb1d0264467c7c949269c66000237b1b7))

`.private/` is the workspace-wide convention for material that must never be published. It was not
  ignored here, so a directory created inside this checkout was one stray `git add` from being
  committed. Ignore it mechanically rather than relying on that never happening.

Claude-Session: https://claude.ai/code/session_01NyCHrzA1psrKMFfroYbzaM

Co-authored-by: Claude Opus 5 <noreply@anthropic.com>

- Ignore every .env variant, not one at a time
  ([#10](https://github.com/OpenAdaptAI/openadapt-telemetry/pull/10),
  [`f585a0e`](https://github.com/OpenAdaptAI/openadapt-telemetry/commit/f585a0ebcf22f158f0ac431a8889bc7ce5ef06e4))

.gitignore did not cover .env.bak or .env.local. A .env.bak containing populated API keys was found
  in a local stash in another repo, untracked and one `git add -A` from being committed.

Use a glob and negate the committed .env.example template.

### Continuous Integration

- Pin pypa/gh-action-pypi-publish to a commit SHA
  ([#9](https://github.com/OpenAdaptAI/openadapt-telemetry/pull/9),
  [`d0570fc`](https://github.com/OpenAdaptAI/openadapt-telemetry/commit/d0570fc17a5fb63aa21d5fc71ac7cb6e195151f7))

This workflow referenced the publish action by the floating `release/v1` tag. Every other release
  pipeline in the org pins a full 40-character commit SHA, so this one could change behaviour with
  no commit in this repo -- including a change that breaks publishing.

That risk is concrete. v1.14.0 bundles twine 6.1.0 and packaging 25.0, which reject Metadata-Version
  2.5 -- the version current hatchling emits:

InvalidDistribution: Invalid distribution metadata:

'2.5' is not a valid metadata version

That pin broke the openadapt-evals 0.91.0 release. The tag, the version commit and the GitHub
  release all landed, then "Publish to PyPI" failed, leaving PyPI stale while every other artifact
  said the version shipped.

Pin v1.14.2 (twine 7.0.0 + packaging 26.2), the version already proven by live uploads of
  openadapt-privacy 1.0.3 and openadapt-types 0.10.1.

Co-authored-by: Claude Opus 5 <noreply@anthropic.com>

### Documentation

- Plain README, and fix the code where it didn't match
  ([#12](https://github.com/OpenAdaptAI/openadapt-telemetry/pull/12),
  [`19d16ef`](https://github.com/OpenAdaptAI/openadapt-telemetry/commit/19d16ef20f7540b5f3c60a0c50ef7e595edb4e24))

* chore: stop tracking compiled Python files

Twelve __pycache__/*.pyc files were committed, so they showed in the GitHub tree and changed on
  every local test run. Remove them from the index and ignore Python build and environment
  artifacts.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>

* fix: apply one opt-out rule to error reports and usage events

Error reports (Sentry/GlitchTip) and usage events (PostHog) each had their own opt-out check, and
  they disagreed:

- `[tool.openadapt] telemetry = false` in pyproject.toml stopped usage events but not error reports.
  - `"enabled": false` in ~/.config/openadapt/telemetry.json stopped error reports but not usage
  events. - DO_NOT_TRACK=yes or DO_NOT_TRACK=on stopped usage events but not error reports.

Both paths now call config.is_telemetry_allowed(), which applies DO_NOT_TRACK, then
  OPENADAPT_TELEMETRY_ENABLED, then pyproject.toml, then the config file. Usage events still stay
  off in CI unless OPENADAPT_TELEMETRY_IN_CI or OPENADAPT_TELEMETRY_ENABLED turns them on. An empty
  OPENADAPT_TELEMETRY_ENABLED now counts as unset on both paths.

Tests no longer read or write the real ~/.config/openadapt and ~/.openadapt files.

* fix: keep host names, arguments and local values out of error reports

The README says the package never sends names, file contents, text content or paths with user names.
  A real Sentry client pointed at a local sink showed four gaps:

- server_name carried the host name, which often contains the user's name (for example
  "alices-macbook"). - extra["sys.argv"] carried the full command line. - Stack frames carried local
  variable values and the source lines around each frame. Values were only pattern-scrubbed, so free
  text such as a patient note passed through. - Transactions from track_performance and
  TelemetrySpan skipped the privacy filter entirely, because only before_send was set.

The client now turns off include_local_variables and include_source_context, and the filter drops
  server_name, sys.argv, frame values and source lines on every event. The same filter runs as
  before_send_transaction and scrubs span descriptions, data and tags. A caller's
  before_send_transaction runs first, like before_send. data_collection, which would supersede
  send_default_pii in newer SDKs, is refused like send_default_pii.

scrub_string now also removes user names from home-directory paths, so a path inside an exception
  message is cleaned the same way as a frame path.

The filter also replaced trace_id with [REDACTED], because a 32-character hex ID matches the
  key-like pattern. That broke the link between errors and traces and put an invalid trace header on
  the envelope. Trace IDs and the sampling context are now kept.

tests/test_sentry_payload.py checks the payloads a real client builds, using an in-memory transport.

* fix: require sentry-sdk 2.15 and drop deprecated calls

pyproject.toml allowed sentry-sdk 2.0.0, but the code needs 2.15.0:

- track_errors calls sentry_sdk.get_current_scope(), added in 2.12.0. On older SDKs the decorator
  raised AttributeError in place of the caller's exception. - TelemetrySpan passes name= to
  start_span, accepted from 2.15.0. On older SDKs every span raised TypeError.

Raise the floor to 2.15.0 and run the tests against it in CI.

Also replace calls that newer SDKs or Python deprecate:

- push_scope() becomes new_scope(). - set_measurement() becomes set_data() for duration_ms. -
  send_default_pii is no longer passed to sentry_sdk.init. The SDK default is off, a caller still
  cannot override it, and a test checks should_send_default_pii() is False on a real client. -
  TelemetryEvent timestamps use datetime.now(timezone.utc) in place of datetime.utcnow().

The test suite now passes with DeprecationWarning treated as an error.

* fix: scrub usage-event property values, not only keys

capture_usage_event dropped properties whose key looked sensitive (password, token, email) but sent
  every value as given, so {"owner": "alice@example.com"} or a path under /Users/alice reached
  PostHog unchanged.

Property values now go through the same string scrubbing as error reports. A value that is fully
  redacted is dropped, as before; a value that is partly redacted, such as a path, is sent with the
  sensitive part replaced.

* fix: scrub log arguments and drop URL query strings in error reports

Once initialize() runs, the SDK's logging integration turns ERROR log records into events and keeps
  recent log lines and HTTP requests as breadcrumbs. Two parts of those reached the server
  unscrubbed:

- logentry.params, the arguments of a call such as logging.error("save failed for %s", path). The
  formatted message was scrubbed, but the raw arguments, including emails and home paths, were sent
  next to it. - The http.query and http.fragment fields of HTTP breadcrumbs, which often carry
  tokens or record IDs (for example ?token=...).

Log arguments are now scrubbed like other strings, whether the SDK gives them as a tuple or a list.
  Query strings and fragments are dropped from breadcrumbs, and query_string and cookies from
  request data. The URL path is kept.

* fix: honor "internal": true in the telemetry config file

The README's config file example listed "internal", and load_config read it, but the client tagged
  reports as internal only from environment variables and CI detection. Setting "internal": true in
  ~/.config/openadapt/telemetry.json did nothing.

The client now tags reports as internal when the config file says so, in addition to the existing
  signals.

* docs: lead the README with what the package does and a quick start

The README opened with a feature list, and its examples called placeholder functions
  (risky_operation, transform, save_demo) that don't exist. It now says on the first screen what the
  package sends, who it is for, and how to turn it off, then gives a quick start (install, set a
  DSN, report an exception) and a doctest that shows the filter without a DSN.

- "Turn it off" lists the four opt-outs and their precedence. The pyproject.toml opt-out, added in
  0.3.0, was missing from the README. - "What is sent" is one table for error reports and usage
  events: destination, trigger, contents and what is removed. It now mentions what the SDK collects
  on its own (log lines, HTTP request URLs, installed packages), which the old "What We Collect"
  table left out. - Limits are in one short section: pattern scrubbing misses names and free text,
  URL paths are kept, and servers see connection IPs. - The failure-signal example and its boundary
  statement, internal-usage tagging, and the full filter rules moved to docs/COMPLIANCE.md, linked
  once. - The GlitchTip query example is gone. docs/COMPLIANCE.md describes the internal and ci tag
  values instead.

tests/test_readme.py now runs the README's examples: the quick start against an in-memory Sentry
  transport (the received message must match the one the README quotes), the no-DSN case, the
  doctest, the usage event, the decorators, and the failure-signal example in docs/COMPLIANCE.md. It
  also fails if process terms such as "admitted" or "signed ledger" appear in the README. The
  in-memory transport moved to conftest.py so the payload tests share it.

CLAUDE.md's internal-usage list and package layout matched an older version of the code; both are
  updated. The PyPI summary is plainer.

* fix: read the pyproject.toml opt-out on Python 3.10

The `[tool.openadapt] telemetry = false` opt-out parses pyproject.toml with tomllib, which Python
  3.10 lacks, and falls back to tomli. tomli was not a dependency, so on Python 3.10 without it the
  opt-out was silently ignored: a fresh 3.10 install in a project that opted out still reported
  is_telemetry_allowed() as True.

Depend on tomli for Python versions before 3.11. The test suite didn't catch this because pytest
  itself pulls in tomli on 3.10, so the new test checks the declared dependency.

* docs: say which Sentry options a caller can override

include_local_variables and include_source_context are off by default, but a caller's initialize()
  kwargs can turn them on. The filter still removes local variables and source lines, so the doc now
  says that instead of implying the options themselves are locked.

* fix: send the package version as the release, not a git commit hash

initialize() didn't set a release, so the Sentry SDK filled it in with the output of `git rev-parse
  HEAD` in the current directory. A report from a process started inside any git checkout carried
  that repository's commit hash, which the README's list of what is sent doesn't include and which
  says nothing about the code that raised.

The release is now `<package_name>@<package_version>`. A caller can still pass release= to
  initialize().

* docs: match the README to what a fresh install sends

Running the README examples against a local HTTP server showed these gaps between the text and the
  code:

- The first screen told people who run OpenAdapt to read this page, but the launcher and engine
  don't depend on this package. It now addresses people whose OpenAdapt packages depend on it, and
  says how to check with pip show. - "Other Python projects can use it with their own DSN" left out
  that usage events go to OpenAdapt's PostHog project by default. - A TelemetrySpan outside a
  track_performance transaction sends nothing, and track_performance sends 1% of calls by default.
  track_feature sends a message event to GlitchTip on every call. - The usage-event example, run as
  a script, sends nothing because the process exits before the background thread posts the event. -
  Usage events carry the OS name, not its version. - Stack frames keep each file's full path apart
  from the user name, which the Limits section now says alongside URL paths.

It also defines DSN on first use, says "usage events" instead of "usage counts" in the README and
  package description, and drops the term "closed-schema". A new test runs the decorator example
  after initialize() and checks what it sends.

---------

Co-authored-by: Claude Opus 5.5 <noreply@anthropic.com>

- Show the PyPI badges in the README
  ([#11](https://github.com/OpenAdaptAI/openadapt-telemetry/pull/11),
  [`5a4fa67`](https://github.com/OpenAdaptAI/openadapt-telemetry/commit/5a4fa67bf4c0d8fe44befa00fd0d578f9b735fe3))

The README kept the PyPI version and downloads badges inside an HTML comment with a note to
  uncomment them once the package was published. The package has been on PyPI since 0.1.0, so the
  badges never showed and the note was out of date.

The badges now sit with the License and Python badges, and the note is gone. A new test,
  tests/test_readme.py, fails if the note comes back or if either PyPI badge ends up inside an HTML
  comment.

Ledger: B253

Co-authored-by: Claude Opus 5.5 <noreply@anthropic.com>

### Features

- Unified default-on zero-PHI product telemetry SDK with local payload inspector
  ([#13](https://github.com/OpenAdaptAI/openadapt-telemetry/pull/13),
  [`7ad44cd`](https://github.com/OpenAdaptAI/openadapt-telemetry/commit/7ad44cd2bae40c7dbd7a1e54d23f5837b15a05eb))

* feat: unify OpenAdapt telemetry with closed event schemas and bounded delivery

Add typed usage helpers, anonymous cohorts and a shared environment vocabulary. Filter Sentry
  envelopes after SDK processing and isolate aggregate failure signals from install IDs. Document
  the wire formats and exercise shutdown, opt-outs and privacy at both transports.

* feat: unify default-on telemetry policy and expose recent PostHog events

Apply machine, environment, project, user, and CI rules at capture and delivery. Preserve both
  install ID formats and clear the migration source on reset.

Add the one-time CLI notice and a private 20-event history without the PostHog key. Cover policy
  precedence, concurrent writes, and ID reuse in tests and document the public helpers.

* feat: auto-disable default telemetry in workstation-runner and headless-daemon modes


## v0.3.1 (2026-07-27)

### Bug Fixes

- Disable PostHog GeoIP enrichment ([#7](https://github.com/OpenAdaptAI/openadapt-telemetry/pull/7),
  [`da7a858`](https://github.com/OpenAdaptAI/openadapt-telemetry/commit/da7a858cbf018c75f0630eb1ec0b682e8aaca0d5))


## v0.3.0 (2026-03-29)

### Features

- Disable telemetry via pyproject.toml [tool.openadapt]
  ([#5](https://github.com/OpenAdaptAI/openadapt-telemetry/pull/5),
  [`a4ffd34`](https://github.com/OpenAdaptAI/openadapt-telemetry/commit/a4ffd34265d78edbf29effb051dbdf1537c23b15))

Enterprises can commit one file to disable telemetry for all devs:

[tool.openadapt] telemetry = false

Walks up from cwd to find nearest pyproject.toml. Uses tomllib (stdlib 3.11+) or tomli fallback.
  Only checks the first pyproject.toml found (nearest to cwd).

Priority: DO_NOT_TRACK > OPENADAPT_TELEMETRY_ENABLED > pyproject.toml > CI detection.

Co-authored-by: Claude Opus 4.6 (1M context) <noreply@anthropic.com>


## v0.2.0 (2026-03-17)


## v0.1.0 (2026-03-05)

### Bug Fixes

- Add README badges for license and Python version
  ([`afb480b`](https://github.com/OpenAdaptAI/openadapt-telemetry/commit/afb480b9f71dc488c875da87bdab54b99451f109))

Add standard badges for license and Python version. PyPI badges are commented out until the package
  is published.

Co-Authored-By: Claude Sonnet 4.5 <noreply@anthropic.com>

- Add README badges for license and Python version
  ([#1](https://github.com/OpenAdaptAI/openadapt-telemetry/pull/1),
  [`5e867d5`](https://github.com/OpenAdaptAI/openadapt-telemetry/commit/5e867d5644028cb97762a0ce53a830d8c0cd96ac))

Add standard badges for license and Python version. PyPI badges are commented out until the package
  is published.

Co-authored-by: Claude Sonnet 4.5 <noreply@anthropic.com>

- Avoid misclassifying non-binary users as internal
  ([`7d64d77`](https://github.com/OpenAdaptAI/openadapt-telemetry/commit/7d64d77423a970c12be06a79ec157a2ab2e6e145))

- Enforce do-not-track precedence and avoid rehashing anon IDs
  ([`6dce201`](https://github.com/OpenAdaptAI/openadapt-telemetry/commit/6dce201e2f1cd2be05606ef1fc71d22c1cead16c))

- Enforce privacy filter precedence for sentry init overrides
  ([`a8f2a57`](https://github.com/OpenAdaptAI/openadapt-telemetry/commit/a8f2a57e1f0287154d98c1cd4c2d7cd00d55e4ac))

- Guard non-dict telemetry config payloads
  ([`8e9a3e1`](https://github.com/OpenAdaptAI/openadapt-telemetry/commit/8e9a3e10d3d9eca92dfbfaef8570c66226e5f0cf))

- Guard request shape and enforce tag cap semantics
  ([`5620452`](https://github.com/OpenAdaptAI/openadapt-telemetry/commit/5620452cfc56336042b3c74d3dc4e52cf2ae0318))

- Harden anon id validation and preserve safe custom tags
  ([`a8c752d`](https://github.com/OpenAdaptAI/openadapt-telemetry/commit/a8c752dba04ff3dc550d7998d990d47f2e9bb785))

- Scrub request header variants and dedupe salt warnings
  ([`2c0b007`](https://github.com/OpenAdaptAI/openadapt-telemetry/commit/2c0b0072882227184ed12108da102e70f074f94f))

- **ci**: Correct semantic-release version targets
  ([`c51d7c0`](https://github.com/OpenAdaptAI/openadapt-telemetry/commit/c51d7c0c5a1d502b8f910d78273963812b3bf759))

### Chores

- Fix existing ruff violations in decorators
  ([`216f6d0`](https://github.com/OpenAdaptAI/openadapt-telemetry/commit/216f6d09337149b2aeec5c50b1e29ff4a940c05c))

### Code Style

- Clear legacy ruff violations
  ([`70afe50`](https://github.com/OpenAdaptAI/openadapt-telemetry/commit/70afe507194d8f0dacd30a77b7145ae090c7a317))

### Continuous Integration

- Scope telemetry tests to PostHog additions
  ([`22663de`](https://github.com/OpenAdaptAI/openadapt-telemetry/commit/22663de436cd4284323d2eaba0ca52c8f8ba99f9))

### Features

- Add PostHog usage events and release automation
  ([`7a204a4`](https://github.com/OpenAdaptAI/openadapt-telemetry/commit/7a204a4a3c264ff1d3d8e448e8cf115fd4ac622f))

- Harden telemetry privacy filters and anon ID policy
  ([`2d9dfa6`](https://github.com/OpenAdaptAI/openadapt-telemetry/commit/2d9dfa64253219a640f100a28111879f281fd31a))

- Make telemetry opt-out and enforce anonymized user IDs
  ([`278e091`](https://github.com/OpenAdaptAI/openadapt-telemetry/commit/278e091b480190b4201e5faed3bca13f6faf11cd))
