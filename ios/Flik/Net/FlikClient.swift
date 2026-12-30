import Foundation
import Network
import UIKit

/// Manages either a USB listener (for PC usbmuxd connection) or direct Wi-Fi TCP connection.
final class FlikClient: ObservableObject {
    enum ConnectionState: Equatable {
        case disconnected
        case listeningUsb
        case connecting(String)
        case connected(serverName: String, transport: String)
    }

    @Published var state: ConnectionState = .disconnected
    @Published var errorMessage: String?
    @Published var resolutionText: String = "--"
    @Published var fps: Int = 0
    @Published var bitrateKbps: Int = 0
    @Published var rttMs: Double = 0
    @Published var droppedFrames: Int = 0

    let decoder = H264Decoder()

    private let netQueue = DispatchQueue(label: "com.flik.network", qos: .userInteractive)
    private var listener: NWListener?
    private var connection: NWConnection?
    private var pingTimer: DispatchSourceTimer?
    private var recvBuffer = Data()
    private var activeTransport = "USB"
    private var handshakeDone = false

    private var bytesInWindow = 0
    private var statsWindowStart = DispatchTime.now().uptimeNanoseconds

    init() {
        decoder.onStatsUpdate = { [weak self] fps, dropped in
            self?.fps = fps
            self?.droppedFrames = dropped
        }
    }

    /// Wait for the Windows PC to connect over USB (usbmuxd) on port 27183.
    func startUsbListener(port: UInt16 = FlikProtocol.defaultPort) {
        stop()
        errorMessage = nil
        activeTransport = "USB"
        decoder.reset()

        do {
            let params = makeTcpParameters()
            guard let nwPort = NWEndpoint.Port(rawValue: port) else { return }
            let newListener = try NWListener(using: params, on: nwPort)

            newListener.stateUpdateHandler = { [weak self] newState in
                guard let self else { return }
                DispatchQueue.main.async {
                    switch newState {
                    case .ready:
                        if case .connected = self.state { return }
                        self.state = .listeningUsb
                    case .failed(let err):
                        self.errorMessage = "USB listener failed: \(err.localizedDescription)"
                        self.stop()
                    default:
                        break
                    }
                }
            }

            newListener.newConnectionHandler = { [weak self] incoming in
                guard let self else { return }
                self.netQueue.async {
                    // Replace any previous connection cleanly
                    self.connection?.cancel()
                    self.attachConnection(incoming, transport: "USB")
                }
            }

            listener = newListener
            newListener.start(queue: netQueue)
            DispatchQueue.main.async {
                self.state = .listeningUsb
            }
        } catch {
            errorMessage = "Could not start USB listener: \(error.localizedDescription)"
            stop()
        }
    }

    /// Connect directly to the Windows PC's LAN IP over Wi-Fi / Hotspot.
    func connectDirect(host: String, port: UInt16 = FlikProtocol.defaultPort) {
        let trimmed = host.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else {
            errorMessage = "Enter your Windows PC's IP address first."
            return
        }
        guard let nwPort = NWEndpoint.Port(rawValue: port) else { return }

        stop()
        errorMessage = nil
        activeTransport = "Wi-Fi"
        decoder.reset()

        let conn = NWConnection(
            host: NWEndpoint.Host(trimmed),
            port: nwPort,
            using: makeTcpParameters()
        )
        DispatchQueue.main.async {
            self.state = .connecting(trimmed)
        }
        netQueue.async { [weak self] in
            self?.attachConnection(conn, transport: "Wi-Fi")
        }
    }

    func stop() {
        netQueue.async { [weak self] in
            guard let self else { return }
            self.pingTimer?.cancel()
            self.pingTimer = nil
            self.connection?.cancel()
            self.connection = nil
            self.listener?.cancel()
            self.listener = nil
            self.recvBuffer.removeAll(keepingCapacity: false)
            self.handshakeDone = false
        }
        decoder.reset()
        DispatchQueue.main.async {
            self.state = .disconnected
            self.fps = 0
            self.bitrateKbps = 0
            self.rttMs = 0
            self.resolutionText = "--"
        }
    }

    private func makeTcpParameters() -> NWParameters {
        let tcp = NWProtocolTCP.Options()
        tcp.noDelay = true
        return NWParameters(tls: nil, tcp: tcp)
    }

    private func attachConnection(_ conn: NWConnection, transport: String) {
        connection = conn
        activeTransport = transport
        recvBuffer.removeAll(keepingCapacity: true)
        handshakeDone = false
        bytesInWindow = 0
        statsWindowStart = DispatchTime.now().uptimeNanoseconds

        conn.stateUpdateHandler = { [weak self] newState in
            guard let self else { return }
            switch newState {
            case .ready:
                self.sendHello(on: conn)
                self.receiveNext(on: conn)
            case .failed(let err):
                self.handleDisconnect("Connection failed: \(err.localizedDescription)")
            case .cancelled:
                break
            default:
                break
            }
        }
        conn.start(queue: netQueue)
    }

    private func sendHello(on conn: NWConnection) {
        let name = UIDevice.current.name
        let packet = FlikProtocol.encodeHello(clientName: name)
        conn.send(content: packet, completion: .contentProcessed { [weak self] err in
            if let err {
                self?.handleDisconnect("Failed to send handshake: \(err.localizedDescription)")
            }
        })
    }

    private func receiveNext(on conn: NWConnection) {
        conn.receive(minimumIncompleteLength: 1, maximumLength: 65536) { [weak self] data, _, isComplete, err in
            guard let self else { return }
            if let err {
                self.handleDisconnect("Stream error: \(err.localizedDescription)")
                return
            }
            if let data, !data.isEmpty {
                self.recvBuffer.append(data)
                self.bytesInWindow += data.count
                self.processBuffer(on: conn)
                self.updateBitrateIfNeeded()
            }
            if isComplete {
                self.handleDisconnect("PC closed the stream.")
                return
            }
            if self.connection === conn {
                self.receiveNext(on: conn)
            }
        }
    }

    private func processBuffer(on conn: NWConnection) {
        do {
            while let packet = try FlikProtocol.tryPopPacket(from: &recvBuffer) {
                try handlePacket(packet, on: conn)
            }
        } catch {
            handleDisconnect(error.localizedDescription)
        }
    }

    private func handlePacket(_ packet: FlikProtocol.Packet, on conn: NWConnection) throws {
        guard let type = FlikProtocol.MsgType(rawValue: packet.msgType) else {
            return
        }
        switch type {
        case .helloAck:
            let ack = try FlikProtocol.decodeHelloAck(packet.payload)
            guard ack.status == 0 else {
                handleDisconnect("PC rejected connection (status \(ack.status))")
                return
            }
            handshakeDone = true
            startPingTimer(on: conn)
            let transport = activeTransport
            DispatchQueue.main.async {
                self.errorMessage = nil
                self.state = .connected(serverName: ack.serverName, transport: transport)
            }
        case .videoConfig:
            let cfg = try FlikProtocol.decodeVideoConfig(packet.payload)
            DispatchQueue.main.async {
                self.resolutionText = "\(cfg.width)x\(cfg.height)@\(cfg.fps)"
            }
        case .videoFrame:
            let frame = try FlikProtocol.decodeVideoFrame(packet)
            decoder.enqueue(frame)
        case .pong:
            let pong = try FlikProtocol.decodePong(packet.payload)
            let nowUs = DispatchTime.now().uptimeNanoseconds / 1000
            if nowUs >= pong.clientTsUs {
                let rtt = Double(nowUs - pong.clientTsUs) / 1000.0
                DispatchQueue.main.async {
                    self.rttMs = rtt
                }
            }
        case .error:
            let info = try FlikProtocol.decodeError(packet.payload)
            handleDisconnect("PC Error (\(info.code)): \(info.message)")
        case .hello, .ping:
            break
        }
    }

    private func startPingTimer(on conn: NWConnection) {
        pingTimer?.cancel()
        let timer = DispatchSource.makeTimerSource(queue: netQueue)
        timer.schedule(deadline: .now() + .seconds(1), repeating: .seconds(1))
        timer.setEventHandler { [weak self, weak conn] in
            guard let self, let conn, self.connection === conn else { return }
            let tsUs = DispatchTime.now().uptimeNanoseconds / 1000
            let pkt = FlikProtocol.encodePing(clientTsUs: tsUs)
            conn.send(content: pkt, completion: .contentProcessed { _ in })
        }
        pingTimer = timer
        timer.resume()
    }

    private func updateBitrateIfNeeded() {
        let now = DispatchTime.now().uptimeNanoseconds
        let elapsed = now - statsWindowStart
        guard elapsed >= 1_000_000_000 else { return }
        let kbps = Int((Double(bytesInWindow) * 8.0 * 1_000_000_000.0) / Double(elapsed) / 1000.0)
        bytesInWindow = 0
        statsWindowStart = now
        DispatchQueue.main.async {
            self.bitrateKbps = kbps
        }
    }

    private func handleDisconnect(_ reason: String) {
        pingTimer?.cancel()
        pingTimer = nil
        connection?.cancel()
        connection = nil
        handshakeDone = false
        recvBuffer.removeAll(keepingCapacity: false)

        let keepListening = (listener != nil)
        DispatchQueue.main.async {
            self.errorMessage = reason
            self.fps = 0
            self.bitrateKbps = 0
            self.rttMs = 0
            self.state = keepListening ? .listeningUsb : .disconnected
        }
    }
}
