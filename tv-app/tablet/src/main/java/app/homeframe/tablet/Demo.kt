package app.homeframe.tablet

import android.annotation.SuppressLint
import android.app.Activity
import android.content.Context
import android.graphics.Color
import android.graphics.drawable.GradientDrawable
import android.net.Uri
import android.view.Gravity
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import androidx.webkit.WebSettingsCompat
import androidx.webkit.WebViewAssetLoader
import androidx.webkit.WebViewFeature
import java.io.ByteArrayInputStream

/**
 * "Try a demo house" (docs/DEMO.md, "In the apps"): the first-run screen's other way in, and
 * Google Play's reviewers' (docs/store/DECLARATIONS.md). The tablet shows the in-browser
 * demo's board (frontend/demo, the real board over a stand-in server that runs in the page)
 * from its own assets, built at build time from the same source and fixtures as the web demo
 * (tv-app/scripts/demo-assets.sh). No server, no Home Assistant, no network: the page is
 * served from the APK at WebViewAssetLoader's address, and every other request is refused
 * before it leaves the WebView.
 *
 * Nothing about the tablet is set up by the demo: no token, no agent, no camera or
 * microphone. Leave demo goes back to the pairing screen.
 */
object Demo {
    /** The board page in the APK (assets/demo/app/index.html), as the tablet shows it. */
    const val PAGE = "demo/app/index.html"
    private const val HOST = WebViewAssetLoader.DEFAULT_DOMAIN

    /** The demo is on: chosen on the pairing screen, and the tablet not set up. */
    fun active(ctx: Context): Boolean { Prefs.init(ctx); return Prefs.demo && !Prefs.provisioned }

    /** Whether this build has the demo board in it (a release always has; a quick debug build may not). */
    fun available(ctx: Context): Boolean = runCatching { ctx.assets.open(PAGE).close(); true }.getOrDefault(false)

    fun start(activity: Activity) {
        if (!available(activity)) return
        Prefs.demo = true
        activity.recreate()
    }

    fun leave(activity: Activity) {
        Prefs.demo = false
        activity.recreate()
    }

    /** The board the web demo shows as its tablet (frontend/demo/shim/server.js `DEVICES.tablet`). */
    private const val BOARD = "kitchen-window"

    /** Which board to open: the web demo's tablet board, else the first the build has (demo/boards.json). */
    fun board(ctx: Context): String {
        val boards = runCatching {
            org.json.JSONArray(ctx.assets.open("demo/boards.json").bufferedReader().use { it.readText() })
        }.getOrNull()
        val ids = (0 until (boards?.length() ?: 0)).map { boards!!.getString(it) }
        return if (ids.isEmpty() || BOARD in ids) BOARD else ids.first()
    }

    /** The address the WebView opens: the board page, as the web demo's tablet (`?as=tablet`). */
    fun url(board: String): String = Uri.Builder().scheme("https").authority(HOST).path("/$PAGE")
        .appendQueryParameter("as", "tablet").appendQueryParameter("dashboard", board).build().toString()

    /** Whether [uri] is the demo's own (the APK's assets), the only thing the demo page may load. */
    fun ours(uri: Uri): Boolean = uri.scheme == "https" && uri.host == HOST && (uri.path ?: "").startsWith("/demo/")

    /** The demo board, with its label and Leave demo, filling [root]. */
    @SuppressLint("SetJavaScriptEnabled")
    fun show(activity: Activity, root: FrameLayout): WebView {
        val loader = WebViewAssetLoader.Builder().addPathHandler("/demo/", PrefixedAssets(activity)).build()
        val w = WebView(activity)
        w.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            useWideViewPort = true
            setSupportZoom(false)
            // nothing but the APK's own assets, through the loader
            allowFileAccess = false
            allowContentAccess = false
            // Safe Browsing asks Google about pages: the demo's are all the APK's own
            safeBrowsingEnabled = false
        }
        if (WebViewFeature.isFeatureSupported(WebViewFeature.ALGORITHMIC_DARKENING)) {
            WebSettingsCompat.setAlgorithmicDarkeningAllowed(w.settings, false)
        }
        w.setBackgroundColor(Color.BLACK)
        // The first start of the WebView on a new install takes seconds (its own process, the
        // board's code, the house's capture) and was a black screen meanwhile (#88): a calm
        // "Opening the demo house" until the board has drawn, the WebView hidden under it.
        val loading = loadingView(activity)
        w.visibility = android.view.View.INVISIBLE
        val reveal = Runnable {
            if (w.visibility == android.view.View.VISIBLE) return@Runnable
            w.visibility = android.view.View.VISIBLE
            // A fade, nothing moves: short at most when the device asks for no animations (ReduceMotion).
            loading.animate().alpha(0f).setDuration(ReduceMotion.fade(250, ReduceMotion.on(activity)))
                .withEndAction { root.removeView(loading) }.start()
        }
        w.webChromeClient = WebChromeClient()
        w.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest) = !ours(request.url)
            // the page's scripts have run (the board starts in them): shown once that frame is drawn
            override fun onPageFinished(view: WebView, url: String?) {
                if (WebViewFeature.isFeatureSupported(WebViewFeature.VISUAL_STATE_CALLBACK)) {
                    androidx.webkit.WebViewCompat.postVisualStateCallback(view, 1) { view.postDelayed(reveal, 400) }
                } else view.postDelayed(reveal, 600)
            }
            override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse =
                (if (ours(request.url)) loader.shouldInterceptRequest(request.url) else null) ?: refused()
        }
        root.addView(w, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT))
        root.addView(loading, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT))
        // never held behind the label for good, whatever the page does
        w.postDelayed(reveal, 20_000)
        root.addView(badge(activity), FrameLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT, Gravity.TOP or Gravity.CENTER_HORIZONTAL)
            .apply { topMargin = (10 * activity.resources.displayMetrics.density).toInt() })
        w.loadUrl(url(board(activity)))
        return w
    }

    /** The dark start-up tone (as the board's) with "Opening the demo house…" in the middle. */
    private fun loadingView(activity: Activity): FrameLayout = FrameLayout(activity).apply {
        setBackgroundColor(Color.rgb(0x0B, 0x0E, 0x14))
        addView(TextView(activity).apply {
            text = activity.getString(R.string.demo_opening); textSize = 20f; gravity = Gravity.CENTER
            setTextColor(Color.argb(200, 255, 255, 255))
            val pad = (24 * activity.resources.displayMetrics.density).toInt(); setPadding(pad, pad, pad, pad)
        }, FrameLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT, Gravity.CENTER))
    }

    /** Anything that is not the demo's own: never fetched. */
    private fun refused() = WebResourceResponse("text/plain", "utf-8", 403, "The demo makes no network requests",
        emptyMap(), ByteArrayInputStream(ByteArray(0)))

    /** "Demo house · made-up data" and Leave demo, top center over the board. */
    private fun badge(activity: Activity): LinearLayout {
        val d = activity.resources.displayMetrics.density
        fun dp(v: Int) = (v * d).toInt()
        return LinearLayout(activity).apply {
            orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL
            background = GradientDrawable().apply { cornerRadius = dp(24).toFloat(); setColor(Color.argb(170, 0, 0, 0)) }
            setPaddingRelative(dp(18), dp(4), dp(6), dp(4))
            addView(TextView(activity).apply {
                text = activity.getString(R.string.demo_label); textSize = 15f; setTextColor(Color.WHITE)
            })
            addView(Button(activity).apply {
                text = activity.getString(R.string.demo_leave); isAllCaps = false; textSize = 15f
                minHeight = dp(48); setOnClickListener { leave(activity) }
            }, LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { marginStart = dp(12) })
        }
    }

    /** `/demo/x` → assets `demo/x` (the loader hands a handler the path after its prefix). */
    private class PrefixedAssets(ctx: Context) : WebViewAssetLoader.PathHandler {
        private val assets = WebViewAssetLoader.AssetsPathHandler(ctx)
        override fun handle(path: String): WebResourceResponse? = assets.handle("demo/$path")
    }
}
