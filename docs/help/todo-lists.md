# Shopping and to-do lists

The shopping list on the kitchen screen, with check-off and add, and a meal plan's ingredients sent to it.

## Do you need it?

Recommended for a kitchen screen.

## What to install, and where

In Home Assistant: Home Assistant's built-in [Shopping list](https://www.home-assistant.io/integrations/shopping_list/), [Local To-do](https://www.home-assistant.io/integrations/local_todo/), or a synced list such as Google Tasks, Todoist or Microsoft To Do. Then add a to-do tile to a board.

Without Home Assistant, Homeframe keeps the lists itself ([Without Home Assistant](without-home-assistant.md)), and a list can also be kept in a task manager you already use, both ways: [Todoist](todoist.md), [Microsoft To Do](microsoft-to-do.md) or [Nextcloud](nextcloud.md) Tasks.

## How Homeframe finds it

Any `todo` entity in Home Assistant. The house menu uses the list called Shopping list if there is one, otherwise the first list.

## Common problems

- **Items added on the screen do not appear elsewhere**: the list is a Local To-do; use a synced list to see it in another app.
