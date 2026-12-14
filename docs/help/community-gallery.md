# Community gallery

The gallery is a shelf of boards, themes and custom tiles that other Homeframe households shared. Each one has a picture, says what it needs, and installs the same way as a file someone sends you: Homeframe checks all of it, shows you what it holds, and changes nothing until you say so.

## What it adds

- **Design → Gallery** in the admin: every entry with its picture, who made it, its license, the screens it suits and what it needs.
- **Try in the demo**: opens the in-browser demo on a matching screen, so you can see it before you install it.
- **Install**: a board becomes a template you can use for any room; a theme joins your themes; a custom tile joins your custom tiles (with **Custom tiles** switched on too). Nothing on a screen changes until you choose it.
- **Custom tiles, reviewed and signed**: a tile is code, so a Homeframe maintainer reads each one and signs it. Homeframe shows a tile only when that signature checks out, checks the file against it again before you see what the tile asks for, and installs only the exact file you reviewed. A signature means it was reviewed, not that it is safe: it still runs in the sandbox and gets only what you give it on a board.

## Do you need it?

Optional. Everything in the gallery is also a `.homeframe` file you can download from the Homeframe website and import under Design → Templates → Import a file.

## What it sends, and to whom

When you open the gallery, your Homeframe server reads one list from the Homeframe website on GitHub Pages, then the picture of each entry. When you install an entry, it downloads that one file and checks it against the list. Nothing is sent with these requests: no account, no name, no address of your home, nothing about your screens. GitHub sees that a computer at your internet address asked for the list, as with any web page.

Turn the feature off under Features and the server never asks.

## The rules every entry follows

- No personal data: no names of people, rooms, devices or places, no addresses, no photos of a real home.
- Pictures show the demo house only.
- A free license: CC0 (no conditions) or CC BY (credit the author); MIT, Apache 2.0 or CC0 for a custom tile.
- Every file passes the same checks your server makes on import before it is published.

## Sharing your own

Share a board or a theme (Design → Templates → Share…, or a custom theme's Share…) and choose **Export for the gallery**. The gallery's contributor guide on the Homeframe website says how to add a picture and send it in.

## Common problems

- **"Couldn't reach the gallery"**: the server has no internet connection, or GitHub Pages did not answer. Try again later; everything you already installed keeps working.
- **"This tile doesn't match what the gallery's maintainers signed"**: the file isn't the one that was reviewed. Nothing was opened or installed. Tell the project (see Security); don't install it from elsewhere.
- **A custom tile marked Withdrawn** (Design → Custom tiles): the gallery took it down. No screen runs it; boards show a plain card. Take it off its boards and remove it.
- **"This file doesn't match the gallery's list"**: the file changed after the list was made. Nothing was installed. Try again in a few minutes, when the website has finished updating.
