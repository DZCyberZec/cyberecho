package it.cyberzec.cybertick

import android.Manifest
import android.annotation.SuppressLint
import android.app.admin.DevicePolicyManager
import android.content.ComponentName
import android.content.Context
import android.content.pm.PackageManager
import android.graphics.ImageFormat
import android.graphics.Rect
import android.graphics.YuvImage
import android.hardware.camera2.CameraCaptureSession
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraDevice
import android.hardware.camera2.CameraManager
import android.hardware.camera2.CaptureRequest
import android.media.ImageReader
import android.media.MediaCodec
import android.media.MediaCodecInfo
import android.media.MediaFormat
import android.os.Bundle
import android.os.Handler
import android.os.HandlerThread
import android.os.SystemClock
import android.util.Log
import android.util.Range
import android.util.Size
import android.view.Surface
import java.io.ByteArrayOutputStream
import java.nio.ByteBuffer
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.concurrent.thread

/**
 * The kitchen camera on request (HANDOFF §12bb, ECHO-CAMERA-PLAN): nothing on screen and no sound (the user's choice), nothing on disk.
 * - [photo]: one JPEG after auto exposure has settled (~0.45 s), returned in memory; RemoteCommands posts it to the server.
 * - [live]: Camera2 straight into the hardware H.264 encoder (its input Surface, no copy), published over RTSP to MediaMTX
 *   (`cucina` path) for Home Assistant. It runs while the server renews it (camera_live on, every 60 s while someone watches)
 *   and stops at the first of: camera_live off, [LEASE_MS] without a renewal, MediaMTX hanging up, an encoder or network error.
 * One user of the camera at a time: a photo during the live (or the reverse) is refused as "busy".
 */
object CameraShare {
    const val TAG = "CyberTickCam"
    const val LEASE_MS = 180_000L
    private const val SETTLE_FRAMES = 12
    private const val SETTLE_MS = 450L
    private const val DARK_MEAN = 6.0 // shortcut: no app API reads the lens cover switch, so a black settled frame counts as "closed"
    private val busy = AtomicBoolean(false)
    @Volatile private var stop = false
    @Volatile private var leaseUntil = 0L
    @Volatile var liveRunning = false; private set
    @Volatile private var ending = false // the stream loop is over, the camera is being closed
    @Volatile private var again = false

    private fun grant(ctx: Context) {
        if (ctx.checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED || !DeviceOwner.active(ctx)) return
        runCatching {
            ctx.getSystemService(DevicePolicyManager::class.java).setPermissionGrantState(ComponentName(ctx, AdminReceiver::class.java),
                ctx.packageName, Manifest.permission.CAMERA, DevicePolicyManager.PERMISSION_GRANT_STATE_GRANTED)
        }
    }

    private fun front(ctx: Context): Pair<CameraManager, String> {
        grant(ctx)
        if (ctx.checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) error("no camera permission")
        val cm = ctx.getSystemService(CameraManager::class.java)
        val ids = cm.cameraIdList // empty while privacy cuts the camera's power
        val id = ids.firstOrNull { cm.getCameraCharacteristics(it).get(CameraCharacteristics.LENS_FACING) == CameraCharacteristics.LENS_FACING_FRONT }
            ?: ids.firstOrNull() ?: error("closed")
        return cm to id
    }

    private fun sizes(cm: CameraManager, id: String, offered: (android.hardware.camera2.params.StreamConfigurationMap) -> Array<Size>?): List<Size> {
        val have = cm.getCameraCharacteristics(id).get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP)?.let(offered).orEmpty()
        return listOf(Size(1280, 720), Size(640, 480)).filter { it in have }.ifEmpty { error("no 720p/480p output") }
    }

    /** Camera opened and a repeating request running on [surface]; null if any step failed within 5 s. Call on [hd]'s thread's peer. */
    @SuppressLint("MissingPermission") // front() checked it
    @Suppress("DEPRECATION") // createCaptureSession(List, …): the API 30 form
    private fun open(cm: CameraManager, id: String, surface: Surface, hd: Handler, template: Int, fps: Range<Int>?): Pair<CameraDevice?, CameraCaptureSession?> {
        val ready = CountDownLatch(1)
        var dev: CameraDevice? = null; var session: CameraCaptureSession? = null
        cm.openCamera(id, object : CameraDevice.StateCallback() {
            override fun onOpened(d: CameraDevice) {
                dev = d
                runCatching {
                    d.createCaptureSession(listOf(surface), object : CameraCaptureSession.StateCallback() {
                        override fun onConfigured(s: CameraCaptureSession) {
                            runCatching {
                                val rq = d.createCaptureRequest(template).apply {
                                    addTarget(surface); fps?.let { set(CaptureRequest.CONTROL_AE_TARGET_FPS_RANGE, it) }
                                }.build()
                                s.setRepeatingRequest(rq, null, hd); session = s
                            }.onFailure { Log.e(TAG, "repeating request: ${it.message}") }
                            ready.countDown()
                        }
                        override fun onConfigureFailed(s: CameraCaptureSession) { Log.e(TAG, "session configure failed"); ready.countDown() }
                    }, hd)
                }.onFailure { Log.e(TAG, "session: ${it.message}"); ready.countDown() }
            }
            override fun onDisconnected(d: CameraDevice) { dev = d; Log.w(TAG, "camera disconnected"); ready.countDown() }
            override fun onError(d: CameraDevice, e: Int) { dev = d; Log.e(TAG, "camera error $e"); ready.countDown() }
        }, hd)
        ready.await(5, TimeUnit.SECONDS)
        return dev to session
    }

    private fun closeOn(hd: Handler, vararg c: AutoCloseable?) {
        val done = CountDownLatch(1)
        hd.post { c.forEach { x -> runCatching { x?.close() } }; done.countDown() } // on the callback thread: no frame is being read meanwhile
        done.await(2, TimeUnit.SECONDS)
    }

    // ------------------------------------------------------------------ photo

    /** One JPEG of the kitchen (blocking, ~1-1.5 s). Throws "busy", "closed" (no camera, or a black frame) or a Camera2 error. */
    fun photo(ctx: Context): ByteArray {
        if (!busy.compareAndSet(false, true)) error("busy")
        try {
            val (cm, id) = front(ctx)
            for (sz in sizes(cm, id) { it.getOutputSizes(ImageFormat.YUV_420_888) }) capture(cm, id, sz)?.let { return it }
            error("no frame")
        } finally { busy.set(false) }
    }

    private fun capture(cm: CameraManager, id: String, sz: Size): ByteArray? {
        val t0 = SystemClock.elapsedRealtime()
        val ht = HandlerThread("camshare-photo").apply { start() }; val hd = Handler(ht.looper)
        val reader = ImageReader.newInstance(sz.width, sz.height, ImageFormat.YUV_420_888, 2)
        val done = CountDownLatch(1)
        var out: ByteArray? = null; var dark = false; var frames = 0; var first = 0L
        reader.setOnImageAvailableListener({ r ->
            val img = r.acquireLatestImage() ?: return@setOnImageAvailableListener
            try {
                frames++; val now = SystemClock.elapsedRealtime(); if (frames == 1) first = now
                if (done.count == 0L || frames < SETTLE_FRAMES || now - first < SETTLE_MS) return@setOnImageAvailableListener
                val (y, u, v) = img.planes
                val mean = CameraProbe.stats(y.buffer, img.width, img.height, y.rowStride, y.pixelStride).mean
                if (mean < DARK_MEAN) dark = true
                else {
                    val nv = nv21(img.width, img.height, Plane(y.buffer, y.rowStride, y.pixelStride), Plane(u.buffer, u.rowStride, u.pixelStride), Plane(v.buffer, v.rowStride, v.pixelStride))
                    out = ByteArrayOutputStream(160_000).also { YuvImage(nv, ImageFormat.NV21, img.width, img.height, null).compressToJpeg(Rect(0, 0, img.width, img.height), 82, it) }.toByteArray()
                }
                Log.i(TAG, "photo ${sz.width}x${sz.height}: frame $frames, mean %.1f, %d B, %d ms".format(mean, out?.size ?: 0, now - t0))
                done.countDown()
            } finally { img.close() }
        }, hd)
        val (dev, session) = open(cm, id, reader.surface, hd, CameraDevice.TEMPLATE_PREVIEW, null)
        if (session != null) done.await(5, TimeUnit.SECONDS)
        closeOn(hd, session, dev, reader); ht.quitSafely()
        if (dark) error("closed")
        return out
    }

    class Plane(val buf: ByteBuffer, val rowStride: Int, val pixelStride: Int)

    /** YUV_420_888 planes as NV21 (Y rows, then V/U interleaved), the layout YuvImage compresses. */
    fun nv21(w: Int, h: Int, y: Plane, u: Plane, v: Plane): ByteArray {
        val out = ByteArray(w * h * 3 / 2)
        for (r in 0 until h) for (c in 0 until w) out[r * w + c] = y.buf.get(r * y.rowStride + c * y.pixelStride)
        var o = w * h
        for (r in 0 until h / 2) for (c in 0 until w / 2) {
            out[o++] = v.buf.get(r * v.rowStride + c * v.pixelStride); out[o++] = u.buf.get(r * u.rowStride + c * u.pixelStride)
        }
        return out
    }

    // ------------------------------------------------------------------ live

    /** Starts the live (or renews its lease). Returns at once; the work is on its own thread. */
    @Synchronized fun live(ctx: Context, host: String): String {
        leaseUntil = SystemClock.elapsedRealtime() + LEASE_MS
        if (liveRunning) { if (ending) again = true; return "live renewed" } // a viewer back while the last live closes: once more
        if (!busy.compareAndSet(false, true)) error("busy")
        stop = false; again = false; liveRunning = true
        val app = ctx.applicationContext
        thread(name = "camshare-live") {
            try {
                do {
                    synchronized(this) { ending = false; again = false; stop = false }
                    val (cm, id) = front(app)
                    for (sz in sizes(cm, id) { it.getOutputSizes(MediaCodec::class.java) }) if (stream(cm, id, sz, host) || stop) break
                } while (again && SystemClock.elapsedRealtime() < leaseUntil)
            } catch (e: Throwable) { Log.e(TAG, "live: ${e.javaClass.simpleName} ${e.message}") }
            finally { synchronized(this) { liveRunning = false; ending = false; busy.set(false) }; Log.i(TAG, "live: camera released") }
        }
        return "live starting"
    }

    @Synchronized fun stopLive(): String { again = false; stop = true; return if (liveRunning) "live stopping" else "live not running" }

    /** One live at [sz]; false only when this size never gave SPS/PPS (then the next size is tried). */
    private fun stream(cm: CameraManager, id: String, sz: Size, host: String): Boolean {
        val t0 = SystemClock.elapsedRealtime()
        val fmt = MediaFormat.createVideoFormat(MediaFormat.MIMETYPE_VIDEO_AVC, sz.width, sz.height).apply {
            setInteger(MediaFormat.KEY_COLOR_FORMAT, MediaCodecInfo.CodecCapabilities.COLOR_FormatSurface)
            setInteger(MediaFormat.KEY_BIT_RATE, if (sz.width >= 1280) 1_300_000 else 900_000)
            setInteger(MediaFormat.KEY_BITRATE_MODE, MediaCodecInfo.EncoderCapabilities.BITRATE_MODE_CBR)
            setInteger(MediaFormat.KEY_FRAME_RATE, 15)
            setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, 1)
            setInteger(MediaFormat.KEY_PREPEND_HEADER_TO_SYNC_FRAMES, 1) // SPS/PPS before each IDR: a late reader decodes at once
        }
        val codec = MediaCodec.createEncoderByType(MediaFormat.MIMETYPE_VIDEO_AVC)
        val ht = HandlerThread("camshare-live-cb").apply { start() }; val hd = Handler(ht.looper)
        var surface: Surface? = null; var dev: CameraDevice? = null; var session: CameraCaptureSession? = null
        var rtsp: RtspPublisher? = null; var sent = 0; var bytes = 0L; var why = ""
        try {
            codec.configure(fmt, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE)
            surface = codec.createInputSurface(); codec.start()
            open(cm, id, surface, hd, CameraDevice.TEMPLATE_RECORD, Range(15, 15)).let { dev = it.first; session = it.second }
            if (session == null) { why = "no session"; return false }
            val info = MediaCodec.BufferInfo()
            var keyed = false
            while (why.isEmpty()) {
                val now = SystemClock.elapsedRealtime()
                why = when {
                    stop -> "stopped"
                    now > leaseUntil -> "lease expired"
                    rtsp?.closed == true -> "server hung up"
                    rtsp == null && now - t0 > 8_000 -> "no SPS/PPS"
                    else -> ""
                }
                if (why.isNotEmpty()) break
                val i = codec.dequeueOutputBuffer(info, 100_000)
                if (i < 0) continue
                val buf = codec.getOutputBuffer(i)!!
                val au = ByteArray(info.size).also { buf.position(info.offset); buf.get(it) }
                codec.releaseOutputBuffer(i, false)
                val key = info.flags and MediaCodec.BUFFER_FLAG_KEY_FRAME != 0
                if (rtsp == null) { // the codec config (or an IDR with its headers) gives the SDP
                    val ps = RtspPublisher.nals(au)
                    val sps = ps.firstOrNull { it[0].toInt() and 0x1f == 7 } ?: continue
                    val pps = ps.firstOrNull { it[0].toInt() and 0x1f == 8 } ?: continue
                    rtsp = RtspPublisher(host, 8554, "cucina", sps, pps)
                    Log.i(TAG, "live ${sz.width}x${sz.height}: publishing to rtsp://$host:8554/cucina, ${SystemClock.elapsedRealtime() - t0} ms from start")
                    if (!key) { codec.setParameters(Bundle().apply { putInt(MediaCodec.PARAMETER_KEY_REQUEST_SYNC_FRAME, 0) }); continue }
                }
                if (info.flags and MediaCodec.BUFFER_FLAG_CODEC_CONFIG != 0 || !keyed && !key) continue // a reader starts on an IDR
                keyed = true
                rtsp.send(au, info.presentationTimeUs); sent++; bytes += au.size
            }
        } catch (e: Throwable) {
            why = "${e.javaClass.simpleName} ${e.message}"
        } finally {
            ending = true
            rtsp?.close()
            closeOn(hd, session, dev); ht.quitSafely()
            runCatching { codec.stop() }; runCatching { codec.release() }; runCatching { surface?.release() }
            val s = (SystemClock.elapsedRealtime() - t0) / 1000.0
            Log.i(TAG, "live ${sz.width}x${sz.height} ended ($why): $sent frames, %.0f kbit/s, %.0f s".format(if (s > 0) bytes * 8 / 1000 / s else 0.0, s))
        }
        return rtsp != null
    }
}
