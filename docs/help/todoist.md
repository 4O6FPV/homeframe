# Todoist

Keep a Homeframe list in Todoist as well: the shopping list on the kitchen screen is your Todoist "Groceries" project, both ways. Works with or without Home Assistant.

## Do you need it?

Only if your family already uses Todoist and you want the same list on the screens. Without it, Homeframe's own lists work on every screen and phone on their own ([Shopping and to-do lists](todo-lists.md)).

With Home Assistant you have two ways, and one is enough:

- **Through Home Assistant**: its [Todoist integration](https://www.home-assistant.io/integrations/todoist/) brings each project in as a to-do list, which the screens use as they are. Nothing to set up in Homeframe.
- **Directly** (this page): no Home Assistant needed, and the list keeps working on the screens when Todoist is unreachable.

If Home Assistant already has a project, Homeframe says so when you go to link it, so the same list does not end up on your boards twice.

## What you need

A Todoist **API token**: in Todoist, your picture → **Settings** → **Integrations** → **Developer** → **Copy API token**. It gives access to your whole Todoist account, so treat it like a password. The free plan is enough.

## In Homeframe

1. Settings → **Calendars & weather** → **Lists** → **Link to a task manager**.
2. Paste the token and press **Connect Todoist**. Homeframe lists your projects.
3. Beside a project, choose the Homeframe list to keep it with (**Shopping**, **To do**, or **A new list**) and press **Link**.

Then use the list as before: on a board's to-do tile, in the phone app, by voice.

## How the two stay the same

- **A change on a screen goes to Todoist first.** Add, tick off, rename or remove an item, and Todoist has it at once. If Todoist is down, the change is made on the screens anyway and marked **Waiting to sync**; Homeframe sends it as soon as Todoist answers again (trying again after 30 seconds, then less often, up to once an hour), in the order the changes were made, and never twice. Waiting changes survive a restart of Homeframe. Settings, Calendars & weather, Lists says how many are waiting. If Todoist turns a change down (a revoked token, say), the screen says so and nothing changes.
- **A change in Todoist shows up here within about five minutes.** New tasks appear, renamed ones are renamed. **Sync now** (beside the list in the admin) reads it at once.
- **Ticked off or deleted in Todoist** shows as ticked off here, and is tidied away after a week like any ticked item.
- **Linking a list that already has items** sends them to the project the first time. Nothing is lost and nothing is doubled.
- **Clearing the ticked items** on a screen tidies Homeframe's list only. Your completed tasks stay in Todoist's history.

Homeframe keeps a task's words and whether it is done, and shows its due date ("Due tomorrow", "Overdue"), its priority ("High priority" for p1, medium for p2, low for p3) and its sub-tasks, indented under their task, wherever the list shows. They can also be set from Homeframe (an automation, the app, Home Assistant's `todo.add_item` and `todo.update_item` with `due_date` or `due_datetime`, and Homeframe's own `priority` and `parent`), and Todoist gets them in its own fields. Labels and sections stay in Todoist.

**Unlink** stops the syncing and keeps the list and its items in Homeframe. **Disconnect Todoist** does that for every list and forgets the token.

## Privacy

The token is stored encrypted on your Homeframe server and is never shown again. Homeframe talks to `api.todoist.com` only, from the server, and reads only the projects you linked. To end its access, reset the token in Todoist (the same Developer page).

## Common problems

- **"Todoist refused the sign-in"**: the token was reset or mistyped. Disconnect and connect again with the current token.
- **A task added in Todoist is not on the screen yet**: wait a few minutes, or press **Sync now**.
- **Everything shows twice**: the project is on your board both as Home Assistant's list and as Homeframe's. Keep one of them on the tile.
- **"Todoist asked Homeframe to slow down"**: Todoist limits how often an app may ask. It clears by itself within a few minutes.
