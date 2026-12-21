# Paperless-ngx

[Paperless-ngx](https://docs.paperless-ngx.com/) is a self-hosted archive for scanned papers. Connected to Homeframe, a letter someone photographed and shared to the household inbox is filed there with your tags in one tap, and documents you tag in Paperless-ngx show up in the inbox for the family to act on.

## Do you need it?

Only if you run Paperless-ngx, or want a searchable archive of the family's papers. The household inbox works without it: items are kept on your Homeframe server until you mark them done or delete them.

## What you need

- Paperless-ngx's address, the one you open it at. An address on your home network is fine.
- An **API token**: in Paperless-ngx, your name (top right) → **My Profile** → **API Auth Token** (press the circle arrow to make one). The token acts as that user: one that may add documents and tags is enough.

## In Homeframe

Settings → **Calendars & weather** → **Documents**:

1. Enter the address and the token.
2. **Tags for stored documents**: tags every document stored from Homeframe gets, separated by commas (for example `Homeframe, Family`). They are made in Paperless-ngx if they do not exist.
3. **Inbox tag** (optional): documents in Paperless-ngx with this tag are copied into the household inbox.
4. Press **Connect Paperless-ngx**. Homeframe checks the address and token before saving anything.

## Storing a document

Each photo or PDF in the **Household inbox** (on the admin's Home, and under Household → **Inbox**) gets a **Store in Paperless-ngx** button. Open the item first to see what it is, then press it: the file is uploaded as it was shared, titled with the note or file name it came with, and tagged. The item is marked done, unless something it proposes (an event, a list item) still waits for you to approve or reject it: storing it does not decide those for you. Paperless-ngx then reads and indexes it as it does any upload, which can take a minute.

The file also stays on your Homeframe server until the inbox deletes its original (**Delete originals after** under Inbox settings, 30 days unless you change it) or you delete the item. Store it before then: once the original is deleted there is nothing left to store, and the button goes away. A pasted text or email body has no file, so it has no button.

Documents that come in from Paperless-ngx (below) are read like anything else shared to the inbox, when reading is on, so a scanned school form can propose its events too.

## Bringing documents into the inbox

With an inbox tag set, Homeframe looks every 15 minutes for documents carrying it (or at once with **Look for new documents now**), and copies each one into the household inbox as a pending item, once. Use it for papers the family should see or act on: tag a scanned school form in Paperless-ngx, and it is on the admin's Home.

Nothing is changed in Paperless-ngx: the tag stays on the document. Deleting the inbox item does not bring it back. At most five documents come in per look, so a tag that is already on hundreds of documents does not flood the inbox. Documents larger than 25 MB (the most the household inbox takes), and ones that are not a PDF or a picture, are skipped, once: they are not asked for again.

## Privacy

The token is stored encrypted on your Homeframe server and is never shown again. Homeframe talks only to the Paperless-ngx address you entered, and only for the two jobs above.

## Common problems

- **"Paperless-ngx refused the token"**: copy the token again from My Profile. If storing fails but connecting worked, the token's user may not add documents or tags.
- **"That address did not answer like Paperless-ngx"**: enter the address of Paperless-ngx itself, including its port (often `:8000`).
- **"That address points at this server or a reserved network"**: `localhost` means the Homeframe server itself, which Homeframe does not fetch from. Use the machine's name or address on your network instead, even when both run on the same computer.
- **The document is not in Paperless-ngx yet**: it is still being read. Look under **File Tasks** in Paperless-ngx.
- **A tagged document did not come in**: check the inbox tag's spelling (upper and lower case do not matter), then press **Look for new documents now**.
