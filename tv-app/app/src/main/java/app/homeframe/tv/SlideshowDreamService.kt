package app.homeframe.tv

import android.service.dreams.DreamService

/** The TV's screensaver. Any key wakes it without acting on that key (DreamService default). */
class SlideshowDreamService : DreamService() {
    // The TV's language before Android 13, which has no per-app language (Language.kt)
    override fun attachBaseContext(base: android.content.Context) = super.attachBaseContext(AppLanguage.wrap(base))

    private var view: SlideshowView? = null

    override fun onAttachedToWindow() {
        super.onAttachedToWindow()
        isInteractive = false
        isFullscreen = true
        isScreenBright = true
        view = SlideshowView(this).also { setContentView(it) }
    }

    override fun onDreamingStarted() {
        super.onDreamingStarted()
        Repo.screensaverActive.value = true
        view?.start()
    }

    override fun onDreamingStopped() {
        Repo.screensaverActive.value = false
        view?.stop()
        super.onDreamingStopped()
    }
}
