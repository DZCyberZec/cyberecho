import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "com.cybertick.voice.demo"
    compileSdk = 35
    buildToolsVersion = "35.0.0"
    defaultConfig {
        applicationId = "com.cybertick.voice.demo"
        minSdk = 30
        targetSdk = 30
        versionCode = 1
        versionName = "0.1"
        ndk { abiFilters += listOf("arm64-v8a", "armeabi-v7a") }
        // From the ignored local.properties, never committed: bridge.secret=..., servers.host=...
        val local = Properties().apply {
            rootProject.file("local.properties").takeIf { it.exists() }?.reader()?.use { load(it) }
        }
        buildConfigField("String", "BRIDGE_SECRET", "\"${local.getProperty("bridge.secret", "")}\"")
        buildConfigField("String", "SERVERS_HOST", "\"${local.getProperty("servers.host", "192.168.1.70")}\"")
    }
    buildFeatures { buildConfig = true }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

kotlin { jvmToolchain(17) }

dependencies {
    implementation(project(":voice"))
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.10.2")
}
