# LLM Vision: an AI check before a popup

[LLM Vision](https://llmvision.org/) is a Home Assistant integration that sends a camera picture to an AI model and returns what it sees. A camera rule can use it to ask "is someone really at the door?" before interrupting anyone.

## Do you need it?

Optional. Without it, a camera rule can use Frigate's stricter score instead.

## What to install, and where

1. Install LLM Vision from HACS and add a provider: a local model (Ollama, LocalAI) or a cloud one (OpenAI, Anthropic, Google). Cloud providers send the picture to that company.
2. Have Frigate's Home Assistant integration installed, so each camera is a `camera.<name>` entity.
3. In Homeframe: Rules → the camera rule → Check → AI, and pick the provider.

## How Homeframe finds it

Homeframe sees LLM Vision's `image_analyzer` action in Home Assistant.

## Common problems

- **The history says "AI unavailable"**: the provider did not answer in 20 seconds, or its account is out of credit. The rule fell back to Frigate's score.
