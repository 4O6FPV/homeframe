# Use cases

What people in a house actually do with Homeframe, per situation and per
surface. Part 2 of the [UI quality program](UI-QUALITY.md). Acceptance
criteria cite rule ids from [UI-STANDARDS.md](UI-STANDARDS.md); a use case
passes on a surface only when its steps work **and** every cited rule holds,
with the evidence that rule asks for. Music is specified in
[MUSIC-MODE.md](MUSIC-MODE.md) and checked in more depth in
[MUSIC-MODE-QA.md](MUSIC-MODE-QA.md).

## The household

- **Adult A**: up first, leaves for work by car, comfortable with tech.
- **Adult B**: works from home some days, mostly uses the walls and voice.
- **Pets**: a dog and a cat (they move at night, set off cameras, never read a screen).
- **A guest**: has never seen the system, has no account.
- **A car**: one shared car with a charge level and a "home / away" state.

## Surfaces

| Key | Surface | Input | Sizes |
|---|---|---|---|
| WALL | Wall panel, Chromium kiosk on a Raspberry Pi 5 (high tier) or Pi 3 (low tier) | touch | 1920x1080, 1280x720 |
| TAB | Android tablet, the tablet app (WebView), also the room's voice satellite | touch, voice | 1280x800 class, both orientations |
| PHONE | Phone, the web app, signed in per person | touch | 390x844 class |
| TV | Android TV / Google TV, the native app | D-pad remote, media and volume keys | 1920x1080 at 3 m |
| EINK | E-ink board, a picture the server draws | none | the panel's native size and greys |

## Priorities

- **P1**: must pass on every listed surface before a release.
- **P2**: must pass before the release after; a known failure is listed in the release notes.
- **P3**: tracked; fixed when the shared layer under it is touched.

Every use case also runs its **adversarial variants**. A variant passes when
nothing is lost, doubled, stuck or wrong afterwards, and the screen says what
happened. The common ones, referred to by letter below:

- **(a) Double tap / double OK** on the same control within 300 ms.
- **(b) Back spam**: Back five times in one second.
- **(c) Mid-animation input**: the next tap or key while a sheet, screen or focus is still moving.
- **(d) Network loss**: the screen's Wi-Fi drops for 20 s mid-step, then returns.
- **(e) Server restart** mid-step.
- **(f) Two people at once**: the same thing changed from two screens within 1 s.
- **(g) Rapid A-then-B**: two different controls within 200 ms.
- **(h) Extreme data**: nothing, one item, 200 items, a 90-character name, a missing image.

---

## Morning

### UC-01 Morning glance (P1)
- **Goal:** Adult A sees time, weather, the first calendar entry and anything wrong without touching anything.
- **Surfaces:** WALL, TAB, TV (morning screen), EINK.
- **Steps:** 1. Walk into the room. 2. The screen wakes on presence (or is already on its day face). 3. Read it from the doorway.
- **Accept:** wake to a fully drawn board in ≤ 1 s with no flash (RESP-7, RESP-11); primary line readable at 3 m (TXT-4); nothing clipped at either wall size (FIT-1); e-ink picture no older than its stated refresh and shows when it was drawn (ERR-4, FIT-10).
- **Adversarial:** (d) before waking: the board shows the last known data marked stale, not an error page; (h) no calendar entries and no weather source; two people walk in at once from different doors (one wake, not two).

### UC-02 Morning brief on the TV (P2)
- **Goal:** Adult B gets the day's brief on the TV when it is first turned on in the morning.
- **Surfaces:** TV.
- **Steps:** 1. Turn the TV on with the remote. 2. The brief shows. 3. OK or Back dismisses it to Home.
- **Accept:** first focus is on the obvious action (DPAD-4); Back and OK both leave it in one press (DPAD-7); text inside the safe area (FIT-3) and at TV sizes (TXT-3).
- **Adversarial:** (b); (a) on dismiss does not also activate the Home tile underneath (RESP-6); the TV is turned on at noon (no brief).

### UC-03 Start the day's scene (P1)
- **Goal:** One touch turns on the morning lights and opens the blinds for this room.
- **Surfaces:** WALL, TAB, PHONE, TV (one-press button).
- **Steps:** 1. Tap the scene (TV: focus it, OK). 2. See it acknowledged. 3. See tiles settle to the new states.
- **Accept:** pressed state ≤ 100 ms (RESP-1); tiles show the intended state at once and reconcile ≤ 2 s (RESP-5); a device that did not respond is named (ERR-9).
- **Adversarial:** (a) runs the scene once (RESP-6); (f) scene on the wall while the other adult turns one of its lights off from a phone: last action wins, both screens agree ≤ 1 s (RESP-9); (d): the tap is refused with a message, not silently queued for later (ERR-6).

## Leaving and arriving

### UC-04 Leave the house (P1)
- **Goal:** Adult A checks everything is closed and locked on the way out, and fixes what is not.
- **Surfaces:** WALL (by the door), PHONE.
- **Steps:** 1. Glance at the exception strip ("garage open", "2 lights on"). 2. Tap an exception. 3. Act on it in the sheet (close, turn off). 4. A sensitive action (lock, garage) asks for confirmation.
- **Accept:** sheet open ≤ 300 ms with its content in the first frame (RESP-3); confirm defaults to the safe choice and names the action (RESP-12, CMP-5); state not shown by colour alone (TXT-7); targets ≥ 9 mm on the wall (TCH-1).
- **Adversarial:** (a) on "close garage" sends one command (a second would reopen it); (c) tap the scrim while the confirm is still appearing: nothing behind it is activated (RESP-8); (d) during the confirm: the action fails visibly and the tile returns to the real state (ERR-6).

### UC-05 Phone switches to the away board (P1)
- **Goal:** Whoever is not home sees their **away** board on their phone; whoever is home sees their **home** board. Each person independently, switched live by presence.
- **Surfaces:** PHONE (one per adult).
- **Steps:** 1. Adult A drives off; Adult B stays in. 2. A's open phone board changes to A's away board (cameras, locks, who is home, the car). 3. B's phone still shows B's home board. 4. A comes back; A's phone returns to the home board.
- **Accept:** the switch follows the presence change within 10 s on an open page and on next open otherwise; it is one cross-fade, never a reload or a blank frame (RESP-7, MOT-1); a line says why the board changed (ERR-7); B's board does not change, flicker or lose scroll position when A leaves (FIT-4); a sheet A has open is not closed under their finger (TCH-7): the switch waits until it is dismissed.
- **Adversarial:** presence flaps home/away three times in a minute (the board changes at most once per stable state); both adults leave within the same second; (d) on mobile data with the home server unreachable: says so and offers retry, no infinite spinner (ERR-5); A signed in on two phones; the phone opened after 8 hours in a pocket shows the right board first, not the old one then a jump.

### UC-06 Sign in on a phone (P1)
- **Goal:** Each adult signs in once on their own phone and gets their own boards.
- **Surfaces:** PHONE.
- **Steps:** 1. Open the address. 2. Enter name and password. 3. Land on your own board.
- **Accept:** the keyboard never covers the field being typed in or the submit button (FIT-6); errors say which field and why, without clearing what was typed (ERR-1); fields ≥ 16 px text so the page does not zoom (TXT-9); works at 200 % text size (FIT-5).
- **Adversarial:** wrong password five times (rate limit explained, ERR-1); (a) on submit; rotate mid-typing (FIT-8); password manager autofill; session expired while the page was in the background (returns to sign-in, then to the same board).

### UC-07 Arrive home (P1)
- **Goal:** Adult A arrives; the house and screens respond without being asked.
- **Surfaces:** WALL (entry), PHONE, TV.
- **Steps:** 1. Car arrives, door opens. 2. The entry wall wakes to its board and greets A if recognised. 3. A taps the arrival scene, or does nothing.
- **Accept:** wake tap never activates the control under it (TCH-9); the greeting does not cover controls or steal focus (ERR-7); A's phone is back on the home board (UC-05).
- **Adversarial:** A and B arrive together (one greeting each or a joint one, no ping-pong); A taps the wall during its wake animation (RESP-8, input applies to the board, never to a control that was not visible yet).

### UC-08 Check the car (P2)
- **Goal:** See whether the car is home, charging and how full, before leaving.
- **Surfaces:** WALL, PHONE (home and away boards), EINK.
- **Steps:** 1. Find the car tile. 2. Read charge and state. 3. Tap for detail.
- **Accept:** numbers use tabular figures and do not shift the layout when they change (FIT-4, TXT-8); "unknown" is shown as unknown with its age, never as 0 % (ERR-9).
- **Adversarial:** (h) the car's integration is unavailable; charge changes while the detail sheet is open.

## Cooking

### UC-09 Set and manage timers (P1)
- **Goal:** Adult B, hands messy, starts two timers, sees them count down, and stops the one that rings.
- **Surfaces:** WALL (kitchen), TAB (voice), TV (the timer follows B to the room they are in).
- **Steps:** 1. "Set a pasta timer for 9 minutes" or tap Timers → 9 min. 2. Start a second. 3. Both show, named, counting. 4. One rings; tap Stop (or say "stop").
- **Accept:** the countdown never reflows its neighbours (FIT-4, TXT-8); the Stop target is the largest on screen and ≥ 14 mm (TCH-1); ringing is shown and heard, and cannot be dismissed by a tap elsewhere (ERR-8); a voice-set timer appears on screen ≤ 1 s after the assistant confirms (VOX-7).
- **Adversarial:** (a) on Stop stops only the ringing timer, not the next one; two timers ring together; (e) with timers running: they are still right afterwards; a timer set by voice in one room cancelled by touch in another (f); wet-finger long press and a palm on the glass (TCH-6).

### UC-10 Follow a recipe with wet hands (P3)
- **Goal:** Read a recipe on the kitchen wall and move through steps.
- **Surfaces:** WALL, TAB.
- **Steps:** 1. Open Recipes. 2. Pick one. 3. Next step / previous step. 4. The screen stays awake.
- **Accept:** step text readable at 1.5 m (TXT-4); next/previous ≥ 14 mm and at fixed positions (TCH-1, CMP-2); the screen does not rest while a recipe is open (ERR-8).
- **Adversarial:** (h) a recipe with 40 steps and no image; (d) after opening: the opened recipe stays readable.

### UC-11 Kitchen controls at arm's length (P1)
- **Goal:** Change the lights, blinds and music volume of the room without leaving the hob.
- **Surfaces:** WALL, TAB.
- **Steps:** 1. Tap a light tile (toggle). 2. Long-press or tap its detail for brightness. 3. Drag the slider. 4. Close the sheet.
- **Accept:** toggle feedback ≤ 100 ms (RESP-1); the slider follows the finger every frame (MOT-2) and a state push from the house does not move the thumb while it is held (TCH-8); a tap on the track also sets the value (TCH-5); the sheet closes by its close button, the scrim and a downward swipe, the same as every other sheet (CMP-4).
- **Adversarial:** (g) toggle then open detail; drag the slider to 0 and back fast (final value wins, one command per ≤ 250 ms); (f) the other adult changes the same light by voice mid-drag; (c) tap a tile while the sheet is still closing.

## Watching TV

### UC-12 Navigate every TV screen with the remote (P1)
- **Goal:** Using only the D-pad, OK and Back, reach and leave every screen of the TV app.
- **Surfaces:** TV (both a Google TV Streamer and a Shield).
- **Steps:** From Home, visit in turn: each Home row and chip, a Room, Cameras (grid and one camera full screen), Music, Music mode, Search, Weather, the seasonal and library rows, Requests, Apps, the Info panel, the Sleep menu, Edit mode, the slideshow, the night screen. On each: move to every focusable item, activate one, press Back until Home.
- **Accept:** every interactive element reachable (DPAD-1); exactly one visible focus at every frame (DPAD-2, DPAD-3); first focus is the obvious one (DPAD-4); returning restores the previous focus (DPAD-5); no traps (DPAD-6); Back goes exactly one level and from Home does not exit to a blank (DPAD-7); focus moves in the pressed direction (DPAD-8); focus move feedback ≤ 100 ms (RESP-1); content inside the safe area (FIT-3); holding a direction scrolls without dropped frames (DPAD-12, MOT-2).
- **Adversarial:** (b) from the deepest screen lands on Home, not outside the app and not on a black frame; (c) press Right ten times fast across a row that is still loading (ERR-2: focus lands on real items, never on a placeholder that disappears); press OK the instant a screen appears; (h) rows with 0 and 200 items; (e) while on each screen; the remote's Home key and return.

### UC-13 Dim the room and start a film (P2)
- **Goal:** From the sofa: lights down, blinds closed, open the streaming app.
- **Surfaces:** TV.
- **Steps:** 1. Home → the room's one-press button ("Movie"). 2. OK. 3. Move to the app tile, OK.
- **Accept:** the button shows it ran (RESP-1, RESP-5); a failure names what did not respond (ERR-9); launching an app gives feedback in ≤ 100 ms and a busy state if the app takes > 1 s (RESP-4).
- **Adversarial:** (a) on the button; (g) button then app tile before the scene finished; the app is not installed (ERR-1).

### UC-14 Pause for an interruption (P2)
- **Goal:** Something needs attention during a film (door, alert, intercom) and the film is not lost.
- **Surfaces:** TV.
- **Steps:** 1. An overlay appears over the playing app. 2. Read it; OK opens it, Back dismisses it. 3. Return to the film where it was.
- **Accept:** the overlay never takes focus from the app unless the user presses a key meant for it (ERR-7); one Back dismisses it and a second Back goes to the app as normal (DPAD-7); the overlay stays inside the safe area (FIT-3) and leaves by itself after its stated time (ERR-8).
- **Adversarial:** two overlays within 2 s (queued or stacked, never overlapping text); (b) dismisses the overlay and does **not** also exit the film; overlay arrives during the TV's screensaver.

### UC-15 Search and request something to watch (P3)
- **Goal:** Find a film across the library; request it if it is not there.
- **Surfaces:** TV, PHONE.
- **Steps:** 1. Open Search. 2. Type with the TV keyboard (or dictate). 3. Move down into results. 4. OK on a result; Request if missing.
- **Accept:** the field never keeps the D-pad (DPAD-6); typing only after OK opens the keyboard; results arrive ≤ 1 s after typing stops or show a busy state (RESP-4); no results is explained (ERR-3).
- **Adversarial:** (h) a query with no results, a 60-character query; Back with the keyboard open closes the keyboard only; (a) on Request sends one request.

## Bedtime and night

### UC-16 Go to bed (P1)
- **Goal:** One action shuts the house down for the night from the bedroom.
- **Surfaces:** TAB (bedside), WALL, TV (Sleep menu), voice.
- **Steps:** 1. Tap "Good night" (or say it; TV: Sleep menu → sleep now / in 30 min). 2. Confirm what is still open ("back door unlocked: lock it?"). 3. Screens go to their night face.
- **Accept:** the night face has no white above about 70 % luminance and no camera feeds (TXT-5); the change is a fade, not a flash (RESP-7, MOT-6); anything that could not be secured is named and stays on screen (ERR-9); the sleep timer shows the time left and how to cancel (RESP-4).
- **Adversarial:** (a) on "Good night"; the other adult is still watching TV in another room (their room is not shut down); (f) one says good night while the other starts music mode.

### UC-17 Night wake (P1)
- **Goal:** At 3 am Adult B checks the time, turns on a dim path light, and is not blinded.
- **Surfaces:** TAB (bedside), WALL (hall).
- **Steps:** 1. Touch the dark screen. 2. The night face appears dim. 3. Tap the one light control. 4. The screen goes dark again by itself.
- **Accept:** the first touch only wakes (TCH-9); the peak luminance of every frame during wake stays under the night cap (TXT-5, RESP-7); the night controls are ≥ 14 mm (TCH-1) and at most 4; rest returns after its stated time without a flash (ERR-8).
- **Adversarial:** the cat walks past (presence wake is suppressed or stays at night brightness); three fast taps on the dark screen (one wake, no control activated); an alert arrives at night (UC-27 night variant); (d) the night face still shows the time.

### UC-18 Bedside alarm (P1)
- **Goal:** Set tomorrow's alarm, wake to it, snooze once, stop it.
- **Surfaces:** TAB (bedside), PHONE.
- **Steps:** 1. Open Alarms, set a time, save. 2. Next morning it rings. 3. Snooze. 4. Stop.
- **Accept:** the next alarm is always visible on the night face (CMP-2); Snooze and Stop are different sizes and positions so a half-asleep tap cannot confuse them, both ≥ 14 mm (TCH-1, TCH-2); the alarm rings with the network down and after a server restart (ERR-10); the time picker works with taps alone, no drag required (TCH-5).
- **Adversarial:** (a) on Snooze snoozes once; (d) and (e) overnight; the tablet was at 5 % battery; both adults have alarms 1 minute apart; changing the alarm from the phone while the tablet shows the editor (f).

## Away from home

### UC-19 Check the house from away (P1)
- **Goal:** Adult A, at work, sees that everything is fine: locks, doors, who is home, the pets on a camera.
- **Surfaces:** PHONE (away board).
- **Steps:** 1. Open the phone (already on the away board, UC-05). 2. Read the status. 3. Tap a camera. 4. Close it.
- **Accept:** status readable without scrolling at 390x844 (FIT-1, FIT-2); a camera shows its first frame ≤ 2 s or a busy state after 1 s and an error with retry after 10 s (RESP-4, ERR-5); the stream leaves no blank frame before the picture (RESP-7); everything inside the phone's safe areas (FIT-7).
- **Adversarial:** on slow mobile data; (d) mid-stream (shows it is reconnecting, recovers without a reload, ERR-4); open and close the camera five times fast (no leaked streams, no stuck spinner); (h) a camera that is offline.

### UC-20 Act on the house from away (P1)
- **Goal:** Lock a door or close the garage that was left open.
- **Surfaces:** PHONE.
- **Steps:** 1. Tap the exception. 2. Confirm. 3. See the real state change.
- **Accept:** the confirm defaults to Cancel and states the action (RESP-12, CMP-5); the tile shows "closing…" until the house reports closed, then closed (RESP-5); a failure reverts and says so within 10 s (ERR-5, ERR-6).
- **Adversarial:** (a); (d) just after confirming (the result is shown truthfully on reconnect, never assumed); (f) Adult B does the same at home.

### UC-21 Let someone in while away (P2)
- **Goal:** A delivery or a friend is at the door; see them and unlock.
- **Surfaces:** PHONE.
- **Steps:** 1. A push or the away board shows "someone at the door". 2. Open the camera. 3. Unlock (confirm, PIN if set). 4. Lock again.
- **Accept:** the unlock control is never adjacent to a non-destructive one without ≥ 16 px between them (TCH-2); a wrong PIN is refused by the server and explained (ERR-1); the lock's state is text plus icon (TXT-7).
- **Adversarial:** (a) on Unlock; the page reloaded mid-PIN; the lock is offline (ERR-9).

## Guests

### UC-22 A guest uses a room (P1)
- **Goal:** A guest with no account and no instructions turns on the lights and adjusts the blinds from the wall in their room.
- **Surfaces:** WALL, TAB.
- **Steps:** 1. Walk up; the screen wakes. 2. Find the light without being told. 3. Toggle it. 4. Adjust the blinds.
- **Accept:** every control has a text label or a universally understood icon with a name (CMP-6); nothing private (calendar details, cameras, other rooms' controls) is on a guest board; a first-time user completes steps 2–4 in ≤ 15 s in a hallway test (CMP-2, CMP-8); no gesture is required that has no visible affordance (TCH-4).
- **Adversarial:** the guest long-presses, swipes from every edge and pinches (nothing breaks, no admin or exit path appears); the guest taps ten tiles in five seconds (g).

### UC-23 Guest mode for the house (P3)
- **Goal:** The adults turn guest mode on; shared screens hide private things.
- **Surfaces:** PHONE (to switch), WALL, TV.
- **Steps:** 1. Turn guest mode on. 2. Walls and TVs change boards. 3. Turn it off after the visit.
- **Accept:** every screen changes ≤ 1 s after the switch (RESP-9) with one cross-fade (MOT-1); the phone states which screens are in guest mode (RESP-5).
- **Adversarial:** a wall that was offline during the switch shows the guest board when it returns (ERR-10); (f).

## Someone at the door

### UC-24 Camera popup where people are (P1)
- **Goal:** Someone is at the front door; the screens in occupied rooms show the camera; a person looks, then dismisses it.
- **Surfaces:** WALL, TAB, TV (overlay), PHONE (push or away board).
- **Steps:** 1. A person is detected at the door. 2. A camera popup appears on the screens of rooms with people in them. 3. Look. 4. Tap/OK to enlarge, or dismiss (tap close, Back), or let it leave by itself.
- **Accept:** the popup shows a live picture in its first visible frame or a still with a busy state, never an empty box (RESP-3, RESP-7); it appears within 3 s of the detection reaching the server; it does not take focus on a TV or close a sheet the user has open (ERR-7, TCH-7); it leaves after its stated time, and touching it keeps it (ERR-8); it never shows on a screen in its night face unless marked urgent (TXT-5); close target ≥ 9 mm (TCH-1).
- **Adversarial:** the dog triggers it (pets are filtered; if it shows, one dismiss is enough and the cooldown holds); two detections on two cameras within 2 s (both visible or queued, no overlap); (a) on close does not hit the tile behind (RESP-6); (b) on the TV dismisses the popup only; popup arrives mid-slider-drag (the drag is not interrupted, TCH-8); (d) with the popup open (says the picture is stale).

### UC-25 Talk to the door or another room (P2)
- **Goal:** Call the kitchen from the bedside, or answer a call.
- **Surfaces:** TAB, WALL (with a satellite), PHONE.
- **Steps:** 1. Menu → Intercom → a room. 2. It rings there. 3. Answer / decline. 4. Talk. 5. Hang up.
- **Accept:** a bar on both ends shows that a microphone is open for the whole call (VOX-1); Answer and Decline are ≥ 14 mm and well apart (TCH-1, TCH-2); busy, asleep and unanswered each say which (ERR-1); hanging up is one tap and is confirmed by the bar going (RESP-1).
- **Adversarial:** both ends call each other at once (f); (d) mid-call (ends cleanly on both sides, no open microphone left); (a) on Answer.

## Alerts

### UC-26 A house alert reaches the right screens (P1)
- **Goal:** The washing is done / a door has been open 10 minutes: the people who can act see it, once.
- **Surfaces:** WALL, TAB, TV, PHONE, EINK.
- **Steps:** 1. The alert is raised. 2. It appears where people are. 3. Someone acknowledges it. 4. It clears everywhere.
- **Accept:** acknowledged on one screen clears on all ≤ 1 s (RESP-9); the alert states what and where in plain words, no ids (ERR-1, TXT-11); severity is not colour alone (TXT-7); it does not steal focus or cover the control in use (ERR-7); contrast ≥ 4.5:1 in every phase (TXT-1).
- **Adversarial:** ten alerts in a minute (grouped, the screen stays usable); (f) two people acknowledge together; (e) with an alert showing (still there after, or correctly gone); an alert whose cause resolved by itself.

### UC-27 A critical alert (P1)
- **Goal:** Smoke, water leak or a door forced: impossible to miss, on every screen, at any hour.
- **Surfaces:** all.
- **Steps:** 1. The alert is raised. 2. Every screen wakes and shows it, with sound where it can. 3. Someone acknowledges it after checking.
- **Accept:** shown on every connected screen ≤ 2 s; it wakes resting and night screens (the one case that overrides TXT-5); it does not flash more than 3 times a second (MOT-6); acknowledging needs a deliberate action, not a tap anywhere (RESP-12); it stays until acknowledged (ERR-8).
- **Adversarial:** a screen offline at the time shows it on reconnect if still active (ERR-10); (a) on acknowledge; acknowledged by voice in another room.

## Music

### UC-28 Start music mode (P1)
- **Goal:** Start whole-house music in chosen rooms from any screen.
- **Surfaces:** WALL, TAB, PHONE, TV, voice.
- **Steps:** 1. Open Music (card, dock, menu; TV: Music screen). 2. Start music mode. 3. Pick rooms or "everywhere". 4. Pick something to play, or continue what is playing. 5. TVs in the chosen rooms wake and show music mode.
- **Accept:** the start control acknowledges ≤ 100 ms and shows a busy state until rooms report playing (RESP-1, RESP-4); every screen in music mode agrees ≤ 1 s (RESP-9); a room that cannot play is shown unavailable and does not fail the start (ERR-9); music already playing continues without a gap; panels and phones are never forced into music mode, only TVs open by themselves.
- **Adversarial:** (a) on Start makes one session; (f) two screens start with different rooms (one session with the union of rooms); (d) on the starting screen (the session still starts or visibly did not, ERR-6); all chosen rooms unavailable (ERR-1); (c) pick a room chip while the sheet is still opening.

### UC-29 Rooms: add, remove, this room (P1)
- **Goal:** Add the garage, drop the bedroom, join from the room you are standing in.
- **Surfaces:** WALL, TAB, PHONE, TV.
- **Steps:** 1. In music mode, toggle a room chip. 2. See it join (playing) or leave. 3. From a screen in another room: "This room" joins.
- **Accept:** a chip shows in / out / joining / unavailable as distinct states, not colour alone (TXT-7, CMP-9); chips ≥ 44 px and 8 px apart on touch (TCH-1, TCH-2); on the TV each chip is reachable and Left/Right never skip tracks while moving between chips (DPAD-9); a removed room stops, gets its volume back and its TV restored; removing the last room ends the session and says so (ERR-7).
- **Adversarial:** (a) on a chip toggles once; (g) add A then remove B; toggle the same room on two screens (f); remove the leader room mid-song (music continues elsewhere without restarting); (d) for one speaker mid-session.

### UC-30 Search and play (P1)
- **Goal:** Find a song, album, artist, playlist or station and play it now, next, or add it.
- **Surfaces:** PHONE and TAB (main), WALL, TV (secondary).
- **Steps:** 1. Open Find music. 2. Type. 3. Results grouped by type. 4. Tap a result → play now / play next / add to queue / add to playlist. 5. Return to now playing.
- **Accept:** the on-screen keyboard never covers the field or the first results, and closing it never closes the sheet (FIT-6, CMP-4); results or a busy state ≤ 1 s after typing stops (RESP-4); old results never replace newer ones (RESP-8); no results is explained with a next step (ERR-3); images have reserved space and never shift the list (FIT-4, MOT-9); on the TV the field never traps the D-pad (DPAD-6).
- **Adversarial:** type, delete and retype quickly (results match the final text); (a) on "play now" plays once; (h) a 90-character title, no artwork, 200 results; (d) mid-search (ERR-4, retry keeps the query); Music Assistant restarts (ERR-1).

### UC-31 Voice search from the mic button (P1)
- **Goal:** Press the mic in search, say the song, and have the text filled in, using the room's voice satellite.
- **Surfaces:** WALL, TAB, PHONE (when at home and a room is known), TV.
- **Steps:** 1. In Find music, press the mic button. 2. The room's satellite chimes and listens; the screen shows "listening". 3. Say "play something by …". 4. The recognised text fills the field; results show. 5. Pick a result (or it plays if asked to).
- **Accept:** nothing listens until the button is pressed (VOX-1); listening state on screen ≤ 300 ms after the press and the chime within the same time (VOX-2); recognised text appears in the field, editable, ≤ 2 s after speech ends (VOX-3, VOX-4); silence ends listening after 8 s with a message (VOX-5); pressing the button again or Back cancels at once (VOX-6); playing music ducks while listening (VOX-9); a screen with no satellite in its room does not show the button, or says why it is disabled (ERR-3).
- **Adversarial:** (a) on the mic starts one listen, not start-then-cancel; speak before the chime; nothing recognised (VOX-8, the field keeps what was typed); the satellite is busy with a timer or a call; two screens in one room press the mic together (f); (d) while listening (ends with a message, the microphone closes); leave the search sheet while listening (listening stops, VOX-6).

### UC-32 Queue (P1)
- **Goal:** See what is next, jump to a track, remove one, reorder, clear.
- **Surfaces:** WALL, TAB, PHONE, TV.
- **Steps:** 1. Open the queue; the current track is marked and in view. 2. Tap a track to play from it. 3. Remove one. 4. Move one up (drag, or the up/down buttons). 5. Clear (confirm).
- **Accept:** reordering works without dragging (TCH-5); the list scrolls at frame rate with 200 items (MOT-2, MOT-10); a change made on another screen appears ≤ 1 s without moving the row under the finger (RESP-9, TCH-7); clear confirms and defaults to Cancel (RESP-12); on the TV the focused row is always fully in view (DPAD-13).
- **Adversarial:** (f) two people reorder at once (both screens end in the same order); remove the playing track; (a) on remove removes one row; the track changes mid-drag; (h) an empty queue (ERR-3).

### UC-33 Transport and volume (P1)
- **Goal:** Play/pause, skip, seek, shuffle/repeat; turn one room down and everything up.
- **Surfaces:** WALL, TAB, PHONE, TV (media and volume keys).
- **Steps:** 1. Play/pause. 2. Next. 3. Seek. 4. Drag a room's slider. 5. Drag the global slider. 6. Mute a room.
- **Accept:** each press acknowledged ≤ 100 ms on the pressing screen and reflected on the others ≤ 1 s (RESP-1, RESP-9); the progress bar advances without layout work and its times use tabular figures (MOT-8, TXT-8); the global slider keeps the rooms' balance and no room exceeds its cap; on the TV, D-pad only navigates, volume keys change volume, an on-screen slider changes only in an explicit adjust state (DPAD-9, DPAD-10); a held slider is not moved by pushes (TCH-8).
- **Adversarial:** next pressed five times fast (skips five, shows the final track, no intermediate art flashes: RESP-7); (f) two people drag the same room's volume; global to 0 and back (balance restored); seek to the last second; (c) press pause while the art is cross-fading.

### UC-34 End music mode (P1)
- **Goal:** End it; the house goes back exactly as it was.
- **Surfaces:** WALL, TAB, PHONE, TV (menu), voice.
- **Steps:** 1. "End music mode". 2. Confirm (defaults to Cancel). 3. Playback stops, rooms ungroup, volumes return (never above normal), TVs return to what they were doing. 4. Every screen leaves music mode.
- **Accept:** confirm follows CMP-5 and RESP-12; every screen shows the session ended ≤ 1 s (RESP-9); a TV that was off is off again; Back from music mode on a TV leaves the screen but does not end the session (DPAD-7).
- **Adversarial:** (a) on confirm; (f) one person ends while another adds a room (ended, and the second screen says so, ERR-7); (e) mid-session then end (the reset still happens); an idle session ends itself and the screens say why.

## Photos

### UC-35 Photos when nobody is using the screen (P2)
- **Goal:** Idle walls and TVs show the household's pictures; a touch or key brings the board back.
- **Surfaces:** WALL, TAB, TV (slideshow / screensaver), EINK.
- **Steps:** 1. Leave the screen idle. 2. Pictures cross-fade. 3. Touch or press any key. 4. The board is back.
- **Accept:** each picture is fully decoded before its fade starts (MOT-9); the fade is opacity only with no dropped frames on the low tier (MOT-1, MOT-2); portrait pictures are composed, never stretched or cropped through a face (FIT-1); the first touch only returns to the board (TCH-9); on the TV any key returns and Back does not also leave Home (DPAD-7); photos never show on a night face (TXT-5).
- **Adversarial:** (h) an empty album, one picture, a 40-megapixel picture, a missing file; touch during a cross-fade (c); (d) for an hour (keeps cycling what it has, ERR-4).

### UC-36 Who is in this picture, more like this (P3)
- **Goal:** From a picture on the wall, see its date and place, favourite it or skip it.
- **Surfaces:** WALL, TAB, TV.
- **Steps:** 1. Tap the picture (TV: OK). 2. A caption and actions appear. 3. Skip / favourite / hide.
- **Accept:** actions ≥ 9 mm (TCH-1); the caption has ≥ 4.5:1 contrast over any picture (TXT-1); "hide" can be undone (RESP-12).
- **Adversarial:** (a) on skip skips one; act during the fade (c).

## Chores

### UC-37 Chores for today (P2)
- **Goal:** See whose turn it is to feed the pets or take the bins out, and tick it off.
- **Surfaces:** WALL, TAB, PHONE, EINK.
- **Steps:** 1. Read today's chores with who they belong to. 2. Tap one to mark it done. 3. It shows as done everywhere.
- **Accept:** done is shown ≤ 100 ms locally and on other screens ≤ 1 s (RESP-1, RESP-9); done can be undone for at least 5 s (RESP-12); done is not shown by colour alone (TXT-7); the e-ink board shows it at its next refresh and states when it was drawn (FIT-10).
- **Adversarial:** (a) marks done once (does not toggle back); (f) both adults tick the same chore; (h) no chores today (ERR-3), 30 chores.

## Wall panel rest and wake

### UC-38 Wake, use, rest (P1)
- **Goal:** A resting wall becomes a board when someone approaches or touches it, and rests again when they leave.
- **Surfaces:** WALL (Pi 5 and Pi 3), TAB.
- **Steps:** 1. The wall shows its resting face (or is dark at night). 2. Approach or touch. 3. The board appears. 4. Use it. 5. Walk away; it rests after its idle time.
- **Accept:** wake is one composited cross-fade to a board that is already drawn: no blank, background-only or half-drawn frame, no brightness spike (RESP-7, MOT-1); wake complete ≤ 500 ms on the Pi 5 and ≤ 1 s on the Pi 3 (RESP-11); the waking touch activates nothing (TCH-9); a sheet in use is never closed by the idle timer while it is being touched (ERR-8); rest does not start during playback of a camera the user opened.
- **Adversarial:** touch during the wake fade (c: applies to the board or is ignored, never to a hidden element); touch at the instant rest begins; wake/rest 50 times in a row (no memory growth, no slower wake); (d) while resting (wakes with stale data marked, ERR-4); (e) while resting (reconnects by itself, ERR-10); the backlight was really off (first frame after power-on is the board, not a flash of white).

### UC-39 The screen recovers by itself (P1)
- **Goal:** After a power cut, a server update or a frozen browser, every screen comes back to its board with nobody touching it.
- **Surfaces:** all.
- **Steps:** 1. The server restarts (or the screen reboots). 2. Screens show they are reconnecting. 3. They return to the right board and state.
- **Accept:** reconnect state shown ≤ 5 s after the link is lost and cleared ≤ 5 s after it is back (ERR-4); no screen needs a manual reload (ERR-10); a TV returns to the screen it was on with focus restored (DPAD-5); no error codes or stack traces on screen (ERR-11).
- **Adversarial:** the server is down for 30 minutes; the server's address changes; a TV asleep through the restart; an update that changes the page (the screen loads the new one at a quiet moment, never mid-touch).

## Coverage

| Priority | Use cases |
|---|---|
| P1 | UC-01, 03, 04, 05, 06, 07, 09, 11, 12, 16, 17, 18, 19, 20, 22, 24, 26, 27, 28, 29, 30, 31, 32, 33, 34, 38, 39 |
| P2 | UC-02, 08, 13, 14, 21, 25, 35, 37 |
| P3 | UC-10, 15, 23, 36 |

| Surface | P1 use cases that must pass on it |
|---|---|
| WALL | 01, 03, 04, 07, 09, 11, 16, 17, 22, 24, 26, 27, 28–34, 38, 39 |
| TAB | 01, 03, 09, 11, 16, 17, 18, 22, 24, 26, 27, 28–34, 38, 39 |
| PHONE | 03, 04, 05, 06, 07, 18, 19, 20, 24, 26, 27, 28–34, 39 |
| TV | 01, 03, 07, 09, 12, 16, 24, 26, 27, 28–34, 39 |
| EINK | 01, 26, 27, 39 |

Results are recorded per surface × use case × variant as in
[UI-QUALITY.md](UI-QUALITY.md) §3: pass/fail, the measured numbers the cited
rules ask for, and the frame evidence.
