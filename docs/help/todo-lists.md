# Shopping and to-do lists

The shopping list on the kitchen screen, with check-off and add, and a meal plan's ingredients sent to it.

## Do you need it?

Recommended for a kitchen screen.

## What to install, and where

In Home Assistant: Home Assistant's built-in [Shopping list](https://www.home-assistant.io/integrations/shopping_list/), [Local To-do](https://www.home-assistant.io/integrations/local_todo/), or a synced list such as Google Tasks, Todoist or Microsoft To Do. Then add a to-do tile to a board.

Without Home Assistant, Homeframe keeps the lists itself ([Without Home Assistant](without-home-assistant.md)), and a list can also be kept in a task manager you already use, both ways: [Todoist](todoist.md), [Microsoft To Do](microsoft-to-do.md) or [Nextcloud](nextcloud.md) Tasks.

## How Homeframe finds it

Any `todo` entity in Home Assistant. The house menu uses the list called Shopping list if there is one, otherwise the first list.

## Aisles

A list that has received a meal's ingredients ([Mealie](mealie.md)) shows aisle headings on Homeframe's screens: produce, bakery, meat & fish, dairy, pantry, frozen, drinks, household, other. Items you add by hand or by voice are placed in an aisle too. Any other list looks as it always did.

- **Wrong aisle?** Pick the right one beside the item. Homeframe remembers it for next time.
- **Your store's order:** Settings → Connections → Mealie → Groceries → Aisle order.
- **Headings on or off for a list:** the same page, under Aisle headings.

The list itself stays a plain list, written in aisle order, so Home Assistant and other apps see ordinary items. The headings are Homeframe's own.

## Share the list

Send what is still to buy to someone at the store, or paste it into a delivery app, as plain text grouped by aisle in your store's order:

- **On a screen:** open the list and choose **Share list**.
- **In the admin:** Settings → Connections → Mealie → Groceries → **Share the shopping list**, then pick the list.

A phone or tablet opens its share sheet. A computer copies the text, ready to paste. Checked-off items are left out, and a list with no grocery items is shared without aisle headings.

There is no button that fills a delivery service's cart: Instacart and the others only take a list through their own developer accounts and keys, which Homeframe does not ask you for. The text pastes into any of them.

## Common problems


- **Aisle headings appeared on my list**: the list received a meal's ingredients. Turn them off under Settings → Connections → Mealie → Groceries.
- **Items added on the screen do not appear elsewhere**: the list is a Local To-do; use a synced list to see it in another app.
