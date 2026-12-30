"""Flik PC streaming server (Milestone 1: Test pattern over USB & Wi-Fi)."""

from __future__ import annotations

import collections
import platform
import socket
import threading
import time
from typing import Deque

from .encoder import StreamProfile, TestPatternEncoder
from .h264 import AccessUnit
from .protocol import (
    DEFAULT_PORT,
    MsgType,
    ProtocolError,
    decode_hello,
    decode_ping,
    encode_error,
    encode_hello_ack,
    encode_pong,
    encode_video_config,
    encode_video_frame,
    read_packet,
)
from .usbmux import UsbmuxError, connect_ipad_over_usb


def get_local_lan_ip() -> str | None:
    """Return the PC's primary LAN IPv4 address without sending any network traffic."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("10.255.255.255", 1))
        ip = sock.getsockname()[0]
        return None if ip.startswith("127.") else ip
    except OSError:
        return None
    finally:
        sock.close()


class _ClientSession:
    """Manages one connected Flik client with a tiny keyframe-aware send queue."""

    def __init__(
        self,
        conn: socket.socket,
        addr: tuple[str, int],
        profile: StreamProfile,
        transport_label: str = "TCP",
    ) -> None:
        self.conn = conn
        self.addr = addr
        self.profile = profile
        self.transport_label = transport_label
        self.client_name = "Client"
        self.closed = threading.Event()
        self._send_lock = threading.Lock()
        self._queue: Deque[tuple[AccessUnit, int]] = collections.deque(maxlen=4)
        self._queue_cond = threading.Condition()
        self._waiting_for_keyframe = True
        self._seq = 0
        self._dropped_frames = 0

    def run(self) -> None:
        """Perform handshake, send VIDEO_CONFIG, then pump video and control packets."""
        try:
            self.conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            self.conn.settimeout(10.0)

            first = read_packet(self.conn)
            if first.msg_type != MsgType.HELLO:
                self._send_raw(encode_error(1, "Expected HELLO packet"))
                return
            self.client_name = decode_hello(first.payload)
            print(
                f"[server] Client connected via {self.transport_label}: "
                f"{self.client_name} ({self.addr[0]}:{self.addr[1]})"
            )

            self.conn.settimeout(None)
            self._send_raw(encode_hello_ack(platform.node() or "Flik-PC"))
            self._send_raw(
                encode_video_config(
                    width=self.profile.width,
                    height=self.profile.height,
                    fps=self.profile.fps,
                )
            )

            writer = threading.Thread(target=self._write_loop, daemon=True)
            writer.start()
            self._read_loop()
        except (EOFError, OSError, ProtocolError) as exc:
            if not self.closed.is_set():
                print(f"[server] Session ended ({self.client_name}): {exc}")
        finally:
            self.close()

    def enqueue_frame(self, au: AccessUnit, pts_us: int) -> None:
        """Queue a frame for sending; skip to next keyframe if the tiny buffer fills."""
        if self.closed.is_set():
            return
        with self._queue_cond:
            if self._waiting_for_keyframe:
                if not au.is_keyframe:
                    return
                self._waiting_for_keyframe = False

            if len(self._queue) == self._queue.maxlen:
                self._dropped_frames += len(self._queue)
                self._queue.clear()
                if not au.is_keyframe:
                    self._waiting_for_keyframe = True
                    self._dropped_frames += 1
                    return

            self._queue.append((au, pts_us))
            self._queue_cond.notify()

    def close(self) -> None:
        if self.closed.is_set():
            return
        self.closed.set()
        with self._queue_cond:
            self._queue_cond.notify_all()
        try:
            self.conn.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self.conn.close()
        except OSError:
            pass

    def _send_raw(self, data: bytes) -> None:
        with self._send_lock:
            self.conn.sendall(data)

    def _write_loop(self) -> None:
        try:
            while not self.closed.is_set():
                with self._queue_cond:
                    while not self._queue and not self.closed.is_set():
                        self._queue_cond.wait(timeout=0.5)
                    if self.closed.is_set():
                        break
                    au, pts_us = self._queue.popleft()

                self._seq += 1
                pkt = encode_video_frame(
                    seq=self._seq,
                    pts_us=pts_us,
                    annex_b_au=au.data,
                    is_keyframe=au.is_keyframe,
                )
                self._send_raw(pkt)
        except OSError:
            self.close()

    def _read_loop(self) -> None:
        while not self.closed.is_set():
            pkt = read_packet(self.conn)
            if pkt.msg_type == MsgType.PING:
                client_ts = decode_ping(pkt.payload)
                server_ts = time.monotonic_ns() // 1000
                self._send_raw(encode_pong(client_ts, server_ts))


class FlikServer:
    """Streams frames to an iPad or Android client over USB (`usbmux`/`adb`) or Wi-Fi."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = DEFAULT_PORT,
        profile: StreamProfile | None = None,
        enable_ipad_usb: bool = True,
    ) -> None:
        self.host = host
        self.port = port
        self.profile = profile or StreamProfile()
        self.enable_ipad_usb = enable_ipad_usb
        self._stop_event = threading.Event()
        self._session_lock = threading.Lock()
        self._active_session: _ClientSession | None = None
        self._server_sock: socket.socket | None = None
        self._encoder: TestPatternEncoder | None = None

    def serve_forever(self) -> None:
        """Start the FFmpeg test pattern encoder and listen/connect for clients."""
        self._encoder = TestPatternEncoder(
            profile=self.profile,
            on_frame=self._on_encoded_frame,
            on_status=print,
        )
        active_enc = self._encoder.start()
        print(
            f"[encoder] Streaming {self.profile.width}x{self.profile.height} "
            f"@ {self.profile.fps} fps ({self.profile.bitrate_kbps} kbps) via {active_enc}"
        )

        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind((self.host, self.port))
        srv.listen(2)
        srv.settimeout(1.0)
        self._server_sock = srv

        lan_ip = get_local_lan_ip()
        print(f"[server] Listening on {self.host}:{self.port}")
        if lan_ip and self.host == "0.0.0.0":
            print(f"[wifi]   Direct IP for iPad/Android on same Wi-Fi: {lan_ip}:{self.port}")

        if self.enable_ipad_usb:
            threading.Thread(
                target=self._ipad_usb_poll_loop,
                name="flik-ipad-usb",
                daemon=True,
            ).start()

        try:
            while not self._stop_event.is_set():
                try:
                    conn, addr = srv.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break

                label = "USB/Local" if addr[0] == "127.0.0.1" else "Wi-Fi"
                self._start_session(conn, addr, label)
        finally:
            self.stop()

    def stop(self) -> None:
        self._stop_event.set()
        with self._session_lock:
            if self._active_session is not None:
                self._active_session.close()
                self._active_session = None
        if self._server_sock is not None:
            try:
                self._server_sock.close()
            except OSError:
                pass
            self._server_sock = None
        if self._encoder is not None:
            self._encoder.stop()
            self._encoder = None

    def _start_session(
        self,
        conn: socket.socket,
        addr: tuple[str, int],
        transport_label: str,
    ) -> None:
        session = _ClientSession(conn, addr, self.profile, transport_label=transport_label)
        with self._session_lock:
            if self._active_session is not None:
                self._active_session.close()
            self._active_session = session

        threading.Thread(
            target=self._run_session,
            args=(session,),
            daemon=True,
        ).start()

    def _ipad_usb_poll_loop(self) -> None:
        last_notice = ""
        while not self._stop_event.is_set():
            with self._session_lock:
                has_active = self._active_session is not None
            if has_active:
                self._stop_event.wait(1.0)
                continue

            try:
                sock, device = connect_ipad_over_usb(self.port)
                last_notice = ""
                self._start_session(
                    sock,
                    ("usbmux:" + device.serial[:8], self.port),
                    "iPad USB",
                )
            except UsbmuxError as exc:
                msg = str(exc)
                if msg != last_notice:
                    print(f"[ipad-usb] {msg}")
                    last_notice = msg
            self._stop_event.wait(1.5)

    def _run_session(self, session: _ClientSession) -> None:
        try:
            session.run()
        finally:
            with self._session_lock:
                if self._active_session is session:
                    self._active_session = None

    def _on_encoded_frame(self, au: AccessUnit, pts_us: int) -> None:
        with self._session_lock:
            session = self._active_session
        if session is not None:
            session.enqueue_frame(au, pts_us)
