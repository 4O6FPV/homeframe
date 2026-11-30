# Travel time and leave-by

How long a drive takes now, on a commute tile, and "leave by 8:10" in the morning brief.

## Do you need it?

Optional, for commuters.

## What to install, and where

In Home Assistant: [Waze Travel Time](https://www.home-assistant.io/integrations/waze_travel_time/) (free) or [Google Maps Travel Time](https://www.home-assistant.io/integrations/google_travel_time/) (needs a Google API key). Make one sensor per route, from home to work. Then pick it on a commute tile, and under People → the person's brief.

## How Homeframe finds it

A sensor from either integration.

## Common problems

- **"Not configured"** on the tile: pick the sensor.
- **No leave-by line**: the person's first event has no place, or their travel-time sensor is not picked.
