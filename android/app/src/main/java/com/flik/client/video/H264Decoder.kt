package com.flik.client.video

import android.media.MediaCodec
import android.media.MediaFormat
import android.os.Build
import android.view.Surface
import com.flik.client.protocol.FlikProtocol.VideoFrame
import java.util.concurrent.locks.ReentrantLock
import kotlin.concurrent.withLock
import kotlin.math.max

/**
 * Low-latency hardware H.264 decoder backed by Android MediaCodec and a SurfaceView Surface.
 *
 * Uses a tiny bounded frame queue; if decoding falls behind, queued non-keyframes are
 * discarded and decoding skips directly to the next IDR keyframe.
 */
class H264Decoder(
    private val width: Int,
    private val height: Int,
    private val surface: Surface,
    private val onStatsUpdate: (renderedFps: Int, droppedFrames: Long) -> Unit,
    private val onError: (String) -> Unit,
) {
    companion object {
        private const val MAX_QUEUE_SIZE = 4
        private const val CODEC_TIMEOUT_US = 10_000L
    }

    private val lock = ReentrantLock()
    private val hasFrame = lock.newCondition()
    private val queue = ArrayDeque<VideoFrame>(MAX_QUEUE_SIZE)
    private var waitingForKeyframe = true

    @Volatile
    private var running = false
    @Volatile
    private var droppedFrames = 0L

    private var codec: MediaCodec? = null
    private var feedThread: Thread? = null
    private var drainThread: Thread? = null

    fun start() {
        if (running) return
        val format = MediaFormat.createVideoFormat(MediaFormat.MIMETYPE_VIDEO_AVC, width, height).apply {
            setInteger(MediaFormat.KEY_MAX_INPUT_SIZE, max(width * height, 512 * 1024))
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                setInteger(MediaFormat.KEY_LOW_LATENCY, 1)
            }
        }

        val decoder = MediaCodec.createDecoderByType(MediaFormat.MIMETYPE_VIDEO_AVC)
        decoder.configure(format, surface, null, 0)
        decoder.start()

        codec = decoder
        running = true
        waitingForKeyframe = true

        feedThread = Thread({ feedLoop(decoder) }, "flik-h264-feed").apply { start() }
        drainThread = Thread({ drainLoop(decoder) }, "flik-h264-drain").apply { start() }
    }

    fun enqueue(frame: VideoFrame) {
        if (!running) return
        lock.withLock {
            if (waitingForKeyframe) {
                if (!frame.isKeyframe) {
                    droppedFrames++
                    return
                }
                waitingForKeyframe = false
            }

            if (queue.size >= MAX_QUEUE_SIZE) {
                // Behind real-time: clear stale frames and jump to the next keyframe.
                droppedFrames += queue.size
                queue.clear()
                if (!frame.isKeyframe) {
                    waitingForKeyframe = true
                    droppedFrames++
                    return
                }
            }

            queue.addLast(frame)
            hasFrame.signal()
        }
    }

    fun stop() {
        running = false
        lock.withLock {
            queue.clear()
            hasFrame.signalAll()
        }
        try {
            feedThread?.join(1000)
        } catch (_: InterruptedException) {
        }
        try {
            drainThread?.join(1000)
        } catch (_: InterruptedException) {
        }
        feedThread = null
        drainThread = null

        codec?.let { mc ->
            try {
                mc.stop()
            } catch (_: IllegalStateException) {
            }
            try {
                mc.release()
            } catch (_: IllegalStateException) {
            }
        }
        codec = null
    }

    private fun feedLoop(decoder: MediaCodec) {
        while (running) {
            val frame = lock.withLock {
                while (running && queue.isEmpty()) {
                    hasFrame.await()
                }
                if (!running) null else queue.removeFirst()
            } ?: break

            try {
                val inputIndex = decoder.dequeueInputBuffer(CODEC_TIMEOUT_US)
                if (inputIndex >= 0) {
                    val inputBuffer = decoder.getInputBuffer(inputIndex)
                    if (inputBuffer != null) {
                        inputBuffer.clear()
                        if (frame.data.size <= inputBuffer.capacity()) {
                            inputBuffer.put(frame.data)
                            val flags = if (frame.isKeyframe) MediaCodec.BUFFER_FLAG_KEY_FRAME else 0
                            decoder.queueInputBuffer(
                                inputIndex,
                                0,
                                frame.data.size,
                                frame.ptsUs,
                                flags,
                            )
                        } else {
                            // Oversized frame: return empty buffer and skip to next keyframe
                            decoder.queueInputBuffer(inputIndex, 0, 0, 0L, 0)
                            lock.withLock { waitingForKeyframe = true }
                            droppedFrames++
                        }
                    }
                } else {
                    // Decoder input saturated -> drop and resync on next keyframe
                    lock.withLock {
                        droppedFrames += queue.size + 1
                        queue.clear()
                        waitingForKeyframe = true
                    }
                }
            } catch (e: IllegalStateException) {
                if (running) {
                    onError("Decoder input error: ${e.message}")
                }
                break
            }
        }
    }

    private fun drainLoop(decoder: MediaCodec) {
        val info = MediaCodec.BufferInfo()
        var frameCount = 0
        var windowStartNs = System.nanoTime()

        while (running) {
            try {
                val outIndex = decoder.dequeueOutputBuffer(info, CODEC_TIMEOUT_US)
                if (outIndex >= 0) {
                    // Render immediately to Surface for lowest latency
                    decoder.releaseOutputBuffer(outIndex, true)
                    frameCount++
                }
                val now = System.nanoTime()
                val elapsedNs = now - windowStartNs
                if (elapsedNs >= 1_000_000_000L) {
                    val fps = ((frameCount * 1_000_000_000.0) / elapsedNs).toInt()
                    onStatsUpdate(fps, droppedFrames)
                    frameCount = 0
                    windowStartNs = now
                }
            } catch (e: IllegalStateException) {
                if (running) {
                    onError("Decoder output error: ${e.message}")
                }
                break
            }
        }
    }
}
