# Arranging a board

Put a room's tiles in your own order, make some bigger or smaller, pin the ones that matter, hide the ones you never use, and show a tile only when it is useful, like the porch camera after dark or the guest room's lights when guests are staying.

## Where

Boards → open a board → **Arrange tiles**. Which tiles a room has comes from the room itself (Rooms → the room → **Tiles & scenes**). Arrange mode only changes how they sit.

## What you can do

- **Reorder.** Drag a tile by its handle. With a keyboard, Tab to the handle, press Space to pick the tile up, move it with the arrow keys and press Space again to put it down (Escape puts it down where it is). Each tile also has **Move up** and **Move down** buttons, which a screen reader names with the tile.
- **Size.** S, M or L. Medium is the size every tile has today. On a wall the row stays one row: a small tile is half as wide as a medium one and a large tile twice as wide. On an upright tablet and a phone the tiles are two to a row and a large tile takes the whole row.
- **Pin.** A pinned tile leads on every screen, and on a person's phone it joins the Quick tiles even when it is a light, a camera or the thermostat.
- **Hide.** The tile stays on the board and keeps its settings, but no screen shows it.
- **Only show when…** Any of: between two times (22:00 to 06:00 runs through midnight), someone is home, someone is in this room (the room's presence sensors or a person's room from Where is everyone), and an entity's state, like `input_boolean.guests` is `on`. Every part you set must hold.

The preview beside the list is the real board at the shape you choose: this screen, an upright tablet, a TV or a phone. It changes as you do. Save and publish as with any other change to the board; Undo and Redo (Ctrl+Z, Ctrl+Shift+Z) and the board's History work the same way.

**Restore to generated** puts the board back to the room's order and sizes, with no pins, hidden tiles or rules. **Duplicate board** makes an unpublished copy, arrangement and all, to try a variant or to give another screen.

## How rules behave on the screens

- A tile shows as soon as its rule holds, and goes a minute after it stops holding, so a motion sensor that blinks off for a few seconds does not make the row jump. A time window opens and closes on the minute.
- While Home Assistant cannot say (a sensor unavailable while it restarts), the tile stays as it was. A new rule whose entity a screen does not know yet shows its tile.
- A screen decides by its own clock. The e-ink displays decide the same way when the server draws their picture.

## Why it is not a free-form grid

Homeframe draws one board on very different screens: a 15-inch wall, an upright tablet, a TV across the room, a phone. Arranging sets the order and the weight of each tile, and every screen still fits the tiles to its glass. A free-form grid would look right on one screen and wrong on the rest.

## Common problems

- **A tile I arranged went back to normal after I changed the room's tiles**: arrangements follow a tile by what it is (its light, camera or speaker), not by its name. A tile that now points at a different device is a new tile. Settings for tiles a board no longer has are kept, in case the tile comes back; Arrange mode lists them and can forget them.
- **"Someone is in this room" is grayed out**: the board's room has no presence sensor. Add one under Rooms & people → Rooms, or set up [room presence](room-presence.md).
- **A rule never shows its tile**: check the entity's state in Home Assistant (Developer tools → States). The state is matched without regard to case, so `On` and `on` are the same.

More detail: [Boards](../BOARDS.md).
