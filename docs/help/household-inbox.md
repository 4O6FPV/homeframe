# Household inbox

Snap a school flyer, share a party invitation or forward the soccer schedule, and Homeframe proposes what to add: the events for the calendar, the things to buy or sign for the lists, the meals for the meal plan. **Nothing is added until someone approves it.** Each proposal can be approved as it is, edited first or rejected.

It works on the AI your house already has. With Home Assistant, Homeframe asks Home Assistant's **AI Task**, which uses whatever AI you set up there, on your own hardware (Ollama, for example) or in the cloud. Without Home Assistant, you can point Homeframe at an AI server of your own. With neither, the inbox still collects what the family shares, as a list of things to file by hand.

## Ways in

- **From a phone.** In any app, **Share** → **Homeframe** → **Household inbox** ([The app on your phone](phone-app.md)). A photo or a PDF.
- **In the admin.** Household → **Inbox**: drop a photo or a PDF on the page, choose a file, or paste the words of an email or a message.
- **By email** (optional, off until you set it up). Make a mailbox for the house (a free one is fine), then forward things to it. Under Household → Inbox → **Inbox settings** → **Forward by email**, give its IMAP server, address and password. Homeframe reads its unread mail every few minutes and marks it read. Each email's text becomes one item, and each photo or PDF attached to it one more. Add your family's addresses under **Only from these addresses** so mail from anyone else is ignored.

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
- The AI server's key and the mailbox's password are kept encrypted on the server and never shown again.

## When something goes wrong

- **"Home Assistant has no AI Task entity to use"**: set up an AI integration in Home Assistant that offers AI Task, or choose its entity under Inbox settings.
- **"That AI Task entity cannot look at photos"**: choose an entity (or a model) that accepts images, or paste the words instead.
- **"Home Assistant did not take the photo"**: Home Assistant needs a media folder (Media → My media should open). The Home Assistant OS and the container have one by default.
- **"That PDF is a scan with no text in it"**: share a photo of the page.
- **Nothing to add was found in it**: the reader found no dates, tasks or meals. Mark it **Done**, or add what you need yourself.
