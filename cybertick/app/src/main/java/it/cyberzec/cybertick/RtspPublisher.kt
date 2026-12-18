package it.cyberzec.cybertick

import android.util.Base64
import java.io.BufferedOutputStream
import java.io.Closeable
import java.io.IOException
import java.io.InputStream
import java.net.InetSocketAddress
import java.net.Socket
import kotlin.concurrent.thread

/**
 * The smallest RTSP publisher MediaMTX takes (HANDOFF §12bb): ANNOUNCE (SDP with SPS/PPS), SETUP (RTP inside this TCP
 * connection, RFC 2326 §10.12), RECORD, then H.264 as RTP (RFC 6184: single NAL packets, FU-A above [MTU]). No audio, no RTCP.
 * MediaMTX authorises the publish by the Echo's IP (bombecam/mediamtx.yml), so there are no credentials here.
 * [closed] turns true when the server hangs up (MediaMTX closes the publisher once nobody watches): the caller stops then.
 */
class RtspPublisher(host: String, port: Int, path: String, sps: ByteArray, pps: ByteArray) : Closeable {
    private val url = "rtsp://$host:$port/$path"
    private val sock = Socket().apply { connect(InetSocketAddress(host, port), 4000); tcpNoDelay = true; soTimeout = 5000 }
    private val out = BufferedOutputStream(sock.getOutputStream(), 64 * 1024)
    private val inp: InputStream = sock.getInputStream()
    private var cseq = 0
    private var session: String? = null
    private var seq = 0
    private val ssrc = (Math.random() * Int.MAX_VALUE).toInt()
    @Volatile var closed = false; private set

    init {
        try {
            request("ANNOUNCE", url, "Content-Type: application/sdp\r\n", sdp(sps, pps))
            request("SETUP", "$url/trackID=0", "Transport: RTP/AVP/TCP;unicast;interleaved=0-1;mode=record\r\n")
            request("RECORD", url, "Range: npt=0.000-\r\n")
            sock.soTimeout = 0
        } catch (e: Throwable) { close(); throw e }
        // what the server sends now (RTCP receiver reports, a TEARDOWN) is only drained; its end means it hung up
        thread(name = "rtsp-drain", isDaemon = true) { runCatching { val b = ByteArray(2048); while (inp.read(b) >= 0) Unit }; close() }
    }

    /** One access unit (MediaCodec's output, Annex B) at [ptsUs]. Throws once the connection is gone. */
    fun send(annexB: ByteArray, ptsUs: Long) {
        if (closed) throw IOException("closed")
        val pk = packets(nals(annexB), (ptsUs * 90 / 1000).toInt(), seq, ssrc)
        seq = (seq + pk.size) and 0xffff
        for (p in pk) { out.write('$'.code); out.write(0); out.write(p.size shr 8); out.write(p.size and 0xff); out.write(p) }
        out.flush()
    }

    private fun request(method: String, uri: String, headers: String, body: String = "") {
        val b = body.toByteArray()
        val s = "$method $uri RTSP/1.0\r\nCSeq: ${++cseq}\r\nUser-Agent: CyberTick\r\n" + (session?.let { "Session: $it\r\n" } ?: "") +
            headers + (if (b.isNotEmpty()) "Content-Length: ${b.size}\r\n" else "") + "\r\n"
        out.write(s.toByteArray()); out.write(b); out.flush()
        val status = line(); val head = generateSequence { line().takeIf { it.isNotEmpty() } }.toList()
        fun header(n: String) = head.firstOrNull { it.startsWith("$n:", ignoreCase = true) }?.substringAfter(':')?.trim()
        repeat(header("Content-Length")?.toIntOrNull() ?: 0) { if (inp.read() < 0) throw IOException("eof") }
        if (status.split(' ').getOrNull(1) != "200") throw IOException("RTSP $method: $status")
        header("Session")?.let { session = it.substringBefore(';') }
    }

    private fun line(): String {
        val sb = StringBuilder()
        while (true) { val c = inp.read(); if (c < 0) throw IOException("eof"); if (c == '\n'.code) break; if (c != '\r'.code) sb.append(c.toChar()) }
        return sb.toString()
    }

    override fun close() { closed = true; runCatching { sock.close() } }

    companion object {
        const val MTU = 1400

        fun sdp(sps: ByteArray, pps: ByteArray): String {
            fun b64(x: ByteArray) = Base64.encodeToString(x, Base64.NO_WRAP)
            val pli = "%02x%02x%02x".format(sps[1], sps[2], sps[3])
            return "v=0\r\no=- 0 0 IN IP4 127.0.0.1\r\ns=CyberTick\r\nc=IN IP4 0.0.0.0\r\nt=0 0\r\nm=video 0 RTP/AVP 96\r\n" +
                "a=rtpmap:96 H264/90000\r\na=fmtp:96 packetization-mode=1;profile-level-id=$pli;sprop-parameter-sets=${b64(sps)},${b64(pps)}\r\n" +
                "a=control:trackID=0\r\n"
        }

        /** The NAL units of an Annex B buffer (start codes 00 00 01 or 00 00 00 01 removed). */
        fun nals(b: ByteArray): List<ByteArray> {
            val starts = ArrayList<Int>() // index of the first byte after each start code
            var i = 0
            while (i + 2 < b.size) {
                if (b[i].toInt() == 0 && b[i + 1].toInt() == 0 && b[i + 2].toInt() == 1) { starts += i + 3; i += 3 } else i++
            }
            return starts.mapIndexed { k, s ->
                var e = if (k + 1 < starts.size) starts[k + 1] - 3 else b.size
                if (k + 1 < starts.size && e > s && b[e - 1].toInt() == 0) e-- // the 4-byte start code's leading zero
                b.copyOfRange(s, e)
            }.filter { it.isNotEmpty() }
        }

        /** RTP packets (12-byte header, payload type 96) for one access unit; the marker bit is on its last packet. */
        fun packets(nals: List<ByteArray>, ts: Int, firstSeq: Int, ssrc: Int): List<ByteArray> {
            val payloads = ArrayList<ByteArray>()
            for (n in nals) {
                if (n.size <= MTU) { payloads += n; continue }
                val ind = (n[0].toInt() and 0xe0) or 28; val type = n[0].toInt() and 0x1f
                var off = 1
                while (off < n.size) {
                    val len = minOf(MTU - 2, n.size - off)
                    val fu = (if (off == 1) 0x80 else 0) or (if (off + len == n.size) 0x40 else 0) or type
                    payloads += byteArrayOf(ind.toByte(), fu.toByte()) + n.copyOfRange(off, off + len)
                    off += len
                }
            }
            return payloads.mapIndexed { k, p ->
                val s = (firstSeq + k) and 0xffff
                byteArrayOf(0x80.toByte(), ((if (k == payloads.lastIndex) 0x80 else 0) or 96).toByte(), (s shr 8).toByte(), s.toByte(),
                    (ts shr 24).toByte(), (ts shr 16).toByte(), (ts shr 8).toByte(), ts.toByte(),
                    (ssrc shr 24).toByte(), (ssrc shr 16).toByte(), (ssrc shr 8).toByte(), ssrc.toByte()) + p
            }
        }
    }
}
