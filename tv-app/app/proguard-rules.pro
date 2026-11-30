# R8 rules for the TV app (release / qa builds with minify on).
# Manifest components (activities, services, the accessibility and dream services, receivers)
# and the libraries' own consumer rules (kotlinx.serialization, OkHttp, Coil, Media3, Lottie,
# Compose) are kept automatically; these cover what they don't.

# Crash reports and logcat should still name our code.
-keepattributes SourceFile,LineNumberTable
-renamesourcefileattribute SourceFile

# kotlinx.serialization: the app's @Serializable models (companions and generated serializers).
-keepclassmembers @kotlinx.serialization.Serializable class app.homeframe.tv.** {
    *** Companion;
    *** INSTANCE;
    kotlinx.serialization.KSerializer serializer(...);
}
-keep,includedescriptorclasses class app.homeframe.tv.**$$serializer { *; }

# androidx.security-crypto pulls in Tink, which references annotations that aren't on the classpath.
-dontwarn com.google.errorprone.annotations.**
-dontwarn javax.annotation.**
-dontwarn com.google.api.client.**
-dontwarn org.joda.time.**
