# Mealie: recipes and meal plans

[Mealie](https://mealie.io/) is a self-hosted recipe manager and meal planner.

## What it adds

- Recipes on the kitchen screen, and cook mode with step-by-step timers.
- The week's meal plan on screens and phones, and tonight's dinner on the glance.
- A recipe's or the week's ingredients added to your shopping list, by aisle.

## Ingredients to the shopping list

On a recipe, press **Add ingredients to the list**. On the meal plan, press **Add this week's ingredients** (meals from today on).

A review sheet opens first and nothing is added until you press Add:

- Each ingredient is ticked. Untick what you already have.
- The same ingredient from several recipes is one line with the amounts added up: "Onion (3)", "Stock (1 1/2 cups)". Amounts are only added when that is exact: the same unit, cups with tablespoons and teaspoons, ounces with pounds, grams with kilograms, milliliters with liters. Anything else is shown side by side: "Flour (2 cups + 200 g)".
- What the house always has (salt, pepper, water and oil to start with) and what is already on the list are shown unticked.
- Items are grouped by aisle. Change an item's aisle on the sheet and Homeframe remembers it.
- With more than one list, pick the list. Homeframe remembers the last one used.

Change the always-have list and the aisle order under Settings → Connections → Mealie → Groceries. See [Shopping and to-do lists](todo-lists.md) for how the list looks afterward.

## Do you need it?

Only for recipe and meal features. Cook-mode timers themselves need nothing else.

## What to install, and where

1. Install Mealie ([installation checklist](https://docs.mealie.io/documentation/getting-started/installation/installation-checklist/)). Versions 1 and 2 both work.
2. In Mealie: your profile → API tokens → generate one.
3. In Homeframe: Settings → Connections → Mealie, with its address (for example `http://mealie.local:9000`) and the token. Choose where ingredients go: a Home Assistant to-do list or Mealie's own shopping list.

## How Homeframe finds it

Homeframe checks Mealie's version endpoint.

## Common problems

- **"Mealie is not configured"**: connect it under Settings → Connections.
- **Ingredients fail to send**: the chosen shopping list does not exist in Home Assistant. Pick a list that does.
