// JNI bridge for com.cybertick.voice.audio.WebRtcApm (WebRTC APM: AEC3 + NS + AGC2 + HPF).
// APM is internally locked: render and capture may run on different threads. Lifetime (create/
// destroy vs. process) is serialized on the Kotlin side.
#include <jni.h>

#include <cstdint>

#include "modules/audio_processing/include/audio_processing.h"

using webrtc::AudioProcessing;
using webrtc::StreamConfig;

namespace {

struct Apm {
  rtc::scoped_refptr<AudioProcessing> apm;
  StreamConfig capture;
  StreamConfig render;
};

constexpr int kMaxFrame = 48000 / 100;  // APM's native max rate; frames are 10 ms

// Copies the frame out, processes it, and writes it back. Returns the APM error code (0 = ok).
template <typename F>
int WithFrame(JNIEnv* env, jshortArray frame, size_t expected, F&& process) {
  if (env->GetArrayLength(frame) != static_cast<jsize>(expected)) return AudioProcessing::kBadDataLengthError;
  int16_t buf[kMaxFrame];
  env->GetShortArrayRegion(frame, 0, expected, buf);
  int rc = process(buf);
  env->SetShortArrayRegion(frame, 0, expected, buf);
  return rc;
}

}  // namespace

extern "C" {

JNIEXPORT jlong JNICALL Java_com_cybertick_voice_audio_WebRtcApm_nativeCreate(JNIEnv*, jclass, jint captureRate,
                                                                              jint renderRate) {
  if (captureRate <= 0 || renderRate <= 0 || captureRate > 48000 || renderRate > 48000) return 0;
  rtc::scoped_refptr<AudioProcessing> apm = webrtc::AudioProcessingBuilder().Create();
  if (!apm) return 0;
  AudioProcessing::Config c;
  c.echo_canceller.enabled = true;
  c.echo_canceller.mobile_mode = false;  // AEC3
  c.noise_suppression.enabled = true;
  c.noise_suppression.level = AudioProcessing::Config::NoiseSuppression::kHigh;
  c.gain_controller2.enabled = true;
  c.gain_controller2.adaptive_digital.enabled = true;
  c.high_pass_filter.enabled = true;
  apm->ApplyConfig(c);
  StreamConfig capture(captureRate, 1), render(renderRate, 1);
  // Initialize up front so the first 10 ms frame isn't paying for allocation.
  webrtc::ProcessingConfig pc;
  pc.input_stream() = pc.output_stream() = capture;
  pc.reverse_input_stream() = pc.reverse_output_stream() = render;
  if (apm->Initialize(pc) != AudioProcessing::kNoError) return 0;
  return reinterpret_cast<jlong>(new Apm{apm, capture, render});
}

JNIEXPORT jint JNICALL Java_com_cybertick_voice_audio_WebRtcApm_nativeRender(JNIEnv* env, jclass, jlong h,
                                                                             jshortArray frame) {
  auto* a = reinterpret_cast<Apm*>(h);
  return WithFrame(env, frame, a->render.num_frames(),
                   [&](int16_t* b) { return a->apm->ProcessReverseStream(b, a->render, a->render, b); });
}

JNIEXPORT jint JNICALL Java_com_cybertick_voice_audio_WebRtcApm_nativeCapture(JNIEnv* env, jclass, jlong h,
                                                                              jshortArray frame, jint delayMs) {
  auto* a = reinterpret_cast<Apm*>(h);
  return WithFrame(env, frame, a->capture.num_frames(), [&](int16_t* b) {
    a->apm->set_stream_delay_ms(delayMs);
    return a->apm->ProcessStream(b, a->capture, a->capture, b);
  });
}

JNIEXPORT void JNICALL Java_com_cybertick_voice_audio_WebRtcApm_nativeDestroy(JNIEnv*, jclass, jlong h) {
  delete reinterpret_cast<Apm*>(h);
}

}  // extern "C"
