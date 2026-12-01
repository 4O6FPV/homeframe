# Reporting a problem

When something goes wrong, **Settings**, then **System**, then **Report a problem** builds a report that helps someone find the cause, with your home taken out of it.

Nothing is sent. You read the report, then download it or open a GitHub issue yourself.

## What a report holds

- The version, how Homeframe is installed (add-on, Docker, built from source), the machine type and the update settings.
- Which features are on, and whether Home Assistant and your other connections work.
- Each screen, TV and tablet as "screen-3" or "tv-1", never by name: what kind it is, whether it is working, its app version and health (memory, whether its page is drawing, safe mode).
- Recent crashes of the TV and tablet apps, and screens that went into safe mode, with the first lines of each crash.
- The server's recent warnings and errors.

## What is taken out

Before you see it, every line goes through a redactor that swaps each of these for a placeholder such as `<ip-2>`:

- the names of your people, accounts, rooms, screens and TVs, and any words you add under **Also hide these words** (a street, a Wi-Fi name, a nickname);
- passwords, keys and tokens, wherever they appear;
- web addresses, e-mail addresses, host names, IP addresses and hardware (MAC) addresses;
- Home Assistant entity ids: `light.kitchen_ceiling` becomes `light.<entity-4>`, so the kind of device stays and its name goes;
- device ids, home folders, map positions and phone numbers.

The same value gets the same placeholder throughout one report, so it still reads: "lost `<ip-2>`, then found it again". The report ends with a count of what was hidden.

Read it anyway before you share it. A redactor finds patterns; it cannot know that a word in a log line is your dog's name. Add such words under **Also hide these words** and build it again.

## Sharing it

- **Download the report**: a `.json` file, exactly the text you saw.
- **Open a GitHub issue**: opens the project's new-issue page in your browser with a title and a short summary filled in (version, install, counts, which warnings happened). Drag the downloaded file into the issue, read both, then submit.

## Crashes

The TV and tablet apps tell your server when they crash, and a Raspberry Pi screen says when it went into safe mode. Your server keeps them and shows them in **Activity** ("The TV app on “Den” crashed.") and in the next report. They stay on your server.

## Anonymous crash summaries (for self-hosters)

The project runs no server that collects crash reports, so by default nothing is ever sent. If you run your own [Sentry](https://sentry.io) (or a service that speaks its protocol, such as GlitchTip), set `HOMEFRAME_CRASH_REPORT_DSN` to its DSN in the server's environment. **Report a problem** then offers **Send anonymous crash summaries**, off until you switch it on. Each summary holds the kind of device, the versions, and the first lines of the crash, redacted as above: no names, addresses or ids. At most ten are sent an hour.
