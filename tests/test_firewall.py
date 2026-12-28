"""A value must have a defined meaning in its field, even if it looks harmless."""

import math

import pytest

from openadapt_telemetry import (
    bucket_count,
    bucket_duration_sec,
    bucket_size_mb,
    classify_app_category,
    sanitize_properties,
)


@pytest.mark.parametrize(
    "category,apps",
    [
        ("spreadsheet", ["EXCEL.EXE", "Microsoft Excel", "Google Sheets - Chrome", "Numbers"]),
        ("browser", ["Google Chrome", "msedge.exe", "Firefox", "Safari", "Brave Browser"]),
        ("ide", ["Code.exe", "Visual Studio Code", "PyCharm", "IntelliJ IDEA"]),
        ("document", ["Microsoft Word", "WINWORD.EXE", "Google Docs", "Pages"]),
        ("design", ["Adobe Photoshop", "Figma", "Illustrator", "Sketch"]),
        ("erp_crm", ["Salesforce", "SAP GUI", "Dynamics 365", "Oracle NetSuite"]),
        ("terminal", ["iTerm2", "Terminal.app", "PowerShell", "cmd.exe", "Windows Terminal"]),
        ("communication", ["Slack", "Microsoft Teams", "Outlook", "Zoom.us"]),
        ("database", ["DBeaver", "MySQL Workbench", "DataGrip", "pgAdmin4"]),
        ("file_manager", ["Finder", "File Explorer", "explorer.exe", "Nautilus"]),
        ("other", ["Patient record", "Jane Doe", "", None, 123, "alice@example.invalid"]),
    ],
)
def test_classification(category, apps):
    for name in apps:
        assert classify_app_category(name) == category
    assert classify_app_category(category) == category


@pytest.mark.parametrize(
    "bad",
    [
        "/Users/alice/private.json",
        "/home/lee/log",
        r"C:\Users\alice\photo.png",
        r"\\server\private",
        "~/secret",
        "data.csv",
        "alice@example.org",
        "https://example.org?mrn=123",
        "https://example.org/patients/12",
        "192.168.1.100",
        "::1",
        "2001:db8::1",
        "123-45-6789",
        "MRN 123456",
        "555-123-4567",
        "+1 (202) 555-0111",
        "sk-abc",
        "Bearer my.token",
        "a" * 129,
        "Alice",
        "secret_label",
        "Jane has a follow-up",
        "screenshot",
        "keystrokes",
        "window_title",
    ],
)
def test_forbidden_keys_and_values(bad):
    assert sanitize_properties(
        {
            "command": bad,
            "error_class": bad,
            "flag_names": [bad, "--json=" + bad],
            "duration_ms": bad,
            "mode": bad,
            "view": bad,
            bad: 1,
            "count": 3,
        }
    ) == {"count": 3, "flag_names": ["--json"]}


def test_reject_opaque_objects_containers_and_invalid_numbers():
    class NoString:
        def __str__(self):
            raise AssertionError("Do not stringify content")

    assert sanitize_properties(
        {
            "screenshot": b"png",
            "count": True,
            "steps": -1,
            "action_count": 123456789,
            "duration_sec": math.nan,
            "latency_ms": math.inf,
            "duration_ms": -1,
            "step_count": 1.23,
            "drop_frame_pct": 100.01,
            "exit_code": 1234567890,
            "entrypoint": {"text": "abc"},
            "command": NoString(),
            "view": ["settings"],
            "reopen_checked": "True",
            "success": False,
            "privacy_scrub_enabled": True,
            "click_count": 0,
            "redaction_count": 1,
            "status": "ok",
        }
    ) == {
        "success": False,
        "privacy_scrub_enabled": True,
        "click_count": 0,
        "redaction_count": 1,
        "status": "ok",
    }
    assert sanitize_properties(None) == {}


def test_buckets_are_half_open_and_invalid_numbers_have_no_value():
    assert [bucket_duration_sec(n) for n in (0, 1, 9.99, 10, 60, 300, 1800)] == [
        "<1",
        "1-9",
        "1-9",
        "10-59",
        "60-299",
        "300-1799",
        "1800+",
    ]
    assert [bucket_count(n) for n in (0, 1, 10, 100, 1000)] == [
        "0",
        "1-9",
        "10-99",
        "100-999",
        "1000+",
    ]
    assert [bucket_size_mb(n) for n in (0.5, 1, 10, 100, 1000)] == [
        "<1",
        "1-9",
        "10-99",
        "100-999",
        "1000+",
    ]
    for bucket in (bucket_duration_sec, bucket_size_mb, bucket_count):
        for value in (-1, True, math.inf, math.nan, "private", None):
            assert bucket(value) == "unknown"
