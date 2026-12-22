# Household inbox

Snap a school flyer, share a party invitation or forward the soccer schedule, and Homeframe proposes what to add: the events for the calendar, the things to buy or sign for the lists, the meals for the meal plan. **Nothing is added until someone approves it.** Each proposal can be approved as it is, edited first or rejected.

It works on the AI your house already has. With Home Assistant, Homeframe asks Home Assistant's **AI Task**, which uses whatever AI you set up there, on your own hardware (Ollama, for example) or in the cloud. Without Home Assistant, you can point Homeframe at an AI server of your own. With neither, the inbox still collects what the family shares, as a list of things to file by hand.

## Ways in

- **From a phone.** In any app, **Share** → **Homeframe** → **Household inbox** ([The app on your phone](phone-app.md)). A photo or a PDF.
- **In the admin.** Household → **Inbox**: drop a photo or a PDF on the page, choose a file, or paste the words of an email or a message.
- **A photo by its link.** Household → Inbox → **Or add a photo by its link**: paste the link of a photo in Immich, or of a picture on the web. Sharing a single link from the phone app does the same when it points at a photo; a link to a page stays words. Homeframe keeps the link, not a copy. See [Photos by link](#photos-by-link).
- **On Telegram** (optional, off until you set it up). Send photos, PDFs, links and messages to a Telegram bot of your own. See [Send on Telegram](#send-on-telegram).
- **On Signal** (optional, off until you set it up). The same, to a number registered in your own signal-cli-rest-api. See [Send on Signal](#send-on-signal).
- **By email** (optional, off until you set it up). Make a mailbox for the house (a free one is fine), then forward things to it. Under Household → Inbox → **Inbox settings** → **Forward by email**, give its IMAP server, address and password. Homeframe reads its unread mail every few minutes and marks it read. Each email's text becomes one item, and each photo or PDF attached to it one more. Add your family's addresses under **Only from these addresses** so mail from anyone else is ignored.

## Photos by link

A photo the house can already reach doesn't need uploading. Paste its link under **Or add a photo by its link**, or send the link alone to the Telegram bot or the Signal number, and the inbox keeps the link. The photo is fetched when it's read and when you open it, and isn't saved on the server.

- **Immich.** Connect Immich first (Connections). Then open the photo in Immich and copy the address from the browser (it ends in `/photos/` and the photo's id), or a shared link to one photo (`/share/…/photos/…`). Homeframe asks Immich for the photo's preview with Immich's API key; a shared link's own key is enough and the API key is not sent. An album's link is refused: share one photo.
- **A picture on the web.** Any `https://` link to the picture itself (not to a page that shows it).

What Homeframe will fetch, so a link can't be used to reach things it shouldn't:

- never this server itself, link-local or cloud metadata addresses, or carrier-grade NAT ranges (Tailscale's addresses included);
- nothing on your own network (10.x, 172.16–31.x, 192.168.x, fc00::/7) except the Immich you connected;
- every redirect is checked the same way, and Immich's key never follows a redirect to another server;
- what comes back must be a photo by its own bytes, at most 25 MB.

The retention setting forgets the link when it would delete an original.

## Send on Telegram

Off until you turn it on. Each household makes its own bot, so no one else's server sits in between.

1. In Telegram, message **@BotFather**, send `/newbot`, and pick a name. BotFather gives you a token (numbers, a colon, then letters).
2. Household → Inbox → **Inbox settings** → **Send on Telegram**: check **Take things sent to a Telegram bot**, paste the token, and **Save inbox settings**. **Test the bot** says the bot's name.
3. Link each person who may send. Under **Link someone**, choose them and press **Make a link code**. They send `/start` and the code to the bot (or open the link shown, which fills it in) within 15 minutes. A code works once. Anyone can also get a code for themselves: in a browser signed in to their account (their phone's is fine), **Account** → **Send on Telegram** → **Get my link code** shows the code, how long it still works (15 minutes) and a button that opens Telegram with it filled in. The section is there only once the house has the bot on.

Once linked, anything they send to the bot in a private chat lands in the inbox as theirs, with the same approval rules as a share from their phone: a photo, a photo or PDF sent as a file, a message's words, or a link to a photo. The bot replies to say it's in the inbox (or why it isn't). It never sends back what was proposed.

- Nobody else can use the bot. Someone who isn't linked is told what the bot is, once an hour at most, and nothing they send is kept. Five wrong codes in an hour and that chat is ignored for the rest of the hour.
- Group chats and channels are ignored.
- `/stop` in the chat unlinks it. An admin can **Unlink** anyone.
- Homeframe asks Telegram for new messages every few seconds (long polling). Nothing of Homeframe has to be reachable from the internet, and no webhook is set. If another program already reads the bot's messages, the settings say so: give Homeframe a bot of its own.
- Telegram sees what's sent to the bot: it's their service. The token is kept encrypted on the server and never shown again.

## Send on Signal

Off until you turn it on. Signal has no bots, so this uses [signal-cli-rest-api](https://github.com/bbernhard/signal-cli-rest-api), a small server you run yourself with a phone number registered in it. If Home Assistant's Signal Messenger integration already sends you alerts, you have one: Homeframe can use the same one and the same number.

1. Run signal-cli-rest-api on your network and register a number in it (its README has the steps; registering needs a number that can get a text or a call once). Use a number of its own, not someone's personal number: whatever that number receives is read by the server. Any of its modes works (`normal`, `native` or `json-rpc`); `json-rpc` answers fastest.
2. Household → Inbox → **Inbox settings** → **Send on Signal**: check **Take things sent to a Signal number**, fill in **signal-cli-rest-api address** (with its port, for example port 8080) and **Its number** (with + and the country code), and **Save inbox settings**. **Test Signal** says whether it's reachable and whether the number is registered there.
3. Link each person who may send, as with Telegram: under **Link someone**, choose them and press **Make a link code**. They send the code to the household's number from their own Signal within 15 minutes. A code works once. Anyone can get a code for themselves under **Account** → **Send on Signal**.

Once linked, a photo, a PDF, a message's words or a link to a photo they send to the number lands in the inbox as theirs, waiting for approval like everything else. Homeframe replies to say it's in the inbox (or why it isn't). Files over 20 MB are refused, and an attachment is deleted from signal-cli-rest-api once Homeframe has it.

- Nobody else can use the number. Someone who isn't linked is told what it is, once an hour at most, and nothing they send is kept. Five wrong codes in an hour and that sender is ignored for the rest of the hour.
- Group messages are ignored, even in a group the number is in.
- `/stop` unlinks. An admin can **Unlink** anyone.
- Homeframe reads the messages from signal-cli-rest-api on your home network. Nothing of Homeframe has to be reachable from the internet.
- signal-cli-rest-api has no sign-in of its own: keep it on your home network, not on the internet.
- signal-cli is unofficial. When Signal changes its servers, update the signal-cli-rest-api container.

## Turn reading on

1. Household → **Inbox** → **Inbox settings**.
2. **Who reads the inbox**:
   - **Home Assistant's AI**: Home Assistant 2025.8 or later, with an AI integration that provides an **AI Task** entity (Settings → Devices & services: OpenAI, Google Gemini, Anthropic, Ollama and others). Choose the entity, or leave Home Assistant's default. To read photos, the entity must accept attachments. Homeframe's connection to Home Assistant must use an administrator's token (it already does, unless you changed it), because the photo is handed to Home Assistant's media folder for the one request and removed straight after.
   - **My own AI server**: the address of an OpenAI-compatible server, ending in `/v1` (Ollama, llama.cpp, LM Studio, or a cloud service), the model, and a key if it asks for one. To read photos, choose a model that sees images.
3. **Save inbox settings**, then **Test reading**: it reads a short made-up note about soccer practice and says what it would add. Nothing of yours is sent for the test.

**Read each new thing as it arrives** is on by default. Turn it off to read an item only when you press **Read** on it.

## Approve, edit or reject

When an item has been read, the phone of whoever may decide says **3 things from the school flyer**, and Household → Inbox (and the admin's **Home**) lists them. Each proposal shows:

- what it is (an event, a list item or a meal), when, where, and who it is for;
- where it goes: the calendar (the person's own when it is for one person who has one, otherwise the household calendar you chose), the list, or the meal plan;
- how sure the reader was (**Sure**, **Likely**, **Check this**) and the words in the document it came from, so you can see why.

**Approve** adds it. **Edit** lets you change the title, the day, the time, the place, the calendar or the list first. The Homeframe app on a phone offers the same edits: the title, the day and time, the place, the calendar, whether it repeats, the list, and a meal's slot. **Reject** keeps it out. When every proposal on an item is decided, the item is done. **Read again** asks once more and keeps what you already approved or rejected.

Times are worked out for your house's time zone, including daylight saving time. A flyer that names another zone ("3 PM Eastern") is changed to yours, and the proposal says so. "Every Tuesday" becomes a repeating event, which you can turn back into a single one when you edit it.

## Who can approve what

Approving adds to the house as the person who pressed it, so their [permissions](../PERMISSIONS.md) apply as everywhere else:

- In the admin, an administrator approves anything.
- On someone's phone, an adult whose profile may use the calendar sees the whole inbox and approves it.
- A **Kid** can share into the inbox and sees what they shared. They may approve a list item if their profile allows lists, but never a calendar event: the phone says to ask an adult.

- On a wall screen, nobody, until you turn that on (below). Then an adult approves with their PIN.

Every reading, approval, edit and rejection is written down on the item and in Settings → **Activity**.

## Approve on a wall screen (beta)

Off until you turn it on: Household → Inbox → **Inbox settings** → **Approve on wall screens**. Then the menu of each wall screen and tablet has an **Inbox** entry that says how many things wait.

1. Open the menu on the screen and press **Inbox**. Each thing that waits is a row: what it is, when and where.
2. Tap the rows you mean (or **Choose all**), then **Approve** or **Decline**.
3. Type your PIN on the keypad. One PIN decides everything you chose.

The PIN is an adult's own, the same one that approves a reward on the chore chart. Each adult sets theirs in the admin under **Account**. The server checks it, and what was approved is written down under that adult's name, with their permissions: an adult whose profile does not add to calendars cannot approve an event here either. A child has no adult's PIN, so a child cannot approve what they shared. After five wrong PINs a screen waits a few minutes before it takes another.

Two things to know before you turn it on:

- Anyone standing at the screen can read the titles of what waits ("Spring concert, Thursday 6:30 PM"). The photo or email itself is never shown on a wall.
- An adult can edit one thing at a time on a wall before approving it (below). Choosing another calendar or list is done on your phone or in the admin.

To change something first, tap just that row, then **Edit**. Change the title, the day and time (the **−** and **+** chips step by a day or a quarter hour), whether it's all day, the place, a list item's due date, or a meal's day and slot. Then **Approve with changes** asks for a PIN as approving does. Editing on a wall is approving with changes: it takes the same adult's PIN and the same permissions, so an adult whose profile does not add to calendars cannot add an event by editing it either. Nothing is changed and left waiting. If the change can't be added (an end before the start), the wall says why and keeps your edit open.

Someone's own Homeframe app keeps its own inbox and does not get this entry. To turn it off again, clear the checkbox, or switch off **Inbox approvals on wall screens** under Features.

## Privacy

- Photos, PDFs and emails stay on your Homeframe server. They are sent to nobody but the AI you choose under **Who reads the inbox**: Home Assistant's, or your own server. With reading off, nothing is sent anywhere.
- A photo is made smaller before it is sent, and its hidden details (the phone's GPS position, the camera) are removed.
- A PDF is read for its words on your server, and only the words are sent. A PDF that is only a scanned picture has no words: share a photo of it instead.
- The originals are deleted after the number of days under **Delete originals after** (30 unless you change it; 0 keeps them until you delete the item). What was proposed and decided is kept, so the history still says what happened. To keep a document for good, store it in [Paperless-ngx](paperless.md) or a [Nextcloud](nextcloud.md) folder before then.
- A photo added by its link is never saved on the server: it's fetched when read or opened, and the retention setting forgets the link.
- The AI server's key, the mailbox's password and the Telegram bot's token are kept encrypted on the server and never shown again.

## When something goes wrong

- **"Home Assistant has no AI Task entity to use"**: set up an AI integration in Home Assistant that offers AI Task, or choose its entity under Inbox settings.
- **"That AI Task entity cannot look at photos"**: choose an entity (or a model) that accepts images, or paste the words instead.
- **"Home Assistant did not take the photo"**: Home Assistant needs a media folder (Media → My media should open). The Home Assistant OS and the container have one by default.
- **"That PDF is a scan with no text in it"**: share a photo of the page.
- **"That link points at this server or a private network"**: Homeframe fetches photos on your own network only from a service you connected, like Immich. Connect it under Connections, or use a link on the internet.
- **"That link is not a photo"**: the link opens a page, not the picture. Open the picture by itself and copy that link.
- **"Telegram refused the bot token"**: paste the token again from BotFather (`/token` there shows it).
- **"That number isn't registered in signal-cli-rest-api"**: register the number there (or check it's typed with + and the country code). `GET /v1/accounts` on signal-cli-rest-api lists the numbers it has.
- **"Homeframe can't reach signal-cli-rest-api at that address"**: check the address and port, and that the container is running.
- **Nothing to add was found in it**: the reader found no dates, tasks or meals. Mark it **Done**, or add what you need yourself.
