"""CLI entrypoint for Flik PC (Milestone 1: Test pattern over USB / Wi-Fi)."""

from __future__ import annotations

import argparse
import signal
import sys

from .adb import setup_usb_reverse
from .encoder import StreamProfile
from .protocol import DEFAULT_PORT
from .server import FlikServer


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="flik-pc",
        description="Flik PC host (Milestone 1: H.264 test pattern for iPad & Android).",
    )
    parser.add_argument("--width", type=int, default=1280, help="Video width (default: 1280)")
    parser.add_argument("--height", type=int, default=720, help="Video height (default: 720)")
    parser.add_argument("--fps", type=int, default=60, choices=(30, 60), help="Target FPS (30 or 60)")
    parser.add_argument("--bitrate", type=int, default=4000, help="Target bitrate in kbps (default: 4000)")
    parser.add_argument(
        "--encoder",
        default="auto",
        choices=("auto", "nvenc", "qsv", "amf", "libx264"),
        help="H.264 encoder preference (default: auto)",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Bind address (default: 127.0.0.1 wired/local-only; use --wifi or 0.0.0.0 for offline LAN)",
    )
    parser.add_argument(
        "--wifi",
        action="store_true",
        help="Also listen on local Wi-Fi/hotspot interfaces (0.0.0.0) without internet",
    )
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"TCP port (default: {DEFAULT_PORT})")
    parser.add_argument(
        "--no-adb",
        action="store_true",
        help="Skip running Android `adb reverse` check on startup",
    )
    parser.add_argument(
        "--no-ipad-usb",
        action="store_true",
        help="Disable automatic iPad USB (usbmuxd) polling",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    print("=== Flik PC Host (Milestone 1: Test Pattern) ===")
    if not args.no_adb:
        ok, msg = setup_usb_reverse(args.port)
        if ok:
            print(f"[android-adb] {msg}")

    profile = StreamProfile(
        width=args.width,
        height=args.height,
        fps=args.fps,
        bitrate_kbps=args.bitrate,
        encoder=args.encoder,
    )
    bind_host = "0.0.0.0" if args.wifi else args.host
    server = FlikServer(
        host=bind_host,
        port=args.port,
        profile=profile,
        enable_ipad_usb=not args.no_ipad_usb,
    )

    def _handle_sig(_signum: int, _frame: object) -> None:
        print("\n[server] Shutting down...")
        server.stop()

    signal.signal(signal.SIGINT, _handle_sig)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _handle_sig)

    try:
        server.serve_forever()
    except RuntimeError as exc:
        print(f"[error] {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
