"""FFmpeg H.264 test-pattern encoder for Milestone 1.

Supports NVENC, Quick Sync (QSV), AMF, and libx264 fallback with zero B-frames
and a 1-second keyframe interval.
"""

from __future__ import annotations

import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import Callable

from .h264 import AccessUnit, AnnexBParser

ENCODER_PRIORITY = ("h264_nvenc", "h264_qsv", "h264_amf", "libx264")
ENCODER_ALIASES = {
    "auto": "auto",
    "nvenc": "h264_nvenc",
    "h264_nvenc": "h264_nvenc",
    "qsv": "h264_qsv",
    "h264_qsv": "h264_qsv",
    "amf": "h264_amf",
    "h264_amf": "h264_amf",
    "x264": "libx264",
    "libx264": "libx264",
}


@dataclass(frozen=True)
class StreamProfile:
    width: int = 1280
    height: int = 720
    fps: int = 60
    bitrate_kbps: int = 4000
    encoder: str = "auto"


def find_ffmpeg() -> str | None:
    """Return path to ffmpeg executable, or None if not found."""
    return shutil.which("ffmpeg")


def list_available_encoders(ffmpeg_path: str) -> set[str]:
    """Query FFmpeg for supported H.264 encoders."""
    try:
        proc = subprocess.run(
            [ffmpeg_path, "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except OSError:
        return set()

    found: set[str] = set()
    output = proc.stdout + "\n" + proc.stderr
    for enc in ENCODER_PRIORITY:
        if enc in output:
            found.add(enc)
    return found


def _build_encoder_args(encoder: str, profile: StreamProfile) -> list[str]:
    gop = max(1, profile.fps)  # Keyframe every 1 second
    bitrate = f"{profile.bitrate_kbps}k"
    bufsize = f"{max(500, profile.bitrate_kbps // 2)}k"

    if encoder == "h264_nvenc":
        return [
            "-c:v", "h264_nvenc",
            "-preset", "p1",
            "-tune", "ll",
            "-zerolatency", "1",
            "-bf", "0",
            "-g", str(gop),
            "-b:v", bitrate,
            "-maxrate", bitrate,
            "-bufsize", bufsize,
        ]
    if encoder == "h264_qsv":
        return [
            "-c:v", "h264_qsv",
            "-preset", "veryfast",
            "-look_ahead", "0",
            "-bf", "0",
            "-g", str(gop),
            "-b:v", bitrate,
            "-maxrate", bitrate,
            "-bufsize", bufsize,
        ]
    if encoder == "h264_amf":
        return [
            "-c:v", "h264_amf",
            "-usage", "ultralowlatency",
            "-quality", "speed",
            "-bf", "0",
            "-g", str(gop),
            "-b:v", bitrate,
            "-maxrate", bitrate,
            "-bufsize", bufsize,
        ]
    # Software fallback: libx264
    return [
        "-c:v", "libx264",
        "-preset", "ultrafast",
        "-tune", "zerolatency",
        "-profile:v", "baseline",
        "-bf", "0",
        "-g", str(gop),
        "-keyint_min", str(gop),
        "-sc_threshold", "0",
        "-b:v", bitrate,
        "-maxrate", bitrate,
        "-bufsize", bufsize,
        "-x264-params", "repeat-headers=1:aud=1:sliced-threads=0",
    ]


def build_test_pattern_cmd(
    ffmpeg_path: str,
    encoder: str,
    profile: StreamProfile,
) -> list[str]:
    """Build the FFmpeg command that outputs an H.264 Annex-B test pattern."""
    lavfi_src = f"testsrc2=size={profile.width}x{profile.height}:rate={profile.fps}"
    return [
        ffmpeg_path,
        "-hide_banner",
        "-loglevel", "error",
        "-re",
        "-f", "lavfi",
        "-i", lavfi_src,
        "-pix_fmt", "yuv420p",
        *_build_encoder_args(encoder, profile),
        "-f", "h264",
        "pipe:1",
    ]


class TestPatternEncoder:
    """Runs FFmpeg in a background thread and emits H.264 Access Units."""

    def __init__(
        self,
        profile: StreamProfile,
        on_frame: Callable[[AccessUnit, int], None],
        on_status: Callable[[str], None] | None = None,
    ) -> None:
        self.profile = profile
        self._on_frame = on_frame
        self._on_status = on_status or (lambda _msg: None)
        self._stop_event = threading.Event()
        self._proc: subprocess.Popen[bytes] | None = None
        self._thread: threading.Thread | None = None
        self.active_encoder: str = ""

    def start(self) -> str:
        """Start FFmpeg and return the active encoder name."""
        ffmpeg_path = find_ffmpeg()
        if not ffmpeg_path:
            raise RuntimeError(
                "FFmpeg not found on PATH. Install FFmpeg first (see README.md)."
            )

        requested = ENCODER_ALIASES.get(self.profile.encoder.lower())
        if not requested:
            raise ValueError(f"Unknown encoder option: {self.profile.encoder}")

        available = list_available_encoders(ffmpeg_path)
        if requested == "auto":
            candidates = [e for e in ENCODER_PRIORITY if e in available] or ["libx264"]
        else:
            candidates = [requested]

        last_err = ""
        for enc in candidates:
            cmd = build_test_pattern_cmd(ffmpeg_path, enc, self.profile)
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                bufsize=0,
            )
            # Wait briefly to verify hardware encoder didn't fail on init
            time.sleep(0.25)
            if proc.poll() is not None:
                err_text = (proc.stderr.read() if proc.stderr else b"").decode(
                    "utf-8", errors="replace"
                ).strip()
                last_err = f"{enc} failed: {err_text or f'exit {proc.returncode}'}"
                self._on_status(f"[encoder] {last_err}; trying next fallback...")
                continue

            self._proc = proc
            self.active_encoder = enc
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._read_loop,
                name="flik-ffmpeg-reader",
                daemon=True,
            )
            self._thread.start()
            return enc

        raise RuntimeError(f"Could not start any H.264 encoder. Last error: {last_err}")

    def stop(self) -> None:
        """Stop FFmpeg and wait for reader thread exit."""
        self._stop_event.set()
        proc = self._proc
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                proc.kill()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._proc = None

    def _read_loop(self) -> None:
        proc = self._proc
        if proc is None or proc.stdout is None:
            return
        parser = AnnexBParser()
        try:
            while not self._stop_event.is_set():
                chunk = proc.stdout.read(32768)
                if not chunk:
                    break
                now_us = time.monotonic_ns() // 1000
                for au in parser.feed(chunk):
                    self._on_frame(au, now_us)
            for tail in parser.flush():
                if not self._stop_event.is_set():
                    self._on_frame(tail, time.monotonic_ns() // 1000)
        finally:
            if not self._stop_event.is_set() and proc.poll() not in (None, 0):
                err = (proc.stderr.read() if proc.stderr else b"").decode(
                    "utf-8", errors="replace"
                ).strip()
                if err:
                    self._on_status(f"[encoder] FFmpeg exited: {err}")
