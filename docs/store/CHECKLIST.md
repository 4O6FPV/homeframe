# Play Console checklist

In order. Times are hands-on time; Google's waits are separate. Steps marked
**(gate)** need a person at a device or a decision. Everything to paste is in this
folder.

## Before the console (≈45 min)

| # | Step | Time |
| --- | --- | --- |
| 1 | The app key is `homeframe-signing.jks` (the key rotation is done: `~/homeframe-keys/signing.properties` exists; docs/RELEASING.md "Rotating the app key"). Make the upload key and its certificate (README.md, Signing, steps 1–2). Back up `~/homeframe-keys`. | 10 min |
| 2 | Set the four `PLAY_UPLOAD_*` GitHub secrets (README.md table). | 5 min |
| 3 | Reviewer access: the built-in **Try a demo house** (both apps, DECLARATIONS.md "App access"). Check it once on the build you upload: first screen → Try a demo house → the house shows, labeled; Leave demo → back to the first screen. | 5 min |
| 4 | **(gate)** On-device check of the play builds: install the CI's `bundlePlayRelease` output via `bundletool` on a spare tablet: pair by code, the access screen, Back, an alarm (README.md, "Needs a real tablet"). Then a TV: pairing by code, the D-pad over every screen. | 25 min |

## Create the two apps (≈20 min)

| # | Step | Time |
| --- | --- | --- |
| 5 | Play Console → **Create app**: "Homeframe for TV", default language English (United States), App, Free. Accept the declarations. | 3 min |
| 6 | Same for "Homeframe Wall Panel". | 3 min |
| 7 | For each app: **Test and release → App integrity → App signing → Use existing app signing key from Java keystore**: download `pepk.jar` and the encryption key, run step 3 of README.md Signing (PEPK with `homeframe-signing.jks`, never the retired `homeframe-release.jks`), upload the zip and the upload certificate. Check that page's app-signing certificate SHA-256 is the new key's. (Same app key for both apps.) | 10 min |
| 8 | **Android developer verification** page: confirm both packages are registered (they are once uploaded; also register them for the direct APKs). | 4 min |

## App content, per app (≈40 min each)

| # | Step | Time |
| --- | --- | --- |
| 9 | Privacy policy URL: `https://homeframe.github.io/homeframe/PRIVACY/` (live after the docs site deploys this branch). | 1 min |
| 10 | App access: **All functionality is available without special access**; paste the instructions from DECLARATIONS.md "App access" if asked. | 2 min |
| 11 | Ads: No. | 1 min |
| 12 | Content rating questionnaire (CONTENT-RATING.md). | 5 min |
| 13 | Target audience: 18+ (CONTENT-RATING.md). | 2 min |
| 14 | Data safety (DATA-SAFETY.md, the app's table). | 15 min |
| 15 | Foreground service declarations + videos; full-screen intent for the tablet (DECLARATIONS.md). Record the videos first: about 5 min each. | 15–30 min |
| 16 | Government / financial / health / news: No to all. | 2 min |

## Store listing, per app (≈20 min each)

| # | Step | Time |
| --- | --- | --- |
| 17 | Main store listing: name, short and full description (listing-*.md). | 5 min |
| 18 | Graphics: icon, feature graphic, (TV) banner, screenshots (graphics/; the TV's are `screenshots/tv-*.png`, 1920×1080, from the TV app in the demo house). | 10 min |
| 19 | Store settings: category House & Home, tags, contact email, website. | 5 min |
| 20 | TV app only: **Advanced settings → Form factors → Android TV**: add it, accept the TV terms; the TV-quality review starts with the first release. | 5 min |

## First release (≈20 min, then Google's review)

| # | Step | Time |
| --- | --- | --- |
| 21 | Push a release tag; the release workflow's `play-bundles` artifact has both AABs and the TV app's `mapping.txt`. | 5 min |
| 22 | **Testing → Internal testing**: create a release, upload the AAB (and the mapping for the TV), release notes from listing-*.md, add yourself as tester. Install it from Play on a TV and a tablet. | 10 min |
| 23 | New personal developer accounts must run a **closed test with 12+ testers for 14 days** before production; an organization account or an older account does not. The project's account already has a published app; check Play Console → Dashboard for the requirement. | 5 min |
| 24 | **Production → Create release** (or promote from testing), countries: all, **Send for review**. Google: usually 1–7 days; the first TV release also gets the TV-quality review. | 5 min |

Total hands-on: about 3 to 3½ hours for both apps, plus the on-device check.

## After it is live

- Every release tag builds the AABs; upload them (or, later, add a
  `r0adkll/upload-google-play` step with a service-account key, secret
  `PLAY_SERVICE_ACCOUNT_JSON`, to the `play-bundles` job).
- Installs from Play report `distribution: play`; the admin's **Update all**
  says "updated by Google Play" for them and never installs over them.
- A TV or tablet can move from the direct build to Play (same signing key):
  install from Play over it; nothing to reset. One still on the retired first
  key takes a lineage build from the server first (docs/RELEASING.md,
  "Rotating the app key").
