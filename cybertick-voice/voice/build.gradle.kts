// Plugin versions come from the including build; library coordinates are pinned here so the
// module drops into another build (cybertick) without a shared version catalog.
plugins {
    id("com.android.library")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "com.cybertick.voice"
    compileSdk = 35
    buildToolsVersion = "35.0.0"

    defaultConfig {
        minSdk = 30
        consumerProguardFiles("consumer-rules.pro")
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    // The WAV fixtures, for the on-device tests.
    sourceSets["androidTest"].assets.srcDir(file("../fixtures/wav"))
    testOptions.unitTests.all {
        // Host (macOS/Linux) builds of the JNI libraries, made by native/build.sh.
        it.systemProperty("java.library.path", file("native-host").absolutePath)
        it.systemProperty("fixtures", file("../fixtures").absolutePath) // module-relative: also right when cybertick includes it
        it.systemProperty("assets", file("src/main/assets").absolutePath)
        file("../local.properties").takeIf { f -> f.exists() }?.let { f ->
            it.systemProperty("localProperties", f.absolutePath)
        }
        // ./gradlew :voice:testDebugUnitTest -Plive[=clip,clip] --tests '*LiveTest*' talks to the real home servers.
        it.systemProperty("live", project.findProperty("live")?.toString() ?: "off")
        it.testLogging { events("passed", "failed", "skipped"); showStandardStreams = true }
    }
}

kotlin { jvmToolchain(17) }

dependencies {
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.10.2")
    implementation("org.jetbrains.kotlinx:kotlinx-serialization-json:1.9.0")
    // 1.18-1.24 die in createSession on armeabi-v7a under an arm64 kernel without compat alignment fixups (the Echo's
    // 4.4): an LDRD on an odd string address (SIGSEGV). 1.25-1.28 do not; 1.29+ add a telemetry provider and INTERNET.
    implementation("com.microsoft.onnxruntime:onnxruntime-android:1.28.0")

    testImplementation("junit:junit:4.13.2")
    testImplementation("com.squareup.okhttp3:mockwebserver:4.12.0")
    testImplementation("org.jetbrains.kotlinx:kotlinx-coroutines-test:1.10.2")
    // Same ai.onnxruntime API as the Android AAR, with desktop natives, so Silero runs in JVM tests.
    testImplementation("com.microsoft.onnxruntime:onnxruntime:1.28.0")

    androidTestImplementation("androidx.test:runner:1.6.2")
    androidTestImplementation("androidx.test.ext:junit:1.2.1")
    androidTestImplementation("androidx.test:rules:1.6.1")
}
