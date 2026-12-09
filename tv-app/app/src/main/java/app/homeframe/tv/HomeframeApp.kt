package app.homeframe.tv

import android.app.Application
import android.content.Intent
import coil.ImageLoader
import coil.ImageLoaderFactory
import coil.disk.DiskCache
import okhttp3.OkHttpClient

class HomeframeApp : Application(), ImageLoaderFactory {
    // The TV's language before Android 13, which has no per-app language (Language.kt)
    override fun attachBaseContext(base: android.content.Context) = super.attachBaseContext(AppLanguage.wrap(base))

    override fun onCreate() {
        super.onCreate()
        AppLanguage.track(this)
        // the device's "Remove animations", read now and watched (#133)
        ReduceMotion.watch(this)
        Watchdog.install(this)
        // Once per process: the heartbeat's lifetime restart count, with why the last one ended (#213)
        RestartLog.processStarted(this)
        Prefs.init(this)
        Repo.init(this)
        // the one media session, saying what Homeframe really plays (#107): idle unless it does
        OwnSession.start(this)
        // Which of our screens is in front: a command that must show one says so to the server
        // only once it is (HubService.verifyShown)
        registerActivityLifecycleCallbacks(object : ActivityLifecycleCallbacks {
            override fun onActivityResumed(a: android.app.Activity) { Front.resumed.value = a.javaClass.simpleName }
            override fun onActivityPaused(a: android.app.Activity) {
                if (Front.resumed.value == a.javaClass.simpleName) Front.resumed.value = null
            }
            override fun onActivityCreated(a: android.app.Activity, b: android.os.Bundle?) = Unit
            override fun onActivityStarted(a: android.app.Activity) = Unit
            override fun onActivityStopped(a: android.app.Activity) = Unit
            override fun onActivitySaveInstanceState(a: android.app.Activity, b: android.os.Bundle) = Unit
            override fun onActivityDestroyed(a: android.app.Activity) = Unit
        })
        if (Prefs.provisioned) startForegroundService(Intent(this, HubService::class.java))
    }

    /** Hub images need the TV's token; everything is disk-cached so a slow hub never shows blank. */
    override fun newImageLoader(): ImageLoader = ImageLoader.Builder(this)
        .okHttpClient {
            // DemoNet first: in the demo house the pictures are the app's own, and nothing leaves it
            OkHttpClient.Builder().addInterceptor(DemoNet).addInterceptor { chain ->
                val req = chain.request()
                val hub = Prefs.hubUrl
                chain.proceed(if (hub.isNotEmpty() && req.url.toString().startsWith(hub))
                    req.newBuilder().header("x-device-token", Prefs.tvToken).build() else req)
            }.build()
        }
        .diskCache { DiskCache.Builder().directory(cacheDir.resolve("images")).maxSizeBytes(400L * 1024 * 1024).build() }
        // short: covers and posters fade in without holding the screen in motion (MOT-3, MOT-9); the
        // wallpaper's own cross-fade is HomeUi's Crossfade
        .crossfade(200)
        .build()
}
