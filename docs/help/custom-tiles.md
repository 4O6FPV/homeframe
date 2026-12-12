# Custom tiles

A custom tile is a tile someone else wrote: a small file you add to Homeframe and place on a board. Use one for something Homeframe has no tile for, such as one big number or a switch drawn your way.

It is other people's code, so Homeframe keeps it in a sandbox. A custom tile:

- sees only the things you choose for it, and nothing else of your home;
- can do only what you tick, and nothing at all unless you tick something;
- can never switch a lock, a garage door, a gate, a door or the alarm, and can never run a script or a scene;
- cannot reach the internet or anything on your network, and cannot see the rest of the screen, your account or the admin;
- is stopped and replaced with a plain card if it gets stuck, floods or misbehaves.

A tile's code never touches the screen's page. It runs on the side, describes its card (text, a few controls, built-in icons), and Homeframe draws it. That is why it cannot reach the internet or the rest of your network, and cannot freeze the screen.

What a tile can still do: show something misleading on its own card, use what you ticked at any time, and trouble the screen it is on (keep its processor busy, or use memory until the browser closes the board, after which Homeframe keeps that tile off the screen for an hour). So read what a tile asks for, and tick only what you would hand its author. The details are in the [threat model](../CUSTOM-TILES.md#threat-model).

Custom tiles are off until you switch them on, and they are in beta.

## Do you need it?

Optional. Every board works without one.

## Add a tile

1. Open **Features** and switch on **Custom tiles**.
2. Open **Design → Custom tiles** and choose **Add a tile from a file…**. Pick the `.hftile` file.
3. Read what it asks for. Each line says what kind of thing it reads and what it wants to do. If its author published a fingerprint, compare it with the one shown.
4. Choose **Add this tile**. This gives it nothing yet.

## Put it on a board

1. Open **Boards**, open a board, and choose **Arrange tiles**.
2. Under **Custom tiles**, choose **Add a custom tile** and pick the tile.
3. For each thing it asks for, choose one of yours.
4. Tick what it may do. Leave a box unticked and the tile can only read.
5. Choose **Add to this board**, then save and publish.

The tile is now in the list with the board's other tiles. Move it, size it, pin it, hide it or give it a rule like any other.

## Before you tick a box

- A tile draws its own card. It can show a wrong number or a misleading message. The name above it is yours; everything under it is the tile's.
- A tile can use what you gave it at any time. If you let it turn the heater on, it can.
- Give it the least it needs. A tile that only shows a temperature needs no boxes ticked.

## Where custom tiles show

On wall screens, tablets and a board opened in a browser. On a slower screen, a board made for a TV, or an older browser, the tile shows a plain card that says "Not shown on this screen". They are not shown on the phone view, Homeframe for TV, the basic view or e-ink displays.

## A newer version

Homeframe never updates a tile by itself. Add the newer file under **Design → Custom tiles**; your boards keep the version you approved. On the board, under **Custom tiles**, choose **Review and use version…**, check what it asks for, and tick what it may do again.

## If a tile stops

The screen shows "This tile stopped working" in its place, and **Design → Custom tiles** lists it under **Stopped on a screen** with the reason. A tile that stopped answering stays off that screen for an hour. Take it off the board, or remove it, if it keeps happening.

## Remove a tile

Take it off every board first (Arrange tiles → Custom tiles → **Take off the board**), then choose **Remove** under **Design → Custom tiles**.

## Writing your own

The developer guide, the full design and the threat model are in [Custom tiles](../CUSTOM-TILES.md). Two examples are in `examples/custom-tiles`.
