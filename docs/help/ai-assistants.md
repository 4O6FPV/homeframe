# AI assistants and the automation API

Homeframe can be driven from outside Home Assistant: a script, Node-RED, a webhook from another service, or an AI assistant such as Claude or ChatGPT that speaks MCP (the Model Context Protocol). All of them use an **API key** you make in the admin, and all of them can do only what that key's scopes allow.

## Make a key

1. Settings → **API and assistants** → **New key**.
2. Name it for where it is used ("Node-RED", "Claude on the laptop"), so you can revoke it on its own later.
3. Tick what it may do. A new key can read, put things on the screens and keep the lists. TVs and music, and deleting, are off until you tick them.
4. Copy the key. It is shown once: Homeframe keeps only a fingerprint of it.

The list shows when each key was last used. **Revoke** stops it at once.

## A webhook

Some services can only call a URL. Tick **Webhook** when you make a key (or later, on its row) and Homeframe gives it a URL of its own. Anyone with the URL can run what the key may do, so treat it like the key. With **Sign every call**, the sender must also sign each call with a secret Homeframe shows you once; an unsigned or replayed call is refused.

## An AI assistant

1. Features → **AI assistants** → turn it on. It is off on every new and upgraded Homeframe, and nothing turns it on but you.
2. Make a key for the assistant (above).
3. In the assistant, add a remote MCP server with Homeframe's address followed by `/api/mcp`, and the header `Authorization: Bearer` followed by the key.

The assistant then sees the screens, rooms, boards and lists, and can show a message, send a screen to a board, raise an alert, leave a note, start a timer or add to the shopping list, as far as the key allows.

## What it can never do

- **Locks, garage doors and alarms are out of reach.** No key, scope or assistant can lock, unlock, open, close, arm or disarm anything through Homeframe.
- **Deleting needs the Delete scope**, which a new key does not have. A deleted board stays in Settings → Activity for 30 days, where you can put it back.
- **Everything is written down.** Every change a key makes is in the audit trail, and Settings → Activity says it in a sentence: which key, what it did.

## Do you need it?

Optional. With Home Assistant, its Homeframe integration does the same for your automations ([The Homeframe integration](homeframe-integration.md)). The full list of actions, with examples, is in the Automation API guide on the Homeframe website.
