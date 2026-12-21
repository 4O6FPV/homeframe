# Nextcloud

Your Nextcloud on the screens and phones, with or without Home Assistant:

- **Calendars**, read and write: an event added on the wall lands in the Nextcloud calendar it was added to.
- **Tasks**: a Homeframe list kept in a Nextcloud Tasks list, both ways.
- **Files**: a document from the household inbox stored in a folder of your Nextcloud.
- **Photos**: the pictures in a folder on the screens' photo frame ([Photos from Nextcloud](nextcloud-photos.md)).

## Do you need it?

Only if your family's calendars, tasks or papers live in Nextcloud. If Home Assistant already has them through its CalDAV integration, they work as they are ([Calendars](calendars.md)): add them one way, not both.

## What you need

- Your Nextcloud's address, the one you open it at (`https://cloud.example.com`). An address on your own network works too.
- Your user name, and an **app password**: in Nextcloud, your picture → **Personal settings** → **Security** → **Devices & sessions** → type "Homeframe" → **Create new app password**. With two-factor sign-in on, an app password is the only kind that works.

## In Homeframe

1. Settings → **Calendars & weather** → **Calendars** → **Connect iCloud or CalDAV**.
2. Choose **Nextcloud**, and enter the address, user name and app password.
3. Homeframe lists your calendars, including ones shared with you. Press **Add** beside each one to show.

Leave **Add and change events from Homeframe** ticked for calendars the screens may add to. A calendar shared with you as read-only stays read-only.

## Adding and changing events

- Phones (the Homeframe app) can add, change and delete on any calendar with changes allowed. Wall screens can once their board allows it (Boards → the board → **Allow calendar edits**).
- A change or delete on a repeating event applies to that day only, never the whole series.
- Homeframe never overwrites a change made elsewhere a moment earlier: it says so, and you try again.
- Homeframe reads each calendar every 15 minutes unless you chose otherwise, and at once after a change made from Homeframe.

## Tasks

A Homeframe list can also be kept in one of your Nextcloud Tasks lists (the Tasks app must be enabled in Nextcloud).

1. Settings → **Calendars & weather** → **Lists** → **Link to a task manager**.
2. In **Lists from**, choose **Task lists** for your Nextcloud account.
3. Beside a task list, choose the Homeframe list to keep it with (or **A new list**) and press **Link**.

A change on a screen goes to Nextcloud first (if Nextcloud is down, it is made on the screens anyway, marked **Waiting to sync**, and sent once Nextcloud answers again, in order and never twice); a change in Nextcloud shows up here within about five minutes, or at once with **Sync now**. A task completed or deleted in Nextcloud shows as ticked off here and is tidied away after a week. Linking a list that already has items sends them up the first time. Homeframe keeps a task's words and whether it is done, and shows its due date, its priority (high, medium or low) and its sub-tasks, indented under their task, wherever the list shows. They can be set from Homeframe too (`due_date` or `due_datetime`, `priority` and `parent` on `todo.add_item` or `todo.update_item`); Nextcloud gets them as the task's DUE, PRIORITY and RELATED-TO. Notes stay in Nextcloud.

## Files

Documents the family shares to the household inbox can be stored in a folder of your Nextcloud.

1. Settings → **Calendars & weather** → **Documents** → **Nextcloud folder for documents**: name a folder, such as `Documents/Homeframe`. It is made if it does not exist.
2. Each photo or PDF in the **Household inbox** (on the admin's Home, and under Household → **Inbox**) then has **Store in Nextcloud**. The file is uploaded as it was shared and the item is marked done, unless something it proposes still waits for you. Store it before the inbox deletes its original (**Delete originals after** under Inbox settings).

A file is never replaced: a second file with the same name gets a number. For a searchable archive with tags, see [Paperless-ngx](paperless.md).

## Privacy

The app password is stored encrypted on your Homeframe server and is never shown again. It is sent only to your Nextcloud. To end Homeframe's access, delete the app password in Nextcloud.

## Common problems

- **"The server refused the user name or app password"**: use the user name you sign in with (not your display name or email, unless you sign in with it) and an app password.
- **"No CalDAV server answers at that address"**: enter the address of Nextcloud itself. If it lives in a folder (`https://example.com/nextcloud`), include the folder.
- **Calendars are missing**: the Calendar app must be enabled in Nextcloud, and a calendar must be yours or shared with you.
- **No task lists to link**: enable the Tasks app in Nextcloud and make a list there first.
- **Storing a file fails**: your Nextcloud user name must be the one in your files' address (Nextcloud shows it under Personal settings). An account that signs in with an email but has another user name should connect with that user name.
