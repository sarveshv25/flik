"""Pure-Python Apple usbmuxd client for connecting to an iPad over USB on Windows.

Requires Apple Mobile Device Support (installed automatically with Apple Devices,
iTunes, or Sideloadly on Windows), which runs usbmuxd on 127.0.0.1:27015.
"""

from __future__ import annotations

import plistlib
import socket
import struct
from dataclasses import dataclass

USBMUX_HOST = "127.0.0.1"
USBMUX_PORT = 27015
_HEADER_STRUCT = struct.Struct("<IIII")
_PROTO_PLIST = 1
_MSG_PLIST = 8


@dataclass(frozen=True)
class UsbIosDevice:
    device_id: int
    serial: str
    connection_type: str


class UsbmuxError(Exception):
    """Raised when usbmuxd is unavailable or rejects a USB connection."""


def _send_plist(sock: socket.socket, payload: dict, tag: int) -> None:
    body = plistlib.dumps(payload)
    header = _HEADER_STRUCT.pack(_HEADER_STRUCT.size + len(body), _PROTO_PLIST, _MSG_PLIST, tag)
    sock.sendall(header + body)


def _recv_exact(sock: socket.socket, size: int) -> bytes:
    buf = bytearray()
    while len(buf) < size:
        chunk = sock.recv(size - len(buf))
        if not chunk:
            raise UsbmuxError("usbmuxd closed the connection unexpectedly")
        buf.extend(chunk)
    return bytes(buf)


def _recv_plist(sock: socket.socket) -> tuple[dict, int]:
    header = _recv_exact(sock, _HEADER_STRUCT.size)
    total_len, _version, msg_type, tag = _HEADER_STRUCT.unpack(header)
    body_len = total_len - _HEADER_STRUCT.size
    body = _recv_exact(sock, body_len) if body_len > 0 else b""
    if msg_type != _MSG_PLIST:
        raise UsbmuxError(f"Unexpected usbmux message type: {msg_type}")
    return plistlib.loads(body), tag


def _open_usbmux_socket(timeout: float = 4.0) -> socket.socket:
    try:
        sock = socket.create_connection((USBMUX_HOST, USBMUX_PORT), timeout=timeout)
        sock.settimeout(timeout)
        return sock
    except OSError as exc:
        raise UsbmuxError(
            "Apple Mobile Device Service (usbmuxd) is not running on 127.0.0.1:27015. "
            "Install Apple Devices / iTunes (or Sideloadly) on Windows and plug in your iPad."
        ) from exc


def list_usb_ios_devices() -> list[UsbIosDevice]:
    """Return iOS/iPadOS devices currently connected over USB."""
    with _open_usbmux_socket() as sock:
        _send_plist(
            sock,
            {
                "MessageType": "ListDevices",
                "ClientVersionString": "flik-pc",
                "ProgName": "flik-pc",
                "kLibUSBMuxVersion": 3,
            },
            tag=1,
        )
        resp, _ = _recv_plist(sock)

    devices: list[UsbIosDevice] = []
    for entry in resp.get("DeviceList", []):
        props = entry.get("Properties", {})
        if props.get("ConnectionType") != "USB":
            continue
        devices.append(
            UsbIosDevice(
                device_id=int(entry["DeviceID"]),
                serial=str(props.get("SerialNumber", "unknown")),
                connection_type="USB",
            )
        )
    return devices


def connect_ipad_over_usb(port: int) -> tuple[socket.socket, UsbIosDevice]:
    """Open a raw TCP tunnel socket to `port` on the first USB-connected iPad."""
    devices = list_usb_ios_devices()
    if not devices:
        raise UsbmuxError(
            "No iPad/iPhone detected over USB. Plug in your iPad with a data cable "
            "and tap 'Trust' on the iPad if prompted."
        )

    device = devices[0]
    sock = _open_usbmux_socket(timeout=5.0)
    try:
        _send_plist(
            sock,
            {
                "MessageType": "Connect",
                "ClientVersionString": "flik-pc",
                "ProgName": "flik-pc",
                "kLibUSBMuxVersion": 3,
                "DeviceID": device.device_id,
                "PortNumber": socket.htons(port),
            },
            tag=2,
        )
        resp, _ = _recv_plist(sock)
        result = int(resp.get("Number", -1))
        if result != 0:
            if result == 3:
                raise UsbmuxError(
                    f"iPad ({device.serial}) found over USB, but Flik is not listening on port {port}. "
                    "Open Flik on your iPad and tap 'Listen (USB)' first."
                )
            raise UsbmuxError(f"usbmuxd Connect failed with error code {result}")
        sock.settimeout(None)
        return sock, device
    except Exception:
        sock.close()
        raise
