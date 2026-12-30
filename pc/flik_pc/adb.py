"""ADB helper for setting up USB tunneling via `adb reverse`."""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass


@dataclass(frozen=True)
class AdbDevice:
    serial: str
    state: str
    detail: str


def find_adb() -> str | None:
    """Return path to adb executable, or None if not found."""
    return shutil.which("adb")


def list_devices(adb_path: str) -> list[AdbDevice]:
    """Return connected Android devices from `adb devices -l`."""
    proc = subprocess.run(
        [adb_path, "devices", "-l"],
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
    )
    devices: list[AdbDevice] = []
    for line in proc.stdout.splitlines()[1:]:
        line = line.strip()
        if not line:
            continue
        parts = line.split(None, 2)
        if len(parts) >= 2:
            serial, state = parts[0], parts[1]
            detail = parts[2] if len(parts) > 2 else ""
            devices.append(AdbDevice(serial=serial, state=state, detail=detail))
    return devices


def setup_usb_reverse(port: int) -> tuple[bool, str]:
    """Run `adb reverse tcp:<port> tcp:<port>` and return (ok, human_message)."""
    adb_path = find_adb()
    if not adb_path:
        return (
            False,
            "ADB not found on PATH. Install Android Platform Tools or run "
            f"`adb reverse tcp:{port} tcp:{port}` manually.",
        )

    try:
        devices = list_devices(adb_path)
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"Failed to run `adb devices`: {exc}"

    if not devices:
        return (
            False,
            "No Android device detected over USB. Connect your phone/tablet, "
            "enable Developer Options -> USB Debugging, and accept the RSA prompt.",
        )

    unauthorized = [d for d in devices if d.state == "unauthorized"]
    ready = [d for d in devices if d.state == "device"]

    if not ready and unauthorized:
        return (
            False,
            f"Device {unauthorized[0].serial} is unauthorized. Unlock your Android "
            "screen and tap 'Allow USB debugging'.",
        )

    if not ready:
        states = ", ".join(f"{d.serial}({d.state})" for d in devices)
        return False, f"No ready Android device found ({states})."

    target = ready[0]
    proc = subprocess.run(
        [adb_path, "-s", target.serial, "reverse", f"tcp:{port}", f"tcp:{port}"],
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
    )
    if proc.returncode != 0:
        err = proc.stderr.strip() or proc.stdout.strip() or "unknown adb error"
        return False, f"adb reverse failed on {target.serial}: {err}"

    return (
        True,
        f"USB tunnel ready on {target.serial} (adb reverse tcp:{port} tcp:{port}).",
    )
