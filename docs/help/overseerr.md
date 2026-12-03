# Seerr, Overseerr and Jellyseerr

A request app where people ask for films and shows to be added to Plex or Jellyfin. Homeframe works with [Seerr](https://docs.seerr.dev/), and with Overseerr and Jellyseerr, the older apps it grew from (they share an API).

## What it adds

- Request a season's missing classic from the TV sofa; the tile then says Requested, then Coming soon.
- A Coming soon tab on TVs (off by default, per TV).
- Search and request on the media center tile.
- **Search on the TVs** gets a third section, "Not in your library · Request it" (see below).
- **Ask for it by voice** through Home Assistant: "request Dune Part Two" (see below).

## Do you need it?

Optional.

## What to install, and where

1. In Overseerr: Settings → General → copy the **API key**.
2. In Homeframe: Settings → Connections → Overseerr, with its address (for example `http://overseerr.local:5055`) and the key.

## How Homeframe finds it

Homeframe tests the address and key when you save. TVs never hold the key; posters come through Homeframe.

## Common problems

- **"Key rejected"**: the API key was regenerated in Overseerr. Paste the new one.
- **The TV's search says to use your phone's keyboard instead of showing one**:
  the TV's default keyboard is Google TV's phone-keyboard bridge, which draws
  nothing on screen. Homeframe then shows its own D-pad keyboard. To get Gboard
  back for every app, the admin's page for that TV offers **Use the on-screen
  keyboard** (it sets Gboard, or the Leanback keyboard, over ADB; never on its
  own, as some people type on their phone on purpose), or on the TV: Settings →
  System → Keyboard → Current keyboard → Gboard.
- **The status still says connected after Overseerr went down**: today the status is set when saved. Save again to re-check.

## Search on the TVs

With Seerr connected, a TV's Search shows a third section beside Plex and Music:
**Not in your library · Request it**. It lists Seerr's movies and shows for the
words searched, leaving out what the Plex section already shows, each with its
poster, year, whether it is a movie or a show, and where it stands:

- **Request**: press OK, and the TV asks "Request *title*?". For a show it asks
  which seasons: **All seasons** (the ones not in Plex yet) or one season.
  The tile then says **Requested ✓**.
- **Requested** or **Coming soon**: somebody asked already.
- **In Plex**: Seerr says it is in Plex; OK opens it there.

A search said to the speaker ("Ask the speaker") fills the same section. The TV
never talks to Seerr: Homeframe searches it and sends the request, and only for
a title one of its searches showed. Without Seerr connected, the section is not
there.

A TV with the **Kid** or **Guest** profile (Rooms & people → Permissions)
shows the section but cannot request: OK says "Ask an adult" (Kid) or "Not
available on this screen" (Guest). Every request and refusal is in Settings →
Activity.

## Ask for it by voice

The Home Assistant integration has an action, **Homeframe: Request a movie or
show** (`homeframe.request_media`), and a voice intent for it:

- "Request Dune Part Two"
- "Add The Bear to the download queue"
- "Download the new season of Severance"
- "Request the Up series"

To use it with Assist and voice satellites, copy
`custom_components/homeframe/sentences/en/homeframe_media.yaml` into your Home
Assistant's `/config/custom_sentences/en/` folder and restart Home Assistant.

Homeframe searches Seerr, picks the match and answers aloud:

- "Requested Dune: Part Two (2024)."
- "Dune: Part Two is already in Plex."
- "I found 3 matches for Dune; which year? 2021, 1984, or the 2000 show?"
- "Did you mean 63 Up, the 2019 documentary, or Up, the 2009 animated movie?"

It requests only when one title clearly fits: the same title, and any hints you
said ("series", "show", "documentary", "animated", a year, "the new season of",
"the one with *actor*"). When it isn't sure it requests nothing and asks; say it
again with the year ("request Dune 1984"). The action also returns the
candidates as data, for an assistant that follows up itself
([AUTOMATION-API.md](../AUTOMATION-API.md), `request_media`).

**Who may ask.** When Home Assistant knows who is speaking (the companion app,
or Assist typed by a signed-in user), Homeframe never requests for a Kid or
Guest person; it says "Requests need an adult". A voice satellite's wake word
does not say who is speaking, so requests from a satellite are not limited by
person, but they are by room: when a screen in the satellite's room has the Kid
or Guest profile, nothing is requested (the voice intent sends the satellite;
an automation can pass `satellite:`). For an automation, pass `person:`
yourself.

The media tile on the walls and tablets follows the same rule: a Kid screen's
**Request** says "Ask an adult", a Guest screen's "Not available on this
screen", and the refusal is in Settings → Activity.
