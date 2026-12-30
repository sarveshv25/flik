<div align="center">

<img src="assets/flik-logo.png" width="140" alt="Flik Logo" />

# Flik

**Turn your iPad (and Android tablet/phone) into a low-latency USB or Wi-Fi second display for your computer.**

[![Build iPad IPA](https://github.com/sarveshv25/flik/actions/workflows/build-ios.yml/badge.svg)](https://github.com/sarveshv25/flik/actions/workflows/build-ios.yml)
![Focus](https://img.shields.io/badge/Current_Focus-Windows_%E2%86%92_iPad-0ea5e9)
![Future](https://img.shields.io/badge/Future_Vision-Windows_%26_Mac_%E2%86%92_iPad_%26_Android-10b981)
![Target](https://img.shields.io/badge/Target-60_FPS_%7C_%3C80ms_USB-22c55e)
![Protocol](https://img.shields.io/badge/Protocol-FLIK_v1-6366f1)

[Quick Start: Windows → iPad](#quick-start-windows--ipad) •
[Architecture](#architecture) •
[Roadmap](#roadmap--milestones) •
[Troubleshooting](#-interactive-troubleshooting) •
[Credits](#third-party-credits)

</div>

---

> **Project Vision & Current Focus**
> - **Now (Milestones 1–7):** Focusing 100% on a rock-solid **Windows 10/11 → iPad** wired USB experience (mirroring, extend mode, touch/keyboard, audio, and settings).
> - **100% Offline Casting:** Internet is only needed once during initial setup (downloading tools and signing `Flik.ipa` via Sideloadly). Once installed, **all casting runs completely offline over your wired USB cable** (even with Wi-Fi and Mobile Data turned off).
> - **Next:** Expanding into **one unified desktop app for Windows & macOS** that connects to **iPad or Android tablets** over the single documented [FLIK Wire Protocol](docs/PROTOCOL.md).

---

## Architecture

```mermaid
flowchart LR
    PC["Windows 10/11 PC<br/>Python + FFmpeg (H.264)"]
    USB["USB Cable<br/>Apple usbmuxd / ADB"]
    WIFI["Same Wi-Fi / Hotspot<br/>TCP / TLS (Future)"]
    IPAD["iPad (Current Focus)<br/>SwiftUI + VideoToolbox"]
    AND["Android Tablet / Phone (Later)<br/>Kotlin + MediaCodec"]

    PC -->|"FLIK v1 Binary Stream"| USB
    PC -.->|"FLIK v1 Binary Stream"| WIFI
    USB --> IPAD
    USB -.-> AND
    WIFI --> IPAD
    WIFI -.-> AND
```

<details>
<summary><b>📁 Click to inspect Project Structure</b></summary>

```text
flik/
├── assets/
│   └── flik-logo.png        # Flik application icon
├── .github/workflows/
│   └── build-ios.yml        # Builds unsigned Flik.ipa on GitHub macOS runners
├── docs/
│   └── PROTOCOL.md          # Shared binary wire protocol (Windows, macOS, iPad, Android)
├── pc/
│   ├── flik_pc/
│   │   ├── adb.py           # Android `adb reverse` USB helper
│   │   ├── encoder.py       # FFmpeg H.264 encoder (QSV / NVENC / AMF / libx264)
│   │   ├── h264.py          # Annex-B Access Unit splitter & SPS/PPS injector
│   │   ├── main.py          # PC CLI entrypoint
│   │   ├── protocol.py      # Flik binary protocol implementation
│   │   ├── server.py        # Streaming server (iPad USB + Wi-Fi + Android USB)
│   │   └── usbmux.py        # Pure-Python Apple usbmuxd USB client for Windows -> iPad
│   ├── tests/
│   │   └── test_protocol.py # Unit tests
│   └── requirements.txt
├── ios/                     # Native iPadOS / iOS SwiftUI + VideoToolbox app
│   ├── project.yml          # XcodeGen project definition
│   └── Flik/
│       ├── FlikApp.swift
│       ├── Protocol/FlikProtocol.swift
│       ├── Video/H264Decoder.swift
│       ├── Net/FlikClient.swift
│       └── UI/{ContentView,VideoSurfaceView}.swift
└── android/                 # Android Kotlin + MediaCodec app (for later expansion)
```

</details>

---

## Quick Start: Windows → iPad

*Click each step below to expand the instructions.*

<details open>
<summary><b>Step 1 — Install Windows prerequisites (Python, FFmpeg, Apple USB driver, Sideloadly)</b></summary>

Open **PowerShell** and run:

1. **Python 3.10+** (verify with `python --version`):
   ```powershell
   winget install Python.Python.3.12 --source winget
   ```
2. **FFmpeg** (close & reopen PowerShell after installing, then verify with `ffmpeg -version`):
   ```powershell
   winget install Gyan.FFmpeg --source winget
   ```
3. **Apple Devices** (provides Apple's Windows `usbmuxd` USB service):
   - Install **Apple Devices** from the Microsoft Store (or **iTunes** from <https://www.apple.com/itunes/>).
4. **Sideloadly** (installs `.ipa` files onto your iPad from Windows):
   - Download & install from <https://sideloadly.io/>.

</details>

<details>
<summary><b>Step 2 — Download <code>Flik.ipa</code> from GitHub Actions (No Mac needed)</b></summary>

1. Open the [**Actions → Build iPad IPA**](https://github.com/sarveshv25/flik/actions/workflows/build-ios.yml) tab in this repository.
2. Click the latest green workflow run (✅).
3. Scroll down to **Artifacts** and download **`Flik-iPad-IPA`**.
4. Unzip it to extract `Flik.ipa`.

</details>

<details>
<summary><b>Step 3 — Sideload <code>Flik.ipa</code> onto your iPad</b></summary>

1. Connect your iPad to your Windows PC with a USB cable and tap **Trust** on the iPad if asked.
2. Open **Sideloadly** on Windows:
   - Confirm your iPad shows up under **iDevice**.
   - Drag `Flik.ipa` onto the **IPA** box.
   - Enter your Apple ID email and click **Start** *(free Apple IDs re-sign every 7 days)*.
3. On your iPad, trust the certificate once:
   - **Settings → General → VPN & Device Management** → tap your Apple ID → **Trust**.
   - *(On iPadOS 16+, if prompted for Developer Mode: **Settings → Privacy & Security → Developer Mode → On**, then restart the iPad.)*

</details>

<details>
<summary><b>Step 4 — Run Milestone 1 (Test Pattern over USB or Wi-Fi)</b></summary>

1. Start the Windows host in PowerShell (defaults to **100% offline wired USB mode**):
   ```powershell
   cd pc
   python -m flik_pc.main
   ```
   Optional flags:
   ```powershell
   # Stream at 1080p @ 60 fps, 6000 kbps (wired USB):
   python -m flik_pc.main --width 1920 --height 1080 --fps 60 --bitrate 6000

   # Enable local offline Wi-Fi/hotspot listener (no internet needed):
   python -m flik_pc.main --wifi
   ```
2. Open **Flik** on your iPad:
   - **USB (Wired — Primary):** Keep **USB (Cable)** selected and tap **Listen (USB)**. Windows connects directly over the USB cable within ~2 seconds — **no Wi-Fi or internet required**.
   - **Wi-Fi (Optional Offline LAN Backup):** Run with `--wifi` on PC, select **Wi-Fi (IP)** on iPad, and enter the local IP printed in PowerShell.
3. Verify the live 60 fps moving color test pattern and green debug overlay:
   `Res: 1280x720@60 | FPS: ~60 | Bitrate: ~4.00 Mbps | Delay: <5 ms | Drop: 0`

</details>

---

## 🛠 Interactive Troubleshooting

<details>
<summary><b>❓ "Apple Mobile Device Service (usbmuxd) is not running" or iPad not detected</b></summary>

- Make sure **Apple Devices** (Microsoft Store) or **iTunes** is installed on Windows.
- Unplug and replug your USB cable, unlock your iPad, and tap **Trust This Computer**.
- Use a data-capable USB cable (some charging-only cables lack data pins).

</details>

<details>
<summary><b>❓ GitHub Actions macOS build is still "Queued"</b></summary>

- Free GitHub `macos-latest` runners are shared across GitHub and occasionally take 10–20 minutes in queue during peak hours.
- Once it completes with a green ✅, **`Flik-iPad-IPA`** stays available under **Artifacts** for 30 days.

</details>

<details>
<summary><b>❓ Wi-Fi mode times out or says "Connection refused"</b></summary>

- Confirm your PC and iPad are on the **exact same Wi-Fi network** (or PC connected to your iPad's hotspot).
- When Windows Defender Firewall asks to allow Python on Private networks, click **Allow**.
- On iPad, allow **Local Network** permission if iPadOS prompts you (**Settings → Flik → Local Network**).

</details>

<details>
<summary><b>❓ "Untrusted Developer" or "Developer Mode Required" on iPad</b></summary>

- **Untrusted Developer:** **Settings → General → VPN & Device Management** → tap your Apple ID → **Trust**.
- **Developer Mode (iPadOS 16+):** **Settings → Privacy & Security → Developer Mode → On**, then reboot your iPad.

</details>

---

## Roadmap & Milestones

### Phase 1: Windows → iPad (Current Focus)
- [x] **Milestone 1:** Test pattern over USB (`usbmuxd`) & Wi-Fi backup, hardware `VideoToolbox` decoding, debug overlay
- [ ] **Milestone 2:** Live Windows screen mirroring (`ddagrab` Desktop Duplication)
- [ ] **Milestone 3:** Extend mode (second display via Virtual Display Driver)
- [ ] **Milestone 4:** Touch-as-mouse (tap, drag, right-click, two-finger scroll) & on-screen keyboard
- [ ] **Milestone 5:** Synced PC audio (WASAPI loopback) with mute & volume
- [ ] **Milestone 6:** Wi-Fi auto-discovery, PIN pairing, and TLS encryption
- [ ] **Milestone 7:** Persistent settings, Windows tray app + installer, and polished iPad UI

### Phase 2: Unified Cross-Platform Expansion (Future)
- [ ] **macOS Host App:** One desktop experience for both **Windows & macOS**
- [ ] **Android Client Completion:** Bring the [Android Kotlin client](android/) to feature parity with iPad
- [ ] **Later Extras:** Single-window casting, pinch zoom, Apple Pencil / stylus support, multi-device casting, file transfer

---

<details>
<summary><b>🤖 Android Client Setup (For Phase 2 / When Ready)</b></summary>

1. Install ADB & Android Studio:
   ```powershell
   winget install Google.PlatformTools --source winget
   winget install Google.AndroidStudio --source winget
   ```
2. Enable **Developer Options → USB debugging** on your Android device.
3. Open `android/` in Android Studio and click **Run ▶**.
4. Run `python -m flik_pc.main` on Windows and tap **Connect (USB)** in the Android app.

</details>

---

## Running PC Unit Tests

```powershell
cd pc
python -m unittest discover -s tests -v
```

---

## Third-Party Credits

Flik builds on top of these open-source projects, developer platforms, and community tools:

| Project / Platform | Role in Flik | Link |
| --- | --- | --- |
| **FFmpeg** (Gyan.dev Windows build) | Video test pattern (`testsrc2`), hardware H.264 encoding (`h264_qsv`, `h264_nvenc`, `h264_amf`, `libx264`), and upcoming `ddagrab` / WASAPI capture | [ffmpeg.org](https://ffmpeg.org/) • [gyan.dev](https://www.gyan.dev/ffmpeg/builds/) |
| **Python** | Cross-platform PC host runtime, socket server, `plistlib`, and `unittest` | [python.org](https://www.python.org/) |
| **Apple `usbmuxd` / Apple Devices** | Windows-to-iPad USB device multiplexing over `127.0.0.1:27015` | [apple.com](https://www.apple.com/) |
| **Apple iPadOS SDK** | `SwiftUI`, `Network.framework`, `AVFoundation` / `VideoToolbox`, and `CoreMedia` hardware decoding | [developer.apple.com](https://developer.apple.com/) |
| **XcodeGen** | Generates `Flik.xcodeproj` from `ios/project.yml` in CI | [github.com/yonaskolb/XcodeGen](https://github.com/yonaskolb/XcodeGen) |
| **GitHub Actions** | Cloud `macos-latest` builds producing `Flik.ipa` from Windows | [github.com/features/actions](https://github.com/features/actions) |
| **Sideloadly** | Windows-to-iPad `.ipa` sideloading tool | [sideloadly.io](https://sideloadly.io/) |
| **Android SDK & Platform Tools (`adb`)** | Kotlin, Jetpack/Material Components, Coroutines, `MediaCodec`, and USB `adb reverse` | [developer.android.com](https://developer.android.com/) |
| **Virtual Display Driver (VDD)** *(planned M3)* | Open-source virtual monitor driver for Windows Extend mode | [github.com/VirtualDrivers/Virtual-Display-Driver](https://github.com/VirtualDrivers/Virtual-Display-Driver) |
