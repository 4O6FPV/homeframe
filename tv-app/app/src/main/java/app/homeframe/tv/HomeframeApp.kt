package app.homeframe.tv

import android.app.Application
import android.content.Intent
import coil.ImageLoader
import coil.ImageLoaderFactory
import coil.disk.DiskCache
import okhttp3.OkHttpClient

class HomeframeApp : Application(), ImageLoaderFactory {
    override fun onCreate() {
        super.onCreate()
        Watchdog.install(this)
        Prefs.init(this)
        Repo.init(this)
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
