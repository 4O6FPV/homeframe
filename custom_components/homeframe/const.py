"""Constants for the Homeframe integration."""

from __future__ import annotations

from datetime import timedelta
from typing import Final

DOMAIN: Final = "homeframe"

CONF_TOKEN: Final = "token"  # noqa: S105 - the config key, not a credential

# How often the screens are polled for their devices and the online sensors.
SCAN_INTERVAL: Final = timedelta(seconds=30)

# The version of Homeframe's integration API this integration speaks.
API_PATH: Final = "/api/integration/v1"

# The kinds of screen Homeframe reports, as a device model.
KIND_MODEL: Final = {
    "wall": "Wall screen",
    "tablet": "Tablet",
    "tv": "TV",
    "frame": "Frame",
}

SERVICE_ALERT: Final = "alert"
SERVICE_CLEAR_ALERT: Final = "clear_alert"
SERVICE_SHOW_CAMERA: Final = "show_camera"
SERVICE_DISPLAY: Final = "display"
SERVICE_ANNOUNCE: Final = "announce"
SERVICE_NOTE: Final = "note"
SERVICE_NOTIFY_PERSON: Final = "notify_person"
SERVICE_TV_COMMAND: Final = "tv_command"
SERVICE_REQUEST_MEDIA: Final = "request_media"

# The voice intent `homeframe.request_media` answers (sentences/en/homeframe_media.yaml).
INTENT_REQUEST_MEDIA: Final = "HomeframeRequestMedia"
# "Tell Sam dinner's ready" (sentences/en/homeframe_messages.yaml, #70).
INTENT_SEND_MESSAGE: Final = "HomeframeSendMessage"
# Household actions by voice (sentences/en/homeframe_actions.yaml, #131): any
# voice setup reaches them, Assist's sentences or an AI agent's tools.
INTENT_SHOW_CAMERA: Final = "HomeframeShowCamera"
INTENT_SHOW_ON_SCREEN: Final = "HomeframeShowOnScreen"
INTENT_ADD_TO_LIST: Final = "HomeframeAddToList"
INTENT_WHATS_ON: Final = "HomeframeWhatsOn"
# "Take it off the TV", "close that" (#241).
INTENT_CLEAR_SCREEN: Final = "HomeframeClearScreen"
# "Let Sam use the TV for an hour": a grown-up's voice gives a kid or a guest
# something non-sensitive for a while (#239).
INTENT_GRANT_ACCESS: Final = "HomeframeGrantAccess"
# What `HomeframeShowOnScreen` can put on a screen (the camera wall on a TV
# only, the shopping list on a wall screen or tablet only, #241).
SCREEN_VIEWS: Final = ["calendar", "photos", "brief", "weather", "cameras", "shopping"]

ATTR_CONFIG_ENTRY_ID: Final = "config_entry_id"
ATTR_KEY: Final = "key"
ATTR_TITLE: Final = "title"
ATTR_MESSAGE: Final = "message"
ATTR_SEVERITY: Final = "severity"
ATTR_KIND: Final = "kind"
ATTR_ROOMS: Final = "rooms"
ATTR_SCREENS: Final = "screens"
ATTR_CAMERA: Final = "camera"
ATTR_SECONDS: Final = "seconds"
ATTR_ACTIONS: Final = "actions"
ATTR_NOTIFY: Final = "notify"
ATTR_WHAT: Final = "what"
ATTR_PAGE: Final = "page"
ATTR_CHIME: Final = "chime"
ATTR_TEXT: Final = "text"
ATTR_HOURS: Final = "hours"
ATTR_DELIVER: Final = "deliver"
ATTR_SILENT: Final = "silent"
ATTR_COMMAND: Final = "command"
ATTR_DATA: Final = "data"
ATTR_PERSON: Final = "person"
ATTR_ROOM: Final = "room"
ATTR_SATELLITE: Final = "satellite"
ATTR_SENDER: Final = "sender"
ATTR_DRY_RUN: Final = "dry_run"
# `person: everyone` in notify_person: everyone at home (a voice message, #70).
EVERYONE: Final = "everyone"
ATTR_URGENT: Final = "urgent"
ATTR_TYPE: Final = "type"
ATTR_YEAR: Final = "year"
ATTR_SEASONS: Final = "seasons"
MEDIA_TYPES: Final = ["movie", "show"]

SEVERITIES: Final = ["info", "warn", "alert", "critical"]
DISPLAY_KINDS: Final = ["camera", "message", "page", "clear"]
# The TV app's commands Homeframe forwards (backend api/integration.py TV_COMMANDS).
TV_COMMANDS: Final = [
    "go_home",
    "show_weather",
    "show_morning",
    "show_night",
    "show_calendar",
    "show_lists",
    "show_cameras",
    "show_camera",
    "start_screensaver",
    "next_wallpaper",
    "open_app",
    "search",
    "play_plex",
]

# Events Homeframe fires on Home Assistant's bus over its own connection.
# A TV's activity changed (tv, room, state, app, title, ...; server = the
# server's unique id): the TV's Activity sensor follows it at once.
EVENT_TV_ACTIVITY: Final = "homeframe_tv_activity"
# An alert was dismissed on a screen (key, by): its phone notifications go.
EVENT_ALERT_DISMISSED: Final = "homeframe_alert_dismissed"
# A message for a person or a room was seen on a screen (id, to, screen).
EVENT_MESSAGE_SEEN: Final = "homeframe_message_seen"
# What a TV's Activity sensor can say.
TV_ACTIVITY_STATES: Final = ["home", "screensaver", "playing", "paused", "idle"]
