# Flik Wire Protocol (v1)

Flik uses a single, transport-agnostic binary protocol over a reliable stream
(TCP over USB `adb reverse`, or TLS-encrypted TCP over Wi-Fi). Designing one
documented protocol allows Android, Windows, and future iOS clients to share
the exact same framing and semantics.

---

## 1. Transport

- **USB (Milestone 1+):** `adb reverse tcp:27183 tcp:27183`
  - PC listens on `127.0.0.1:27183`.
  - Android connects to `127.0.0.1:27183`.
- **Wi-Fi (Milestone 6+):** TLS 1.2/1.3 over TCP on port `27183` (with UDP/mDNS discovery).

All multi-byte integers are **unsigned big-endian (network byte order)** unless
noted otherwise.

---

## 2. Packet Framing

Every message starts with a fixed **16-byte header**, followed by `payload_len`
bytes of payload:

```text
 0                   1                   2                   3
 0 1 2 3 4 5 6 7 8 9 0 1 2 3 4 5 6 7 8 9 0 1 2 3 4 5 6 7 8 9 0 1
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|                     Magic ("FLIK" = 0x464C494B)               |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|    Version    |   Msg Type    |             Flags             |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|                         Payload Length                        |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|                            Reserved                           |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|                         Payload (N bytes)                     |
~                              ...                              ~
```

| Field | Size | Type | Description |
| --- | --- | --- | --- |
| `magic` | 4 bytes | ASCII | Always `FLIK` (`0x46 0x4C 0x49 0x4B`). |
| `version` | 1 byte | `uint8` | Protocol version. Currently `1`. |
| `msg_type` | 1 byte | `uint8` | Message type identifier (see table below). |
| `flags` | 2 bytes | `uint16` | Message-type specific flags (`0` if unused). |
| `payload_len` | 4 bytes | `uint32` | Length of payload in bytes (max `16_777_216`). |
| `reserved` | 4 bytes | `uint32` | Reserved for future use (`0`). |

---

## 3. Message Types

### Implemented in Milestone 1

| Code | Name | Direction | Description |
| --- | --- | --- | --- |
| `0x01` | `HELLO` | Client → Server | Client handshake with client name and capabilities. |
| `0x02` | `HELLO_ACK` | Server → Client | Server handshake response with session info. |
| `0x03` | `VIDEO_CONFIG` | Server → Client | Video stream dimensions, FPS, and codec info. |
| `0x04` | `VIDEO_FRAME` | Server → Client | One complete H.264 Annex-B Access Unit (frame). |
| `0x05` | `PING` | Client → Server | Latency probe containing client monotonic timestamp (µs). |
| `0x06` | `PONG` | Server → Client | Echoes `client_ts_us` plus `server_ts_us`. |
| `0x7F` | `ERROR` | Bidirectional | UTF-8 error code and human-readable message. |

### Reserved for Upcoming Milestones

| Code | Name | Milestone | Description |
| --- | --- | --- | --- |
| `0x10` | `AUDIO_CONFIG` | M5 | Audio sample rate, channels, codec (Opus / PCM). |
| `0x11` | `AUDIO_FRAME` | M5 | Low-latency audio packet with PTS. |
| `0x20` | `INPUT_TOUCH` | M4 | Pointer/mouse move, click, drag, scroll events. |
| `0x21` | `INPUT_KEY` | M4 | Virtual keycode / modifier events. |
| `0x22` | `INPUT_TEXT` | M4 | UTF-8 text injection from soft keyboard. |
| `0x30` | `PAIR_REQUEST` | M6 | PIN pairing challenge. |
| `0x31` | `PAIR_RESPONSE` | M6 | PIN pairing result / token. |
| `0x40` | `CONTROL_SETTINGS` | M7 | Client requests resolution/FPS/bitrate changes. |

---

## 4. Payload Formats (Milestone 1)

### `0x01` `HELLO` (Client → Server)
| Offset | Size | Type | Description |
| --- | --- | --- | --- |
| 0 | 2 | `uint16` | `client_name_len` |
| 2 | N | UTF-8 | Client device name (e.g., `"Pixel 8"`). |

### `0x02` `HELLO_ACK` (Server → Client)
| Offset | Size | Type | Description |
| --- | --- | --- | --- |
| 0 | 1 | `uint8` | `status` (`0 = OK`, non-zero = rejected). |
| 1 | 2 | `uint16` | `server_name_len` |
| 3 | N | UTF-8 | Host PC name. |

### `0x03` `VIDEO_CONFIG` (Server → Client)
| Offset | Size | Type | Description |
| --- | --- | --- | --- |
| 0 | 2 | `uint16` | Video width in pixels (e.g., `1280`). |
| 2 | 2 | `uint16` | Video height in pixels (e.g., `720`). |
| 4 | 2 | `uint16` | Target FPS (e.g., `60`). |
| 6 | 1 | `uint8` | Codec (`1 = H.264 Annex-B`). |
| 7 | 1 | `uint8` | Flags (`0` reserved). |

### `0x04` `VIDEO_FRAME` (Server → Client)
Header `flags` bit 0 (`0x0001`): `1` if this Access Unit is an IDR keyframe
(with SPS/PPS prepended), `0` otherwise.

| Offset | Size | Type | Description |
| --- | --- | --- | --- |
| 0 | 4 | `uint32` | `seq`: monotonically increasing frame number. |
| 4 | 8 | `uint64` | `pts_us`: capture/encode timestamp in microseconds. |
| 12 | M | bytes | H.264 Annex-B Access Unit (`00 00 00 01 ...`). |

### `0x05` `PING` (Client → Server)
| Offset | Size | Type | Description |
| --- | --- | --- | --- |
| 0 | 8 | `uint64` | `client_ts_us`: client monotonic clock in microseconds. |

### `0x06` `PONG` (Server → Client)
| Offset | Size | Type | Description |
| --- | --- | --- | --- |
| 0 | 8 | `uint64` | `client_ts_us`: echoed unmodified from `PING`. |
| 8 | 8 | `uint64` | `server_ts_us`: server monotonic clock in microseconds. |

### `0x7F` `ERROR`
| Offset | Size | Type | Description |
| --- | --- | --- | --- |
| 0 | 2 | `uint16` | `code`: error code. |
| 2 | 2 | `uint16` | `msg_len` |
| 4 | N | UTF-8 | Human-readable error message. |
