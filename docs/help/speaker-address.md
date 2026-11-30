# An address speakers can reach

When Homeframe plays a sound on a speaker (an alarm, an intercom message, the voice search chime), the speaker fetches the sound from Homeframe itself. Speakers cannot use names like `homeframe.local`, or HTTPS certificates they do not trust, so they need the server's plain local IP address.

## Do you need it?

For alarms that ring on speakers, intercom messages on voice speakers, and Homeframe's own listen chime.

## What to set up, and where

1. Give the server a fixed IP address on your router (a DHCP reservation).
2. In Homeframe: Settings → Network → **Names this server answers to**, and add that IP address.

## How Homeframe finds it

Homeframe uses the first plain IP address in that list.

## Common problems

- **The alarm rings on the screen but not the speaker**, or **"No address a speaker can fetch from"**: add the IP address as above.
