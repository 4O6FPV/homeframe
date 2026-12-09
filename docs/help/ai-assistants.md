# AI assistants and the automation API

Homeframe can be driven from outside Home Assistant: a script, Node-RED, a webhook from another service, or an AI assistant such as Claude or ChatGPT that speaks MCP (the Model Context Protocol). A script or a webhook uses an **API key** you make in the admin. An assistant can sign in by itself, or use a key too. Each can do only what you ticked for it.

## Make a key

1. Settings → **API and assistants** → **New key**.
2. Name it for where it is used ("Node-RED", "Claude on the laptop"), so you can revoke it on its own later.
3. Tick what it may do. A new key can read, put things on the screens and keep the lists. TVs and music, and deleting, are off until you tick them.
4. Copy the key. It is shown once: Homeframe keeps only a fingerprint of it.

The list shows when each key was last used. **Revoke** stops it at once.

## A webhook

Some services can only call a URL. Tick **Webhook** when you make a key (or later, on its row) and Homeframe gives it a URL of its own. Anyone with the URL can run what the key may do, so treat it like the key. With **Sign every call**, the sender must also sign each call with a secret Homeframe shows you once; an unsigned or replayed call is refused.

## Connect an AI assistant

1. Features → **AI assistants** → turn it on. It is off on every new and upgraded Homeframe, and nothing turns it on but you.
2. Settings → **API and assistants** → **Copy the address**. It is Homeframe's address followed by `/api/mcp`.
3. In the assistant, add a remote MCP server (some call it a custom connector) and paste the address. Leave any key or secret fields empty.
4. The assistant opens Homeframe in your browser. Sign in as an admin if you are asked to.
5. Homeframe shows who wants to connect: the assistant's name, where it comes from, and where your browser is sent back to. Check that it is the assistant you just set up.
6. Choose what it may do. Homeframe lists only what the assistant asked for: you can untick any of it, and you cannot give it more than it asked for. Reading, the screens and the lists come ticked; TVs and music, media requests, board suggestions and deleting are listed only when the assistant asked for them, and are off until you tick them. You can also give it a name of your own, such as "Claude on the laptop".
7. **Connect**. The assistant is listed under Settings → API and assistants → **Connected assistants**, with when it was last used.

The assistant then sees the screens, rooms, boards and lists, and can show a message, send a screen to a board, raise an alert, leave a note, start a timer or add to the shopping list, as far as you allowed.

**Disconnect** in that list stops it at once. To change what it may do, disconnect it and connect it again. **Sign out everywhere** under Account also disconnects every assistant you connected.

Over plain `http://`, an assistant can only connect at an address on your home network (or on the same machine). At a public address Homeframe needs `https://`.

### Where the assistant runs matters

- **An assistant on the web or on your phone** (the assistant's own servers call Homeframe) can only reach a Homeframe that has a public https name. Set one up first ([Remote access](remote-access.md)) and make sure the name is under Settings → Network → **Names this server answers to**; then use that name in step 2.
- **An assistant on your own computer** (a desktop or command-line app at home) can use Homeframe's home address. Some of these apps insist on https even at home; if yours refuses the address, use the public name, or a key (below).

- **Behind a reverse proxy**, set Settings → Network → **Reverse proxy address** ([Remote access](remote-access.md)). Without it every visitor looks like the proxy to Homeframe, so one misbehaving visitor's limit on sign-in attempts is everybody's. An assistant that is already connected keeps working either way.
- **A name in another alphabet** is not accepted in an assistant's own address or return address; such a name must be given in its `xn--` form. This keeps a look-alike name off the page where you approve.

### If it cannot sign in by itself

Some assistants only take a key. Make one (above), and in the assistant add the same address with the header `Authorization: Bearer` followed by the key.

### If something looks wrong

- **The page says the request ran out.** It waits ten minutes. Start again from the assistant.
- **The page says the client cannot connect.** The assistant's own description could not be read or is not valid. Use a key instead, and tell us on GitHub which assistant it was.
- **Homeframe says an assistant was disconnected because a sign-in token was used twice.** Either the assistant made a mistake or somebody copied its sign-in. Connect it again; if it keeps happening, do not.

## Letting an assistant suggest board changes

An assistant cannot change a board. If you tick **Propose board changes** on its key (it is off for a new key), it can suggest a change to a board's tiles: add a tile, take one off, move or resize one, or point one at something else, with a short reason.

Nothing changes on any screen. The next time you open that board (Boards → the board), it says **An assistant proposed changes**, with what would change and why:

- **Review** puts the changes in your draft, so you can look at them in the preview and change anything. Publish when you are happy, or use Undo.
- **Publish** puts them on the screens. It is a normal publish: History has the version before, and **Roll back** puts it back.
- **Discard** drops the suggestion. The board stays as it is.

Boards shows which boards have a suggestion waiting. An assistant can only suggest tiles Homeframe itself offers for a room, never a lock, an alarm or a garage door.

## What it can never do

- **Locks, garage doors and alarms are out of reach.** No key, scope or assistant can lock, unlock, open, close, arm or disarm anything through Homeframe.
- **It cannot publish a board.** A board change from an assistant waits until a person publishes it.
- **Deleting needs the Delete scope**, which a new key does not have. A deleted board stays in Settings → Activity for 30 days, where you can put it back.
- **It is never you.** A connected assistant has what you ticked for it and nothing else. It does not get your admin rights, and it stops working if you stop being an admin.
- **Everything is written down.** Every change a key or an assistant makes is in the audit trail, and Settings → Activity says it in a sentence: which one, what it did.

## Do you need it?

Optional. With Home Assistant, its Homeframe integration does the same for your automations ([The Homeframe integration](homeframe-integration.md)). The full list of actions, with examples, is in the Automation API guide on the Homeframe website.
