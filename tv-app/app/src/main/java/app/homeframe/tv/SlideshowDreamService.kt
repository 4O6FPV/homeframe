package app.homeframe.tv

import android.service.dreams.DreamService

/** The TV's screensaver. Any key wakes it without acting on that key (DreamService default). */
class SlideshowDreamService : DreamService() {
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
