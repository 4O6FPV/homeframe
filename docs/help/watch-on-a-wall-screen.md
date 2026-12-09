# Watch on a wall screen

A capable mini PC behind a wall screen can play video on the screen itself: a film or a show from your Plex library, or a YouTube video. Every other screen keeps handing films to a TV with [Watch on TV](plex.md).

## What it adds

- **Play on this screen**: on the Watch page, press **Play** on a title that is in Plex and choose **This screen**; the TVs are listed under it. With nowhere else to play, it starts on the screen at once. It picks up where Plex says you left it, and Plex marks it watched when it ends.
- **YouTube**: send a YouTube link to the screen from its admin page, or from Home Assistant. It plays in YouTube's own embedded player.
- **A player made for a wall**: large play, pause, seek and volume controls; a keyboard works too (Space, the arrow keys, M, Esc). It can shrink to a corner while you use the board, and it closes itself when the video ends.
- **It gives way**: a call, the doorbell or a ringing alarm pauses the video and moves it to the corner, and it carries on afterward. When you answer the door on this screen, the video waits until you press **Done** on the door's camera. Talking to a camera from this screen pauses it until you stop talking. A new alert lowers the sound for a few seconds, and so does the screen's own voice assistant while it listens and answers. A resting screen pauses it.
- **It shows in Now Playing**: while the video is in its corner, the board's Now Playing card shows its title, how far through it is, play and pause, and the volume, as it does for music. Tap the title to bring the video back to full screen.
- **Subtitles**: a film with a subtitle file next to it in Plex gets a **CC** button (or press C). See [What plays, and what does not](#what-plays-and-what-does-not).

## Do you need it?

No. It is off until you turn it on, for each screen.

## What you need

- **A mini PC in the top tier.** Homeframe gives a mini PC the top tier by itself once it has measured all of these: an AMD or Intel graphics driver running, a processor with 4 or more threads, 8 GB of memory, and its browser decoding video on the graphics card. A Raspberry Pi and a tablet do not qualify: a Pi 5 has no hardware decoder for the most common video format.
- **The Homeframe mini PC image**, or Debian 13 set up by Homeframe's installer. Both install the video drivers (`mesa-va-drivers` for AMD, `intel-media-va-driver` for Intel).
- **Plex connected** to play films here: [Plex and Seasons](plex.md). And [Overseerr](overseerr.md) for the Watch page's search.
- **An internet connection on the screen** for YouTube only.

## Turn it on

1. Open **Screens**, pick the screen, then **Device**.
2. Turn on **Play video on this screen itself**. If the row says **Not available on this screen**, the sentence under it says what is missing.
3. Set the **Starting volume**, where it is asked for. A screen with a speaker volume of its own plays video at that volume, and says so here instead; see [Sound](#sound).
4. For YouTube, also turn on **Allow YouTube videos**.

## What plays, and what does not

- **Plex**: a file the browser can play as it is (H.264, VP9 or AV1 video with AAC, MP3, Opus, Vorbis or FLAC sound, in MP4, MKV or WebM) plays directly. Anything else, such as HEVC video or Dolby and DTS sound, is converted by your Plex server while it plays (as an HLS stream), which needs a Plex server fast enough to do that, and a browser on the screen that plays HLS streams by itself. Homeframe ships no HLS player of its own: on a screen whose browser cannot, a file that needs converting does not play, and the screen says so ("This file needs converting, and this screen could not play the converted version. Try it on a TV.") and closes the player. Files that play directly are not affected.
- **YouTube**: any video its owner allows to be embedded. YouTube shows its own ads; Homeframe does not block them and does not download videos.
- **Not Netflix, Disney+, Prime Video or other paid streaming services.** They require copy protection (Widevine DRM) that the browser on a Homeframe screen does not have. Use a TV for those.
- **Subtitles, where Plex has them as a file.** A SubRip (`.srt`) or WebVTT (`.vtt`) subtitle file that Plex keeps next to the film (a file you put beside it, or one Plex downloaded) can be shown: the **CC** button turns it on and off. It starts on when Plex has that subtitle selected for you. With several, the selected one is used, else the first. Subtitles stored inside the film's file, and picture subtitles (PGS, VobSub, from discs), are not shown.
- **No audio track choice.** The file's default audio plays.
- **No YouTube search on the screen.** Send a link instead.

## Sound

The video plays through the speaker the screen uses for everything else ([Microphone, speaker and camera on a wall screen](wall-screen-sound.md)).

- **A screen with a speaker volume of its own**: the player's volume is that volume. The slider in the player, the **Volume** sheet in the board's menu, the screen's Device page and Home Assistant's volume all set the same level, and a video starts at whatever it is. A change made anywhere else while a video plays moves the player's slider too. **Starting volume** is not used, and the screen's Device page does not ask for it.
- **A screen without one** (its sound is not set up, or it has not reported a speaker): the player has a volume of its own, and each video starts at the **Starting volume**.
- **Mute** in the player silences the video only.

## YouTube and your privacy

YouTube is the one part of this that reaches outside your home. While a YouTube video plays, the screen loads YouTube's player from `youtube-nocookie.com` (YouTube's privacy-enhanced address), and Google sees the screen's internet address and what is played, as it would for any embedded YouTube video. Nothing connects to YouTube until a video is sent to a screen with **Allow YouTube videos** on. Your Homeframe server never contacts YouTube.

## From Home Assistant

With the [Homeframe integration](homeframe-integration.md), a screen that can watch gets a media player in Home Assistant, named after the screen. `media_player.play_media` with a YouTube link plays it on the screen (only where **Allow YouTube videos** is on). Pause, play, stop, seek and volume work on whatever the screen is playing, a Plex film included, so automations, voice assistants and Homeframe's media tiles on other screens can show it and pause it. Its state follows the screen within about 30 seconds.

## Kid and guest screens

Playing on this screen follows the same rule as Watch on TV: a Kid screen outside its TV hours, or a screen whose profile has no media, is told so and nothing plays. See [Kid, guest and simple screens](../PERMISSIONS.md).

## Common problems

- **"Not available on this screen"**: the sentence under it names what is missing. The usual one on a new mini PC is the video driver; with the Homeframe image it is already installed.
- **A film stutters**: it is probably being converted by Plex. Check the Plex server's load, or play it on a TV.
- **"This file needs converting, and this screen could not play the converted version"**: the file is not one the browser plays as it is, and either the browser on this screen cannot play Plex's converted stream (HLS), or Plex could not convert it. Play it on a TV. Files in H.264 with AAC sound play without converting.
- **No CC button**: Plex has no separate subtitle file for this film. Subtitles inside the film's file are not shown yet.
- **The volume slider moves back**: the level could not be saved to the screen. Check that the screen is connected.
- **"YouTube could not play this video here"**: its owner does not allow embedding. It will not play in any embedded player.
- **"YouTube did not answer"**: the screen has no internet connection, or YouTube is blocked on your network.
