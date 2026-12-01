# Content rating, target audience, ads, app access

## Content rating (IARC questionnaire)

Same answers for both apps, except the one marked.

| Section | Answer |
| --- | --- |
| Email for IARC | the project's public address |
| Category | **All other app types** (not a game, not social, not a communication app) |
| Violence, fear, sexuality, nudity, language, controlled substances, crude humour | **No** to every question |
| Gambling: simulated or real | **No** |
| Does the app allow users to interact or exchange content with other users? | TV: **No**. Tablet: **Yes** (the intercom: people in the same home talk between their own screens). Moderation is not applicable: there are no strangers, only the household's own screens. |
| Does the app share the user's current physical location with other users? | **No** |
| Does the app allow users to purchase digital goods? | **No** |
| Does the app contain or show user-generated content not made by the user? | **No** (photos and cameras are the user's own) |
| Is the app a web browser or search engine? | **No** (the tablet shows the user's own server's panel, not the web) |
| Does the app contain news? | **No** |

Expected result: **Everyone / PEGI 3 / USK 0**; the tablet may carry the
"Users Interact" descriptor.

## Target audience and content

| Question | Answer |
| --- | --- |
| Target age groups | **18 and over** only |
| Could the app unintentionally appeal to children? | **No** (a home-control screen set up by adults; the chores feature is managed by parents from their admin) |
| Store presence: appeals to children? | No |

## Ads

**No**, the app does not contain ads.

## App access

**All functionality is available without special access**: both apps have
**Try a demo house** on their first screen, which runs the whole app on a
built-in made-up house with no server, account or network. The text to paste,
if the form asks for instructions, and what the reviewer sees: DECLARATIONS.md,
"App access".

A public demo server (`ghcr.io/homeframe/homeframe-demo` behind HTTPS) is no
longer needed for review. It remains a way to show pairing itself; docs/DEMO.md
has the plan for a hosted one (pairing then needs the server to trust every
address: `/api/pair/start` answers 403 "from the home network" otherwise).

## News, COVID-19, data safety, government, financial features, health

Not a news app; not a COVID-19 app; not a government app; no financial
features; no health features. Data safety: DATA-SAFETY.md.
