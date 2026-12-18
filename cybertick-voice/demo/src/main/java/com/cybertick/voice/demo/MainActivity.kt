package com.cybertick.voice.demo

import android.Manifest
import android.app.Activity
import android.content.pm.PackageManager
import android.media.AudioManager
import android.os.Bundle
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView
import com.cybertick.voice.DeviceTools
import com.cybertick.voice.VoiceConfig
import com.cybertick.voice.VoicePipeline
import kotlinx.coroutines.MainScope
import kotlinx.coroutines.cancel
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.launch
import org.json.JSONObject
import kotlin.math.roundToInt

/** Start/stop the pipeline and watch its state; timers are only remembered, volume is real. */
class MainActivity : Activity() {
    private val ui = MainScope()
    private lateinit var pipeline: VoicePipeline

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val host = BuildConfig.SERVERS_HOST
        pipeline = VoicePipeline(this, VoiceConfig(
            sttHost = host, ttsHost = host,
            llmUrl = "http://$host:8088/v1/chat/completions", llmKey = BuildConfig.BRIDGE_SECRET,
        ), DemoTools(getSystemService(AudioManager::class.java)))
        val status = TextView(this).apply { textSize = 20f; setPadding(32, 32, 32, 32) }
        val toggle = Button(this).apply { text = "Start" }
        toggle.setOnClickListener {
            if (toggle.text == "Start") {
                if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
                    requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), 1)
                    return@setOnClickListener
                }
                pipeline.start(); toggle.text = "Stop"
            } else {
                pipeline.stop(); toggle.text = "Start"
            }
        }
        setContentView(LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            addView(toggle); addView(status)
        })
        ui.launch {
            combine(pipeline.state, pipeline.lastTranscript, pipeline.lastReply) { s, t, r -> "$s\n\nTu: $t\n\nAssistente: $r" }
                .collect { status.text = it }
        }
    }

    override fun onDestroy() {
        pipeline.stop()
        ui.cancel()
        super.onDestroy()
    }
}

private class DemoTools(private val audio: AudioManager) : DeviceTools {
    private val timers = mutableListOf<Pair<String, Long>>()

    override suspend fun run(name: String, arguments: String): String {
        val a = JSONObject(arguments)
        return when (name) {
            "start_timer" -> {
                val s = a.getDouble("seconds").roundToInt()
                val label = a.optString("label")
                timers += label to System.currentTimeMillis() + s * 1000L
                val w = if (s % 60 == 0) "${s / 60} minute${if (s == 60) "" else "s"}" else "$s seconds"
                if (label.isEmpty()) "started a $w timer with no label" else "started a $w timer labeled \"$label\""
            }
            "list_timers" -> if (timers.isEmpty()) "no timers" else timers.joinToString("; ") { (l, end) ->
                val left = ((end - System.currentTimeMillis()) / 1000).coerceAtLeast(0)
                "${if (l.isEmpty()) "a timer with no label" else "\"$l\""} with $left seconds left"
            }
            "cancel_timers" -> { val n = timers.size; timers.clear(); if (n == 1) "canceled one timer" else "canceled $n timers" }
            "stop" -> "stopped anything playing"
            "set_volume" -> {
                val max = audio.getStreamMaxVolume(AudioManager.STREAM_MUSIC)
                val level = a.getDouble("level").roundToInt().coerceIn(0, 30)
                audio.setStreamVolume(AudioManager.STREAM_MUSIC, level * max / 30, 0)
                "volume is $level of 30"
            }
            else -> throw IllegalArgumentException("$name is not available in the demo")
        }
    }
}
