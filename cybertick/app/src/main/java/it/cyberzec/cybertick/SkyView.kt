package it.cyberzec.cybertick

import android.content.Context
import android.opengl.GLES30.*
import android.opengl.GLSurfaceView
import android.os.SystemClock
import android.util.Log
import android.view.Choreographer
import javax.microedition.khronos.egl.EGLConfig
import javax.microedition.khronos.opengles.GL10
import kotlin.math.exp

/**
 * Live sky: one GLES 3.0 fragment shader drawn behind the Compose UI.
 * Renders at half resolution (the sky is soft; the hardware scaler upsamples for free) and at 30 fps,
 * driven by Choreographer so it stops completely when paused or hidden.
 */
class SkyView(context: Context) : GLSurfaceView(context) {
    private val renderer = Renderer()
    private var running = false
    private var frame = 0
    /** Vsyncs per frame: 2 = 30 fps, 4 = 15, 6 = 10 (night, low setting). */
    @Volatile var divisor = 2

    private val tick = object : Choreographer.FrameCallback {
        override fun doFrame(t: Long) {
            if (!running) return
            if (frame++ % divisor == 0) requestRender() // 60 Hz vsync / divisor
            Choreographer.getInstance().postFrameCallback(this)
        }
    }

    init {
        setEGLContextClientVersion(3)
        setEGLConfigChooser(8, 8, 8, 0, 0, 0)
        preserveEGLContextOnPause = true
        setRenderer(renderer)
        renderMode = RENDERMODE_WHEN_DIRTY
    }

    override fun onSizeChanged(w: Int, h: Int, ow: Int, oh: Int) {
        super.onSizeChanged(w, h, ow, oh)
        holder.setFixedSize(w / 2, h / 2)
    }

    /** Animation off: clouds, rain and stars stand still (the gradient still follows time and weather). */
    fun setFrozen(on: Boolean) = queueEvent { renderer.frozen = on }

    fun setSky(p: SkyParams, snap: Boolean = false) {
        val f = p.toFloats()
        queueEvent { renderer.target(f, snap) }
    }

    /** Called with the activity lifecycle and when a full-screen page covers the sky. */
    fun setRunning(on: Boolean) {
        if (on == running) return
        running = on
        if (on) { onResume(); Choreographer.getInstance().postFrameCallback(tick) }
        else { Choreographer.getInstance().removeFrameCallback(tick); onPause() }
    }

    private class Renderer : GLSurfaceView.Renderer {
        private var prog = 0
        private val u = IntArray(8)
        private var w = 1; private var h = 1
        private var cur: FloatArray? = null
        private var to: FloatArray? = null
        private var last = 0L
        private val t0 = SystemClock.uptimeMillis()
        var frozen = false
        private var held = 0L

        fun target(f: FloatArray, snap: Boolean) {
            to = f
            if (snap || cur == null) cur = f.copyOf()
        }

        override fun onSurfaceCreated(gl: GL10?, config: EGLConfig?) {
            prog = link(VERT, FRAG)
            listOf("uRes", "uTime", "uTop", "uMid", "uBot", "uSun", "uFx", "uDay").forEachIndexed { i, n -> u[i] = glGetUniformLocation(prog, n) }
        }

        override fun onSurfaceChanged(gl: GL10?, width: Int, height: Int) {
            w = width; h = height; glViewport(0, 0, w, h)
        }

        override fun onDrawFrame(gl: GL10?) {
            val now = SystemClock.uptimeMillis()
            val c = cur; val t = to
            if (c != null && t != null) {
                // exponential approach, tau 15 s: ~98% of a palette change is done after 60 s, and retargeting never jumps
                val k = 1f - exp(-(now - last).coerceIn(0, 1000) / 15000f)
                for (i in c.indices) c[i] += (t[i] - c[i]) * k
            }
            last = now
            val p = c ?: FloatArray(17)
            if (prog == 0) return
            glUseProgram(prog)
            glUniform2f(u[0], w.toFloat(), h.toFloat())
            if (!frozen) held = now - t0
            glUniform1f(u[1], (held % 14_400_000L) / 1000f) // wraps every 4 h: one imperceptible cloud jump
            glUniform3f(u[2], p[0], p[1], p[2]); glUniform3f(u[3], p[3], p[4], p[5]); glUniform3f(u[4], p[6], p[7], p[8])
            glUniform3f(u[5], p[9], p[10], p[11])
            glUniform4f(u[6], p[12], p[13], p[14], p[15])
            glUniform1f(u[7], p[16])
            glDrawArrays(GL_TRIANGLES, 0, 3)
        }

        private fun shader(type: Int, src: String): Int {
            val s = glCreateShader(type)
            glShaderSource(s, src); glCompileShader(s)
            val ok = IntArray(1); glGetShaderiv(s, GL_COMPILE_STATUS, ok, 0)
            if (ok[0] == 0) Log.e("SkyView", "shader: " + glGetShaderInfoLog(s)) // no sky, but no crash loop on a kiosk
            return s
        }

        private fun link(v: String, f: String): Int {
            val p = glCreateProgram()
            glAttachShader(p, shader(GL_VERTEX_SHADER, v)); glAttachShader(p, shader(GL_FRAGMENT_SHADER, f))
            glLinkProgram(p)
            val ok = IntArray(1); glGetProgramiv(p, GL_LINK_STATUS, ok, 0)
            if (ok[0] == 0) { Log.e("SkyView", "link: " + glGetProgramInfoLog(p)); return 0 }
            return p
        }
    }

    companion object {
        // Full-screen triangle from gl_VertexID: no buffers needed.
        private const val VERT = """#version 300 es
void main() {
    vec2 p = vec2(float((gl_VertexID << 1) & 2), float(gl_VertexID & 2));
    gl_Position = vec4(p * 2.0 - 1.0, 0.0, 1.0);
}"""

        private const val FRAG = """#version 300 es
precision highp float;
uniform vec2 uRes;
uniform float uTime;
uniform vec3 uTop, uMid, uBot;
uniform vec3 uSun;   // x, y (0..1 from top-left), strength
uniform vec4 uFx;    // clouds, rain, snow, stars
uniform float uDay;  // 0 night .. 1 day: how lit the clouds are
out vec4 o;

float h21(vec2 p) { p = fract(p * vec2(123.34, 456.21)); p += dot(p, p + 45.32); return fract(p.x * p.y); }
float vnoise(vec2 p) {
    vec2 i = floor(p), f = fract(p), u = f * f * (3.0 - 2.0 * f);
    return mix(mix(h21(i), h21(i + vec2(1, 0)), u.x), mix(h21(i + vec2(0, 1)), h21(i + vec2(1, 1)), u.x), u.y);
}
float fbm(vec2 p) {
    float v = 0.0, a = 0.5;
    mat2 m = mat2(1.6, 1.2, -1.2, 1.6);
    for (int i = 0; i < 5; i++) { v += a * vnoise(p); p = m * p; a *= 0.5; }
    return v;
}

void main() {
    vec2 fc = gl_FragCoord.xy;
    vec2 uv = fc / uRes;            // y up
    float y = 1.0 - uv.y;           // 0 at the top, like the CSS gradient
    float asp = uRes.x / uRes.y;
    float t = uTime;

    vec3 c = y < 0.55 ? mix(uTop, uMid, y / 0.55) : mix(uMid, uBot, (y - 0.55) / 0.45);

    // sun: wide warm bloom + tight halo + soft core
    vec2 p = vec2(uv.x * asp, uv.y), sp = vec2(uSun.x * asp, 1.0 - uSun.y);
    float d = length(p - sp);
    vec3 sunCol = vec3(1.0, 0.82, 0.42);
    c += sunCol * uSun.z * (0.16 * exp(-d * 3.2) + 0.30 * exp(-d * d * 22.0) + 0.45 * exp(-d * d * 700.0));

    // clouds: domain-warped fbm drifting slowly to the right, thinning toward the horizon
    vec2 q = vec2(uv.x * asp * 1.3 + t * 0.004, uv.y * 3.2);
    float n = fbm(q + vec2(0.9 * vnoise(q * 0.7 + vec2(t * 0.003, 0.0)), 0.0)); // one-octave warp: same billow, half the cost
    float th = mix(0.74, 0.40, clamp(uFx.x, 0.0, 1.0));
    float cl = smoothstep(th, th + 0.30, n) * smoothstep(0.08, 0.55, uv.y);
    vec3 lit = mix(uMid * 1.25 + 0.04, vec3(0.93, 0.95, 0.97), 0.25 + 0.45 * uDay);
    vec3 cloudCol = lit * (0.78 + 0.32 * smoothstep(th, th + 0.55, n)) + sunCol * uSun.z * 0.25 * exp(-d * 2.5);
    c = mix(c, cloudCol, cl * (0.35 + 0.35 * clamp(uFx.x, 0.0, 1.0)));

    // stars: one per lucky cell, twinkling, hidden by clouds and near the horizon
    if (uFx.w > 0.0) {
        vec2 g = fc / uRes.y * 46.0, id = floor(g), f = fract(g) - 0.5;
        float r = h21(id);
        if (r > 0.9) {
            vec2 off = (vec2(h21(id + 3.1), h21(id + 7.7)) - 0.5) * 0.6;
            float s = smoothstep(0.16, 0.0, length(f - off)) * (0.55 + 0.45 * sin(t * (0.8 + 2.0 * r) + r * 40.0));
            c += vec3(0.95, 0.97, 1.0) * s * uFx.w * (1.0 - cl) * smoothstep(0.3, 0.7, uv.y) * (0.5 + 5.0 * (r - 0.9));
        }
    }

    // rain: three parallax layers of slanted streaks + a slight dim
    if (uFx.y > 0.0) {
        c *= 1.0 - 0.18 * min(uFx.y, 1.0);
        for (int i = 0; i < 3; i++) {
            float fi = float(i), sc = 26.0 + fi * 18.0;
            vec2 rp = vec2((uv.x + uv.y * 0.14) * asp * sc, uv.y);
            float col = floor(rp.x), r = h21(vec2(col, fi * 13.0));
            float yy = fract(uv.y * (1.6 + fi * 0.5) + t * (1.1 + 0.5 * r + 0.35 * fi) + r * 17.0);
            float streak = smoothstep(0.0, 0.02, yy) * smoothstep(0.16, 0.02, yy);
            float wdt = smoothstep(0.5, 0.0, abs(fract(rp.x) - 0.5) * (3.0 + fi));
            c += vec3(0.67, 0.82, 0.98) * streak * wdt * step(0.45, r) * uFx.y * (0.14 + 0.08 * fi);
        }
    }

    // snow: three layers of swaying flakes
    if (uFx.z > 0.0) {
        for (int i = 0; i < 3; i++) {
            float fi = float(i), sc = 9.0 + fi * 6.0;
            vec2 sp2 = vec2(uv.x * asp, uv.y + t * (0.035 + 0.02 * fi)) * sc;
            sp2.x += sin(sp2.y * 0.7 + t * 0.6 + fi) * 0.35;
            vec2 id = floor(sp2), f = fract(sp2) - 0.5;
            float r = h21(id + fi * 31.0);
            vec2 off = (vec2(h21(id + 1.3), h21(id + 2.9)) - 0.5) * 0.6;
            c += vec3(0.95) * smoothstep(0.075 - 0.015 * fi, 0.0, length(f - off)) * step(0.5, r) * uFx.z * (0.75 - 0.15 * fi);
        }
    }

    // two soft hill silhouettes along the bottom, as in the mockup
    float x = uv.x;
    float h1 = 0.115 + 0.010 * sin(x * 5.0 + 0.4) + 0.006 * sin(x * 13.0 + 1.0);
    float h2 = 0.075 + 0.008 * sin(x * 7.0 + 2.1) + 0.005 * sin(x * 17.0);
    float aa = 1.5 / uRes.y;
    vec3 ink = vec3(0.031, 0.055, 0.063);
    c = mix(c, ink, 0.35 * smoothstep(h1 + aa, h1 - aa, uv.y));
    c = mix(c, ink, 0.45 * smoothstep(h2 + aa, h2 - aa, uv.y));

    // dither: kills 8-bit banding on the long gradients
    c += (h21(fc + fract(t * 7.0) * 61.0) - 0.5) / 255.0;
    o = vec4(c, 1.0);
}"""
    }
}
