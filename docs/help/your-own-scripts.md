# Your own Home Assistant scripts

Some things are each household's own: what "Goodnight" does, how a finished cooking timer is announced, what happens when an alarm rings. For these, Homeframe can call a script you wrote instead of its built-in behaviour.

## Do you need it?

No. Every hook is empty on a new install, and empty means Homeframe's own behaviour.

## What to set up, and where

Write the script in Home Assistant (Settings → Automations & scenes → Scripts; [script docs](https://www.home-assistant.io/docs/scripts/)). Then in Homeframe: Settings → Connections → Home Assistant → **Your own scripts**, and pick it for a hook.

The hooks:

| Hook | Your script gets | Without it |
|---|---|---|
| TV buttons | `room`, `action` | The built-in buttons |
| TV music: add or remove a speaker | `action`, `leader`, `speaker` | Home Assistant's join and unjoin |
| TV music: move it here | `source`, `target` | Music Assistant's queue transfer |
| TV sleep timer | `room`, `minutes` | Homeframe turns the TV off |
| TV search: Plex results | `query`, `id` | No Plex results |
| TV posters: watched, hide | `rating_key`, `action` | No such menu items |
| Alert dismissed | `key`, `clear` | Home Assistant hears the event only |
| Cooking timer done | `recipe`, `step`, `message` | The screens chime |
| Alarm ringing, dismissed, wake routine | the alarm | Homeframe's own effects |

## Common problems

- **A button does nothing**: with the TV buttons hook set, every button goes to your script, including scenes. Check the script's trace in Home Assistant.
