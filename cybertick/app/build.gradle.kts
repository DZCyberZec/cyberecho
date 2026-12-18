import java.nio.file.Files

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
    id("org.jetbrains.kotlin.plugin.serialization")
}

android {
    namespace = "it.cyberzec.cybertick"
    compileSdk = 35

    defaultConfig {
        applicationId = "it.cyberzec.cybertick"
        minSdk = 30
        targetSdk = 35
        versionCode = (findProperty("versionCode") as String?)?.toInt() ?: 1 // -PversionCode=N for an OTA build
        versionName = "0.2.0"
    }

    // One APK per ABI, no universal one: the Echo (32-bit userland, ro.product.cpu.abilist = armeabi-v7a,armeabi) gets the small v7a
    // one, a 64-bit-only device (recent tablets, CyberGlamp, Mirasena) the arm64 one. The OTA server sends each its own (Ota.kt).
    splits { abi { isEnable = true; reset(); include("armeabi-v7a", "arm64-v8a"); isUniversalApk = false } }

    // Release key (A1): ~/.config/cybertick/release.jks, password from CYBERTICK_KEYSTORE_PASSWORD or the macOS Keychain
    // (security add-generic-password -s cybertick-release -a cybertick). Every OTA must carry this signature: never lose it.
    val releaseJks = file(System.getProperty("user.home") + "/.config/cybertick/release.jks")
    val releasePass = System.getenv("CYBERTICK_KEYSTORE_PASSWORD") ?: if (!releaseJks.exists()) null else runCatching {
        providers.exec { commandLine("security", "find-generic-password", "-s", "cybertick-release", "-a", "cybertick", "-w") }
            .standardOutput.asText.get().trim().ifEmpty { null }
    }.getOrNull()
    signingConfigs {
        if (releasePass != null) create("release") {
            storeFile = releaseJks; storePassword = releasePass; keyAlias = "cybertick"; keyPassword = releasePass
        }
    }
    buildTypes {
        release {
            // R8 (Fase 2): dex 26 -> ~5 MB. kotlinx.serialization, Compose, Media3, OkHttp, Tink and onnxruntime (voice's
            // consumer-rules.pro) bring their own keep rules; the manifest's classes are kept by AAPT.
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
            signingConfig = signingConfigs.findByName("release") // null: unsigned, which no device installs
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    buildFeatures {
        compose = true
        buildConfig = true
    }
}

// Standard split schema: versionCode = abi code * 1000 + base (-PversionCode=N, below 1000): v7a 3N, arm64 4N, so a device that runs both
// takes arm64. The installed code is read at run time (Version in App.kt), BuildConfig only sees the base.
val abiCodes = mapOf("armeabi-v7a" to 3, "arm64-v8a" to 4)
androidComponents {
    onVariants { v ->
        v.outputs.forEach { o ->
            val abi = o.filters.find { it.filterType == com.android.build.api.variant.FilterConfiguration.FilterType.ABI }?.identifier
            val base = o.versionCode.orNull ?: 1
            require(base < 1000) { "versionCode (the base, -PversionCode) must be below 1000" }
            if (abi != null) o.versionCode.set(abiCodes.getValue(abi) * 1000 + base)
        }
    }
}

// R8's mapping.txt per versionCode, outside build/ (a clean must not lose it): crash and OTA reports decode with
// `retrace release-mappings/<versionCode>/mapping.txt trace.txt`. The two ABIs share one mapping.
val releaseBase = (findProperty("versionCode") as String?)?.toInt() ?: 1
val archiveMapping by tasks.registering {
    val mapping = layout.buildDirectory.file("outputs/mapping/release/mapping.txt")
    val root = rootProject.layout.projectDirectory
    doLast {
        var first: File? = null // the second ABI's file is a hard link to the first: 50 MB once, not twice
        abiCodes.values.forEach { code ->
            val to = root.file("release-mappings/${code * 1000 + releaseBase}/mapping.txt").asFile
            to.parentFile.mkdirs(); to.delete()
            if (first == null) { mapping.get().asFile.copyTo(to); first = to } else Files.createLink(to.toPath(), first!!.toPath())
        }
    }
}
tasks.configureEach { if (name == "assembleRelease") finalizedBy(archiveMapping) }

kotlin { jvmToolchain(17) }

dependencies {
    implementation(project(":voice"))
    val bom = platform("androidx.compose:compose-bom:2025.05.01")
    implementation(bom)
    implementation("androidx.compose.foundation:foundation")
    implementation("androidx.compose.ui:ui")
    implementation("androidx.activity:activity-compose:1.10.1")
    implementation("androidx.core:core-ktx:1.16.0")
    implementation("androidx.security:security-crypto:1.1.0")
    implementation("org.jetbrains.kotlinx:kotlinx-serialization-json:1.9.0")
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    // Cameras (RTSP/HLS) and radio streams; one pinned version for all four
    val media3 = "1.9.4" // newest stable on compileSdk 35 (1.10+ needs compileSdk 36)
    implementation("androidx.media3:media3-exoplayer:$media3")
    implementation("androidx.media3:media3-exoplayer-hls:$media3")
    implementation("androidx.media3:media3-exoplayer-rtsp:$media3")
    implementation("androidx.media3:media3-ui:$media3")

    testImplementation("junit:junit:4.13.2")
    testImplementation("com.squareup.okhttp3:mockwebserver:4.12.0")
}
