import Foundation

enum FlikProtocol {
    static let magic: [UInt8] = [0x46, 0x4C, 0x49, 0x4B] // "FLIK"
    static let version: UInt8 = 1
    static let headerSize = 16
    static let defaultPort: UInt16 = 27183
    static let maxPayloadLen = 16 * 1024 * 1024

    static let flagKeyframe: UInt16 = 0x0001

    enum MsgType: UInt8 {
        case hello = 0x01
        case helloAck = 0x02
        case videoConfig = 0x03
        case videoFrame = 0x04
        case ping = 0x05
        case pong = 0x06
        case error = 0x7F
    }

    struct Packet {
        let msgType: UInt8
        let flags: UInt16
        let payload: Data
        let reserved: UInt32
    }

    struct HelloAck {
        let status: UInt8
        let serverName: String
    }

    struct VideoConfig {
        let width: Int
        let height: Int
        let fps: Int
        let codec: Int
    }

    struct VideoFrame {
        let seq: UInt32
        let ptsUs: UInt64
        let isKeyframe: Bool
        let data: Data
    }

    struct Pong {
        let clientTsUs: UInt64
        let serverTsUs: UInt64
    }

    struct ErrorInfo {
        let code: UInt16
        let message: String
    }

    enum ProtocolError: LocalizedError {
        case invalidMagic
        case unsupportedVersion(UInt8)
        case payloadTooLarge(Int)
        case malformedPayload(String)

        var errorDescription: String? {
            switch self {
            case .invalidMagic:
                return "Invalid packet magic (not a Flik server)"
            case .unsupportedVersion(let v):
                return "Unsupported Flik protocol version: \(v)"
            case .payloadTooLarge(let size):
                return "Payload exceeds 16 MiB limit (\(size) bytes)"
            case .malformedPayload(let msg):
                return "Malformed packet: \(msg)"
            }
        }
    }

    static func pack(msgType: MsgType, payload: Data = Data(), flags: UInt16 = 0, reserved: UInt32 = 0) -> Data {
        var out = Data(capacity: headerSize + payload.count)
        out.append(contentsOf: magic)
        out.append(version)
        out.append(msgType.rawValue)
        out.appendUInt16BE(flags)
        out.appendUInt32BE(UInt32(payload.count))
        out.appendUInt32BE(reserved)
        out.append(payload)
        return out
    }

    static func tryPopPacket(from buffer: inout Data) throws -> Packet? {
        guard buffer.count >= headerSize else { return nil }

        let base = buffer.startIndex
        for i in 0..<4 {
            if buffer[base + i] != magic[i] {
                throw ProtocolError.invalidMagic
            }
        }

        let ver = buffer[base + 4]
        guard ver == version else {
            throw ProtocolError.unsupportedVersion(ver)
        }

        let msgType = buffer[base + 5]
        let flags = buffer.readUInt16BE(at: base + 6)
        let payloadLen = Int(buffer.readUInt32BE(at: base + 8))
        let reserved = buffer.readUInt32BE(at: base + 12)

        guard payloadLen <= maxPayloadLen else {
            throw ProtocolError.payloadTooLarge(payloadLen)
        }

        let totalSize = headerSize + payloadLen
        guard buffer.count >= totalSize else { return nil }

        let payloadStart = base + headerSize
        let payloadEnd = base + totalSize
        let payload = buffer.subdata(in: payloadStart..<payloadEnd)
        buffer.removeFirst(totalSize)

        return Packet(msgType: msgType, flags: flags, payload: payload, reserved: reserved)
    }

    static func encodeHello(clientName: String) -> Data {
        let nameBytes = Data(clientName.utf8.prefix(255))
        var payload = Data(capacity: 2 + nameBytes.count)
        payload.appendUInt16BE(UInt16(nameBytes.count))
        payload.append(nameBytes)
        return pack(msgType: .hello, payload: payload)
    }

    static func encodePing(clientTsUs: UInt64) -> Data {
        var payload = Data(capacity: 8)
        payload.appendUInt64BE(clientTsUs)
        return pack(msgType: .ping, payload: payload)
    }

    static func decodeHelloAck(_ payload: Data) throws -> HelloAck {
        guard payload.count >= 3 else {
            throw ProtocolError.malformedPayload("HELLO_ACK too short")
        }
        let base = payload.startIndex
        let status = payload[base]
        let nameLen = Int(payload.readUInt16BE(at: base + 1))
        guard payload.count >= 3 + nameLen else {
            throw ProtocolError.malformedPayload("HELLO_ACK truncated")
        }
        let nameData = payload.subdata(in: (base + 3)..<(base + 3 + nameLen))
        let name = String(data: nameData, encoding: .utf8) ?? "Flik-PC"
        return HelloAck(status: status, serverName: name)
    }

    static func decodeVideoConfig(_ payload: Data) throws -> VideoConfig {
        guard payload.count >= 8 else {
            throw ProtocolError.malformedPayload("VIDEO_CONFIG too short")
        }
        let base = payload.startIndex
        let width = Int(payload.readUInt16BE(at: base))
        let height = Int(payload.readUInt16BE(at: base + 2))
        let fps = Int(payload.readUInt16BE(at: base + 4))
        let codec = Int(payload[base + 6])
        return VideoConfig(width: width, height: height, fps: fps, codec: codec)
    }

    static func decodeVideoFrame(_ packet: Packet) throws -> VideoFrame {
        let payload = packet.payload
        guard payload.count >= 12 else {
            throw ProtocolError.malformedPayload("VIDEO_FRAME too short")
        }
        let base = payload.startIndex
        let seq = payload.readUInt32BE(at: base)
        let ptsUs = payload.readUInt64BE(at: base + 4)
        let data = payload.subdata(in: (base + 12)..<payload.endIndex)
        let isKeyframe = (packet.flags & flagKeyframe) != 0
        return VideoFrame(seq: seq, ptsUs: ptsUs, isKeyframe: isKeyframe, data: data)
    }

    static func decodePong(_ payload: Data) throws -> Pong {
        guard payload.count >= 16 else {
            throw ProtocolError.malformedPayload("PONG too short")
        }
        let base = payload.startIndex
        return Pong(
            clientTsUs: payload.readUInt64BE(at: base),
            serverTsUs: payload.readUInt64BE(at: base + 8)
        )
    }

    static func decodeError(_ payload: Data) throws -> ErrorInfo {
        guard payload.count >= 4 else {
            throw ProtocolError.malformedPayload("ERROR too short")
        }
        let base = payload.startIndex
        let code = payload.readUInt16BE(at: base)
        let msgLen = Int(payload.readUInt16BE(at: base + 2))
        guard payload.count >= 4 + msgLen else {
            throw ProtocolError.malformedPayload("ERROR truncated")
        }
        let msgData = payload.subdata(in: (base + 4)..<(base + 4 + msgLen))
        let msg = String(data: msgData, encoding: .utf8) ?? "Unknown PC error"
        return ErrorInfo(code: code, message: msg)
    }
}

private extension Data {
    func readUInt16BE(at offset: Int) -> UInt16 {
        (UInt16(self[offset]) << 8) | UInt16(self[offset + 1])
    }

    func readUInt32BE(at offset: Int) -> UInt32 {
        (UInt32(self[offset]) << 24)
            | (UInt32(self[offset + 1]) << 16)
            | (UInt32(self[offset + 2]) << 8)
            | UInt32(self[offset + 3])
    }

    func readUInt64BE(at offset: Int) -> UInt64 {
        var value: UInt64 = 0
        for i in 0..<8 {
            value = (value << 8) | UInt64(self[offset + i])
        }
        return value
    }

    mutating func appendUInt16BE(_ value: UInt16) {
        append(UInt8((value >> 8) & 0xFF))
        append(UInt8(value & 0xFF))
    }

    mutating func appendUInt32BE(_ value: UInt32) {
        append(UInt8((value >> 24) & 0xFF))
        append(UInt8((value >> 16) & 0xFF))
        append(UInt8((value >> 8) & 0xFF))
        append(UInt8(value & 0xFF))
    }

    mutating func appendUInt64BE(_ value: UInt64) {
        for shift in stride(from: 56, through: 0, by: -8) {
            append(UInt8((value >> shift) & 0xFF))
        }
    }
}
