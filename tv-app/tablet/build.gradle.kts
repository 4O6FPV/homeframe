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
// The Google Play build is signed with the UPLOAD key (upload-keystore.properties, same
// four keys, never committed); Play re-signs it with the app-signing key
// (docs/store/README.md, "Signing"). Without the file the play AAB is unsigned.
val uploadProps = Properties().apply {
    val f = rootProject.file("upload-keystore.properties")
    if (f.exists()) f.inputStream().use { load(it) }
}

// The version code from the version name, so every build of a release tag gets the
// same, always-increasing number (docs/RELEASING.md, "Version codes"):
// 1 MMM mmm ppp s  -> 1_000_000_000 + major·10^7 + minor·10^4 + patch·10 + stage,
// stage 0-8 for -rc.N and 9 for the release itself. Above every timestamp code the
// builds used before (yyDDDHHMM < 10^9), so installed apps take it as an update.
// HF_VERSION_CODE still overrides it.
fun versionCodeFor(name: String): Int {
    val m = Regex("""^v?(\d+)\.(\d+)\.(\d+)(?:-rc\.?(\d+))?""").find(name) ?: return 1
    val (major, minor, patch) = m.destructured
    val rc = m.groupValues[4].toIntOrNull()
    require(major.toInt() < 110 && minor.toInt() < 1000 && patch.toInt() < 1000) { "version $name out of range" }
    // Nine release candidates at most per version (rc.1..rc.8 → 1..8); any other suffix is 0
    require(rc == null || rc in 1..8) { "release candidates run from -rc.1 to -rc.8 ($name)" }
    val stage = if (rc == null) (if (name.contains('-')) 0 else 9) else rc
    return 1_000_000_000 + major.toInt() * 10_000_000 + minor.toInt() * 10_000 + patch.toInt() * 10 + stage
}

android {
    namespace = "app.homeframe.tablet"
    compileSdk = 36

    defaultConfig {
        applicationId = "app.homeframe.tablet"
        minSdk = 28
        targetSdk = 35
        versionName = (System.getenv("HF_VERSION_NAME") ?: "0.24.1").removePrefix("v")
        versionCode = System.getenv("HF_VERSION_CODE")?.toInt() ?: versionCodeFor(versionName!!)
        // Tablets are ARM. MediaPipe's native library is 7-15 MB per ABI; x86 builds of it
        // would more than double the APK for emulators only.
        ndk { abiFilters += listOf("arm64-v8a", "armeabi-v7a") }
    }
    // `direct` (the server's ADB install, the GitHub release) and `play` (Google Play), as
    // the TV app's (docs/store/README.md). The Play build leaves out device owner, keeping
    // wireless debugging on, USE_EXACT_ALARM and the battery-optimisation request
    // (src/play/AndroidManifest.xml), and targets the API level Play requires of phone and
    // tablet apps (36 since 2026-08-31). Back is handled through OnBackInvokedCallback in
    // both, so the two behave the same.
    flavorDimensions += "distribution"
    productFlavors {
        create("direct") {
            dimension = "distribution"
            isDefault = true
            buildConfigField("String", "DISTRIBUTION", "\"direct\"")
        }
        create("play") {
            dimension = "distribution"
            targetSdk = 36
            buildConfigField("String", "DISTRIBUTION", "\"play\"")
        }
        // The Amazon Appstore's fallback (docs/store/AMAZON.md, "If a reviewer objects"): the
        // play build without the HOME intent and "Display over other apps" (src/amazon), for a
        // reviewer who holds them against the launcher and floating-window policy. Built and
        // linted in CI, uploaded only if asked for; the play bundle is what Amazon gets today.
        create("amazon") {
            dimension = "distribution"
            targetSdk = 36
            buildConfigField("String", "DISTRIBUTION", "\"amazon\"")
            buildConfigField("boolean", "OVERLAY", "false")
            buildConfigField("boolean", "HOME_APP", "false")
            manifestPlaceholders["homeCategory"] = "app.homeframe.category.NOT_HOME"
        }
    }
    // What the amazon flavor drops, said in each build: `OVERLAY` (SYSTEM_ALERT_WINDOW is
    // declared), `HOME_APP` (KioskActivity can be the home app) and the HOME category of its
    // intent filter (a placeholder, so the other builds' manifests are unchanged; in the amazon one
    // it is a category of Homeframe's own that no intent asks for, which matches nothing more).
    productFlavors.matching { it.name != "amazon" }.configureEach {
        buildConfigField("boolean", "OVERLAY", "true")
        buildConfigField("boolean", "HOME_APP", "true")
        manifestPlaceholders["homeCategory"] = "android.intent.category.HOME"
    }
    // The amazon build is the play build less two entries: Play's own code (no self-update).
    sourceSets { getByName("amazon") { java.srcDir("src/play/java") } }
    signingConfigs {
        if (keyProps.isNotEmpty()) create("release") {
            storeFile = file(keyProps.getProperty("storeFile"))
            storePassword = keyProps.getProperty("storePassword")
            keyAlias = keyProps.getProperty("keyAlias")
            keyPassword = keyProps.getProperty("keyPassword")
        }
        if (uploadProps.isNotEmpty()) create("upload") {
            storeFile = file(uploadProps.getProperty("storeFile"))
            storePassword = uploadProps.getProperty("storePassword")
            keyAlias = uploadProps.getProperty("keyAlias")
            keyPassword = uploadProps.getProperty("keyPassword")
        }
    }
    // Each flavor its own key; the release build type sets none, so these hold (debug
    // keeps the debug key: a build type's own signing config wins over a flavor's).
    if (keyProps.isNotEmpty()) productFlavors.getByName("direct").signingConfig = signingConfigs.getByName("release")
    if (uploadProps.isNotEmpty()) {
        productFlavors.getByName("play").signingConfig = signingConfigs.getByName("upload")
        // Amazon signs every app again with its own key; the upload key is only for the upload.
        productFlavors.getByName("amazon").signingConfig = signingConfigs.getByName("upload")
    }
    buildTypes {
        release {
            isMinifyEnabled = false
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
    // "Try a demo house" (docs/DEMO.md, "In the apps"): the in-browser demo's board
    // (frontend/demo, built with DEMO_ONLY=app), which the WebView shows from the app's own
    // assets (DemoBoard.kt). Made at build time by tv-app/scripts/demo-assets.sh into
    // tv-app/demo-assets/ (never committed), from the same source and fixtures as the web
    // demo, so the two cannot drift. A release build refuses to go without it; a quick debug
    // build without it just has no demo button.
    sourceSets { getByName("main") { assets.srcDir(rootProject.file("demo-assets/tablet")) } }
}

val demoAssets = rootProject.file("demo-assets/tablet/demo/app/index.html")
val checkDemoAssets = tasks.register("checkDemoAssets") {
    doLast {
        if (!demoAssets.exists()) throw GradleException(
            "No demo board in demo-assets/tablet: run tv-app/scripts/demo-assets.sh first (docs/DEMO.md, \"In the apps\")")
    }
}
tasks.matching { Regex("merge(Direct|Play|Amazon)(Release|Qa)Assets").matches(it.name) }.configureEach { dependsOn(checkDemoAssets) }

// The amazon build's promise (docs/store/AMAZON.md, "If a reviewer objects"), held on its
// merged manifest: no "Display over other apps", and no activity offers itself as a home
// screen. CI runs `checkAmazonReleaseStoreManifest` beside the build's lint; the others' manifests
// still have both.
androidComponents {
    onVariants { variant ->
        val manifest = variant.artifacts.get(com.android.build.api.artifact.SingleArtifact.MERGED_MANIFEST)
        val amazon = variant.flavorName == "amazon"
        tasks.register("check${variant.name.replaceFirstChar { it.uppercase() }}StoreManifest") {
            inputs.file(manifest)
            doLast {
                val text = manifest.get().asFile.readText()
                val overlay = "android.permission.SYSTEM_ALERT_WINDOW" in text
                val home = "android.intent.category.HOME\"" in Regex("<activity[\\s\\S]*?</activity>").findAll(text).joinToString { it.value }
                if (amazon && (overlay || home)) throw GradleException(
                    "The amazon build must not declare SYSTEM_ALERT_WINDOW (${overlay}) or a HOME activity (${home})")
                if (!amazon && !(overlay && home)) throw GradleException(
                    "The ${variant.name} build lost SYSTEM_ALERT_WINDOW (${!overlay}) or KioskActivity's HOME (${!home})")
            }
        }
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.15.0")
    implementation("androidx.webkit:webkit:1.12.1")
    implementation("androidx.lifecycle:lifecycle-service:2.8.7")
    implementation("com.squareup.okhttp3:okhttp:4.12.1")
    // JSON through kotlinx's tree API (no compiler plugin): it also runs in plain JVM
    // unit tests, where Android's org.json is a stub.
    implementation("org.jetbrains.kotlinx:kotlinx-serialization-json:1.7.3")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.9.0")
    // Presence (PresenceSense): MediaPipe Tasks' object detector, Apache-2.0, on-device only.
    // The model (EfficientDet-Lite0 int8, COCO) is in src/main/assets.
    implementation("com.google.mediapipe:tasks-vision:0.10.35")
    // "Scan a code" on the setup screen (#108, QrScan.kt): ZXing's QR decoder, Apache-2.0,
    // pure Java, on the device; no Google Play services.
    implementation("com.google.zxing:core:3.5.4")
    // The Home Assistant voice satellite (voice/, docs/TABLET-APP.md), ported from Ava
    // (third_party/ava): the ESPHome API's messages, the wake word front end (JNI),
    // LiteRT for the wake word models, Media3 for replies and announcements.
    implementation(project(":esphomeproto"))
    implementation(project(":microfeatures"))
    implementation("com.google.ai.edge.litert:litert:1.4.1")
    implementation("androidx.media3:media3-exoplayer:1.5.1")
    // The tablet as a speaker (speaker/, docs/TABLET-APP.md): Sendspin's Noise handshake
    // needs X25519, which Android's own providers lack below API 31; Tink's (Apache-2.0),
    // the version the TV app already ships.
    implementation("com.google.crypto.tink:tink-android:1.24.0")
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.jetbrains.kotlinx:kotlinx-coroutines-test:1.9.0")
}
