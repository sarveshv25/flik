"""H.264 Annex-B byte-stream parser and Access Unit (frame) assembler.

Splits raw Annex-B bytes from FFmpeg stdout into complete H.264 Access Units,
caches SPS/PPS parameter sets, and ensures every IDR keyframe carries SPS+PPS.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator

NAL_SLICE_NON_IDR = 1
NAL_SLICE_IDR = 5
NAL_SEI = 6
NAL_SPS = 7
NAL_PPS = 8
NAL_AUD = 9

_START_CODE_4 = b"\x00\x00\x00\x01"
_START_CODE_3 = b"\x00\x00\x01"


@dataclass(frozen=True)
class AccessUnit:
    """One complete H.264 video frame in Annex-B format."""

    data: bytes
    is_keyframe: bool


def _find_start_code(buf: bytearray | bytes, start: int = 0) -> tuple[int, int]:
    """Return (start_code_offset, nal_body_offset) or (-1, -1) if not found."""
    idx = buf.find(_START_CODE_3, start)
    if idx == -1:
        return -1, -1
    if idx > 0 and buf[idx - 1] == 0:
        return idx - 1, idx + 3
    return idx, idx + 3


def _is_first_mb_zero(nal_body: bytes) -> bool:
    """Return True if a VCL slice NAL starts at macroblock 0 (first_mb_in_slice == 0).

    In H.264, `first_mb_in_slice` is the very first syntax element in `slice_header()`,
    encoded as unsigned Exp-Golomb ue(v). Value 0 is coded as a single `1` bit,
    so the MSB of byte 1 (immediately after the 1-byte NAL header) is 1.
    """
    return len(nal_body) >= 2 and (nal_body[1] & 0x80) != 0


class AnnexBParser:
    """Incremental parser turning an Annex-B byte stream into AccessUnits."""

    def __init__(self) -> None:
        self._buf = bytearray()
        self._au_nals: list[bytes] = []
        self._au_has_vcl = False
        self._au_is_keyframe = False
        self._au_has_sps = False
        self._au_has_pps = False
        self.latest_sps: bytes | None = None
        self.latest_pps: bytes | None = None

    def feed(self, chunk: bytes) -> Iterator[AccessUnit]:
        """Feed raw Annex-B bytes and yield any completed AccessUnits."""
        self._buf.extend(chunk)
        for nal_body in self._extract_complete_nals():
            au = self._push_nal(nal_body)
            if au is not None:
                yield au

    def flush(self) -> list[AccessUnit]:
        """Flush any trailing NAL / Access Units at end-of-stream."""
        out: list[AccessUnit] = []
        sc_off, body_off = _find_start_code(self._buf, 0)
        if sc_off != -1 and body_off < len(self._buf):
            trailing = bytes(self._buf[body_off:])
            self._buf.clear()
            if trailing:
                au = self._push_nal(trailing)
                if au is not None:
                    out.append(au)
        last = self._finish_au()
        if last is not None:
            out.append(last)
        return out

    def _extract_complete_nals(self) -> Iterator[bytes]:
        sc1, body1 = _find_start_code(self._buf, 0)
        if sc1 == -1:
            # Keep only up to 3 trailing zero bytes that could start a start code
            if len(self._buf) > 3:
                del self._buf[:-3]
            return

        consumed = 0
        while True:
            sc2, body2 = _find_start_code(self._buf, body1)
            if sc2 == -1:
                break
            if sc2 > body1:
                yield bytes(self._buf[body1:sc2])
            consumed = sc2
            sc1, body1 = sc2, body2

        if consumed > 0:
            del self._buf[:consumed]
        elif sc1 > 0:
            # Discard junk bytes before the first start code
            del self._buf[:sc1]

    def _push_nal(self, nal_body: bytes) -> AccessUnit | None:
        if not nal_body:
            return None
        nal_type = nal_body[0] & 0x1F

        completed: AccessUnit | None = None
        is_vcl = nal_type in (NAL_SLICE_NON_IDR, NAL_SLICE_IDR)

        # Start a new Access Unit when we already have a VCL slice and encounter:
        # - AUD (9), SPS (7), PPS (8), SEI (6), or
        # - Another primary VCL slice (1 or 5) with first_mb_in_slice == 0.
        if self._au_has_vcl:
            starts_new_au = (
                nal_type in (NAL_AUD, NAL_SPS, NAL_PPS, NAL_SEI)
                or (is_vcl and _is_first_mb_zero(nal_body))
            )
            if starts_new_au:
                completed = self._finish_au()

        if nal_type == NAL_SPS:
            self.latest_sps = nal_body
            self._au_has_sps = True
        elif nal_type == NAL_PPS:
            self.latest_pps = nal_body
            self._au_has_pps = True
        elif nal_type == NAL_SLICE_IDR:
            self._au_has_vcl = True
            self._au_is_keyframe = True
        elif nal_type == NAL_SLICE_NON_IDR:
            self._au_has_vcl = True

        self._au_nals.append(nal_body)
        return completed

    def _finish_au(self) -> AccessUnit | None:
        if not self._au_has_vcl:
            return None

        parts: list[bytes] = []
        # Guarantee every IDR keyframe carries SPS + PPS for instant mid-stream recovery.
        if self._au_is_keyframe:
            if not self._au_has_sps and self.latest_sps is not None:
                parts.append(_START_CODE_4 + self.latest_sps)
            if not self._au_has_pps and self.latest_pps is not None:
                parts.append(_START_CODE_4 + self.latest_pps)

        for nal in self._au_nals:
            parts.append(_START_CODE_4 + nal)

        au = AccessUnit(data=b"".join(parts), is_keyframe=self._au_is_keyframe)

        self._au_nals.clear()
        self._au_has_vcl = False
        self._au_is_keyframe = False
        self._au_has_sps = False
        self._au_has_pps = False
        return au
