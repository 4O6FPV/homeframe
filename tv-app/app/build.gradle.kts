import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
    id("org.jetbrains.kotlin.plugin.serialization")
}

// Signing: keystore and passwords live outside the repo (keystore.properties
// points at them). Every update must use the same key or `install -r` fails.
val keyProps = Properties().apply {
    val f = rootProject.file("keystore.properties")
    if (f.exists()) f.inputStream().use { load(it) }
}

android {
    namespace = "app.homeframe.tv"
    compileSdk = 35

    defaultConfig {
        applicationId = "app.homeframe.tv"
        minSdk = 30
        targetSdk = 35
        versionCode = (System.getenv("HF_VERSION_CODE") ?: "1").toInt()
        versionName = System.getenv("HF_VERSION_NAME") ?: "0.16.3"
        // A test build that can show a pretend music mode session (MusicModeFake), never a store build
        buildConfigField("boolean", "MUSIC_FAKE", if (System.getenv("HF_MUSIC_FAKE") == "1") "true" else "false")
        buildConfigField("boolean", "FRAME_PULSE", "false")
        // A test build whose camera full screen starts with the sound off (silent checks on a TV
        // whose volume can't be lowered over adb); never a store build
        buildConfigField("boolean", "CAMERA_START_MUTED", if (System.getenv("HF_CAMERA_MUTED") == "1") "true" else "false")
    }
    signingConfigs {
        if (keyProps.isNotEmpty()) create("release") {
            storeFile = file(keyProps.getProperty("storeFile"))
            storePassword = keyProps.getProperty("storePassword")
            keyAlias = keyProps.getProperty("keyAlias")
            keyPassword = keyProps.getProperty("keyPassword")
        }
    }
    buildTypes {
        // Android's pseudo-locales (en-XA accented and longer, ar-XB right to left) in the builds
        // that are never deployed: tools/tvcrawl/scenarios/pseudo.json, docs/TRANSLATING.md.
        debug { isPseudoLocalesEnabled = true }
        release {
            // R8 (MOT-14): APK 29 MB -> 5.9 MB; every screen and the cameras walked on the office Streamer,
            // key-to-frame times unchanged (2026-11-27). HF_MINIFY=0 builds without it.
            isMinifyEnabled = System.getenv("HF_MINIFY") != "0"
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
            if (keyProps.isNotEmpty()) signingConfig = signingConfigs.getByName("release")
        }
        // The release build plus FramePulse, for measuring with tools/uiqa; never deployed.
        create("qa") {
            initWith(getByName("release"))
            matchingFallbacks += "release"
            buildConfigField("boolean", "FRAME_PULSE", "true")
            isPseudoLocalesEnabled = true
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
    buildFeatures { compose = true; buildConfig = true }
}

dependencies {
    val composeBom = platform("androidx.compose:compose-bom:2024.10.01")
    implementation(composeBom)
    implementation("androidx.activity:activity-compose:1.9.3")
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.foundation:foundation")
    implementation("androidx.compose.animation:animation")
    implementation("androidx.tv:tv-material:1.0.0")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.8.7")
    implementation("androidx.lifecycle:lifecycle-service:2.8.7")
    implementation("androidx.core:core-ktx:1.15.0")
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    implementation("org.jetbrains.kotlinx:kotlinx-serialization-json:1.7.3")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.9.0")
    implementation("io.coil-kt:coil-compose:2.7.0")
    implementation("com.airbnb.android:lottie-compose:6.5.2")   // Meteocons weather icons (MIT, assets/meteocons)
    implementation("androidx.media3:media3-exoplayer:1.4.1")
    implementation("androidx.media3:media3-exoplayer-rtsp:1.4.1")
    implementation("androidx.media3:media3-ui:1.4.1")
    implementation("androidx.security:security-crypto:1.1.0-alpha06")
    // Installs the APK's baseline profile (src/main/baseline-prof.txt + the Compose libraries' own)
    // so ART compiles the UI code ahead of time; without it a sideloaded build ran interpreted /
    // JIT ("status=verify"), and Back to Home spent 464 ms just measuring (MOT-14, 2026-11-26).
    implementation("androidx.profileinstaller:profileinstaller:1.4.1")
    testImplementation("junit:junit:4.13.2")
}
