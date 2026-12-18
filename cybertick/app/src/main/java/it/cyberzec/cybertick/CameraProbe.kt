package it.cyberzec.cybertick

import android.Manifest
import android.annotation.SuppressLint
import android.app.admin.DevicePolicyManager
import android.content.ComponentName
import android.content.Context
import android.content.pm.PackageManager
import android.graphics.BitmapFactory
import android.graphics.ImageFormat
import android.hardware.camera2.CameraCaptureSession
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraDevice
import android.hardware.camera2.CameraManager
import android.hardware.camera2.CaptureFailure
import android.hardware.camera2.CaptureRequest
import android.media.ImageReader
import android.os.Handler
import android.os.HandlerThread
import android.os.SystemClock
import android.util.Log
import java.nio.ByteBuffer
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.concurrent.thread

/**
 * ECHO-CAMERA-PLAN step 0: does the front camera deliver frames to this app while it is in front?
 * `adb shell am start -n it.cyberzec.cybertick/.Provision --ez camera_probe true` (DUMP-guarded alias: adb only).
 * Frames stay in memory: only size, mean luma, variance and timings reach the log (tag CyberTickCam); nothing is saved or sent.
 * Stats of the 1st frame and of frame [SETTLE] (auto exposure has had ~0.3 s), then the camera closes.
 */
object CameraProbe {
    const val TAG = "CyberTickCam"
    private const val SETTLE = 10
    private const val TIMEOUT_MS = 6000L
    private val running = AtomicBoolean(false)

    data class Stats(val mean: Double, val variance: Double)

    /** Mean and variance of a luma plane laid out as Image.Plane gives it (row and pixel strides). */
    fun stats(buf: ByteBuffer, w: Int, h: Int, rowStride: Int, pixelStride: Int): Stats {
        var sum = 0L; var sq = 0L
        for (y in 0 until h) {
            val row = y * rowStride
            for (x in 0 until w) { val v = buf.get(row + x * pixelStride).toInt() and 0xff; sum += v; sq += v * v }
        }
        val n = w.toDouble() * h; val m = sum / n
        return Stats(m, sq / n - m * m)
    }

    fun run(ctx: Context) {
        if (!running.compareAndSet(false, true)) { Log.w(TAG, "probe already running"); return }
        val t0 = SystemClock.elapsedRealtime()
        thread(name = "camprobe") {
            try { probe(ctx.applicationContext, t0) } catch (e: Throwable) { Log.e(TAG, "probe: ${e.javaClass.simpleName} ${e.message}") } finally { running.set(false) }
        }
    }

    private fun probe(ctx: Context, t0: Long) {
        if (DeviceOwner.active(ctx)) {
            val dpm = ctx.getSystemService(DevicePolicyManager::class.java)
            val ok = runCatching { dpm.setPermissionGrantState(ComponentName(ctx, AdminReceiver::class.java), ctx.packageName, Manifest.permission.CAMERA, DevicePolicyManager.PERMISSION_GRANT_STATE_GRANTED) }
            Log.i(TAG, "grant CAMERA as device owner: ${ok.getOrElse { it.message }}")
        }
        if (ctx.checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) { Log.e(TAG, "no CAMERA permission"); return }
        val cm = ctx.getSystemService(CameraManager::class.java)
        val ids = cm.cameraIdList
        val id = ids.firstOrNull { cm.getCameraCharacteristics(it).get(CameraCharacteristics.LENS_FACING) == CameraCharacteristics.LENS_FACING_FRONT } ?: ids.firstOrNull()
            ?: run { Log.e(TAG, "no camera"); return }
        val map = cm.getCameraCharacteristics(id).get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP)
        Log.i(TAG, "ids ${ids.toList()}, using $id")
        for ((fmt, w, h) in listOf(Triple(ImageFormat.YUV_420_888, 640, 480), Triple(ImageFormat.YUV_420_888, 320, 240), Triple(ImageFormat.JPEG, 640, 480))) {
            if (map?.getOutputSizes(fmt)?.any { it.width == w && it.height == h } != true) { Log.w(TAG, "${name(fmt)} ${w}x$h not offered"); continue }
            if (attempt(cm, id, fmt, w, h, t0)) break
        }
    }

    private fun name(fmt: Int) = if (fmt == ImageFormat.JPEG) "JPEG" else "YUV"

    /** One open-stream-close round; true once a frame arrived. */
    @SuppressLint("MissingPermission") // checked in probe()
    @Suppress("DEPRECATION") // createCaptureSession(List, …): the API 30 form
    private fun attempt(cm: CameraManager, id: String, fmt: Int, w: Int, h: Int, t0: Long): Boolean {
        val what = "${name(fmt)} ${w}x$h"
        val ht = HandlerThread("camprobe-cb").apply { start() }
        val hd = Handler(ht.looper)
        val done = CountDownLatch(1)
        val reader = ImageReader.newInstance(w, h, fmt, 2)
        var dev: CameraDevice? = null; var session: CameraCaptureSession? = null
        var frames = 0; var failures = 0; var firstAt = 0L
        val tStart = SystemClock.elapsedRealtime()
        Log.i(TAG, "$what: opening camera $id")
        reader.setOnImageAvailableListener({ r ->
            val img = r.acquireLatestImage() ?: return@setOnImageAvailableListener
            try {
                frames++
                val now = SystemClock.elapsedRealtime()
                if (frames == 1) firstAt = now
                if (frames == 1 || frames == SETTLE) {
                    val p = img.planes[0]
                    val s = if (fmt == ImageFormat.JPEG) {
                        val b = p.buffer; val bytes = ByteArray(b.remaining()).also { b.get(it) }
                        val bmp = BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
                        val px = IntArray(bmp.width * bmp.height).also { bmp.getPixels(it, 0, bmp.width, 0, 0, bmp.width, bmp.height) }; bmp.recycle()
                        val luma = ByteArray(px.size) { i -> val c = px[i]; (((c shr 16 and 0xff) * 299 + (c shr 8 and 0xff) * 587 + (c and 0xff) * 114) / 1000).toByte() }
                        stats(ByteBuffer.wrap(luma), img.width, img.height, img.width, 1)
                    } else stats(p.buffer, img.width, img.height, p.rowStride, p.pixelStride)
                    Log.i(TAG, "$what frame $frames: ${img.width}x${img.height} mean %.1f variance %.1f, %d ms from command, %d ms from open".format(s.mean, s.variance, now - t0, now - tStart))
                }
                if (frames >= SETTLE || now - firstAt > 1500) done.countDown()
            } finally { img.close() }
        }, hd)
        cm.openCamera(id, object : CameraDevice.StateCallback() {
            override fun onOpened(d: CameraDevice) {
                dev = d; Log.i(TAG, "$what: opened in ${SystemClock.elapsedRealtime() - tStart} ms")
                runCatching {
                    d.createCaptureSession(listOf(reader.surface), object : CameraCaptureSession.StateCallback() {
                        override fun onConfigured(s: CameraCaptureSession) {
                            session = s; Log.i(TAG, "$what: session configured at ${SystemClock.elapsedRealtime() - tStart} ms")
                            runCatching {
                                val rq = d.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW).apply { addTarget(reader.surface) }.build()
                                s.setRepeatingRequest(rq, object : CameraCaptureSession.CaptureCallback() {
                                    override fun onCaptureFailed(s: CameraCaptureSession, r: CaptureRequest, f: CaptureFailure) {
                                        if (++failures <= 3) Log.w(TAG, "$what: capture failed, reason ${f.reason} (0 error, 1 flushed), frame ${f.frameNumber}")
                                    }
                                }, hd)
                            }.onFailure { Log.e(TAG, "$what: repeating request: ${it.message}"); done.countDown() }
                        }
                        override fun onConfigureFailed(s: CameraCaptureSession) { Log.e(TAG, "$what: session configure failed"); done.countDown() }
                    }, hd)
                }.onFailure { Log.e(TAG, "$what: session: ${it.message}"); done.countDown() }
            }
            override fun onDisconnected(d: CameraDevice) { dev = d; Log.e(TAG, "$what: disconnected"); done.countDown() }
            override fun onError(d: CameraDevice, e: Int) { dev = d; Log.e(TAG, "$what: camera error $e (1 in use, 2 max cameras, 3 disabled, 4 device, 5 service)"); done.countDown() }
        }, hd)
        val inTime = done.await(TIMEOUT_MS, TimeUnit.MILLISECONDS)
        val closed = CountDownLatch(1)
        hd.post { // on the callback thread: no frame is being read while the reader closes
            runCatching { session?.close() }; runCatching { dev?.close() }; reader.close(); closed.countDown()
        }
        closed.await(2, TimeUnit.SECONDS); ht.quitSafely()
        Log.i(TAG, "$what: ${if (inTime) "done" else "TIMEOUT after $TIMEOUT_MS ms"}, $frames frames, $failures capture failures, camera closed")
        return frames > 0
    }
}
