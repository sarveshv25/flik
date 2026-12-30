import SwiftUI
import UIKit

struct ContentView: View {
    enum ConnectMode: String, CaseIterable, Identifiable {
        case usb = "USB (Cable)"
        case wifi = "Wi-Fi (IP)"
        var id: String { rawValue }
    }

    @StateObject private var client = FlikClient()
    @AppStorage("flik_pc_ip") private var pcIpAddress = ""
    @State private var mode: ConnectMode = .usb
    @State private var showDebug = true
    @State private var isFullscreen = false
    @State private var showControls = true

    private var isConnected: Bool {
        if case .connected = client.state { return true }
        return false
    }

    var body: some View {
        ZStack {
            Color.black.ignoresSafeArea()

            VideoSurfaceView(displayLayer: client.decoder.displayLayer)
                .ignoresSafeArea()
                .contentShape(Rectangle())
                .onTapGesture {
                    if isConnected {
                        withAnimation(.easeInOut(duration: 0.2)) {
                            showControls.toggle()
                        }
                    }
                }

            if showDebug {
                VStack {
                    HStack {
                        Text(debugText)
                            .font(.system(size: 12, design: .monospaced))
                            .foregroundColor(Color(red: 0.29, green: 0.87, blue: 0.50))
                            .padding(.horizontal, 10)
                            .padding(.vertical, 6)
                            .background(Color.black.opacity(0.72))
                            .cornerRadius(8)
                        Spacer()
                    }
                    Spacer()
                }
                .padding(14)
            }

            if !isConnected {
                guideCard
            }

            if showControls || !isConnected {
                VStack {
                    Spacer()
                    controlBar
                }
            }
        }
        .statusBar(hidden: isFullscreen)
        .onChange(of: isConnected) { connected in
            UIApplication.shared.isIdleTimerDisabled = connected
            if !connected {
                showControls = true
            }
        }
    }

    private var guideCard: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("Flik for iPad — Milestone 1 (Test Pattern)")
                .font(.headline)
                .foregroundColor(.white)

            Picker("Mode", selection: $mode) {
                ForEach(ConnectMode.allCases) { item in
                    Text(item.rawValue).tag(item)
                }
            }
            .pickerStyle(.segmented)

            if mode == .usb {
                Text(
                    "1. Plug your iPad into your Windows PC with a USB cable (tap Trust if asked).\n"
                    + "2. Make sure Apple Devices or iTunes (or Sideloadly) is installed on Windows.\n"
                    + "3. On Windows, run: python -m flik_pc.main\n"
                    + "4. Tap Listen (USB) below."
                )
                .font(.subheadline)
                .foregroundColor(Color(white: 0.85))
                .fixedSize(horizontal: false, vertical: true)
            } else {
                VStack(alignment: .leading, spacing: 8) {
                    Text("1. Connect your PC and iPad to the same Wi-Fi (or hotspot).\n2. On Windows, run: python -m flik_pc.main\n3. Enter the Wi-Fi IP printed by Windows:")
                        .font(.subheadline)
                        .foregroundColor(Color(white: 0.85))
                        .fixedSize(horizontal: false, vertical: true)

                    TextField("e.g. 192.168.1.42", text: $pcIpAddress)
                        .textFieldStyle(.roundedBorder)
                        .keyboardType(.numbersAndPunctuation)
                        .disableAutocorrection(true)
                }
            }

            if let err = client.errorMessage {
                Text(err)
                    .font(.footnote)
                    .foregroundColor(Color(red: 0.99, green: 0.65, blue: 0.65))
                    .padding(10)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(Color.red.opacity(0.25))
                    .cornerRadius(8)
            }
        }
        .padding(22)
        .frame(maxWidth: 480)
        .background(Color(red: 0.09, green: 0.11, blue: 0.16).opacity(0.92))
        .cornerRadius(16)
        .padding(24)
    }

    private var controlBar: some View {
        HStack(spacing: 12) {
            Text(statusLabel)
                .font(.footnote)
                .foregroundColor(.white)
                .lineLimit(1)

            Spacer()

            Button(showDebug ? "Hide Debug" : "Debug") {
                showDebug.toggle()
            }
            .buttonStyle(.bordered)
            .tint(.gray)

            Button(isFullscreen ? "Exit Full" : "Fullscreen") {
                isFullscreen.toggle()
                if isFullscreen && isConnected {
                    showControls = false
                }
            }
            .buttonStyle(.bordered)
            .tint(.gray)

            Button(actionButtonLabel) {
                handlePrimaryAction()
            }
            .buttonStyle(.borderedProminent)
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 10)
        .background(Color(red: 0.06, green: 0.09, blue: 0.16).opacity(0.88))
    }

    private var statusLabel: String {
        switch client.state {
        case .disconnected:
            return "Disconnected"
        case .listeningUsb:
            return "Waiting for Windows PC over USB..."
        case .connecting(let host):
            return "Connecting to \(host)..."
        case .connected(let server, let transport):
            return "Connected: \(server) (\(transport))"
        }
    }

    private var actionButtonLabel: String {
        switch client.state {
        case .disconnected:
            return mode == .usb ? "Listen (USB)" : "Connect (Wi-Fi)"
        case .listeningUsb, .connecting, .connected:
            return "Disconnect"
        }
    }

    private func handlePrimaryAction() {
        switch client.state {
        case .disconnected:
            if mode == .usb {
                client.startUsbListener()
            } else {
                client.connectDirect(host: pcIpAddress)
            }
        case .listeningUsb, .connecting, .connected:
            client.stop()
        }
    }

    private var debugText: String {
        let bitrateStr: String
        if client.bitrateKbps >= 1000 {
            bitrateStr = String(format: "%.2f Mbps", Double(client.bitrateKbps) / 1000.0)
        } else {
            bitrateStr = "\(client.bitrateKbps) kbps"
        }
        return String(
            format: "Res: %@ | FPS: %d | Bitrate: %@ | Delay: %.1f ms | Drop: %d",
            client.resolutionText,
            client.fps,
            bitrateStr,
            client.rttMs,
            client.droppedFrames
        )
    }
}
