# Send to a screen

Send a YouTube video or playlist from your phone to a wall screen, or a song, album or playlist to your speakers. You don't need the app: any phone browser signed in to Homeframe works.

## What you need

- For wall screens: [YouTube on wall screens](youtube-on-wall-screens.md) turned on, and a screen that allows YouTube.
- For the speakers: [Music Assistant](music-assistant.md) with its **YouTube Music** provider added (in Music Assistant, under **Settings**, **Music providers**). Homeframe doesn't need a key or an account for this; Music Assistant does the signing in.
- For search: YouTube Music in Music Assistant (songs, albums, playlists), a YouTube API key (videos and playlists, see [Search](youtube-on-wall-screens.md#search-optional)), or both. Without either, pasting a link still works.

## Use it

1. On your phone, open your Homeframe address followed by `/send` (for example `https://homeframe.example/send`). Sign in if it asks.
2. Paste a link, or type what you're looking for and press **Go**.
3. Pick where: **Play on** a screen, or **Play in** a room. If music is already playing, you can choose **Play now on the speakers**, **Play next** or **Add to the queue**.

Any YouTube link works: a video, a Short, a live stream, a playlist, a `youtu.be` link, a YouTube Music link, or a share that has a link somewhere in its text.

## Share from the YouTube app (Android)

1. Open `/send` in Chrome on the phone and choose **Install app** (or **Add to Home screen**) from Chrome's menu. This needs your Homeframe address to use `https`.
2. In YouTube or YouTube Music, tap **Share** and pick **Send to Homeframe**. The page opens with the link filled in.

## With the Homeframe app

If the phone has the [Homeframe app](phone-app.md) set up as your own, you don't need the page or a sign-in: in YouTube or YouTube Music, tap **Share**, then **Share to Homeframe** (Android) or **Homeframe** (iPhone). A sheet opens with the same choices. Music mode's **YouTube** filter is in the app's music screen too.

On iPhone the share sheet entry needs a signed build of the app (a TestFlight or App Store install).

## iPhone and iPad without the app

Safari doesn't let a web page show up in the share sheet. You can still:

- **Paste**: in YouTube, tap **Share**, then **Copy link**, then paste it on the `/send` page. Add the page to your Home Screen to keep it one tap away.
- **Use a Shortcut**: in the Shortcuts app, make a new shortcut, turn on **Show in Share Sheet** and set it to accept **URLs** and **Text**. Add **Open URLs** with `https://homeframe.example/send?url=` followed by **Shortcut Input** (use **URL Encode** on it first). Then **Share**, **Send to Homeframe** works from any app.

## Who may send

The same rules as on the screens. A Kid outside their music or TV hours, a guest whose music is **Queue only** (they can add a song to music that's already playing, but can't start it), and a profile with no watching are held to those rules here too.

## Common problems

- **"No screen here can play YouTube right now"**: no screen has **Allow YouTube videos** on, or YouTube on wall screens is off.
- **"Playing YouTube links on the speakers needs YouTube Music in Music Assistant"**: add the YouTube Music provider in Music Assistant.
- **No Send to Homeframe in Android's share sheet**: install the page from Chrome first (step 1 above). It only shows up over `https`.
- **A video won't play on the screen**: see [What will not play](youtube-on-wall-screens.md#what-will-not-play).
