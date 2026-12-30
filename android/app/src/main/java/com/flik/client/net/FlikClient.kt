package com.flik.client.net

import android.os.Build
import com.flik.client.protocol.FlikProtocol
import com.flik.client.protocol.FlikProtocol.VideoConfig
import com.flik.client.protocol.FlikProtocol.VideoFrame
import java.io.BufferedInputStream
import java.io.DataInputStream
import java.io.EOFException
import java.io.OutputStream
import java.net.ConnectException
import java.net.InetSocketAddress
import java.net.Socket
import java.net.SocketTimeoutException

/**
 * USB TCP client connecting to `127.0.0.1:27183` via `adb reverse`.
 */
class FlikClient(
    private val host: String = "127.0.0.1",
    private val port: Int = FlikProtocol.DEFAULT_PORT,
    private val listener: Listener,
) {
    interface Listener {
        fun onConnecting()
        fun onConnected(serverName: String)
        fun onVideoConfig(config: VideoConfig)
        fun onVideoFrame(frame: VideoFrame)
        fun onNetworkStats(bitrateKbps: Int, rttMs: Float)
        fun onDisconnected(reason: String?)
    }

    @Volatile
    private var running = false
    private var socket: Socket? = null
    private var outStream: OutputStream? = null
    private val writeLock = Any()
    private var ioThread: Thread? = null
    private var pingThread: Thread? = null

    fun connect() {
        if (running) return
        running = true
        ioThread = Thread({ runClient() }, "flik-tcp-client").apply { start() }
    }

    fun disconnect() {
        running = false
        try {
            socket?.close()
        } catch (_: Exception) {
        }
        ioThread?.interrupt()
        pingThread?.interrupt()
    }

    private fun runClient() {
        listener.onConnecting()
        var disconnectReason: String? = null
        try {
            val sock = Socket()
            sock.tcpNoDelay = true
            sock.connect(InetSocketAddress(host, port), 4000)
            socket = sock
            outStream = sock.getOutputStream()

            val input = DataInputStream(BufferedInputStream(sock.getInputStream(), 65536))
            val deviceName = "${Build.MANUFACTURER} ${Build.MODEL}".trim()
            sendRaw(FlikProtocol.encodeHello(deviceName))

            val ackPkt = FlikProtocol.readPacket(input)
            if (ackPkt.msgType == FlikProtocol.MSG_ERROR) {
                val err = FlikProtocol.decodeError(ackPkt.payload)
                throw IllegalStateException(err.message)
            }
            if (ackPkt.msgType != FlikProtocol.MSG_HELLO_ACK) {
                throw IllegalStateException("Unexpected handshake packet: ${ackPkt.msgType}")
            }
            val ack = FlikProtocol.decodeHelloAck(ackPkt.payload)
            if (ack.status != 0) {
                throw IllegalStateException("Server rejected connection (status=${ack.status})")
            }

            listener.onConnected(ack.serverName)
            startPingLoop()

            var bytesInWindow = 0L
            var windowStartNs = System.nanoTime()
            var latestRttMs = 0f

            while (running) {
                val pkt = FlikProtocol.readPacket(input)
                bytesInWindow += FlikProtocol.HEADER_SIZE + pkt.payload.size

                when (pkt.msgType) {
                    FlikProtocol.MSG_VIDEO_CONFIG -> {
                        val cfg = FlikProtocol.decodeVideoConfig(pkt.payload)
                        listener.onVideoConfig(cfg)
                    }
                    FlikProtocol.MSG_VIDEO_FRAME -> {
                        val frame = FlikProtocol.decodeVideoFrame(pkt)
                        listener.onVideoFrame(frame)
                    }
                    FlikProtocol.MSG_PONG -> {
                        val pong = FlikProtocol.decodePong(pkt.payload)
                        val nowUs = System.nanoTime() / 1000L
                        if (nowUs >= pong.clientTsUs) {
                            latestRttMs = (nowUs - pong.clientTsUs) / 1000f
                        }
                    }
                    FlikProtocol.MSG_ERROR -> {
                        val err = FlikProtocol.decodeError(pkt.payload)
                        disconnectReason = "PC Error (${err.code}): ${err.message}"
                        break
                    }
                }

                val now = System.nanoTime()
                val elapsedNs = now - windowStartNs
                if (elapsedNs >= 1_000_000_000L) {
                    val kbps = ((bytesInWindow * 8.0 * 1_000_000_000.0) / elapsedNs / 1000.0).toInt()
                    listener.onNetworkStats(kbps, latestRttMs)
                    bytesInWindow = 0L
                    windowStartNs = now
                }
            }
        } catch (_: EOFException) {
            if (running) disconnectReason = "PC closed the stream."
        } catch (_: ConnectException) {
            disconnectReason =
                "Could not reach PC on 127.0.0.1:$port. Make sure `python -m flik_pc.main` is running and `adb reverse tcp:$port tcp:$port` succeeded."
        } catch (_: SocketTimeoutException) {
            disconnectReason = "Connection timed out. Check USB cable and PC server."
        } catch (e: Exception) {
            if (running) {
                disconnectReason = e.message ?: "Connection error"
            }
        } finally {
            running = false
            try {
                socket?.close()
            } catch (_: Exception) {
            }
            socket = null
            outStream = null
            listener.onDisconnected(disconnectReason)
        }
    }

    private fun startPingLoop() {
        pingThread = Thread({
            while (running) {
                try {
                    sendRaw(FlikProtocol.encodePing(System.nanoTime() / 1000L))
                    Thread.sleep(1000L)
                } catch (_: InterruptedException) {
                    break
                } catch (_: Exception) {
                    break
                }
            }
        }, "flik-ping").apply { start() }
    }

    private fun sendRaw(bytes: ByteArray) {
        synchronized(writeLock) {
            val out = outStream ?: return
            out.write(bytes)
            out.flush()
        }
    }
}
