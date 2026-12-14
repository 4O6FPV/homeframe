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
    namespace = "app.homeframe.tv"
    compileSdk = 35

    defaultConfig {
        applicationId = "app.homeframe.tv"
        minSdk = 28
        targetSdk = 35
        versionName = (System.getenv("HF_VERSION_NAME") ?: "0.16.6").removePrefix("v")
        versionCode = System.getenv("HF_VERSION_CODE")?.toInt() ?: versionCodeFor(versionName!!)
        // A test build that can show a pretend music mode session (MusicModeFake), never a store build
        buildConfigField("boolean", "MUSIC_FAKE", if (System.getenv("HF_MUSIC_FAKE") == "1") "true" else "false")
        buildConfigField("boolean", "FRAME_PULSE", "false")
        // A test build whose camera full screen starts with the sound off (silent checks on a TV
        // whose volume can't be lowered over adb); never a store build
        buildConfigField("boolean", "CAMERA_START_MUTED", if (System.getenv("HF_CAMERA_MUTED") == "1") "true" else "false")
    }
    // Two ways out (docs/store/README.md): `direct` is what the server installs over ADB and
    // the GitHub release carries, everything included; `play` is the Google Play build,
    // without what Play does not allow a store app (src/play/AndroidManifest.xml): the
    // remote's key service (an AccessibilityService), the media-session listener, keeping
    // wireless debugging on, and QUERY_ALL_PACKAGES. Play updates it; the server never
    // installs over it (BuildConfig.DISTRIBUTION, reported in the hello).
    flavorDimensions += "distribution"
    productFlavors {
        create("direct") {
            dimension = "distribution"
            isDefault = true
            buildConfigField("String", "DISTRIBUTION", "\"direct\"")
        }
        create("play") {
            dimension = "distribution"
            buildConfigField("String", "DISTRIBUTION", "\"play\"")
        }
        // The Amazon Appstore's fallback (docs/store/AMAZON.md, "If a reviewer objects"): the
        // play build without the HOME intent and "Display over other apps" (src/amazon), for a
        // reviewer who holds them against the launcher and floating-window policy. Built and
        // linted in CI, uploaded only if asked for; the play bundle is what Amazon gets today.
        create("amazon") {
            dimension = "distribution"
            buildConfigField("String", "DISTRIBUTION", "\"amazon\"")
            buildConfigField("boolean", "OVERLAY", "false")
            manifestPlaceholders["homeCategory"] = "app.homeframe.category.NOT_HOME"
        }
    }
    // What the amazon flavor drops, said in each build: `OVERLAY` (SYSTEM_ALERT_WINDOW is
    // declared) and the HOME category of HomeActivity's intent filter (a placeholder, so the
    // other builds' manifests are unchanged; in the amazon one it is a category of
    // Homeframe's own that no intent asks for, which matches nothing more).
    productFlavors.matching { it.name != "amazon" }.configureEach {
        buildConfigField("boolean", "OVERLAY", "true")
        manifestPlaceholders["homeCategory"] = "android.intent.category.HOME"
    }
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
        // Android's pseudo-locales (en-XA accented and longer, ar-XB right to left) in the builds
        // that are never deployed: tools/tvcrawl/scenarios/pseudo.json, docs/TRANSLATING.md.
        debug { isPseudoLocalesEnabled = true }
        release {
            // R8 (MOT-14): APK 29 MB -> 5.9 MB; every screen and the cameras walked on the office Streamer,
            // key-to-frame times unchanged (2026-11-27). HF_MINIFY=0 builds without it.
            isMinifyEnabled = System.getenv("HF_MINIFY") != "0"
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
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
    // "Try a demo house" (docs/DEMO.md, "In the apps"): the house the in-app hub serves
    // (DemoHouse.kt), from the in-browser demo's capture (tools/demo/app_house.py), and the
    // album's pictures. Made at build time by tv-app/scripts/demo-assets.sh into
    // tv-app/demo-assets/ (never committed), from the same fixtures as the web demo, so the
    // two cannot drift. A release build refuses to go without it; a quick debug build
    // without it just has no demo button.
    sourceSets { getByName("main") { assets.srcDir(rootProject.file("demo-assets/tv")) } }
}

val demoAssets = rootProject.file("demo-assets/tv/demo/house.json")
val checkDemoAssets = tasks.register("checkDemoAssets") {
    doLast {
        if (!demoAssets.exists()) throw GradleException(
            "No demo house in demo-assets/tv: run tv-app/scripts/demo-assets.sh first (docs/DEMO.md, \"In the apps\")")
        // and every picture the house names (the in-app hub's album)
        val house = groovy.json.JsonSlurper().parse(demoAssets) as Map<*, *>
        val missing = (house["pictures"] as? List<*>).orEmpty().map { it.toString() }
            .filterNot { demoAssets.resolveSibling("pictures/$it").exists() }
        if (missing.isNotEmpty()) throw GradleException(
            "demo-assets/tv lacks the pictures ${missing.joinToString()}: run tv-app/scripts/demo-assets.sh again")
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
                    "The ${variant.name} build lost SYSTEM_ALERT_WINDOW (${!overlay}) or HomeActivity's HOME (${!home})")
            }
        }
    }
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
    implementation("com.squareup.okhttp3:okhttp:4.12.1")
    implementation("org.jetbrains.kotlinx:kotlinx-serialization-json:1.7.3")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.9.0")
    implementation("io.coil-kt:coil-compose:2.7.0")
    implementation("com.airbnb.android:lottie-compose:6.7.1")   // Meteocons weather icons (MIT, assets/meteocons)
    implementation("androidx.media3:media3-exoplayer:1.4.1")
    implementation("androidx.media3:media3-exoplayer-rtsp:1.4.1")
    implementation("androidx.media3:media3-ui:1.4.1")
    implementation("androidx.security:security-crypto:1.1.0")
    // Installs the APK's baseline profile (src/main/baseline-prof.txt + the Compose libraries' own)
    // so ART compiles the UI code ahead of time; without it a sideloaded build ran interpreted /
    // JIT ("status=verify"), and Back to Home spent 464 ms just measuring (MOT-14, 2026-11-26).
    implementation("androidx.profileinstaller:profileinstaller:1.4.1")
    testImplementation("junit:junit:4.13.2")
}
