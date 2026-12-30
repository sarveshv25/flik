package com.flik.client

import android.content.res.Configuration
import android.os.Bundle
import android.view.Surface
import android.view.SurfaceHolder
import android.view.View
import android.view.WindowManager
import androidx.appcompat.app.AppCompatActivity
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import java.util.Locale
import com.flik.client.databinding.ActivityMainBinding
import com.flik.client.net.FlikClient
import com.flik.client.protocol.FlikProtocol.VideoConfig
import com.flik.client.protocol.FlikProtocol.VideoFrame
import com.flik.client.video.H264Decoder

class MainActivity : AppCompatActivity(), SurfaceHolder.Callback, FlikClient.Listener {

    private lateinit var binding: ActivityMainBinding
    private var client: FlikClient? = null
    private var decoder: H264Decoder? = null

    private var currentSurface: Surface? = null
    private var pendingConfig: VideoConfig? = null
    private var isConnected = false
    private var isFullscreen = false
    private var showDebugOverlay = true

    @Volatile
    private var latestFps = 0
    @Volatile
    private var latestDropped = 0L
    @Volatile
    private var latestBitrateKbps = 0
    @Volatile
    private var latestRttMs = 0f

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        binding = ActivityMainBinding.inflate(layoutInflater)
        setContentView(binding.root)

        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        binding.videoSurface.holder.addCallback(this)

        binding.btnConnect.setOnClickListener {
            if (client != null) {
                disconnectStream()
            } else {
                connectStream()
            }
        }

        binding.btnDebug.setOnClickListener {
            showDebugOverlay = !showDebugOverlay
            binding.debugOverlay.visibility = if (showDebugOverlay) View.VISIBLE else View.GONE
        }

        binding.btnFullscreen.setOnClickListener {
            setFullscreen(!isFullscreen)
        }

        binding.videoSurface.setOnClickListener {
            if (isConnected) {
                val visible = binding.controlBar.visibility == View.VISIBLE
                binding.controlBar.visibility = if (visible) View.GONE else View.VISIBLE
            }
        }

        updateDebugText()
    }

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        binding.videoSurface.requestLayout()
    }

    override fun onDestroy() {
        disconnectStream()
        super.onDestroy()
    }

    private fun connectStream() {
        binding.errorBanner.visibility = View.GONE
        binding.btnConnect.text = getString(R.string.disconnect)
        binding.statusText.text = getString(R.string.status_connecting)
        val c = FlikClient(listener = this)
        client = c
        c.connect()
    }

    private fun disconnectStream() {
        client?.disconnect()
        client = null
        stopDecoder()
        pendingConfig = null
        isConnected = false
        runOnUiThread {
            binding.btnConnect.text = getString(R.string.connect_usb)
            binding.statusText.text = getString(R.string.status_disconnected)
            binding.guideCard.visibility = View.VISIBLE
            binding.controlBar.visibility = View.VISIBLE
        }
    }

    private fun setFullscreen(enable: Boolean) {
        isFullscreen = enable
        val controller = WindowCompat.getInsetsController(window, window.decorView)
        controller.systemBarsBehavior =
            WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
        if (enable) {
            controller.hide(WindowInsetsCompat.Type.systemBars())
            if (isConnected) binding.controlBar.visibility = View.GONE
        } else {
            controller.show(WindowInsetsCompat.Type.systemBars())
            binding.controlBar.visibility = View.VISIBLE
        }
    }

    // --- SurfaceHolder.Callback ---

    override fun surfaceCreated(holder: SurfaceHolder) {
        currentSurface = holder.surface
        val cfg = pendingConfig
        if (cfg != null && decoder == null) {
            startDecoder(cfg, holder.surface)
        }
    }

    override fun surfaceChanged(holder: SurfaceHolder, format: Int, width: Int, height: Int) {
        currentSurface = holder.surface
    }

    override fun surfaceDestroyed(holder: SurfaceHolder) {
        currentSurface = null
        stopDecoder()
    }

    // --- FlikClient.Listener ---

    override fun onConnecting() {
        runOnUiThread {
            binding.statusText.text = getString(R.string.status_connecting)
        }
    }

    override fun onConnected(serverName: String) {
        isConnected = true
        runOnUiThread {
            binding.statusText.text = "${getString(R.string.status_connected)}: $serverName (USB)"
            binding.guideCard.visibility = View.GONE
            binding.errorBanner.visibility = View.GONE
        }
    }

    override fun onVideoConfig(config: VideoConfig) {
        pendingConfig = config
        runOnUiThread {
            binding.videoSurface.setVideoSize(config.width, config.height)
            val surface = currentSurface
            if (surface != null) {
                stopDecoder()
                startDecoder(config, surface)
            }
            updateDebugText()
        }
    }

    override fun onVideoFrame(frame: VideoFrame) {
        decoder?.enqueue(frame)
    }

    override fun onNetworkStats(bitrateKbps: Int, rttMs: Float) {
        latestBitrateKbps = bitrateKbps
        latestRttMs = rttMs
        runOnUiThread { updateDebugText() }
    }

    override fun onDisconnected(reason: String?) {
        stopDecoder()
        client = null
        pendingConfig = null
        isConnected = false
        runOnUiThread {
            binding.btnConnect.text = getString(R.string.connect_usb)
            binding.statusText.text = getString(R.string.status_disconnected)
            binding.guideCard.visibility = View.VISIBLE
            binding.controlBar.visibility = View.VISIBLE
            if (!reason.isNullOrBlank()) {
                binding.errorBanner.text = reason
                binding.errorBanner.visibility = View.VISIBLE
            }
            latestFps = 0
            latestBitrateKbps = 0
            latestRttMs = 0f
            updateDebugText()
        }
    }

    private fun startDecoder(config: VideoConfig, surface: Surface) {
        val dec = H264Decoder(
            width = config.width,
            height = config.height,
            surface = surface,
            onStatsUpdate = { fps, dropped ->
                latestFps = fps
                latestDropped = dropped
                runOnUiThread { updateDebugText() }
            },
            onError = { msg ->
                runOnUiThread {
                    binding.errorBanner.text = msg
                    binding.errorBanner.visibility = View.VISIBLE
                }
            },
        )
        dec.start()
        decoder = dec
    }

    private fun stopDecoder() {
        decoder?.stop()
        decoder = null
    }

    private fun updateDebugText() {
        val cfg = pendingConfig
        val res = if (cfg != null) "${cfg.width}x${cfg.height}@${cfg.fps}" else "--"
        val bitrateStr = if (latestBitrateKbps >= 1000) {
            String.format(Locale.US, "%.2f Mbps", latestBitrateKbps / 1000f)
        } else {
            "$latestBitrateKbps kbps"
        }
        binding.debugOverlay.text = String.format(
            Locale.US,
            "Res: %s | FPS: %d | Bitrate: %s | Delay: %.1f ms | Drop: %d",
            res,
            latestFps,
            bitrateStr,
            latestRttMs,
            latestDropped,
        )
    }
}
