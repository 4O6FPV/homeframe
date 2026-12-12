# The Homeframe integration for Home Assistant

Homeframe's integration gives Home Assistant actions such as "show a camera on the screens", "raise an alert", "announce" and "leave a note", and shows each screen as a device.

## Do you need it?

Only if you want your own automations to put things on the screens, or to use screens and TV activity in automations. Homeframe works without it.

## What to install, and where

1. In Home Assistant: Settings → **Marketplace** → **Add from link**, paste the Homeframe repository's GitHub address (the first time, it asks you to connect GitHub), download **Homeframe**, and restart Home Assistant.
2. With an older Home Assistant (no Marketplace), install [HACS](https://hacs.xyz/docs/use/), then HACS → ⋮ → **Custom repositories**, add the Homeframe repository with type **Integration**, download **Homeframe**, and restart.
3. With the Homeframe add-on, skip this step and the next: Home Assistant shows **Homeframe, discovered**, and **Add** then **Submit** connects it with no token. Otherwise, in Homeframe: Settings → Connections → Home Assistant integration → **New token**. Copy it (it starts with `hfm_` and is shown once).
4. In Home Assistant: Settings → Devices & services shows **Homeframe, discovered**. Press Add and paste the token. If it is not discovered, add the integration and type Homeframe's address.

Needs Home Assistant 2025.2 or later.

## What it adds

- Actions: `homeframe.alert`, `homeframe.clear_alert`, `homeframe.show_camera`, `homeframe.display`, `homeframe.announce`, `homeframe.note`, `homeframe.notify_person`, `homeframe.request_media`, `homeframe.tv_command`.
- Voice sentences to copy into Home Assistant's `/config/custom_sentences/en/`: `homeframe_media.yaml` ("request Dune Part Two", [Seerr](overseerr.md)) `homeframe_messages.yaml` ("tell Sam dinner's ready", [messages by voice](../MESSAGES.md#by-voice)) and `homeframe_actions.yaml` ("show the front door camera on the kitchen screen", "put the calendar on the living room screen", "put the weather on the TV", "show the shopping list", "take it off the TV", "add milk to the shopping list", "what's on today?"; [household actions by voice](../HOME-ASSISTANT.md#household-actions-by-voice)). An AI conversation agent needs no file: the same intents are its tools.
- A device for each screen, with an online sensor, and an activity sensor for each TV (playing, paused, idle).
- For each Frame (a display-only photo frame): **Next photo** and **Previous photo** buttons, a **Paused** switch, and an **Album** select (*Screensaver photos*, *Built-in*, or an album from the picture library).
- **Homeframe Scoped voice**, a conversation agent, and the **Homeframe scoped voice** Assist pipeline that uses it, made only when a tablet has the Kid or Guest profile. Kid and Guest tablets' voice goes through it, so they can do only what their profile allows ([Voice on Kid and Guest tablets](scoped-voice.md)).

- Home Assistant announces Homeframe's address on its own network, so a new screen on that network finds Homeframe even when the server is on another one. It is only where to look: a screen is still set up with its code and setup key. To turn it off, see [Found on the network](network-discovery.md).

## How Homeframe finds it

Homeframe knows the integration is installed when Home Assistant has it, and that it is working when it calls in with its token.

## Common problems

- **"Reconfigure" notice in Home Assistant**: the token was revoked. Make a new one and paste it.
- **A Kid or Guest tablet's voice stays off**: see [Voice on Kid and Guest tablets](scoped-voice.md).
- **Not discovered**: Homeframe runs in a container without host networking, or on another network. Add it by address.
