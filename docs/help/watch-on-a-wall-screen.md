# Watch on a wall screen

A capable mini PC behind a wall screen can play video on the screen itself: a film or a show from your Plex library, or a YouTube video. Every other screen keeps handing films to a TV with [Watch on TV](plex.md).

## What it adds

- **Play on this screen**: on the Watch page, press **Play** on a title that is in Plex and choose **This screen**; the TVs are listed under it. With nowhere else to play, it starts on the screen at once. It picks up where Plex says you left it, and Plex marks it watched when it ends.
- **YouTube**: send a YouTube link to the screen from its admin page, or from Home Assistant. It plays in YouTube's own embedded player. To paste a link on the screen itself, send one from a phone, or search, turn on [YouTube on wall screens](youtube-on-wall-screens.md).
- **A player made for a wall**: large play, pause, seek and volume controls; a keyboard works too (Space, the arrow keys, M, Esc). It can shrink to a corner while you use the board, and it closes itself when the video ends.
- **It gives way**: a call, the doorbell or a ringing alarm pauses the video and moves it to the corner, and it carries on afterward. When you answer the door on this screen, the video waits until you press **Done** on the door's camera. Talking to a camera from this screen pauses it until you stop talking. A new alert lowers the sound for a few seconds, and so does the screen's own voice assistant while it listens and answers. A resting screen pauses it.
- **It shows in Now Playing**: while the video is in its corner, the board's Now Playing card shows its title, how far through it is, play and pause, and the volume, as it does for music. Tap the title to bring the video back to full screen. A phone with the Homeframe page open shows it in its mini player at the foot of the page when no music is playing: the title, pause and play, and stop, and a tap opens its controls. This works with any version of the [Homeframe integration](homeframe-integration.md): the server tells the phone which of Home Assistant's media players are screens.
- **Subtitles and audio tracks**: a film with subtitles gets a **CC** button (or press C). It opens a list of the film's subtitle tracks and **Off**: tap one, or move with the arrow keys and press Enter. A film with more than one audio track lists those in the same place, above the subtitles (or press A); the button then shows a waveform as well. See [What plays, and what does not](#what-plays-and-what-does-not).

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
- **Subtitles.** The **CC** button lists every subtitle track Plex knows for the film, and **Off**. Your choice is saved in Plex for that film, the same as choosing it in a Plex app, so the film starts with it next time, here or on a TV. How a track gets to the screen depends on what it is:
    - *A subtitle file next to the film* (`.srt`, `.vtt`, `.ass`; one you put beside it, or one Plex downloaded) shows right away.
    - *Text subtitles inside the film's file* are read out of the file by the Homeframe server first. Reading a whole track takes a few seconds for an episode and up to two minutes for a very large film, so the screen does not wait for it: it shows the few minutes of subtitles around where the film is, which are there in a second or two (it says **Preparing subtitles** if that takes longer), and takes the whole track when the server has it. The film keeps playing all the while. A track read once is kept on the server, so the next time, after a restart too, it is instant.
    - *Picture subtitles* (PGS and VobSub, from Blu-ray and DVD) cannot be turned into text, so Plex draws them into the picture. The film restarts from where it was as a converted stream, which takes a few seconds and makes the Plex server work as hard as it does for any converted film. Choosing **Off** or a text track goes back to the film as it was. Picture subtitles are offered only on a screen whose browser plays Plex's converted stream. On a screen whose browser does not, the list names them and says where they can be seen ("This screen cannot show picture subtitles (English, Deutsch). To see them, play it on a TV.") instead of leaving them out without a word.
    - *Styled subtitles* (ASS and SSA) keep their fonts, sizes, colors, outlines, shadows and boxes, their italics, bold and line breaks, and where each line sits: a translated sign shows on the sign, at the spot the subtitle file puts it. Karaoke lines color each syllable as it is sung. Fades, moving lines and changes of color or size (ASS `\fad`, `\move`, `\t`) play too, in steps of a tenth of a second rather than smoothly. What a screen's browser cannot draw is left out: turned, slanted or stretched letters, blur, and drawn shapes. A font the file names is used where the screen has it installed; otherwise the screen's own font is used, at the same size. Fonts carried inside the film's file are not used.
- **Audio tracks.** A film with more than one audio track lists them under **Audio** in the same list, each with its language, its channels and format where Plex knows them (such as "5.1 · Dolby Digital"), and **Default** on the one the file marks as its default. Your choice is saved in Plex for that film, the same as choosing it in a Plex app.
    - A mini PC's browser switches between the file's audio tracks itself, at once, while the film plays on: Homeframe starts it with Chromium's `AudioVideoTracks` feature on. This covers every track it can play as it is (AAC, MP3, Opus, Vorbis, FLAC); nothing is asked of Plex. A browser without that feature plays one audio track of a file and cannot be asked for another: the first one it can play (in an MP4 file, the first one the file has switched on).
    - *Any other track* comes from your Plex server: the film restarts from where it was as a converted stream, which takes a few seconds. Plex copies the picture where the screen can play it as it is and converts only the sound, so this is light work for the server. Choosing the file's own track goes back to the film as it was. This is how a track the browser cannot play (Dolby Digital, DTS) is heard, and on a browser that cannot switch tracks itself, every track but the first. Such tracks are offered only on a screen whose browser plays Plex's converted stream. On a screen whose browser can neither switch nor play the converted stream, the list says which one track plays there ("This screen plays only one of this film's audio tracks: English. To hear another, play it on a TV.") instead of offering choices that cannot work.
    - A film that Plex has another track selected for (because you chose it in a Plex app, or because of your Plex account's audio language) starts with that track: switched by the browser where it can, else as a converted stream on a screen that can play one. A track switched by the browser itself is not saved in Plex.
- **YouTube on the Watch page** (a link, search, recently played) is a feature of its own, off until you turn it on: [YouTube on wall screens](youtube-on-wall-screens.md). Without it, send a link from the admin or Home Assistant.

## Sound

The video plays through the speaker the screen uses for everything else ([Microphone, speaker and camera on a wall screen](wall-screen-sound.md)).

- **A screen with a speaker volume of its own**: the player's volume is that volume. The slider in the player, the **Volume** sheet in the board's menu, the screen's Device page and Home Assistant's volume all set the same level, and a video starts at whatever it is. A change made anywhere else while a video plays moves the player's slider too. **Starting volume** is not used, and the screen's Device page does not ask for it.
- **A screen without one** (its sound is not set up, or it has not reported a speaker): the player has a volume of its own, and each video starts at the **Starting volume**.
- **Mute** in the player silences the video only.

## YouTube and your privacy

YouTube is the one part of this that reaches outside your home. While a YouTube video plays, the screen loads YouTube's player from `youtube-nocookie.com` (YouTube's privacy-enhanced address), and Google sees the screen's internet address and what is played, as it would for any embedded YouTube video. Nothing connects to YouTube until a video is sent to a screen with **Allow YouTube videos** on. Your Homeframe server never contacts YouTube, unless you add a YouTube API key for search ([YouTube on wall screens](youtube-on-wall-screens.md)).

## From Home Assistant

With the [Homeframe integration](homeframe-integration.md), a screen that can watch gets a media player in Home Assistant, named after the screen. `media_player.play_media` with a YouTube link plays it on the screen (only where **Allow YouTube videos** is on). Pause, play, stop, seek and volume work on whatever the screen is playing, a Plex film included, so automations, voice assistants and Homeframe's media tiles on other screens can show it and pause it. Its state follows the screen within about 30 seconds.

## Kid and guest screens

Playing on this screen follows the same rule as Watch on TV: a Kid screen outside its TV hours, or a screen whose profile has no media, is told so and nothing plays. See [Kid, guest and simple screens](../PERMISSIONS.md).

## Common problems

- **"Not available on this screen"**: the sentence under it names what is missing. The usual one on a new mini PC is the video driver; with the Homeframe image it is already installed.
- **A film stutters**: it is probably being converted by Plex. Check the Plex server's load, or play it on a TV.
- **"This file needs converting, and this screen could not play the converted version"**: the file is not one the browser plays as it is, and either the browser on this screen cannot play Plex's converted stream (HLS), or Plex could not convert it. Play it on a TV. Files in H.264 with AAC sound play without converting.
- **No CC button**: Plex lists no subtitles for this film that the screen can show. Closed captions carried inside the picture itself are not shown.
- **"These subtitles could not be shown"**: the Homeframe server could not read that track out of the film, or Plex could not switch to it. Choose another track, or try again once Plex is reachable.
- **"Preparing subtitles" stays for a long time**: the server could not read just the part of the film it needed, so it is reading the whole of a very large film from Plex to find its subtitles. It reads at the speed of the disk and the network between the two. Picture subtitles instead wait for Plex's conversion to start: check the Plex server's load.
- **The volume slider moves back**: the level could not be saved to the screen. Check that the screen is connected.
- **"The owner of this video does not allow it to play outside YouTube"**: its owner does not allow embedding. It will not play in any embedded player. The other things YouTube says no to are listed in [YouTube on wall screens](youtube-on-wall-screens.md#what-will-not-play).
- **"YouTube did not answer"**: the screen has no internet connection, or YouTube is blocked on your network.
