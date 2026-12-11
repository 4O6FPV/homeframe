# Arranging a board

Put a room's tiles in your own order, make some bigger or smaller, pin the ones that matter, hide the ones you never use, show a tile only when it is useful, like the porch camera after dark or the guest room's lights when guests are staying, and show a tile twice, like the front door camera small all day and large at night.

## Where

Boards → open a board → **Arrange tiles**. Which tiles a room has comes from the room itself (Rooms → the room → **Tiles & scenes**). Arrange mode only changes how they sit.

## What you can do

- **Reorder.** Drag a tile by its handle. With a keyboard, Tab to the handle, press Space to pick the tile up, move it with the arrow keys and press Space again to put it down (Escape puts it down where it is). Each tile also has **Move up** and **Move down** buttons, which a screen reader names with the tile.
- **Size.** S, M or L. Medium is the size every tile has today. On a wall the row stays one row: a small tile is half as wide as a medium one and a large tile twice as wide. On an upright tablet and a phone the tiles are two to a row and a large tile takes the whole row.
- **Pin.** A pinned tile leads on every screen, and on a person's phone it joins the Quick tiles even when it is a light, a camera or the thermostat.
- **Hide.** The tile stays on the board and keeps its settings, but no screen shows it.
- **Only show when…** Any of: between two times (22:00 to 06:00 runs through midnight), someone is home, someone is in this room (the room's presence sensors or a person's room from Where is everyone), and an entity's state, like `input_boolean.guests` is `on`. Every part you set must hold.

- **Duplicate.** Shows the tile a second time, right after the first. The copy starts with the same size, pin and rule, and from then on its size, pin, place and rule are its own: keep the front door camera small all day, and give its copy size L and "only show when" 21:00 to 06:00. A copy always shows what its tile shows, live, because it is the same tile drawn again. **Remove** (on a copy only) takes the copy away and leaves the tile as it was. A board can have up to 8 copies.

- **Arrange for.** One arrangement serves every screen unless you give phones, tablets or TVs their own. Choose **Phones**, **Tablets** or **TVs**, then **Arrange phones separately** (or tablets, or TVs): that shape starts from the arrangement all screens have now, and from then on its order, sizes, pins, hidden tiles, rules and copies are its own. See "One arrangement per shape" below.

The preview beside the list is the real board at the shape you choose: this screen, an upright tablet, a TV, a phone showing the wall board, or a person's phone face, at home or away. **Phone, person's away face** shows the sections a phone has while its person is out (the doors, the cameras first, the lights left on), so you can check them without leaving the house; it changes nothing about which face a real phone shows. The preview changes as you do, and a rule you just added decides on the house's live states right away, before you save. Save and publish as with any other change to the board; Undo and Redo (Ctrl+Z, Ctrl+Shift+Z) and the board's History work the same way.

**Restore to generated** puts the screens you are arranging back to the room's order and sizes, with no pins, hidden tiles, rules or copies. With **Arrange for** on All screens it resets the arrangement for all screens and leaves a phone's, tablet's or TV's own arrangement alone; on Phones, Tablets or TVs it resets only that shape, which keeps an arrangement of its own (the generated one) and does not go back to following all screens. When phones, tablets or TVs have their own arrangement, **Restore every screen** clears everything at once: every screen is back to generated and no shape has its own. **Duplicate board** makes an unpublished copy, arrangement and all, to try a variant or to give another screen.

## One arrangement per shape

A wall, a phone, a tablet and a TV are read differently: the camera that leads on the wall may be the last thing you want first on a phone. **Arrange for** lets one board keep a different arrangement for phones, for tablets, for TVs, or any of them.

- **All screens** is the board's arrangement. Every screen shows it, as before, until a shape has its own.
- **Phones**, **Tablets** and **TVs** show the arrangement for all screens until you press **Arrange phones separately** (or tablets, or TVs). The shape then starts as a copy of what all screens have now.
- From then on the shape's arrangement stands in place of the board's, whole. A change you make for all screens no longer reaches that shape, and a change for the shape reaches nothing else. A tile hidden for all screens can show on phones, and the other way round.
- **Remove the phones' arrangement** (or the tablets', or the TVs') puts that shape back on the arrangement for all screens. Undo brings it back.
- Choosing a shape also turns the preview to that shape, so you see what you are arranging.

Which screens count: a **phone** is the Homeframe app on a phone, a board whose screen size is a phone's, or any board opened in a phone's browser; a **tablet** is the Homeframe app on a tablet, or a board whose screen size is a tablet's; a **TV** is a board whose screen size is a TV's. Wall screens and e-ink displays always show the arrangement for all screens. Tablets show it too until you arrange them separately.

## How rules behave on the screens

- A tile shows as soon as its rule holds, and goes a minute after it stops holding, so a motion sensor that blinks off for a few seconds does not make the row jump. A time window opens and closes on the minute.
- While Home Assistant cannot say (a sensor unavailable while it restarts), the tile stays as it was. A rule whose entity does not exist shows its tile.
- A screen decides by its own clock. The e-ink displays decide the same way when the server draws their picture.

## How copies behave

- A copy and its tile are independent in everything Arrange mode sets. Hiding the tile does not hide its copy, so you can hide the original and keep only a copy with a rule.
- A board's own tiles come from its room and cannot be removed here, only hidden. If the room stops having a tile (Rooms → the room → **Tiles & scenes**), its copies go with it. Their settings are kept, and they come back if the tile does; Arrange mode lists them and can forget them.
- Copies belong to the arrangement they were made in: a copy made for phones shows on phones only.
- A copy counts as a tile: a wall's row holds six, so a copy can push the last tile off the row. On a phone, a copied camera is still listed once among the cameras.
- **Duplicate board** takes copies along, like the rest of the arrangement. A board shared as a file does not carry its arrangement, so it does not carry copies.

## Why it is not a free-form grid

Homeframe draws one board on very different screens: a 15-inch wall, an upright tablet, a TV across the room, a phone. Arranging sets the order and the weight of each tile, and every screen still fits the tiles to its glass. A free-form grid would look right on one screen and wrong on the rest.

## Common problems

- **A tile I arranged went back to normal after I changed the room's tiles**: arrangements follow a tile by what it is (its light, camera or speaker), not by its name. A tile that now points at a different device is a new tile. Settings for tiles a board no longer has are kept, in case the tile comes back; Arrange mode lists them and can forget them.
- **"Someone is in this room" is grayed out**: the board's room has no presence sensor. Add one under Rooms & people → Rooms, or set up [room presence](room-presence.md).
- **I changed the arrangement and my phone (or TV) did not follow**: that shape has its own arrangement. Choose it under **Arrange for** and change it there, or remove its arrangement to have it follow all screens again.
- **A rule never shows its tile**: check the entity's state in Home Assistant (Developer tools → States). The state is matched without regard to case, so `On` and `on` are the same.

More detail: [Boards](../BOARDS.md).
