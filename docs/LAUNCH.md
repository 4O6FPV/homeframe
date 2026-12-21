# Launch checklist

Everything left before Homeframe goes public, most important first. **Owner**
is who does it: the **maintainer** (decisions, accounts, anything public or
signed in the project's name) or **agents** (work that can be done and
checked here, then handed to the maintainer to approve). Publishing to GitHub is deliberately the **last** step:
everything else is ready and checked before anything leaves this machine.

Status: ☐ open · ◐ in progress · ☑ done.

## 1. Decisions only the maintainer can make

| # | Item | Owner | Status | Notes |
| --- | --- | --- | --- | --- |
| 1.1 | **License: MIT or Apache-2.0** | Maintainer | ☑ | Apache-2.0, chosen 2026-11-30 for its explicit patent grant and its fit with Home Assistant and Android. `scripts/set-licence.sh` switched LICENSE to it, added NOTICE and set the SPDX id in the manifests ([LICENSING.md](LICENSING.md)). |
| 1.2 | **GitHub owner and repository name** (a personal account or an organization; `homeframe` is the expected repo name) | Maintainer | ☐ | An organization reads better for a project and survives a maintainer change. Check the name is free on GitHub, GHCR and PyPI, and has no trademark clash. Then `scripts/set-owner.sh <owner> <repo>`. |
| 1.3 | **Commit identity for the public history** | Maintainer | ☐ | The squashed first commit needs an author. Use a GitHub noreply address, not a personal email ([RELEASING.md](RELEASING.md)). |
| 1.4 | **Release signing key for the TV and tablet apps** | Maintainer | ☐ | The key the installed apps already use, as four repository secrets. Keep an offline backup: a lost key means reinstalling the app on every TV and tablet. |
| 1.5 | **Community channel**: GitHub Discussions only, or Discussions plus Discord | Maintainer | ☐ | Recommended: Discussions at launch (searchable, no extra account, no moderation load). Add Discord later if people ask. |
| 1.6 | **Public face of the project**: name on the README and posts, or the project only | Maintainer | ☐ | Affects the bus-factor message (section 5) and the forum and Reddit posts. |
| 1.7 | **Launch date** | Maintainer | ☐ | Pick a weekday morning in the US, when the release can be watched for a day afterwards. |

## 2. Must be done before the first push

| # | Item | Owner | Status | Notes |
| --- | --- | --- | --- | --- |
| 2.1 | Publish-safety audit: history, tree, images | agents | ☑ | The history is never published. The first push is one squashed commit made by `scripts/make-public-history.sh`. The tree passes `check-private.sh`, gitleaks and an OCR pass over every image. |
| 2.2 | Re-run the audit on the exact commit that will be published | agents, then the maintainer | ☐ | `make-public-history.sh` plus gitleaks on the export. Add any new house words to the deny-list first. |
| 2.3 | Third-party license audit and `THIRD_PARTY_NOTICES.md` generated in CI | agents | ◐ | [LICENSING.md](LICENSING.md). Resolved: Google's adb replaced by Debian's (H1, a real-TV pairing test with the new image still to do), the TV sounds regenerated (M2). Open: the source offer for the Pi and x86 images (H2), notices inside the APKs (M3). |
| 2.4 | README, CONTRIBUTING, CODE_OF_CONDUCT, SECURITY, issue and PR templates, CHANGELOG, [VERSIONING.md](VERSIONING.md), release checklist | agents | ☑ | Review the README's claims (section 4) against reality on launch day. |
| 2.5 | Demo image (one `docker run`, a made-up house) and screenshots from it | agents | ◐ | [DEMO.md](DEMO.md). The README's screenshots come from it. |
| 2.6 | Docs site (mkdocs-material, GitHub Pages workflow), building strictly | agents | ◐ | Goes live with the first push to `main`. Enable Pages (source: GitHub Actions) in the repository settings. |
| 2.7 | Clean Home Assistant walkthrough using only the public docs: the add-on, the integration and the first screen | agents | ◐ | Done on a throwaway Home Assistant OS VM. See "Clean install proof" below for what still needs a real GitHub repository. |
| 2.8 | Product gaps in the launch cut: Plex rows without the publisher, big text, RTL names, i18n groundwork, beta labels | agents (launch-gaps) | ◐ | The competitive analysis's gap list (section 7). |
| 2.9 | Themes (3–4 finished worlds at launch) | agents (themes) | ◐ | They sell in screenshots: re-take the README screenshots once they land. |
| 2.10 | Install media: the Pi image, the x86 installer, adoption by code and setup key | agents (install-media) | ◐ | Until it lands, the README lists the mini PC as "coming soon". |
| 2.11 | Set the repository secrets: `HOMEFRAME_PRIVATE_WORDS`, the four `TV_*` signing secrets | Maintainer | ☐ | Before the first push, so CI's first run is complete. |
| 2.12 | Release workflow ties it together: signed TV and tablet APKs, multi-arch server, add-on and demo images (provenance, SBOM, cosign-signed), the integration zip, notices, signed checksums | agents | ☑ | The Pi image and the x86 installer (install-media) must attach to the same release with their checksums and source offer (docs/LICENSING.md, H2); wire them in when that branch lands. |

## 3. The first push and the first release (in this order)

| # | Item | Owner | Notes |
| --- | --- | --- | --- |
| 3.1 | Create the empty repository, with no README, license or template | Maintainer | Description: "Every screen in your home, one calm system. Walls, tablets, phones, TVs and e-ink, run by your own Home Assistant." Topics: `home-assistant`, `dashboard`, `kiosk`, `wall-panel`, `android-tv`, `e-ink`, `raspberry-pi`, `self-hosted`, `hacs`, `home-assistant-addon`. |
| 3.2 | `make-public-history.sh --owner … --repo … --author …`, gitleaks, then push | Maintainer | [RELEASING.md](RELEASING.md), "The first public push". |
| 3.3 | Repository settings: Discussions on, private vulnerability reporting on, Pages from Actions, branch protection on `main` (CI required), squash merges | Maintainer | Labels: `good first issue`, `help wanted`, `hardware`, `triage`, `bug`, `enhancement`, `docs`. |
| 3.4 | Tag `v0.1.0`; watch the release workflow | Maintainer | Signed APKs, multi-arch images, the add-on and demo images, checksums. |
| 3.5 | Make the GHCR packages public (`homeframe`, `homeframe-addon`, `homeframe-demo`) | Maintainer | New packages are private, and Home Assistant cannot pull them until this is done. |
| 3.6 | Repeat the clean Home Assistant walkthrough against the real repository URL: the add-on from the store, and the integration through the Marketplace's Add from link | agents | The two steps that cannot be proven before the repository exists. |
| 3.7 | Seed Discussions: Announcements (the launch post), Q&A, Show and tell (screens in people's homes), Ideas, Device reports | agents draft, maintainer posts | |
| 3.8 | File 5–10 `good first issue` items from the backlog | agents draft, maintainer approves | So the first contributors have somewhere to start. |

## 4. Launch content (drafts by agents, posted by maintainer)

| # | Item | Owner | Status | Notes |
| --- | --- | --- | --- | --- |
| 4.1 | **Demo video**, 60–90 s, from the demo house plus one real wall, TV and tablet | maintainer records, agents script | ☐ | Shot list in [DEMO.md](DEMO.md). Blur anything real: names, calendar, photos, the house. |
| 4.2 | **Home Assistant community forum post** ("Share your Projects!") | agents draft | ☐ | Draft below. |
| 4.3 | **Reddit r/homeassistant post** | agents draft | ☐ | Draft below. Image post with the video, text in the first comment. |
| 4.4 | **Reddit r/selfhosted post** | agents draft | ☐ | Draft below. Lead with self-hosted and no cloud, Home Assistant second. |
| 4.5 | **Raspberry Pi Imager listing** (the Homeframe Pi image in the Imager's "Other specific-purpose OS" list) | maintainer submits, agents prepare | ☐ | Needs a published, stable image URL and an `os_list` JSON entry (name, description, icon, url, extract size and sha256, release date). Submitted to Raspberry Pi through their published process; accepted images must keep working, so wait until the image has been out for a few releases (it has: nine by v0.3.6). Left: write a card with Imager and start it on a Pi 5, 4 and 3 ([SUBMITTING.md](https://github.com/homeframe/homeframe/blob/main/image/imager/SUBMITTING.md)). Until then, the custom-repository URL in Imager's settings works. |
| 4.6 | **Home Assistant Marketplace default list** (Homeframe found by searching Settings → Marketplace, with no link and no GitHub sign-in). Since Home Assistant 2026 the Marketplace is built in and lists the HACS default repositories; "Add from link" asks every user to connect GitHub first, which a non-technical user will stumble on | agents prepare, maintainer submits | ☑ | Listed 2026-12-14 (hacs/default#15418).  Needs the first full release (v0.1.0) and passing hassfest and HACS validation runs without `ignore`; description, topics and the `brand/` folder are already there (no `home-assistant/brands` PR since HA 2026.3). Then a pull request to `hacs/default` (docs/HOME-ASSISTANT.md). Do it in the first weeks after launch: it removes the hardest step of the integration install. |
| 4.7 | The official Home Assistant add-on community list | later | ☐ | After a few stable releases. |
| 4.8 | **Share the five guides where the questions come up** (from closed issue #167) | maintainer posts, agents draft | ☐ | Forums and threads where people ask these questions (the Home Assistant forum, r/homeassistant, r/selfhosted). In our own words, and only where a guide actually answers the thread. |

## 5. Messages to get right

- **Bus factor.** "Homeframe is built and run every day by one household. It
  is open source and fully local. Home Assistant stays the source of truth,
  so your house keeps working if Homeframe stops, and a backup exports
  everything. The project is looking for co-maintainers: device testers,
  translators, and someone who knows Android TV." Say it plainly in the README
  FAQ (done) and in every launch post. Do not oversell.
- **Honest claims.** Anything not run for weeks on a real device is labeled
  beta, in the admin, the README and HARDWARE.md (e-ink, the x86 mini PC, the
  add-on until 3.6).
- **What it is not.** Not a Home Assistant replacement, not a cloud service,
  not on Apple TV, and on Amazon Fire devices only by hand so far (Fire OS 7
  or later, untested by us on real Fire hardware; not Vega OS).
- **Privacy.** No telemetry, no account, nothing leaves the house except the
  calls to services the owner configures and the daily release check (off in
  one click, carries no identifier; the add-on makes none).

### Draft: Home Assistant community forum

> **Homeframe — every screen in your home, one calm system (walls, tablets,
> phones, TVs, e-ink)**
>
> I've been building Homeframe for my own house for about a year, and it's
> ready for other homes. It's a small server (an add-on or one Docker
> container) that turns Raspberry Pi touchscreens, old Android tablets,
> phones, Android/Google TVs and e-ink displays into one set of screens for
> the house, set up from a web page, with no YAML.
>
> What makes it different from a dashboard:
> - **One system for every screen**: the same rooms, people, themes and
>   alerts on the wall, the tablet, the TV and the phone. Add a screen by
>   typing the code it shows.
> - **The TV joins the house**: an Android TV home screen with the room's
>   lights, camera popups when someone's at the door, and whole-home music on
>   the remote. The server installs and updates the app.
> - **Family hub, no subscription**: calendar, chores and rewards, meals,
>   photos, notes and a per-person morning brief.
> - **Screens that behave like appliances**: properly dark at night, wake as
>   you walk up, signed updates with automatic rollback.
>
> Everything beyond Home Assistant and one screen is optional, and the admin
> tells you what each feature needs.
>
> **Try it without installing:** `docker run --rm -p 8080:8080
> ghcr.io/<owner>/homeframe-demo`, then open http://localhost:8080/admin.
>
> **Install:** add the repository to the add-on store (button in the README),
> and the integration by searching for Homeframe in the Marketplace.
>
> It's 0.x: it runs every day in one house and needs more homes. Device
> reports (what worked, what didn't) are the most useful thing you can send.
> It's open source (<license>). <repo link> · <docs link> · <video>

### Draft: r/homeassistant

> **Title:** I made Homeframe: one system for every screen in the house
> (walls, tablets, TVs, e-ink), set up from a web page, no YAML [open source]
>
> *(video)*
>
> First comment: what it is (three lines), the four reasons above as
> bullets, the demo command, the install button, "0.x, one house so far, it
> needs your device reports", and links. Answer the "why not HA dashboards"
> question up front, in one line: HA has no Android kiosk, no TV home screen,
> no e-ink, and no screen management; Homeframe is the screens layer on top,
> not a replacement.

### Draft: r/selfhosted

> **Title:** Homeframe: self-hosted wall screens and TV home screen for the
> whole house: local, no cloud, no subscription (Docker, open source)
>
> Lead with: one container; runs on x86 or ARM; no account, no telemetry; a
> family calendar, chores, meals and photos that wall-calendar companies
> charge monthly for, on hardware you already own; Android TV home screen
> installed by your own server. It needs Home Assistant for the smart-home
> parts (say so in the first paragraph; this sub will ask). Demo command,
> screenshots, links.

## Clean install proof

A new-user walkthrough on a throwaway Home Assistant OS 18.4 (Home Assistant
2026.11, Supervisor 2026.11.0), following only the README and the docs:

| Step | Proven before publishing | Still needs the public repository |
| --- | --- | --- |
| Add the add-on repository by URL (Settings → Apps → Install app → ⋮ → Repositories) | ☑ the same layout served from a local git URL (`scripts/addon-test-repo.sh`) | the real GitHub URL, and the README's "Add repository" button (3.6) |
| Install, start and open the add-on | ☑ built on the Home Assistant machine (about 2.5 minutes); an update to a newer build offered and applied | pulling the published image from GHCR, which is much faster (3.5, 3.6) |
| First run: account, already connected to Home Assistant, the guided setup | ☑ | — |
| First screen: a browser paired by code, put in a room, showing its board | ☑ | — |
| Integration: offered by the add-on through Supervisor discovery and connected with one press (no token); devices and services; an alert raised from Home Assistant shows in the admin | ☑ installed by copying `custom_components/homeframe` (the manual path, also the release's integration zip) | Settings → Marketplace → Add from link (needs the repository and a GitHub connection), or the Marketplace default list (4.6) |

What a stranger tripped on, fixed on the way: Home Assistant 2026 calls
add-ons *apps* and has a built-in Marketplace instead of HACS; the docs named
admin menus from before the redesign ("Setup → …"); dependencies nobody could
detect read "Found, not set up" on a bare Home Assistant; the guide offered
Fire TV; the add-on had no icon; a new install's built-in album was empty, so
resting screens were plain dark (now eight sample scenes drawn by code); and
the integration needed a token pasted even with the add-on on the same Home
Assistant (now offered through Supervisor discovery); the add-on's Web UI opened
outside Home Assistant on port 8095 (now inside it, through ingress, signed in
as the Home Assistant admin). Also found: built images shipped no themes (the
catalog was missing from the wheel; fixed, with a test).
