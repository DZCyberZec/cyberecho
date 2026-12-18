package com.cybertick.voice

import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.Properties

/** Fixtures and assets of the build (paths set by voice/build.gradle.kts), and a WAV reader. */
object TestFiles {
    val fixtures = File(System.getProperty("fixtures"))
    val assets = File(System.getProperty("assets"))

    fun fixture(path: String) = File(fixtures, path)
    fun asset(name: String) = File(assets, name).readBytes()

    val local: Properties = Properties().apply {
        System.getProperty("localProperties")?.let { File(it) }?.takeIf { it.exists() }?.reader()?.use { load(it) }
    }

    /** 16-bit PCM WAV samples (first channel) and rate; skips chunks afconvert adds (FLLR...). */
    fun wav(path: String): Pair<ShortArray, Int> {
        val b = ByteBuffer.wrap(fixture(path).readBytes()).order(ByteOrder.LITTLE_ENDIAN)
        require(b.getInt(0) == 0x46464952 && b.getInt(8) == 0x45564157) { "$path is not a WAV" }
        var pos = 12
        var rate = 0
        var channels = 1
        while (pos + 8 <= b.limit()) {
            val id = b.getInt(pos)
            val size = b.getInt(pos + 4)
            if (id == 0x20746d66) { // "fmt "
                channels = b.getShort(pos + 10).toInt()
                rate = b.getInt(pos + 12)
                require(b.getShort(pos + 22).toInt() == 16) { "$path is not 16-bit" }
            } else if (id == 0x61746164) { // "data"
                val n = size / 2 / channels
                return ShortArray(n) { b.getShort(pos + 8 + it * 2 * channels) } to rate
            }
            pos += 8 + size + (size and 1)
        }
        error("$path has no data")
    }

    fun silence(ms: Int, rate: Int = 16000) = ShortArray(rate * ms / 1000)

    /** Quiet room noise (about -60 dBFS), so models see a live microphone rather than digital zero. */
    fun noise(ms: Int, rate: Int = 16000, seed: Long = 1): ShortArray {
        val r = java.util.Random(seed)
        return ShortArray(rate * ms / 1000) { (r.nextGaussian() * 30).toInt().toShort() }
    }

    fun concat(vararg parts: ShortArray): ShortArray {
        val out = ShortArray(parts.sumOf { it.size })
        var i = 0
        for (p in parts) { p.copyInto(out, i); i += p.size }
        return out
    }

    fun mix(a: ShortArray, b: ShortArray) = ShortArray(a.size) {
        (a[it] + (if (it < b.size) b[it].toInt() else 0)).coerceIn(-32768, 32767).toShort()
    }
}
