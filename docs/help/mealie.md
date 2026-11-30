# Mealie: recipes and meal plans

[Mealie](https://mealie.io/) is a self-hosted recipe manager and meal planner.

## What it adds

- Recipes on the kitchen screen, and cook mode with step-by-step timers.
- The week's meal plan on screens and phones, and tonight's dinner on the glance.
- The week's ingredients sent to your shopping list.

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
