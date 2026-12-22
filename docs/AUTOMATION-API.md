# Automation API, webhooks and AI assistants

Homeframe's screens can be driven from outside: by Home Assistant (the
[integration](HOME-ASSISTANT.md)), by anything that can send an HTTP request
(Node-RED, a script, another hub), by a webhook, and by an AI assistant that
speaks the Model Context Protocol (MCP). This page is the design and the
reference for all of them.

## Design

### One action layer

Every way in calls the same code: `backend/homeframe/automation/`. An
**action** is a name (`show_message`, `add_list_item`, `show_board`), a
**scope** it needs, a model that validates its input, and a handler that does
it through the code paths the screens already use (the house alert, the
display request, the TV hub, the to-do services, the cook timers). The layer
checks, in order:

1. the action exists and the key holds its scope;
2. the input is valid (the same Pydantic model whoever calls);
3. the hard safety rules (below);
4. it runs, and a write is written to the audit trail with the key, the way in
   (`integration`, `http`, `webhook`, `mcp`) and what it did.

The Home Assistant integration's endpoints (`/api/integration/v1/...`), the
HTTP API (`/api/automation/v1/...`), webhooks and the MCP server are four thin
front doors over that one layer. A rule added in the layer holds for all four.

### Keys and scopes

An **API key** is made in the admin (Settings → API and assistants), named for
where it is used, shown once and stored only as a digest, like the integration
tokens and the screens' device tokens. It is sent as
`Authorization: Bearer <key>`. Each key holds scopes:

| Scope | What it allows | Ticked for a new key |
| --- | --- | --- |
| `read` | Read screens, rooms, boards, lists, notes, timers and countdowns | Yes |
| `screens` | Messages, cameras, pages and boards on screens; alerts; announcements; the TVs' photo frame | Yes |
| `lists` | List items, notes, timers and countdowns: add, tick off, remove | Yes |
| `tv` | TV commands and music mode | No |
| `media` | Ask Seerr (Overseerr, Jellyseerr) for movies and shows; this starts downloads | No |
| `boards` | Read the tile catalog and propose changes to a board's tiles, a phone's or TV's layout of it, and a copy of it; a person publishes them | No |
| `rules` | Propose a new rule of the kinds that only show things; a person approves it | No |
| `delete` | Delete boards and lists (kept in Activity for 30 days and restorable) and countdowns | No |

A key can be renamed, have its scopes changed, and be revoked; the admin
shows when each key was last used. So can an assistant that signed in with
OAuth: its scopes change in place, and the token it already holds follows at
once (a scope taken away stops working on the next call, not at the next
refresh). Making, changing and revoking a key are audit-logged, as is every
key that is refused.

### Asking for more

Every key and connected assistant has three tools whatever its scopes, none
of which does anything by itself: `get_my_access` (its scopes, any it holds
for a while and until when, what it could ask for, its requests waiting),
`request_access` (scopes, a reason, and the hours it needs them) and
`withdraw_request`. A refusal for a missing scope names `request_access`.

Over MCP, a `tools/call` for a tool the token's scopes do not cover is answered
`403` with `WWW-Authenticate: Bearer error="insufficient_scope", scope="<held
and needed scopes>", resource_metadata="…"` (the authorization spec's step-up)
and a JSON-RPC error whose `data` is `{"error": "insufficient_scope", "scope":
"…"}`. A client that signs in again with that `scope` reaches the consent page
with only the new scopes offered; approving adds them to the same assistant
(new tokens, the old ones stop), and `request_access` works as before. A
proposed rule may carry `presence` (`persons_home`, `persons_away`: person
entities, as a board's presence rules say them); it is saved as the rule's
conditions.

A request waits in the admin, under Settings → API and assistants and in
Household → Inbox, as **Assistants are asking**. An admin approves what was
asked or less, never more (the server refuses an approval naming a scope
that was not asked for), for an hour, four, a day, a week or the hours the
assistant asked for, or until taken back; or turns it down. A scope given for
a while ends by itself. **Take back** on a scope (a chip on the key's or the
assistant's row) ends it at once, for good or for a while; revoking the key
or disconnecting the assistant ends everything, its waiting requests too.

Nothing an assistant holds reaches the routes that decide
(`/api/automation/requests`, `/api/automation/access`,
`PATCH /api/automation/assistants/{id}`): they are for an admin's own session.
`service_buttons` (Home Assistant's integration only) can never be asked for.
One access request per assistant (a new one replaces it), five requests of
any kind waiting, ten requests in ten minutes. In the trail: `access.approve`,
`access.take_back`, `assistant.change`, `assistant_request.rule`,
`assistant_request.board_copy` and `assistant_request.deny`, each said in a
sentence in Settings → Activity.

### Rules and board copies are proposals too

- **A rule** (`propose_rule`, the `rules` scope): a rule as the rules editor
  saves it, with a reason. Only the kinds that show things: a message, an
  alert, a note, the morning brief, waking the screens, switching a board or
  page, the screensaver. Never `call_service`, a button, a widget of its own,
  or a camera rule. An admin's approval saves it (checked again then) and
  the engine runs it at once; it is then an ordinary rule under Rules.
- **A copy of a board** (`propose_board_copy`, the `boards` scope): an
  approval makes the copy, unpublished, as Boards → Duplicate does. The
  assistant can then propose changes to the copy's tiles like any board's.

The Home Assistant integration's token is the same kind of record with a fixed
set of scopes: `read`, `screens`, `lists`, `tv`, `media`, and one only it holds,
`service_buttons` (an alert's buttons that call a Home Assistant service).

### Webhooks

A key can have a **webhook**: a URL with a long random id in it,
`/api/automation/v1/hooks/<id>`, for senders that can only call a URL. The
URL is shown once and stored as a digest. It can carry an **HMAC secret**: then
every call must be signed (below), and an unsigned or stale call is refused. A
webhook runs the same actions with the same scopes as its key.

### MCP

A built-in MCP server at `/api/mcp` (the Streamable HTTP transport, JSON
answers, no session state), authenticated by the same API keys. Its tools are
the actions; its resources are the screens, rooms, boards and lists. A key
sees only the tools its scopes allow. It is **off by default**: the feature
*AI assistants* (`ai_assistants` in `backend/homeframe/features/registry.yaml`)
is never switched on by an upgrade or by the setup guide, only by a person in
Features. While it is off, `/api/mcp` answers 403 and says where to switch it
on.

### Signing in with OAuth

An assistant does not need a pasted key: an MCP client that follows MCP's
authorization (revision 2026-07-28: OAuth 2.1 with PKCE) signs in by itself.
Homeframe is the protected resource (the MCP server) and its own
authorization server. The code is `backend/homeframe/automation/oauth.py`
(the rules), `api/oauth.py` (the endpoints and the consent page) and
`storage/oauth_grants.py` (what is kept).

- **Finding it.** `/api/mcp` without a valid credential answers 401 with
  `WWW-Authenticate: Bearer resource_metadata="…", scope="read screens lists"`.
  The metadata (RFC 9728) names this server as the authorization server, whose
  own metadata (RFC 8414) names the endpoints.
- **Who the client is.** Client ID Metadata Documents, the revision's
  preferred way: the client's id is an https URL where it publishes its name
  and redirect addresses. Homeframe fetches it only for a signed-in admin,
  only over https, only from public addresses (the name is resolved once and
  the request sent to the checked address), at most 32 KiB in 5 seconds, never
  following a redirect, and keeps it for an hour (or what its `Cache-Control`
  says, between a minute and a day). Dynamic Client Registration (RFC 7591,
  deprecated by the revision) is kept for clients that predate the documents:
  it is rate-limited per address and stores nothing, because the client id it
  answers is the registration itself, signed by this server. Such an id does
  not expire: registering is open to anybody, so an expiry would stop nobody
  and would break an honest client that kept its id; what a client may do is
  decided by a person at consent, every time.
- **Consent.** The authorization endpoint needs the admin's ordinary signed-in
  session (password, single sign-on or a sign-in proxy, whatever the house
  uses); anybody else is sent to sign in first, and a signed-in non-admin is
  refused. The page names the client, where it was published, the host the
  browser is sent back to, the admin approving, and the scopes, in the words
  the key form uses. What a new key gets is ticked; TVs, media requests, board
  proposals and Delete are there but unticked, whatever the client asked for.
  The admin can rename the assistant. The page has no script, may not be
  framed, and its form carries a one-time value made for that admin and that
  request. Before consent the browser is never sent to the client: a
  malformed request (no PKCE, another response type, another resource) is
  said on a Homeframe page, so a registered address cannot be used as a
  redirector. The browser leaves for the client only by Connect or Cancel.
  A request made before signing in is parked for ten minutes under a cookie,
  not in the address.
- **Limits.** Per address: 20 registrations in ten minutes, 30 authorization
  requests a minute from somebody not signed in (and 8 parked requests, an
  address only ever pushing out its own), 20 refused token requests a minute.
  None of them refuses a signed-in admin's consent page, a valid code or a
  valid refresh token. Behind a reverse proxy, name it under *Reverse proxy
  address*, or every visitor is one address. Host names in a client id or a
  redirect address are ASCII only (`xn--` for an international name).
- **Tokens.** Authorization code with PKCE S256 only: no implicit flow, no
  password grant, no client secrets. A code lives 60 seconds and works once;
  a second use ends the grant the first one made. An access token (`hfo_…`)
  lives an hour. A refresh token (`hfr_…`) is replaced every time it is used
  and lapses after 90 unused days; a used one presented again ends the grant
  and Activity says so. Only SHA-256 digests are stored, as for keys. A token
  is bound to the client, to the exact redirect address, and to the MCP
  server's address it was issued at (RFC 8707): it is refused at any other
  address and by the HTTP API and webhooks.
- **Redirect addresses.** https, or http on `localhost`, `127.0.0.1` or
  `[::1]` (a native app's own listener), registered beforehand and compared
  exactly; a loopback address may use any port. Nothing is ever sent to an
  address that did not match.
- **Who it acts as.** Its own entry, like a key: the scopes the admin ticked,
  the same limits, and the audit trail under its name. It never holds the
  approving admin's rights. It is ended, for good, when that account is
  deleted or stops being an admin (making the person an admin again brings
  nothing back) and when it is disconnected under Settings → API and
  assistants; it does not work while AI assistants are switched off. It is
  also ended when the approver signs out everywhere, and when the sign-in
  provider ends the session it was approved in, or signs the approver out
  ([OIDC-SIGN-IN.md](OIDC-SIGN-IN.md#ai-assistants-go-with-the-session)). It
  is not ended by the approver changing their password.
- **This server's address.** The issuer and every address in the metadata come
  from *Names this server answers to*, not from a Host header: a public name is
  used only when it is on that list, and always as https; a LAN address or a
  local name is used as the request reached it. All of it answers 404 while
  AI assistants are off.

### Board changes are proposals

A key never changes a board. With the `boards` scope (not ticked for a new
key) it can **propose** a change to a board's tiles: add one, remove one, move
or resize one, or bind one to something else. The proposal is kept beside the
board, in a collection of its own (`dashboard_proposals`): neither the
published copy the screens show nor the draft a person is editing is touched.

- **One open proposal per board.** It holds the board's tiles and their
  arrangement as the assistant would like them, with which key asked, the way
  it came in, the client's name for itself and the reasons it gave. A further
  call adds to it. If a person has changed the board's draft since, the next
  call starts over from the draft.
- **Checked as the admin's own edits are.** The changed board goes through the
  board model and the same validation as Publish. What was already wrong with
  the board does not block a proposal; a proposal that adds a problem (an
  entity Home Assistant does not have) is refused, in words.
- **Only what the admin itself offers.** A tile comes from the room's
  candidates (Rooms → Window), read with `get_tile_catalog`. A lock, an alarm
  panel or a garage door is never in the catalog and never accepted.
- **A person publishes.** The board editor says "An assistant proposed
  changes", with what would change on the screens and why. **Review** puts the
  proposal in the board's draft, where it is edited and previewed like any
  draft; **Publish** publishes it through the board's own publish, so it is a
  version to roll back to like any other; **Discard** drops it. A publish that
  carried the proposal closes it. No action, scope or key publishes.
- **Limits.** Six tiles on a board (the room window's own limit), a reason of
  at most 200 characters, 30 proposal calls per key in ten minutes, on top of
  the per-key write limit.
- **In the trail.** Each proposal call is `automation.propose_tile_*` under
  the key, a person's publish of one is `dashboard.proposal.publish` and a
  discard `dashboard.proposal.discard`; Settings → Activity says each in a
  sentence.

The arrangement a proposal changes is the board's own, unless the call names
a screen shape: `propose_tile_move` and `propose_tile_copy` take `shape`
(`phone`, `tablet` or `tv`) and then change that shape's own layout, begun from
the board's when the shape had none. `propose_tile_copy` shows a tile a second
time (the same tile in another place or size). `get_board_layout` lists each
shape's own layout under `shapes`, and the editor's note says what changes on
phones, tablets or TVs. A tile comes off a board on every shape at once; on
one shape only, it is hidden there.

### Safety

- **Locks, garage doors and alarms are never controllable through this layer.**
  No action calls a Home Assistant service except the to-do list services on a
  `todo.` entity. An alert's buttons (Home Assistant's own integration only)
  are dropped, and the call says so, when they name a `lock`,
  `alarm_control_panel` or `cover` service or entity, or anything with
  "garage" in it. A script can do anything, and Homeframe cannot see inside
  one: a script that opens the garage is the house's own responsibility.
- **Every write is audit-logged** (`automation.<action>` in the trail, under
  `apikey:<id>`), and refusals too. Settings → Activity says each one in a
  sentence for API keys and assistants.
- **Deleting needs `delete`**, which no new key holds unless somebody ticks it.
  A deleted board or list goes to the trash and is restored from Activity.
- Keys are rate limited per key (the screens' service-call limiter), and a
  flood of wrong keys from one address is slowed to 429 without filling the
  trail.

### Defaults chosen by the project lead (not yet confirmed by the maintainer)

Sensible defaults the build follows; each can be revisited.

1. An alert button from Home Assistant that names a lock, an alarm panel, any
   cover (blinds included) or anything "garage" is dropped. (No button in the
   house's own configuration is affected.)
2. Home Assistant's integration calls are in the audit trail but not said in
   Settings → Activity.
3. Making an API key is the opt-in for the HTTP API and webhooks; only MCP has
   a feature switch.
4. A new key holds `read`, `screens` and `lists`; `tv` and `delete` are
   unticked; removing a list item needs only `lists`.
5. `show_board` is temporary: until the screen's rules move it, it reconnects,
   or its `seconds` pass. It never changes a screen's own board.
6. The admin's tab is named "API and assistants".

### Not in this version

- **More of a board from an assistant.** An assistant can propose changes to
  a board's tiles and its phone, tablet and TV layouts, and a copy of it
  (above). The board's other settings (its theme, its idle screen, "only show
  when" rules, its scenes) stay in the admin.
- **More of OAuth.** No token revocation endpoint for clients (an admin
  disconnects an assistant), no private-use redirect schemes (`myapp://`),
  and no browser-only MCP clients on another origin (the MCP server refuses a
  foreign `Origin`).

## Reference

The examples use `homeframe.local:8080` for Homeframe's address and keep the
key in a shell variable:

```bash
HF=http://homeframe.local:8080
KEY=hfm_...   # Settings → API and assistants → New key
```

Every answer is JSON. A refusal is an HTTP status with `{"detail": "..."}` in
words: 401 (no key, or a wrong one), 403 (the key lacks the scope; it says
which), 404 (no such action, board, list), 409 (it cannot be done now: a board
still in use), 422 (the input; it says which field), 429 (too many: wait a
minute).

### Who am I, and what may I do

```bash
curl -s -H "Authorization: Bearer $KEY" $HF/api/automation/v1/info
curl -s -H "Authorization: Bearer $KEY" $HF/api/automation/v1/actions   # with each input's JSON schema
```

### Reads (scope `read`)

| GET `/api/automation/v1/...` | Action | Answers |
| --- | --- | --- |
| `screens` | `get_screens` | every wall, tablet and TV (`tv:<id>`), its room, online, and the rooms |
| `rooms` | `get_rooms` | the rooms and the screens in each |
| `boards` | `get_boards` | every board, its pages, the screens and rooms that show it |
| `boards/{board}` | `get_board` | one board (id or name): its pages and each tile's type and subject |
| `boards/{board}/layout` | `get_board_layout` | one board's tiles in the order its screens show them: each tile's key, kind, label, what it is bound to, size, pinned, hidden; and the proposal waiting on it |
| `lists` | `get_lists` | every list, Homeframe's own and Home Assistant's to-do lists, with open counts |
| `lists/{list}` | `get_list` | one list's items (id like `todo.shopping`, or its name); a task's `due`, `priority` (`high`, `medium`, `low`) and `parent` (its parent task's `uid`) only when its list has them |
| `notes` | `get_notes` | the notes up now |
| `timers` | `get_timers` | the timers |
| `countdowns` | `get_countdowns` | the countdowns, and the ones showing now |

```bash
curl -s -H "Authorization: Bearer $KEY" $HF/api/automation/v1/screens
curl -s -H "Authorization: Bearer $KEY" "$HF/api/automation/v1/lists/Shopping"
```

### Actions

`POST /api/automation/v1/actions/<action>` with the input as a JSON body. Rooms
and screens narrow where something shows; neither means every screen. A TV's
screen id is `tv:<id>` (see `screens`).

| Action | Scope | Input |
| --- | --- | --- |
| `show_message` | screens | `message`, `title`, `seconds` (5–3600, 60), `rooms`, `screens` |
| `show_camera` | screens | `camera`, `title`, `seconds`, `rooms`, `screens` |
| `show_page` | screens | `page` (a board's page; on TVs `home`, `weather`, `morning`, `night`, `cameras`), `rooms`, `screens` |
| `clear_screens` | screens | `rooms`, `screens` |
| `display` | screens | `what` (`camera`, `message`, `page`, `clear`) and the fields above: Home Assistant's `homeframe.display` |
| `show_board` | screens | `board` (id or name), `page`, `screens` or `rooms` (`["all"]`: every wall and tablet), `seconds` (0: stay) |
| `next_photo` | screens | `rooms`, `screens` (Frames, resting walls and tablets in photo mode, the TVs' photo frame; the answer names any screen that is offline or not showing photos) |
| `alert` | screens | `key`, `title`, `message`, `severity` (`info`, `warn`, `alert`, `critical`), `kind`, `rooms`, `camera`, `seconds` (0: until cleared), `clear` |
| `clear_alert` | screens | `key` |
| `announce` | screens | `message`, `title`, `seconds` (10–600), `rooms`, `chime` |
| `notify_person` | screens | `person` (a name or `person.*`) or `room`, `message`, `urgent`, `hours`: a message for a person, routed to the screen nearest them ([MESSAGES.md](MESSAGES.md)); the key's name is who it is from |
| `frame` | screens | `screen` (a Frame's id), `action` (`next`, `previous`, `pause`, `resume` or `album`), `album` (with `album`: an album id, empty for its screensaver's photos): a Frame's controls ([help/frames.md](help/frames.md)) |
| `add_list_item` | lists | `list` (id or name), `item` |
| `complete_list_item` | lists | `list`, `item` (its words or uid), `done` (true) |
| `remove_list_item` | lists | `list`, `item` |
| `add_note` | lists | `text`, `rooms`, `hours` (24; 0 until removed) |
| `remove_note` | lists | `id` |
| `start_timer` | lists | `minutes` or `seconds`, `label` |
| `cancel_timer` | lists | `id` |
| `add_countdown` | lists | `title`, `date` (YYYY-MM-DD), `yearly`, `show_days`, `emoji` |
| `remove_countdown` | delete | `id` |
| `delete_list` | delete | `list` (Homeframe's own lists only; restorable from Activity for 30 days) |
| `delete_board` | delete | `board` (refused while anything uses it; restorable from Activity) |
| `get_tile_catalog` | boards | `board`, `room` (empty: the board's own): the kinds of tile, the sizes, the limit, and the tiles the room offers, each with its key. A read |
| `propose_tile_add` | boards | `board`, `tile` (a key from the catalog), `room`, `label`, `position` (1 first), `size` (`s`, `m`, `l`), `reason` |
| `propose_tile_remove` | boards | `board`, `tile` (its key from `get_board_layout`, or its label), `reason` |
| `propose_tile_move` | boards | `board`, `tile`, any of `position`, `size` (`s`, `m`, `l`, `auto`), `pinned`, `hidden`, and `reason` |
| `propose_tile_rebind` | boards | `board`, `tile`, `to` (a catalog key of the same kind), `room`, `label`, `reason` |
| `withdraw_board_proposal` | boards | `board`: takes back the proposal waiting on it |
| `tv_command` | tv | `command` (`go_home`, `show_weather`, `show_morning`, `show_night`, `show_calendar`, `show_lists` (`data.list`: which list), `show_cameras`, `show_camera`, `start_screensaver`, `next_wallpaper`, `open_app`, `search`, `play_plex`), `data`, `rooms`, `screens` |
| `music_volume` | tv | `direction` (`up`, `down`), `scope` (`home`, `room`), `room`, `step` (1–10, 3) |
| `music_transport` | tv | `action` (`next`, `previous`) |
| `request_media` | media | `title` (as said: "Dune Part Two", "the Up series", "the new season of Severance"), `type` (`movie`, `show`), `year`, `seasons` (`all`, `latest` or numbers), `person` (who asks, when known), `satellite` (the voice satellite that heard it: an `assist_satellite` entity or device id): requests one clear match in Seerr ([help/overseerr.md](help/overseerr.md)) |

`request_media` always answers with a sentence to say (`speech`) and an
`outcome`: `requested`, `in_plex`, `already_requested`, `ambiguous` (nothing was
requested; `candidates` lists the two or three best with `title`, `year`, `kind`
and `description`, so an assistant can ask and call again with the `year` or
`type`), `not_found`, `not_permitted` (a Kid or Guest `person`, or a `satellite` in a
room with a Kid or Guest screen: nothing is searched or requested), `not_configured` or `unavailable`. The words are read for
hints: "series", "show", "documentary", "animated", "movie", a year, "the new
season of", "season 2 of", and an actor ("the one with Keanu Reeves"). When the
first search fits none of them it searches again in other words ("Up series",
"Up collection"). A title is requested only when it fits every hint and clearly
leads the next one; otherwise the answer is a question. Each call is in the
audit trail with its outcome.

The `propose_tile_*` actions change nothing on a screen: each answers with the
proposal as it now stands (`changes` against what the screens show, and the
proposed `tiles`), which waits in the admin's board editor for a person
("Board changes are proposals", above).

```bash
# A message on the kitchen's screens for two minutes
curl -s -X POST -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \
  -d '{"message": "Dinner in 5 minutes", "rooms": ["kitchen"], "seconds": 120}' \
  $HF/api/automation/v1/actions/show_message

# The party board on every screen in the living room, back to normal after an hour
curl -s -X POST -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \
  -d '{"board": "Party", "rooms": ["living_room"], "seconds": 3600}' \
  $HF/api/automation/v1/actions/show_board

# Milk on the shopping list, then ticked off
curl -s -X POST -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \
  -d '{"list": "Shopping", "item": "Milk"}' $HF/api/automation/v1/actions/add_list_item
curl -s -X POST -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \
  -d '{"list": "Shopping", "item": "Milk"}' $HF/api/automation/v1/actions/complete_list_item

# A 10-minute timer on every screen
curl -s -X POST -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \
  -d '{"minutes": 10, "label": "Pasta"}' $HF/api/automation/v1/actions/start_timer

# An alert until it is cleared, then cleared
curl -s -X POST -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \
  -d '{"key": "washer", "title": "The washer is done", "severity": "info"}' \
  $HF/api/automation/v1/actions/alert
curl -s -X POST -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \
  -d '{"key": "washer"}' $HF/api/automation/v1/actions/clear_alert

# The TVs' photo frame moves on
curl -s -X POST -H "Authorization: Bearer $KEY" $HF/api/automation/v1/actions/next_photo
```

An alert's `actions` (buttons that call a Home Assistant service) are for Home
Assistant's integration only; an API key that sends them is refused.

### Webhooks

A key's webhook URL is shown once, when it is made (Settings → API and
assistants). Either name the action in the URL and send its input, or send
both in the body:

```bash
HOOK=$HF/api/automation/v1/hooks/<webhook id>
curl -s -X POST -H "Content-Type: application/json" -d '{"message": "Doorbell"}' $HOOK/show_message
curl -s -X POST -H "Content-Type: application/json" \
  -d '{"action": "add_note", "data": {"text": "Package at the door", "hours": 4}}' $HOOK
```

A signed webhook needs two headers: the time in Unix seconds, and an HMAC-SHA256
of the time, a dot and the raw body, keyed with the secret:

```bash
SECRET=hfs_...   # shown once with the webhook
BODY='{"message": "Doorbell"}'
TS=$(date +%s)
SIG=$(printf '%s.%s' "$TS" "$BODY" | openssl dgst -sha256 -hmac "$SECRET" | sed 's/^.* //')
curl -s -X POST -H "Content-Type: application/json" \
  -H "X-Homeframe-Timestamp: $TS" -H "X-Homeframe-Signature: sha256=$SIG" \
  -d "$BODY" $HOOK/show_message
```

A call more than five minutes off the server's clock, or one already received,
is refused (401).

### MCP

Turn on Features → AI assistants and give the assistant the server
`$HF/api/mcp`. A client that supports MCP's authorization signs in by itself
(above): it opens Homeframe in a browser, an admin approves, and it appears
under Settings → API and assistants. For example, in Claude Code:

```bash
claude mcp add --transport http homeframe $HF/api/mcp
```

Or make a key and send it as a header:

```bash
claude mcp add --transport http homeframe $HF/api/mcp --header "Authorization: Bearer $KEY"
```

The OAuth endpoints, for a client's author:

| | |
| --- | --- |
| `GET /.well-known/oauth-protected-resource` (also with `/api/mcp` appended) | The resource (`$HF/api/mcp`) and its authorization server (RFC 9728) |
| `GET /.well-known/oauth-authorization-server` | The endpoints below, `S256`, `client_id_metadata_document_supported` (RFC 8414) |
| `POST /api/oauth/register` | Dynamic registration: `{"client_name", "redirect_uris"}` → `client_id` (RFC 7591) |
| `GET /api/oauth/authorize` | `response_type=code`, `client_id`, `redirect_uri`, `code_challenge`, `code_challenge_method=S256`, `state`, `scope`, `resource` |
| `POST /api/oauth/token` | `grant_type=authorization_code` (`code`, `client_id`, `code_verifier`, `redirect_uri`, `resource`) or `refresh_token` (`refresh_token`, `client_id`) |

The answer to the browser carries `code`, `state` and `iss` (RFC 9207).

The protocol versions spoken are 2025-11-25, 2025-06-18 and 2025-03-26.
Tools: every action above that the key's scopes allow (except `display`, whose
four kinds are tools of their own), each with its input schema and the hints
an assistant reads (`readOnlyHint`, `destructiveHint`, `idempotentHint`).
With the `boards` scope an assistant reads `get_board_layout` and
`get_tile_catalog`, then proposes with `propose_tile_add`,
`propose_tile_remove`, `propose_tile_move` and `propose_tile_rebind`; the
server's instructions tell it that a proposal waits for a person.
Resources: `homeframe://screens`, `homeframe://rooms`, `homeframe://boards`,
`homeframe://lists`, and each board and list (`homeframe://boards/{board}`,
`homeframe://lists/{list}`).

```bash
curl -s -X POST -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc": "2.0", "id": 1, "method": "tools/list"}' $HF/api/mcp
```

### Home Assistant's integration

`/api/integration/v1/{alert,display,announce,note,notify_person,tv_command,music_volume,music_transport,frame,request_media}`
are the actions `alert`, `display`, `announce`, `add_note`, `notify_person`,
`tv_command`, `music_volume`, `music_transport`, `frame` and `request_media` with the integration's token
([HOME-ASSISTANT.md](HOME-ASSISTANT.md)). Their answers are unchanged; they are
now also in the audit trail (`via: integration`), and an alert's buttons that
would touch a lock, a garage door or an alarm are dropped (the answer lists them
in `dropped_buttons`).

The integration's scoped voice agent for Kid and Guest tablets (#68,
[PERMISSIONS.md](PERMISSIONS.md#voice)) has three routes of its own, with the
same token: `voice/report` (how it routed each tablet's satellite; with
`{"query": true}` only which tablets need it), `voice/check` (`intent`,
`targets`, `text`, and which satellite: `panel`, `esphome`, `satellite`,
`device`, `person`; answers `allow`, `scoped`, `profile` and, when refused,
`speech`) and `voice/queue_song` (`song`: one song to the end of the room's
queue, answering `speech`).

`voice/message` is a message by voice (#70, [MESSAGES.md](MESSAGES.md#by-voice)):
the words as said (`text`: "tell Sam dinner's ready"), or already taken apart
(`to`: a person, a room or `everyone`, and `message`), with `deliver`,
`sender`, `urgent`, `hours`, `silent`, `dry_run`, and where it was said
(`panel`, `esphome`, `satellite`, `device`, `area`, and `person` for the
speaker). It answers `handled` (false: not a message, leave it to the
assistant), `ok`, `speech` to say, and what was sent: `to` (names), `ids`,
`message`, `deliver`, `sender`. A dry run checks everything and sends nothing.

`voice/action` is a household action by voice (#131,
[HOME-ASSISTANT.md](HOME-ASSISTANT.md#household-actions-by-voice)), what the
integration's `HomeframeShowCamera`, `HomeframeShowOnScreen`,
`HomeframeClearScreen`, `HomeframeAddToList` and `HomeframeWhatsOn` intents
call. `action` is `show_camera` (`camera`, `screen`, `seconds`), `show`
(`what`: `calendar`, `photos`, `brief`, or on a TV `weather` or `cameras`;
`screen`), `clear` (`screen`), `add_to_list` (`item`, `list`) or `whats_on`
(`who`: a person or a room), with the words as said (`text`) and where it was
said (`panel`, `esphome`, `satellite`, `device`, `area`, `person`, and `scoped`
when it came through the scoped agent). Homeframe finds the camera, the
screens, the list or the person by name, holds a Kid or Guest screen's voice to
its profile, and answers `handled` (false: a list that is not Homeframe's),
`ok`, `speech` to say and, when refused, `why`. A camera and a list item run as
the `show_camera` and `add_list_item` actions and are in the trail as those;
`show` is `voice.show`.
