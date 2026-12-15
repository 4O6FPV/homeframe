# Calendars by signing in

Instead of finding each calendar's secret link ([Calendar links](calendar-links.md)), sign in to Google or Microsoft 365 once and pick calendars from your account's list. Homeframe only reads them unless you allow changes: then phones (and wall screens whose board allows it) can add, change and delete events too ([Changes from Homeframe](#changes-from-homeframe)).

## Do you need it?

Only without Home Assistant, or for calendars Home Assistant does not have. Calendar links still work and need no setup; signing in is for people who find the links confusing or whose work account has them switched off.

## Before you start: your own sign-in app

Google and Microsoft only let an app read calendars if it is registered with them. Homeframe is self-hosted, so there is no shared Homeframe app (its secret would be public). Instead you register a small app of your own, once. It takes about 10 minutes and costs nothing. You get a **client ID** (and, from Google, a **client secret**) to paste into Homeframe.

Why a code instead of a normal sign-in page? Google and Microsoft only send a sign-in back to an internet address, and your Homeframe is usually at a home address. So Homeframe shows a short code, you sign in on your phone, and Homeframe checks with Google or Microsoft until you are done. Nothing on the internet ever needs to reach your Homeframe.

## Google

### Make the app

1. On a computer, open console.cloud.google.com and sign in with the Google account whose calendars you want.
2. **Make a project.** At the top left, next to the Google Cloud logo, is a project picker. Press it, then **New project**. Name it "Homeframe" and press **Create**. When it is made, make sure the picker shows it.
3. **Turn on the Calendar API.** In the search bar at the top, type "Google Calendar API" and open it (under Marketplace). Press the blue **Enable** button.
4. **Describe the app.** In the search bar, type "Google Auth Platform" and open it. If it says the platform is not configured yet, press **Get started**:
   - App name: "Homeframe". User support email: yours.
   - Audience: **External**.
   - Contact information: your email again. Agree to the policy, then **Create**.
5. **Publish it.** In the left menu, open **Audience**. Under **Publishing status** it says "Testing". Press **Publish app** and confirm. (In "Testing", Google ends the sign-in after 7 days, and the calendars would stop updating every week.) You do not need Google's verification for your own use.
6. **Make the client.** In the left menu, open **Clients**, then **+ Create client**:
   - Application type: **TVs and Limited Input devices**.
   - Name: "Homeframe". Press **Create**.
7. A box shows **Client ID** (a long string ending in `.apps.googleusercontent.com`) and **Client secret**. Copy both. You can find them again under **Clients**.

### Sign in from Homeframe

1. Settings → **Calendars & weather** → **Calendars** → **Sign in to an account**.
2. Choose **Google**, paste the client ID and client secret, and press **Get a code**.
3. Homeframe shows a code and the address `google.com/device`. On your phone or computer, open that address, type the code, and sign in.
4. Google warns "Google hasn't verified this app". That is your own app: press **Advanced**, then **Go to Homeframe (unsafe)**. Allow **See your calendars**.
5. Back in Homeframe the account appears by itself within a few seconds. Press **Add** beside each calendar you want on the screens.

### If Google says the app cannot ask for calendars

Google documents the code sign-in for a short list of permissions, and some accounts or new apps get the error "invalid scope". Homeframe then offers the other way Google allows for apps on your own computers:

1. In the Google Auth Platform, **Clients** → **+ Create client**, Application type **Desktop app**, name "Homeframe desktop", **Create**. Copy its client ID and secret.
2. In Homeframe, choose **Google**, **Sign in with a link instead**, paste the new ID and secret, and press **Get a link**.
3. Open the link, sign in and allow **See your calendars** (with the same "unverified app" steps as above).
4. Your browser then tries to open a page that does not load ("This site can't be reached"). That is expected. Copy the whole address from the address bar (it contains `code=`) and paste it into Homeframe, then press **Finish**.

## Microsoft 365 and Outlook.com

### Make the app

1. On a computer, open entra.microsoft.com and sign in. With a personal Outlook.com account and no organization, Microsoft first asks you to make a free Azure account; follow its steps.
2. In the left menu: **Applications** → **App registrations** → **+ New registration**.
   - Name: "Homeframe".
   - Supported account types: **Accounts in any organizational directory and personal Microsoft accounts** (pick the "this organizational directory only" option instead if it is only for your work account).
   - Redirect URI: leave it empty. Press **Register**.
3. The app's overview page shows **Application (client) ID**. Copy it.
4. In the app's left menu, open **Authentication**. Near the bottom, under **Advanced settings**, set **Allow public client flows** to **Yes**, and press **Save** at the top.
5. Open **API permissions** → **+ Add a permission** → **Microsoft Graph** → **Delegated permissions**. Search for "Calendars", tick **Calendars.Read**, and press **Add permissions**. (Some work accounts need an administrator to approve it; the page says so with a warning sign.) To keep Homeframe lists in Microsoft To Do as well, also tick **Tasks.ReadWrite** ([Microsoft To Do](microsoft-to-do.md)). To let Homeframe add and change events ([Changes from Homeframe](#changes-from-homeframe)), also tick **Calendars.ReadWrite**.

### Sign in from Homeframe

1. Settings → **Calendars & weather** → **Calendars** → **Sign in to an account**.
2. Choose **Microsoft 365**, paste the client ID, and press **Get a code**. Leave **Organization** empty unless the app is only for your work account (then type your organization's domain, such as `contoso.com`).
3. Open `microsoft.com/devicelogin` on your phone or computer, type the code, sign in, and accept **Read your calendars**.
4. The account appears in Homeframe within a few seconds. Press **Add** beside each calendar you want.

## In Homeframe after signing in

Each calendar you add works like a calendar link: give it a name, a color and whose it is, pick how often it is read again (every 30 minutes suits most families), and choose it on a board's calendar tile and in the morning brief. Repeating events, all-day events and time zones come from Google or Microsoft already worked out.

Unless you allow changes (below), events are read-only on the screens. Add and change them in Google Calendar or Outlook; they appear at the next read, or press **Read now**.

## Changes from Homeframe

Off until you turn it on, in two steps, so nothing is ever written to a calendar you did not choose.

1. **Allow changes on the account.** When signing in, tick **Let Homeframe add, change and delete events**. For an account already signed in, press **Allow changes** beside it: you sign in to the same account again (its calendars stay as they are) and allow the wider permission. Signing in again with a different account is refused.
2. **Turn changes on for each calendar.** The calendar → **Edit** → **Add and change events from Homeframe**. A calendar the account can only read (a holiday calendar, one shared with you read-only) stays read-only.

Who may change a calendar is the same as for every other calendar: anyone signed in on a phone, and a wall screen only when its board allows calendar edits.

The permissions asked for:

| | Read only (the default) | With changes allowed |
|---|---|---|
| Google | `calendar.readonly` | `calendar.readonly` and `calendar.events` (events only: Homeframe cannot make, share or delete calendars) |
| Microsoft | `Calendars.Read` | `Calendars.ReadWrite` instead of `Calendars.Read` |

Microsoft: add **Calendars.ReadWrite** to your app's **API permissions** first (Microsoft step 5), or the sign-in is refused. Google: nothing changes in your app; the code sign-in may refuse the wider permission ("invalid scope"), and the link way works ([below](#if-google-says-the-app-cannot-ask-for-calendars)).

**Repeating events.** A change or delete from Homeframe is to **this event**; deleting **all events** deletes the whole series. **This and following** is not offered: do that in Google Calendar or Outlook. A new event can repeat on Google; on Microsoft the screens do not offer a repeat (add repeating events in Outlook).

**When Google or Microsoft cannot be reached**, a change waits instead of failing: it shows on the screens at once, marked **Waiting to sync**, and is sent when the service answers again (tried again after 30 seconds, then less and less often, up to once an hour). A restart does not lose it, and a new event is never added twice. The calendar's line in the admin says how many changes are waiting. A change the service refuses when it is finally sent (the event was deleted meanwhile, for example) is dropped, and the calendar's line says so until you press **Read now**.

To stop changes, turn them off for each calendar (what was still waiting is dropped), or sign in again without ticking the box.

## Disconnecting

Settings → **Calendars & weather** → **Calendars** → the account → **Disconnect**. Homeframe removes the account's calendars from the screens and forgets everything it kept.

- **Google**: Homeframe also tells Google to end the sign-in.
- **Microsoft**: Microsoft has no way for an app to end its own sign-in. Remove it yourself: for a personal account at account.live.com/consent/Manage, for a work account at myapps.microsoft.com (your profile → **Apps**).

You can also remove Homeframe's access from your account at any time (Google: myaccount.google.com/connections). Homeframe then says the account needs signing in again.

## Privacy

- Homeframe never sees your password: you sign in on Google's or Microsoft's own page.
- It asks only to **read** calendars (Google's `calendar.readonly`; Microsoft's `Calendars.Read`), unless you allow changes (Google's `calendar.events` as well; Microsoft's `Calendars.ReadWrite` instead). It cannot see your email, contacts or files. Only if you tick **Also my Microsoft To Do lists** does it also ask to read and change your to-do lists (`Tasks.ReadWrite`).
- The lasting sign-in (a refresh token) and Google's client secret are stored encrypted on your Homeframe server and are never shown in the admin or sent to screens. The short-lived access token is kept only in memory.
- Homeframe talks only to Google's and Microsoft's sign-in and calendar addresses, from the server. Your app is yours: no other Homeframe install uses it.

## Common problems

- **"did not accept that client ID"**: check you copied the whole ID, and that the client's type is **TVs and Limited Input devices** (Google) or that **Allow public client flows** is on (Microsoft).
- **"Google will not give the calendar to this kind of client"**: use the Desktop app way above.
- **"The code ran out"**: codes last 15 to 30 minutes. Press **Get a code** again.
- **"The account's sign-in has ended. Sign in again"**: the sign-in was removed, the password changed, or (Google) the app was still in "Testing" and 7 days passed. Publish the app (Google step 5), disconnect, and sign in again.
- **"Access blocked: Homeframe has not completed the Google verification process"**: the app is still in "Testing" and your account is not a test user. Publish the app (Google step 5).
- **"The account does not allow changing that calendar"**: the account can only read it, or it was signed in before you allowed changes. Press **Allow changes** beside the account.
- **"…in their own app"**: "this and following" changes, and new repeating events on Microsoft, are made in Google Calendar or Outlook.
- **A work account says you need administrator approval**: your organization controls which apps may read calendars. Ask its administrator, or use the calendar's published link instead ([Calendar links](calendar-links.md)).
