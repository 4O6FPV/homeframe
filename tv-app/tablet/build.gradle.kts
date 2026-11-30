import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

// Signing: the same keystore.properties as the TV app (tv-app/keystore.properties,
// mounted at build time, never committed). Every update must use the same key or
// `install -r` fails.
val keyProps = Properties().apply {
    val f = rootProject.file("keystore.properties")
    if (f.exists()) f.inputStream().use { load(it) }
}

android {
    namespace = "app.homeframe.tablet"
    compileSdk = 35

    defaultConfig {
        applicationId = "app.homeframe.tablet"
        minSdk = 30
        targetSdk = 35
        versionCode = (System.getenv("HF_VERSION_CODE") ?: "1").toInt()
        versionName = System.getenv("HF_VERSION_NAME") ?: "0.1.0"
        // Tablets are ARM. MediaPipe's native library is 7-15 MB per ABI; x86 builds of it
        // would more than double the APK for emulators only.
        ndk { abiFilters += listOf("arm64-v8a", "armeabi-v7a") }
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
        release {
            isMinifyEnabled = false
            if (keyProps.isNotEmpty()) signingConfig = signingConfigs.getByName("release")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
    buildFeatures { buildConfig = true }
    // Wake word models are memory-mapped straight out of the APK (voice/WakeWords.kt).
    androidResources { noCompress += "tflite" }
}

dependencies {
    implementation("androidx.core:core-ktx:1.15.0")
    implementation("androidx.webkit:webkit:1.12.1")
    implementation("androidx.lifecycle:lifecycle-service:2.8.7")
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    // JSON through kotlinx's tree API (no compiler plugin): it also runs in plain JVM
    // unit tests, where Android's org.json is a stub.
    implementation("org.jetbrains.kotlinx:kotlinx-serialization-json:1.7.3")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.9.0")
    // Presence (PresenceSense): MediaPipe Tasks' object detector, Apache-2.0, on-device only.
    // The model (EfficientDet-Lite0 int8, COCO) is in src/main/assets.
    implementation("com.google.mediapipe:tasks-vision:0.10.35")
    // The Home Assistant voice satellite (voice/, docs/TABLET-APP.md), ported from Ava
    // (third_party/ava): the ESPHome API's messages, the wake word front end (JNI),
    // LiteRT for the wake word models, Media3 for replies and announcements.
    implementation(project(":esphomeproto"))
    implementation(project(":microfeatures"))
    implementation("com.google.ai.edge.litert:litert:1.4.1")
    implementation("androidx.media3:media3-exoplayer:1.5.1")
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.jetbrains.kotlinx:kotlinx-coroutines-test:1.9.0")
}
