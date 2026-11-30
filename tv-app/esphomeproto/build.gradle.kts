// The ESPHome native API's protobuf messages and its plaintext framing, for the
// tablet's voice satellite. Ported from Ava (github.com/brownard/Ava, Apache-2.0;
// see third_party/ava). A plain JVM library, so its code runs in unit tests.
plugins {
    id("java-library")
    id("org.jetbrains.kotlin.jvm")
    id("com.google.protobuf")
}

java {
    sourceCompatibility = JavaVersion.VERSION_17
    targetCompatibility = JavaVersion.VERSION_17
}

kotlin { jvmToolchain(17) }

val protobufVersion = "4.28.3"

protobuf {
    protoc { artifact = "com.google.protobuf:protoc:$protobufVersion" }
    generateProtoTasks {
        all().forEach {
            it.builtins {
                getByName("java") { option("lite") }
                create("kotlin") { option("lite") }
            }
        }
    }
}

// protoc's generated Java trips javac's deprecation lints by the hundred; the code is not ours.
tasks.withType<JavaCompile>().configureEach { options.isWarnings = false }

dependencies {
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-core:1.9.0")
    api("com.google.protobuf:protobuf-javalite:$protobufVersion")
    api("com.google.protobuf:protobuf-kotlin-lite:$protobufVersion")
}
