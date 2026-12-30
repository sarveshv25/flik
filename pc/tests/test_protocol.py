"""Unit tests for Flik protocol framing and H.264 Annex-B Access Unit parsing."""

import plistlib
import socket
import struct
import threading
import unittest

from flik_pc.h264 import AnnexBParser
from flik_pc.usbmux import _recv_plist, _send_plist
from flik_pc.protocol import (
    FLAG_KEYFRAME,
    HEADER_SIZE,
    MAGIC,
    MsgType,
    ProtocolError,
    decode_hello,
    decode_ping,
    encode_hello_ack,
    encode_video_config,
    encode_video_frame,
    pack_packet,
    read_packet,
)


class ProtocolTests(unittest.TestCase):
    def test_packet_roundtrip_over_socketpair(self) -> None:
        s1, s2 = socket.socketpair()
        try:
            frame_pkt = encode_video_frame(
                seq=42,
                pts_us=123456789,
                annex_b_au=b"\x00\x00\x00\x01\x65\x88\x84",
                is_keyframe=True,
            )
            cfg_pkt = encode_video_config(1280, 720, 60)
            ack_pkt = encode_hello_ack("TestPC")

            def _send() -> None:
                s1.sendall(ack_pkt + cfg_pkt + frame_pkt)
                s1.close()

            t = threading.Thread(target=_send, daemon=True)
            t.start()

            p1 = read_packet(s2)
            self.assertEqual(p1.msg_type, MsgType.HELLO_ACK)
            self.assertEqual(p1.payload[0], 0)

            p2 = read_packet(s2)
            self.assertEqual(p2.msg_type, MsgType.VIDEO_CONFIG)
            w, h, fps, codec, _ = struct.unpack("!HHHBB", p2.payload)
            self.assertEqual((w, h, fps, codec), (1280, 720, 60, 1))

            p3 = read_packet(s2)
            self.assertEqual(p3.msg_type, MsgType.VIDEO_FRAME)
            self.assertEqual(p3.flags, FLAG_KEYFRAME)
            seq, pts = struct.unpack_from("!IQ", p3.payload, 0)
            self.assertEqual((seq, pts), (42, 123456789))
            self.assertEqual(p3.payload[12:], b"\x00\x00\x00\x01\x65\x88\x84")
            t.join(timeout=2)
        finally:
            s1.close()
            s2.close()

    def test_decode_hello_and_ping(self) -> None:
        name = "Pixel 8"
        raw = name.encode("utf-8")
        payload = struct.pack("!H", len(raw)) + raw
        self.assertEqual(decode_hello(payload), name)
        self.assertEqual(decode_ping(struct.pack("!Q", 999_999)), 999_999)

    def test_rejects_bad_magic(self) -> None:
        s1, s2 = socket.socketpair()
        try:
            bad = b"NOPE" + pack_packet(MsgType.PING, b"\x00" * 8)[4:]
            self.assertEqual(len(bad[:HEADER_SIZE]), HEADER_SIZE)
            s1.sendall(bad)
            s1.close()
            with self.assertRaises(ProtocolError):
                read_packet(s2)
        finally:
            s1.close()
            s2.close()
        self.assertEqual(MAGIC, b"FLIK")


class AnnexBParserTests(unittest.TestCase):
    def test_splits_frames_and_prepends_sps_pps_on_idr(self) -> None:
        sps = b"\x67\x42\xc0\x1f"
        pps = b"\x68\xce\x3c\x80"
        idr = b"\x65\x88\x84\x21"  # bit 7 of byte 1 is 1 (first_mb_in_slice=0)
        p_slice1 = b"\x41\x9a\x22\x11"  # bit 7 of byte 1 is 1 -> new frame
        p_slice2 = b"\x41\x40\x33\x44"  # bit 7 of byte 1 is 0 -> continuation slice
        idr2 = b"\x65\x88\x99\x00"  # second IDR without inline SPS/PPS

        stream = (
            b"\x00\x00\x00\x01" + sps
            + b"\x00\x00\x01" + pps
            + b"\x00\x00\x00\x01" + idr
            + b"\x00\x00\x01" + p_slice1
            + b"\x00\x00\x01" + p_slice2
            + b"\x00\x00\x00\x01" + idr2
        )

        parser = AnnexBParser()
        aus = []
        # Feed 5 bytes at a time to verify incremental boundary handling
        for i in range(0, len(stream), 5):
            aus.extend(parser.feed(stream[i : i + 5]))
        aus.extend(parser.flush())

        self.assertEqual(len(aus), 3)
        self.assertTrue(aus[0].is_keyframe)
        self.assertIn(sps, aus[0].data)
        self.assertIn(pps, aus[0].data)
        self.assertIn(idr, aus[0].data)

        # Both continuation slices should remain grouped in frame 2
        self.assertFalse(aus[1].is_keyframe)
        self.assertIn(p_slice1, aus[1].data)
        self.assertIn(p_slice2, aus[1].data)

        # Second IDR should automatically have cached SPS and PPS prepended
        self.assertTrue(aus[2].is_keyframe)
        self.assertTrue(aus[2].data.startswith(b"\x00\x00\x00\x01" + sps))
        self.assertIn(b"\x00\x00\x00\x01" + pps, aus[2].data)
        self.assertIn(b"\x00\x00\x00\x01" + idr2, aus[2].data)


class UsbmuxTests(unittest.TestCase):
    def test_usbmux_plist_roundtrip(self) -> None:
        s1, s2 = socket.socketpair()
        try:
            payload = {"MessageType": "Connect", "DeviceID": 3, "PortNumber": socket.htons(27183)}
            _send_plist(s1, payload, tag=7)
            decoded, tag = _recv_plist(s2)
            self.assertEqual(tag, 7)
            self.assertEqual(decoded["MessageType"], "Connect")
            self.assertEqual(decoded["DeviceID"], 3)
            self.assertEqual(decoded["PortNumber"], socket.htons(27183))
            self.assertIsInstance(plistlib.dumps(decoded), bytes)
        finally:
            s1.close()
            s2.close()


if __name__ == "__main__":
    unittest.main()
