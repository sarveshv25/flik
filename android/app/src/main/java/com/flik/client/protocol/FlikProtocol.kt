package com.flik.client.protocol

import java.io.DataInputStream
import java.io.EOFException
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.nio.charset.StandardCharsets

object FlikProtocol {
    val MAGIC = byteArrayOf('F'.code.toByte(), 'L'.code.toByte(), 'I'.code.toByte(), 'K'.code.toByte())
    const val VERSION: Byte = 1
    const val HEADER_SIZE = 16
    const val DEFAULT_PORT = 27183
    const val MAX_PAYLOAD_LEN = 16 * 1024 * 1024

    const val FLAG_KEYFRAME = 0x0001

    const val MSG_HELLO: Byte = 0x01
    const val MSG_HELLO_ACK: Byte = 0x02
    const val MSG_VIDEO_CONFIG: Byte = 0x03
    const val MSG_VIDEO_FRAME: Byte = 0x04
    const val MSG_PING: Byte = 0x05
    const val MSG_PONG: Byte = 0x06
    const val MSG_ERROR: Byte = 0x7F

    data class Packet(
        val msgType: Byte,
        val flags: Int,
        val payload: ByteArray,
        val reserved: Long,
    )

    data class HelloAck(val status: Int, val serverName: String)

    data class VideoConfig(
        val width: Int,
        val height: Int,
        val fps: Int,
        val codec: Int,
    )

    data class VideoFrame(
        val seq: Long,
        val ptsUs: Long,
        val isKeyframe: Boolean,
        val data: ByteArray,
    )

    data class Pong(val clientTsUs: Long, val serverTsUs: Long)

    data class ErrorInfo(val code: Int, val message: String)

    class ProtocolException(message: String) : Exception(message)

    fun pack(
        msgType: Byte,
        payload: ByteArray = ByteArray(0),
        flags: Int = 0,
        reserved: Int = 0,
    ): ByteArray {
        val buf = ByteBuffer.allocate(HEADER_SIZE + payload.size).order(ByteOrder.BIG_ENDIAN)
        buf.put(MAGIC)
        buf.put(VERSION)
        buf.put(msgType)
        buf.putShort((flags and 0xFFFF).toShort())
        buf.putInt(payload.size)
        buf.putInt(reserved)
        buf.put(payload)
        return buf.array()
    }

    @Throws(EOFException::class, ProtocolException::class)
    fun readPacket(input: DataInputStream): Packet {
        val header = ByteArray(HEADER_SIZE)
        input.readFully(header)
        val buf = ByteBuffer.wrap(header).order(ByteOrder.BIG_ENDIAN)

        for (i in 0 until 4) {
            if (buf.get() != MAGIC[i]) {
                throw ProtocolException("Invalid packet magic (not a Flik server)")
            }
        }
        val version = buf.get()
        if (version != VERSION) {
            throw ProtocolException("Unsupported protocol version: $version")
        }
        val msgType = buf.get()
        val flags = buf.short.toInt() and 0xFFFF
        val payloadLen = buf.int.toLong() and 0xFFFFFFFFL
        val reserved = buf.int.toLong() and 0xFFFFFFFFL

        if (payloadLen > MAX_PAYLOAD_LEN) {
            throw ProtocolException("Payload exceeds limit: $payloadLen bytes")
        }

        val payload = ByteArray(payloadLen.toInt())
        if (payload.isNotEmpty()) {
            input.readFully(payload)
        }
        return Packet(msgType = msgType, flags = flags, payload = payload, reserved = reserved)
    }

    fun encodeHello(clientName: String): ByteArray {
        val nameBytes = clientName.toByteArray(StandardCharsets.UTF_8)
        val cappedLen = minOf(nameBytes.size, 255)
        val buf = ByteBuffer.allocate(2 + cappedLen).order(ByteOrder.BIG_ENDIAN)
        buf.putShort(cappedLen.toShort())
        buf.put(nameBytes, 0, cappedLen)
        return pack(MSG_HELLO, buf.array())
    }

    fun encodePing(clientTsUs: Long): ByteArray {
        val buf = ByteBuffer.allocate(8).order(ByteOrder.BIG_ENDIAN)
        buf.putLong(clientTsUs)
        return pack(MSG_PING, buf.array())
    }

    fun decodeHelloAck(payload: ByteArray): HelloAck {
        if (payload.size < 3) throw ProtocolException("HELLO_ACK payload too short")
        val buf = ByteBuffer.wrap(payload).order(ByteOrder.BIG_ENDIAN)
        val status = buf.get().toInt() and 0xFF
        val nameLen = buf.short.toInt() and 0xFFFF
        if (payload.size < 3 + nameLen) throw ProtocolException("HELLO_ACK truncated")
        val name = String(payload, 3, nameLen, StandardCharsets.UTF_8)
        return HelloAck(status = status, serverName = name)
    }

    fun decodeVideoConfig(payload: ByteArray): VideoConfig {
        if (payload.size < 8) throw ProtocolException("VIDEO_CONFIG payload too short")
        val buf = ByteBuffer.wrap(payload).order(ByteOrder.BIG_ENDIAN)
        val width = buf.short.toInt() and 0xFFFF
        val height = buf.short.toInt() and 0xFFFF
        val fps = buf.short.toInt() and 0xFFFF
        val codec = buf.get().toInt() and 0xFF
        return VideoConfig(width = width, height = height, fps = fps, codec = codec)
    }

    fun decodeVideoFrame(packet: Packet): VideoFrame {
        if (packet.payload.size < 12) throw ProtocolException("VIDEO_FRAME payload too short")
        val buf = ByteBuffer.wrap(packet.payload).order(ByteOrder.BIG_ENDIAN)
        val seq = buf.int.toLong() and 0xFFFFFFFFL
        val ptsUs = buf.long
        val data = packet.payload.copyOfRange(12, packet.payload.size)
        val isKeyframe = (packet.flags and FLAG_KEYFRAME) != 0
        return VideoFrame(seq = seq, ptsUs = ptsUs, isKeyframe = isKeyframe, data = data)
    }

    fun decodePong(payload: ByteArray): Pong {
        if (payload.size < 16) throw ProtocolException("PONG payload too short")
        val buf = ByteBuffer.wrap(payload).order(ByteOrder.BIG_ENDIAN)
        return Pong(clientTsUs = buf.long, serverTsUs = buf.long)
    }

    fun decodeError(payload: ByteArray): ErrorInfo {
        if (payload.size < 4) throw ProtocolException("ERROR payload too short")
        val buf = ByteBuffer.wrap(payload).order(ByteOrder.BIG_ENDIAN)
        val code = buf.short.toInt() and 0xFFFF
        val msgLen = buf.short.toInt() and 0xFFFF
        if (payload.size < 4 + msgLen) throw ProtocolException("ERROR payload truncated")
        val message = String(payload, 4, msgLen, StandardCharsets.UTF_8)
        return ErrorInfo(code = code, message = message)
    }
}
