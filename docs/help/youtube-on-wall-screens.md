# YouTube on wall screens

Play a YouTube video on a wall screen: paste a link on the screen, send one from your phone, or search. It plays in YouTube's own embedded player, on a screen that can [play video itself](watch-on-a-wall-screen.md).

## What it adds

- **On the Watch page**, a **YouTube** part: a field for a link (or a search), and the videos played here recently.
- **Paste or type a link** on the screen with the on-screen keyboard, and press **Play**. Any YouTube link works (a video, a Short, a live stream, a playlist, a `youtu.be` or YouTube Music link); a link with a start time starts there. A playlist plays through to its last video.
- **Send it from your phone**: open the Watch page on the phone, or the [Send to a screen](send-to-a-screen.md) page (which Android's share sheet can open), paste the link, and choose the screen. A screen that cannot play video itself (a Raspberry Pi, a tablet) sends to one that can in the same way.
- **Search**, if you add your own YouTube API key (below). Results are YouTube's, each with YouTube's small picture of the video, and a live stream is marked **LIVE**. **Playlists** searches playlists instead (a search of its own, 100 more units).
- **Recently played here**: the last 12 videos played in the house, to play again. **Clear** empties the row.
- **The player**: YouTube's own, with its own controls, captions and quality settings, and its ads. Homeframe's bar sits under it: play and pause, back and forward, a seek bar, captions, mute and volume, shrink to the corner, close. A live stream shows **LIVE** in place of the seek bar. When the video ends the player closes and you are back where you started it; Homeframe does not go on to another video.
- **Captions**: the **CC** button in Homeframe's bar (or C on a keyboard) turns YouTube's captions on or off. They are YouTube's own, in the screen's language where the video has that one, and a video with no captions shows none. Each screen keeps its own choice, so the next video there starts the same way. Your server keeps it with the screen's other settings, so clearing the screen's browser or setting the screen up again does not lose it; turning captions on in the kitchen does not change the bedroom.
- Everything a wall screen's video does for a film, it does for YouTube: it pauses for a call or the doorbell, shows in Now Playing, and can be paused or stopped from the admin and from Home Assistant. See [Watch on a wall screen](watch-on-a-wall-screen.md).

## Do you need it?

No. It is off until you turn it on, and an update never turns it on.

## What you need

- **A screen that can play video itself**: a mini PC in the top tier, with **Play video on this screen itself** on. See [Watch on a wall screen](watch-on-a-wall-screen.md). A Raspberry Pi and a tablet cannot play it themselves; they and your phone can send a video to a screen that can. TVs have YouTube's own app.
- **An internet connection on that screen.**
- For search only: **a YouTube Data API key** of your own.

## Turn it on

1. Open **Features** and turn on **YouTube on wall screens**.
2. Open **Screens**, pick the screen, then **Device**. Turn on **Play video on this screen itself**, then **Allow YouTube videos**.
3. Open the Watch page on that screen, or on your phone. The **YouTube** part is under the house's own titles.

## Search (optional)

Searching uses YouTube's Data API, which needs a key. Homeframe does not come with one: each household uses its own, and it is free.

1. In the [Google Cloud console](https://console.cloud.google.com/), make a project, enable **YouTube Data API v3**, and create an **API key**.
2. In the admin, open **Settings**, then **Integrations**, and find **YouTube search**. Paste the key and press **Save**. Homeframe checks it with YouTube once before keeping it.

What to know about the key:

- It is kept on your Homeframe server with its other secrets. It is never shown again and never sent to a screen: the server asks YouTube, and the screen gets the answer.
- Google gives a new key 10,000 units a day, and one search costs 100: about 100 searches a day. Homeframe remembers each search for 10 minutes and stops at 90 a day; the page then says that today's searches are used up. Pasting a link never uses the key.
- Only videos their owners allow to be embedded are searched for.
- **Remove the key** turns search off again.

## What will not play

YouTube decides what its embedded player plays. When a video does not, the screen says why and closes the player:

- **"The owner of this video does not allow it to play outside YouTube"**: the uploader has switched embedding off. Much official music is like this.
- **"This video is not available"**: it was removed, or is private.
- **"YouTube did not start this video. It may be age-restricted or need a sign-in"**: a wall screen is not signed in to YouTube, so anything that needs an account does not play.
- **"YouTube did not answer"**: the screen has no internet connection, or YouTube is blocked on your network.
- **"YouTube would not play here because it could not tell which page asked"**: YouTube needs to know the address of the page that embeds it. Open the screen by its usual Homeframe address.

Homeframe does not download videos, does not play them any other way than in YouTube's player, and does not block or skip YouTube's ads.

## YouTube and your privacy

This is the one part of the Watch page that reaches outside your home.

- **While a video plays**, the screen loads YouTube's player from `youtube-nocookie.com` (YouTube's privacy-enhanced address), and Google sees the screen's internet address and what is played, as for any embedded YouTube video. Nothing on a screen connects to YouTube until a video is played there, with one exception: search results (next).
- **When you search**, your Homeframe server sends the words you searched for to YouTube's API with your key. Nothing else about you or your house is sent. The screen or phone showing the results gets each result's small picture through your Homeframe server, which fetches it from YouTube's picture address (`i.ytimg.com`) and nowhere else, and keeps it in memory for a day. So Google sees your server's internet address and which pictures it fetched, and the screen itself contacts YouTube only when a video plays. A house with no API key has no search and fetches no pictures.
- **When a video is sent to a screen** and an API key is set, your server asks YouTube whether the video has captions (1 unit of the key's quota; for a video with no captions from its uploader, 50 more units to check for YouTube's automatic captions, at most 15 times a day). The answer is kept in memory, so playing the same video again does not ask again.
- **Recently played** is kept on your server: each video's id, and its title and channel once known. An entry is dropped after 30 days, and **Clear** (on the Watch page, or under **Settings**, **Integrations**, **YouTube search**) removes them all at once.
- YouTube's API and its player are used under the [YouTube Terms of Service](https://www.youtube.com/t/terms); what Google does with what it receives is in the [Google Privacy Policy](https://policies.google.com/privacy).

## Kid and guest screens

The YouTube part follows the same rule as the rest of watching: a Kid screen outside its TV hours, or a screen whose profile has no media, has no YouTube part and cannot send a video. See [Kid, guest and simple screens](../PERMISSIONS.md).

## Common problems

- **There is no YouTube part on the Watch page**: **YouTube on wall screens** is off under **Features**, or this screen's profile does not allow watching right now.
- **"No screen in this house can play YouTube yet"**: no screen has both **Play video on this screen itself** and **Allow YouTube videos** on. Only a top-tier mini PC offers them.
- **"That screen is not connected right now"**: the screen you sent to is off or offline.
- **Captions do not show**: the video has none, or none YouTube will show in an embedded player. With an API key set, the player hides the **CC** button for a video YouTube says has no captions at all. Without a key, or when YouTube did not answer in time, the button is always there and cannot tell whether a video has any.
- **A search result has no picture**: YouTube sent none, or your Homeframe server could not reach `i.ytimg.com`. The row still plays.
- **The field says "Paste a YouTube link" and will not search**: no API key is set. See [Search](#search-optional).
- **"YouTube did not accept the API key"**: check that **YouTube Data API v3** is enabled for the key's project, and that the key has no restriction that excludes your server.
