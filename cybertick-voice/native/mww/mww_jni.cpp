// microWakeWord streaming inference for com.cybertick.voice.wake.MicroWakeWord.
// Adapted from home-assistant/android MicroWakeWordEngine.cpp (Apache-2.0): same frontend, ops,
// stride and quantisation as ESPHome, but it returns the raw probability per inference so the
// sliding window and threshold live (configurable, testable) in Kotlin.
#include <jni.h>
#include <algorithm>
#include <array>
#include <cmath>
#include <cstring>
#include <memory>

#include "Logging.h"
#include "MicroFrontendWrapper.h"
#include "flatbuffers/flatbuffers.h"
#include "tensorflow/lite/micro/micro_interpreter.h"
#include "tensorflow/lite/micro/micro_mutable_op_resolver.h"
#include "tensorflow/lite/micro/micro_resource_variable.h"
#include "tensorflow/lite/schema/schema_generated.h"

static constexpr char TAG[] = "cybertick_mww";

namespace {
struct Engine {
    MicroFrontendWrapper frontend;
    std::unique_ptr<uint8_t[]> model;
    std::array<uint8_t, 64 * 1024> arena{};
    std::array<uint8_t, 4096> varArena{};
    tflite::MicroMutableOpResolver<20> ops;
    std::unique_ptr<tflite::MicroInterpreter> interp;
    float scale = 1.f;
    int zero = 0;
    int stride = 1;
    int step = 0;

    explicit Engine(int stepMs) : frontend(16000, static_cast<size_t>(stepMs)) {}

    bool load(const uint8_t* data, size_t size) {
        if (!frontend.isInitialized()) return false;
        model = std::make_unique<uint8_t[]>(size);
        std::memcpy(model.get(), data, size);
        ops.AddCallOnce(); ops.AddVarHandle(); ops.AddReshape(); ops.AddReadVariable();
        ops.AddStridedSlice(); ops.AddConcatenation(); ops.AddAssignVariable(); ops.AddConv2D();
        ops.AddMul(); ops.AddAdd(); ops.AddMean(); ops.AddFullyConnected(); ops.AddLogistic();
        ops.AddQuantize(); ops.AddDepthwiseConv2D(); ops.AddAveragePool2D(); ops.AddMaxPool2D();
        ops.AddPad(); ops.AddPack(); ops.AddSplitV();
        auto* alloc = tflite::MicroAllocator::Create(varArena.data(), varArena.size());
        auto* vars = alloc ? tflite::MicroResourceVariables::Create(alloc, 20) : nullptr;
        flatbuffers::Verifier verifier(model.get(), size);
        if (!vars || !tflite::VerifyModelBuffer(verifier)) return false;
        interp = std::make_unique<tflite::MicroInterpreter>(tflite::GetModel(model.get()), ops,
                                                             arena.data(), arena.size(), vars);
        if (interp->AllocateTensors() != kTfLiteOk) return false;
        TfLiteTensor* in = interp->input(0);
        TfLiteTensor* out = interp->output(0);
        if (!in || in->type != kTfLiteInt8 || in->dims->size != 3 ||
            in->dims->data[2] != (int)PREPROCESSOR_FEATURE_SIZE || !out || out->type != kTfLiteUInt8) {
            LOGE(TAG, "unexpected model tensors");
            return false;
        }
        stride = in->dims->data[1];
        if (in->quantization.type == kTfLiteAffineQuantization) {
            auto* q = static_cast<TfLiteAffineQuantization*>(in->quantization.params);
            if (q && q->scale && q->zero_point) { scale = q->scale->data[0]; zero = q->zero_point->data[0]; }
        }
        return true;
    }

    // Highest probability (0..255) of the inferences this audio completed, -1 if none ran.
    int process(const int16_t* pcm, size_t n) {
        int best = -1;
        for (auto& frame : frontend.processSamples(pcm, n)) {
            int8_t* dst = tflite::GetTensorData<int8_t>(interp->input(0)) + PREPROCESSOR_FEATURE_SIZE * step;
            for (size_t i = 0; i < PREPROCESSOR_FEATURE_SIZE; i++) {
                int v = static_cast<int>(std::lround(frame[i] / scale + static_cast<float>(zero)));
                dst[i] = static_cast<int8_t>(std::max(-128, std::min(127, v)));
            }
            if (++step < stride) continue;
            step = 0;
            if (interp->Invoke() != kTfLiteOk) return -1;
            best = std::max(best, static_cast<int>(interp->output(0)->data.uint8[0]));
        }
        return best;
    }
};
}  // namespace

extern "C" {
JNIEXPORT jlong JNICALL Java_com_cybertick_voice_wake_MicroWakeWord_nativeCreate(
        JNIEnv* env, jclass, jbyteArray model, jint stepMs) {
    jsize n = env->GetArrayLength(model);
    jbyte* data = env->GetByteArrayElements(model, nullptr);
    auto e = std::make_unique<Engine>(stepMs);
    bool ok = e->load(reinterpret_cast<const uint8_t*>(data), static_cast<size_t>(n));
    env->ReleaseByteArrayElements(model, data, JNI_ABORT);
    return ok ? reinterpret_cast<jlong>(e.release()) : 0;
}

JNIEXPORT jint JNICALL Java_com_cybertick_voice_wake_MicroWakeWord_nativeProcess(
        JNIEnv* env, jclass, jlong h, jshortArray pcm, jint len) {
    jshort* s = env->GetShortArrayElements(pcm, nullptr);
    int p = reinterpret_cast<Engine*>(h)->process(s, static_cast<size_t>(len));
    env->ReleaseShortArrayElements(pcm, s, JNI_ABORT);
    return p;
}

JNIEXPORT void JNICALL Java_com_cybertick_voice_wake_MicroWakeWord_nativeReset(JNIEnv*, jclass, jlong h) {
    auto* e = reinterpret_cast<Engine*>(h);
    e->frontend.reset();
    e->step = 0;
    // The model's streaming state is resource variables: re-allocating would be the only full
    // reset; a few hundred ms of fresh audio flushes them in practice, as on ESPHome.
}

JNIEXPORT void JNICALL Java_com_cybertick_voice_wake_MicroWakeWord_nativeDestroy(JNIEnv*, jclass, jlong h) {
    delete reinterpret_cast<Engine*>(h);
}
}
