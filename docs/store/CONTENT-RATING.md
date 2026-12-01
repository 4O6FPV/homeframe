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

Until the apps have a built-in demo house, choose **All or some functionality
is restricted** and give instructions. Two options:

1. **A demo server reachable from the internet** (recommended until the
   built-in demo exists): run `ghcr.io/homeframe/homeframe-demo` on a small
   public host with HTTPS. Instructions for the reviewer:

   ```text
   This app is the screen for a self-hosted server. We run a demo server for review.
   1. Open the app. On "Set up Homeframe", choose "Type an address" and enter: <demo address>
   2. The app shows a 6-letter code. Open <demo address>/admin in a browser, sign in as
      demo / <password>, open Screens → Add a screen → Enter the code on the screen,
      type the code and choose a room.
   3. The TV/tablet shows the demo house. All data is made up.
   ```

   Pairing refuses addresses outside the server's trusted networks
   (`/api/pair/start` returns 403 "from the home network"); the demo server
   must treat every address as trusted.

2. **A built-in "Try a demo house"** button on the first screen (planned): then answer **All functionality is available without special
   access** and the reviewer needs nothing.

## News, COVID-19, data safety, government, financial features, health

Not a news app; not a COVID-19 app; not a government app; no financial
features; no health features. Data safety: DATA-SAFETY.md.
