# Microsoft To Do

Keep a Homeframe list in Microsoft To Do as well, both ways: what you add on the kitchen screen is in the To Do app on your phone, and the other way round. Works with or without Home Assistant.

## Do you need it?

Only if your family already uses Microsoft To Do. Homeframe's own lists work on every screen and phone on their own ([Shopping and to-do lists](todo-lists.md)). If Home Assistant already brings your To Do lists in through an integration, the screens use those as they are, and Homeframe tells you when you go to link one it already has.

## What you need

The same Microsoft sign-in the calendars use ([Calendars by signing in](calendar-sign-in.md) has the steps for making your own sign-in app), with one more permission:

1. At entra.microsoft.com, open your app registration → **API permissions** → **+ Add a permission** → **Microsoft Graph** → **Delegated permissions**.
2. Search for "Tasks", tick **Tasks.ReadWrite**, and press **Add permissions**.

`Tasks.ReadWrite` lets Homeframe read and change your to-do lists and nothing else: not your mail, files or contacts.

## In Homeframe

1. Settings → **Calendars & weather** → **Calendars** → **Sign in to an account** → **Microsoft 365**.
2. Paste the client ID, tick **Also my Microsoft To Do lists**, and press **Get a code**. Sign in on your phone with the code.
3. Then, under **Lists** → **Link to a task manager**, choose **Microsoft To Do** in **Lists from**, pick the Homeframe list to keep each one with, and press **Link**.

An account you signed in before To Do was offered has only the calendar permission. Disconnect it and sign in again with the box ticked; its calendars are added back the same way.

## How the two stay the same

- **A change on a screen goes to Microsoft To Do first.** If Microsoft is down, the change is made on the screens anyway, marked **Waiting to sync**, and sent once To Do answers again, in order and never twice (it survives a restart of Homeframe). If Microsoft turns it down (the sign-in ran out, say), the screen says so and nothing changes.
- **A change in the To Do app shows up here within about five minutes**, or at once with **Sync now**.
- **Completed or deleted in To Do** shows as ticked off here, and is tidied away after a week.
- **Linking a list that already has items** sends them up the first time. Nothing is lost and nothing is doubled.
- **Clearing the ticked items** on a screen tidies Homeframe's list only.

Homeframe keeps a task's words and whether it is done, and shows its due date and its importance ("High priority", "Low priority") wherever the list shows. They can be set from Homeframe too (`due_date` and `priority` on `todo.add_item` or `todo.update_item`). To Do keeps a due day, not a time, and a task is important or not: asking for a due time, a medium priority or a sub-task is turned down in words rather than half done. Reminders, steps and notes stay in To Do; a step is not a task of its own, so it is not shown.

## Privacy

Homeframe never sees your Microsoft password. Its sign-in is kept encrypted on your server, and it talks only to Microsoft's sign-in and Graph addresses. To end its access, disconnect the account in Homeframe and remove the app's access in your Microsoft account ([Calendars by signing in](calendar-sign-in.md) says where).

## Common problems

- **"Sign in to Microsoft with To Do lists allowed"**: the account was signed in without the box ticked. Sign in again with it.
- **The sign-in is refused after ticking the box**: the app registration is missing **Tasks.ReadWrite**, or a work account needs an administrator to approve it.
- **A work or school account shows no lists**: some organizations switch To Do off. Ask your administrator.
