package app.homeframe.tv

import android.app.Activity
import android.os.Bundle
import android.view.KeyEvent

/** "Start the slideshow" from HA/voice/hub: the screensaver's view as an activity; any key closes it. */
class SlideshowActivity : Activity() {
    private lateinit var view: SlideshowView
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        view = SlideshowView(this)
        setContentView(view)
    }
    override fun onResume() { super.onResume(); Repo.screensaverActive.value = true; view.start() }
    override fun onPause() { Repo.screensaverActive.value = false; view.stop(); super.onPause() }
    override fun onKeyDown(keyCode: Int, event: KeyEvent?): Boolean { finish(); return true }
}
