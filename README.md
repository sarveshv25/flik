# Flik

**Flik** turns your **iPad** (and **Android** phone/tablet) into a low-latency USB or Wi-Fi monitor (mirror or second screen) for your Windows 10/11 PC.

---

## Milestone Progress

- [x] **Milestone 1:** Test pattern over USB & Wi-Fi (`iPad` + `Android` clients, hardware H.264 decoding, debug overlay)
- [ ] **Milestone 2:** Screen mirroring (`ddagrab` Desktop Duplication)
- [ ] **Milestone 3:** Extend mode (Virtual Display Driver second screen)
- [ ] **Milestone 4:** Touch-as-mouse and on-screen keyboard
- [ ] **Milestone 5:** Synced PC audio (WASAPI loopback)
- [ ] **Milestone 6:** Wi-Fi auto-discovery, PIN pairing, and TLS
- [ ] **Milestone 7:** Settings persistence, Windows tray app, installer & packages

---

## Project Structure

```text
flik/
├── .github/workflows/
│   └── build-ios.yml        # Builds unsigned Flik.ipa on GitHub macOS runners
├── docs/
│   └── PROTOCOL.md          # Shared binary wire protocol (iPad, Android, Windows)
├── pc/
│   ├── flik_pc/
│   │   ├── adb.py           # Android `adb reverse` USB helper
│   │   ├── encoder.py       # FFmpeg H.264 encoder (NVENC / QSV / AMF / libx264)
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
└── android/                 # Android Kotlin + MediaCodec app
```

---

## Beginner Setup Guide: iPad + Windows 10/11 (No Mac Needed)

Because Apple only lets macOS compile iPad apps, Flik includes a free **GitHub Actions** workflow that builds `Flik.ipa` in the cloud, which you install onto your iPad from Windows using **Sideloadly**.

### Step 1: Install Required Tools on Windows

Open **PowerShell** and run:

1. **Python 3.10+** (verify with `python --version`):
   ```powershell
   winget install Python.Python.3.12 --source winget
   ```
2. **FFmpeg** (verify in a new PowerShell window with `ffmpeg -version`):
   ```powershell
   winget install Gyan.FFmpeg --source winget
   ```
3. **Apple Devices** (installs Apple's Windows USB driver / `usbmuxd` so Windows can talk to your iPad over USB):
   - Install **Apple Devices** from the Microsoft Store (or **iTunes** from <https://www.apple.com/itunes/> — the non-Microsoft-Store installer works great with Sideloadly).
4. **Sideloadly** (free Windows tool to install `.ipa` files onto your iPad):
   - Download & install from <https://sideloadly.io/>.

---

### Step 2: Build `Flik.ipa` for Free Using GitHub Actions

1. Create a free account at <https://github.com> if you don't have one, and create a new repository (e.g. `flik`).
2. Push this `flik` folder to GitHub:
   ```powershell
   cd C:\Users\reamo\.gemini\antigravity\scratch\flik
   git init
   git branch -M main
   git add .
   git commit -m "Milestone 1: Flik PC + iPad + Android"
   git remote add origin https://github.com/<YOUR-USERNAME>/flik.git
   git push -u origin main
   ```
3. On GitHub, open your repository → click the **Actions** tab → click **Build iPad IPA**.
4. Wait ~2–3 minutes for the green checkmark ✅, then scroll down to **Artifacts** and download **`Flik-iPad-IPA`** (unzip it to get `Flik.ipa`).

---

### Step 3: Install `Flik.ipa` onto Your iPad

1. Plug your iPad into your Windows PC with a USB cable and tap **Trust** on the iPad if asked.
2. Open **Sideloadly** on Windows:
   - Make sure your iPad appears under **iDevice**.
   - Drag and drop `Flik.ipa` onto the **IPA** icon.
   - Enter your Apple ID email and click **Start** (free Apple IDs re-sign every 7 days).
3. On your iPad, trust your developer certificate once:
   - **Settings → General → VPN & Device Management** → tap your Apple ID → **Trust**.
   - *(On iPadOS 16+, if prompted for Developer Mode: **Settings → Privacy & Security → Developer Mode → On**, then restart the iPad.)*

---

### Step 4: Run Milestone 1 (Test Pattern on iPad)

1. In PowerShell on Windows:
   ```powershell
   cd C:\Users\reamo\.gemini\antigravity\scratch\flik\pc
   python -m flik_pc.main
   ```
   Flik starts FFmpeg at 720p @ 60 fps (`h264_qsv` / `h264_nvenc` / `h264_amf` / `libx264`), automatically watches for your iPad over USB, and prints your local Wi-Fi IP as a backup.

2. Open **Flik** on your iPad:
   - **Over USB (Cable):** Leave **USB (Cable)** selected and tap **Listen (USB)**. Within ~2 seconds, Windows connects over USB automatically!
   - **Over Wi-Fi (Backup):** Switch to **Wi-Fi (IP)**, enter the IP printed in PowerShell (e.g. `192.168.1.42`), tap **Connect (Wi-Fi)**, and allow Local Network access if iPadOS asks.
   - *(If Windows Firewall pops up on first run, allow Python on Private networks.)*

3. You should see the live 60 fps moving test pattern and the green debug overlay:
   `Res: 1280x720@60 | FPS: ~60 | Bitrate: ~4.00 Mbps | Delay: <5 ms | Drop: 0`

---

## Android Setup (When Ready)

1. Install ADB & Android Studio:
   ```powershell
   winget install Google.PlatformTools --source winget
   winget install Google.AndroidStudio --source winget
   ```
2. Enable **Developer Options → USB debugging** on your Android device.
3. Open `flik/android` in Android Studio and click **Run ▶**.
4. Run `python -m flik_pc.main` on Windows and tap **Connect (USB)** in the Android app.

---

## Running PC Unit Tests

```powershell
cd pc
python -m unittest discover -s tests -v
```
