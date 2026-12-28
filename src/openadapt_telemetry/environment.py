"""Coarse local environment detection. Never return host names or device identifiers."""

from __future__ import annotations

import os
import platform
import re
import sys
import time
from functools import lru_cache
from importlib import metadata
from pathlib import Path
from typing import Any, get_args

from ._schema import Surface
from .config import _load_config_file

SURFACES = get_args(Surface)
PACKAGE_SURFACES = {
    **{"openadapt-" + s.replace("_", "-"): s for s in SURFACES},
    "openadapt": "other",
    "openadapt-telemetry": "other",
    "openadapt-capture": "recorder",
    "openadapt-wrap": "wrap_sdk",
    "openadapt-replay": "flow",
    "openadapt-workflows": "flow",
    "openadapt-retrieval": "ml",
    "openadapt-agent": "ml",
}
# Exclude local build labels, IPv4 addresses, and arbitrary numeric strings.
_VERSION = re.compile(r"[0-9]{1,3}(?:\.[0-9]{1,3}){1,2}(?:(?:a|b|rc|\.dev|\.post)[0-9]{1,3})?")


def safe_version(value: object) -> str:
    return value if type(value) is str and _VERSION.fullmatch(value) else "unknown"


def _gpu(system: str, arch: str) -> tuple[bool, str]:
    """Use OS hints without launching a driver, subprocess, or ML framework."""
    if system == "darwin" and arch == "arm64":
        return True, "apple"
    if Path("/dev/nvidiactl").exists():
        return True, "nvidia"
    if Path("/dev/kfd").exists():
        return True, "amd"
    vendors = {"0x10de": "nvidia", "0x1002": "amd", "0x8086": "intel"}
    try:
        for device in Path("/sys/class/drm").glob("card[0-9]*/device/vendor"):
            vendor = device.read_text().strip().lower()
            return True, vendors.get(vendor, "unknown")
    except OSError:
        pass
    if Path("/dev/dri").is_dir():
        return True, "unknown"
    return False, "none" if system == "linux" else "unknown"


def _install_method(dist: metadata.Distribution | None, system: str, container: bool) -> str:
    if os.getenv("APPIMAGE"):
        return "appimage"
    if getattr(sys, "frozen", False) or hasattr(sys, "_MEIPASS"):
        return {"windows": "msi", "darwin": "dmg"}.get(system, "unknown")
    if os.getenv("UV_TOOL_DIR") or "/archive-v" in sys.prefix.replace("\\", "/"):
        return "uvx"
    if os.getenv("UV") or os.getenv("UV_RUN_RECURSION_DEPTH"):
        return "uv"
    if container:
        return "docker"
    if dist:
        installer = (dist.read_text("INSTALLER") or "").strip()
        if installer in ("uv", "pip"):
            return installer
    if (Path(__file__).resolve().parents[2] / ".git").exists():
        return "source"
    return "unknown"


@lru_cache(maxsize=32)
def _distribution(package: str) -> metadata.Distribution | None:
    try:
        return metadata.distribution(package) if package != "other" else None
    except metadata.PackageNotFoundError:
        return None


def environment_properties(
    package_name: str, package_version: str | None = None, surface: Surface | None = None
) -> dict[str, Any]:
    """Create authoritative context without forwarding caller-supplied metadata."""
    from .client import is_ci_environment, is_internal_user

    package = package_name.lower().replace("_", "-") if type(package_name) is str else ""
    if package not in PACKAGE_SURFACES:
        package = "other"
    if type(surface) is not str or surface not in SURFACES:
        surface = PACKAGE_SURFACES.get(package, "other")
    dist = _distribution(package)
    version = safe_version(package_version or (dist.version if dist else None))
    system = platform.system().lower()
    if system not in ("linux", "darwin", "windows", "freebsd"):
        system = "other"
    arch = platform.machine().lower()
    if arch not in (
        "x86_64",
        "amd64",
        "arm64",
        "aarch64",
        "x86",
        "i386",
        "i686",
        "armv7l",
        "ppc64le",
    ):
        arch = "other"
    container = bool(
        os.getenv("container")
        or os.getenv("KUBERNETES_SERVICE_HOST")
        or Path("/.dockerenv").exists()
        or Path("/run/.containerenv").exists()
    )
    release = platform.release().split("-")[0]
    os_version = (
        release
        if system == "windows" and release in ("7", "8", "10", "11")
        else safe_version(release)
    )
    has_gpu, vendor = _gpu(system, arch)
    return {
        "surface": surface,
        "package": package,
        "package_version": version,
        "version": version,
        "python_version": safe_version(platform.python_version()),
        "os": system,
        "platform": system,
        "os_version": os_version,
        "arch": arch,
        "install_method": _install_method(dist, system, container),
        "is_ci": is_ci_environment(),
        "is_container": container,
        "is_internal": is_internal_user() or _load_config_file().get("internal") is True,
        "has_gpu": has_gpu,
        "gpu_vendor": vendor,
        "timestamp": int(time.time()),
    }
