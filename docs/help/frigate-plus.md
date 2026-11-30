# Frigate+ and custom models

[Frigate+](https://docs.frigate.video/plus/) is a paid service that trains a detection model on your own cameras' images. It also recognises extra things such as packages and delivery vans.

## What it adds

Fewer false camera popups, and "package at the door" rules. Homeframe uses whatever labels Frigate reports, so a better model gives better rules.

## Do you need it?

No. The free models detect people, cars and animals.

Frigate's other add-ons (custom classification models, licence plates, descriptions) are not used by Homeframe today; Homeframe reads only the person, face and object labels.

## What to install, and where

Sign up at Frigate+, submit images from your cameras, and set the trained model in Frigate's `model:` config.

## How Homeframe finds it

From Frigate's config. Homeframe asks you to confirm, because the model path does not always say.
