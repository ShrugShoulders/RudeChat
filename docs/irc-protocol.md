# IRC protocol handling

This page covers how `RudeChatClient` speaks IRC: connecting, registering, negotiating capabilities, parsing server limits, and reacting to each command and numeric. For the Qt side see [pyqt.md](pyqt.md). For how a chat line travels through the app, see [message-flow.md](message-flow.md). For slash commands the user types, see [commands.md](commands.md).

All code lives in [`rude_client.py`](../src/rudechat4/rude_client.py) unless noted. Line numbers are from the tree at the time of writing and will drift.

## Parsing and framing

The client reads bytes, splits them into lines, and hands each line to `irctokens.tokenise` (from the `irctokens` package). A token object gives `.command`, `.params`, `.source` and `.hostmask` (with `.nickname`). Message tags are parsed by `irctokens` but the client never reads them.

Two details are easy to miss:

- Lines end at `\n`, and a `\r` before it is dropped, so a server, bridge or bouncer that sends a bare `\n` works as well as CRLF. A buffer of over 65536 characters with no line break is dropped, in both the welcome loop and the main loop.
- Each `read(4096)` chunk goes through one incremental UTF-8 decoder per connection (`decode_received`, reset by `cap_reset`), so a character cut by the end of a read is completed by the next one. Bytes that are not UTF-8 are read as Windows-1252, which older clients send. DCC chat lines are read the same way. Both [`handle_incoming_message`](../src/rudechat4/Client/client_dispatch.py) and [`_await_welcome_message`](../src/rudechat4/Client/client_registration.py) use it.

Outgoing lines are built as f-strings in [`send_message`](../src/rudechat4/Client/client_sending.py).

Before tokenising, the receive loop strips `\x1b[?25h`, `\x1b[?7h`, `\x06` and `\a` from the text. If the server's `use_irc_colors` setting is off, it also removes IRC colour codes (`\x03` plus digits) with a regex.

## Server config keys

`read_config` ([client_settings.py](../src/rudechat4/Client/client_settings.py)) reads a server's settings. These keys decide the connection behaviour described below. For the full list and defaults, see [data-files.md](data-files.md).

| Key | Effect on the protocol |
| --- | --- |
| `server`, `port`, `ssl_enabled`, `ignore_cert` | Where and how the socket opens |
| `nickname` | Sent in `NICK` and `USER` (unless ZNC is on) |
| `sasl_enabled`, `sasl_username`, `sasl_password`, `sasl_mechanism`, `sasl_cert`, `sasl_key`, `sasl_ecdsa_key` | SASL login. The certificate is presented in the TLS handshake |
| `use_nickserv_auth`, `nickserv_password` | `PRIVMSG NickServ :IDENTIFY ...` after the MOTD |
| `server_password` | `PASS` line for a server or bouncer that needs one |
| `znc_connection`, `znc_user`, `znc_password` | `PASS` line, ZNC login name, and ZNC playback handling |
| `use_auto_join`, `auto_join_channels` | Whether `JOIN` runs after registration |
| `auto_rejoin`, `auto_join_invite` | Rejoin after `KICK`, join on `INVITE` |
| `auto_whois` | `WHOIS` on first DM from a nick, and background `WHOIS` of away users |
| `send_ctcp_response` | Master switch for CTCP handling (see below) |

## Connection and registration

[`RudeGui.create_tasks`](../src/rudechat4/GUI/gui_servers.py) starts a connection. It sets `is_connected`, awaits `connect()`, then starts the long-running tasks (keep-alive, receive loop and others). Because `connect()` is awaited first, registration finishes inside `_await_welcome_message` before the normal receive loop exists.

```
connect()
 ├─ connect_to_server()      open socket (TLS if ssl_enabled); send PASS if set
 ├─ send_initial_commands()  CAP LS 302, NICK, USER
 └─ wait_for_welcome()       -> _await_welcome_message()  (registration loop)
        reads lines, runs CAP / SASL / NickServ / ZNC logic,
        stops when it decides the session is ready
then create_tasks starts handle_incoming_message (steady-state loop) and the rest
```

### Opening the socket

`connect_to_server` ([client_connection.py](../src/rudechat4/Client/client_connection.py)) uses `asyncio.open_connection` inside `wait_for` with a 256 second timeout.

- TLS off: plain TCP.
- TLS on and `ignore_cert` falsy: default SSL context with hostname checking and `CERT_REQUIRED`.
- TLS on and `ignore_cert` truthy: `check_hostname = False`, `CERT_NONE`.
- TLS on and `cert_fingerprint` set: `open_trusted` connects with `CERT_NONE`, then compares the SHA-256 of the certificate the server showed (`Util/cert_pin.py`) with the setting. A mismatch closes the socket and raises `CertificateRejected`, which `reconnect` does not retry. This wins over `ignore_cert`.
- TLS on, no pin, and the normal check fails with `SSLCertVerificationError`: `trust_or_refuse` fetches the fingerprint with a second `CERT_NONE` connection, asks through `gui.ask_trust_certificate` (a non-modal box that returns a future), and on Trust saves the fingerprint to the server's settings and connects through `open_trusted`, so the certificate checked is the one shown.

Check the `ignore_cert` read. `read_config` uses `config.get(...)`, which returns a string. The string `"False"` is truthy in Python, so the `if not self.ignore_cert` branch is skipped and the `elif self.ignore_cert` branch runs. With the shipped `libera.rudeserver`, which contains `ignore_cert = False`, I expect certificate checks to be off. I read this from the code and did not run it against a server. `getboolean` would fix it.

Only `asyncio.TimeoutError` is caught here. Other connection errors (refused, DNS failure) propagate to the caller.

The client sends `PASS` straight after the socket opens, before any `CAP` line. A password with a space, or one that starts with `:`, goes as `PASS :<password>`, so the server reads all of it. With `znc_connection` on it sends `znc_password`, or `<znc_user>[@<znc_client_id>][/<znc_network>]:<znc_password>` when `znc_network` or `znc_client_id` is set (ZNC splits at the first `:`, then the last `/`, then the last `@`). Otherwise it sends `server_password` if that is set, and nothing if it's blank.

### First lines

`send_initial_commands` ([client_connection.py](../src/rudechat4/Client/client_connection.py)) sends, in order:

1. `CAP LS 302`
2. `NICK <nickname>` and `USER <nickname> 0 * :<nickname>`, or the same with `znc_user` when ZNC is on.

`PASS`, when there is a password, goes before these. Without TLS (and with `sts` not disabled) `PASS`, `NICK` and `USER` wait after `CAP LS` (`release_registration`): until the capability list has arrived with no `sts` upgrade, the server answers 421 or 451 (no `CAP` command), or 10 seconds pass.

The client does not send `CAP END` itself at this point. `CAP END` comes later from the `CAP` and SASL handlers.

### The registration loop

`_await_welcome_message` is a long `match tokens.command` block with its own state flags: `received_001`, `motd_received`, `sasl_authenticated`, `logged_in` (set by numeric 900), `nickserv_sent`, `znc_connected`, plus counters for 366 and topic replies. It reuses the `prtcl_*` handlers from the steady-state loop for most commands. Three things set it apart:

- It reads with `await self.reader.read(4096)` and no timeout. The 60 second `MAX_WAIT_TIME` and the 0.30 second ZNC quiet period are only checked after a read returns, so a silent server can leave it waiting.
- If no `001` has arrived when the 60 second `MAX_WAIT_TIME` passes, it raises `ConnectionError`. `connect` fails, so `create_tasks` and `reconnect` don't set `is_connected` and don't start the loops. Once `001` has arrived, hitting the cap still joins anyway.
- A blank or malformed line (`tokenise` raises `IndexError` or `ValueError`) is logged and skipped, as in the main receive loop. `ERROR`, `432`, `464` and `465` end registration at once with a `ConnectionError` that names the reason (erroneous nickname, wrong server password, banned, or the server's own `ERROR` text).
- On `001` it adopts the nickname the server welcomed you with (`params[0]`), in case the server cut it to NICKLEN or changed it, then enables the Upload File menu action (it asks for confirmation before the chosen file is sent to the paste service, naming the file, its size and the host, and warning for names like `.rudeserver` or `id_rsa`) and sets the input placeholder to "Type here...".
- Its exit conditions depend on the login mode (next sections).

When the loop decides registration is done it usually sends a bare `AWAY` (to clear any away state left by a previous session or by ZNC), clears the chat view and shows the startup art. Exceptions are noted per mode.

### Plain registration (no SASL, NickServ or ZNC)

On `376` (end of MOTD), if `use_auto_join` is on, the client calls `automatic_join` (a `JOIN` per channel, 0.1 s apart), sends `AWAY` and returns. If `use_auto_join` is off it returns with no `AWAY`.

Numerics `433` (nick in use), `436` (nick collision) and `437` (nickname temporarily unavailable) during registration call `handle_nickname_conflict`, as does `432` for a fallback nickname. It tries each of `fallback_nicknames` first. After those it adds a random number from 1 to 99 to the original nickname (never to a nickname it already changed), trims the name so the result fits `NICKLEN`, sends `NICK`, and updates `self.nickname`. If the server shows a shorter nick than the one sent, it cut it, and that length becomes the limit. The same nickname is never sent twice in a row. After 10 tries the connect fails with a message. A new registration (`send_initial_commands`) starts again from the original nickname if the last one was made this way.

### SASL

Set `sasl_enabled` to turn it on. The sequence:

1. On `CAP LS`, the client collects every capability. A multi-line list (`CAP * LS * :...`) is read to its last line. The `sasl=` value, if there is one, gives the mechanisms the server accepts. `CAP NEW` and numeric 908 update that list. Then the client sends `CAP REQ :sasl` along with the other capability requests.
2. On `CAP ACK` containing `sasl`, `sasl_start` builds the list of mechanisms to try (`rude_sasl.build_candidates`) from `sasl_mechanism`, the server's list, and whether a password and a loaded client certificate exist. It sends `AUTHENTICATE <mechanism>` for the first one.
3. Each `AUTHENTICATE` line from the server goes to a `ChallengeReader`, which joins 400 character pieces and decodes them. A complete challenge goes to the mechanism's `respond`, and the answer is sent back in pieces of at most 400 characters, with a closing `+` when needed (`rude_sasl.encode_authenticate`). `prtcl_AUTHENTICATE` does this.
4. PLAIN answers with the base64 of `username\0username\0password`. EXTERNAL answers with `+`. SCRAM does three steps (client first, client final, then an empty answer to the server's signature) and checks the server's signature. Any local error sends `AUTHENTICATE *` and stops SASL.
5. On `903`, `prtcl_903` logs "SASL authentication successful with <mechanism>." to `RudeChat4.log` and sends `CAP END`. `907` counts as success. `900` sets `logged_in`. Joining happens when `903`, `900`, `005` and the MOTD have all been seen, or at `376` if `903` already arrived.
6. On `904`, `905` or `906`, `sasl_try_next` starts the next mechanism if the server hadn't started the exchange yet, or if the failed mechanism used no password (EXTERNAL). Otherwise SASL ends, the client prints the failure and sends `CAP END`. If no mechanism can be started at all, `sasl_give_up` sends `CAP END` and the welcome loop treats SASL as finished.

If the server answers `CAP NAK` for `sasl`, the client sets `sasl_enabled` to false and sends `CAP END`.

The mechanisms are PLAIN, EXTERNAL, ECDSA-NIST256P-CHALLENGE, SCRAM-SHA-1, SCRAM-SHA-256 and SCRAM-SHA-512 (no channel binding). ECDSA-NIST256P-CHALLENGE sends the account name, receives a 32 byte challenge and returns the DER ECDSA signature of those bytes used as the digest. `AUTHENTICATE` payloads, the `PASS` line and the key in a `JOIN` line are replaced with `<hidden>` in the debug log.

### NickServ

With `use_nickserv_auth` on and SASL and ZNC off, the client waits for `376`, then sends `PRIVMSG NickServ :IDENTIFY <nickname> <password>` and sets `nickserv_sent`. The string ends with its own `\r\n` and `send_message` adds another, so the server receives an extra empty line, which it ignores.

It joins channels when numeric `900` arrives. Two other paths also complete registration:

- A `NOTICE` from NickServ whose text contains "invalid password" makes `prtcl_NOTICE` return `True`. The loop then joins anyway (if `use_auto_join` is on), sends `AWAY` and returns.
- Numeric `042` sends a second form of the identify command (`IDENTIFY <password>` without the nickname) and joins. I couldn't tell from the code which networks send `042`.

If the network never sends `900`, the loop waits until the 60 second cap, and only checks that after more data arrives.

### ZNC

ZNC mode changes three things: the login lines (above), how the client treats joins during registration, and how it handles replayed history.

- `JOIN` lines for your own nick go to `join_znc_channel` ([client_registration.py](../src/rudechat4/Client/client_registration.py)). It adds the channel to `joined_channels` and `channel_messages` without sending a `JOIN`. The bouncer already joined for you. `JOIN` lines from other nicks go to `prtcl_JOIN`.
- When `use_auto_join` is off, the client buffers `PRIVMSG` tokens (`PRIVMSGTOKENS`), topics (`332`, `333`, `TOPIC`) and names (`353`, `366`) instead of handling them at once. `reset_timer` stamps the time of the last such line. Once more than 0.30 seconds pass with no new stamp (checked at the next line), the client replays the buffered topics and names, then runs `process_PRIVMSG_tokens`, and returns.
- `process_PRIVMSG_tokens` calls `prtcl_PRIVMSG(..., znc_privmsg=True)` for each buffered message, which saves and highlights without displaying (see [message-flow.md](message-flow.md)). It then sends `CAP REQ` for `away-notify`, `account-notify` and `extended-join`, sends `AWAY`, waits 0.8 s, and clears the chat view.
- The "Syncing with ZNC" banner prints once, after the MOTD arrives.
- `use_auto_join` has no effect. Topics, name lists and `PRIVMSG` lines are held until the stream is quiet for 0.3 s (or 60 s pass), however many channels there are, then applied. No `JOIN` is sent.
- Numeric `464` raises `ZncLoginRefused`. The connect fails with advice on what to check, and `reconnect` stops instead of retrying.

During registration in ZNC mode, ZNC may send a `NICK` from the nick the client logged in with (`znc_user`) to its real network nickname. The first such line, once per registration, goes to `change_nickname(..., is_from_token=True)` with the new nick. I couldn't confirm ZNC's exact behaviour from the code, so this follows ZNC's documented habit of telling the client its network nick. Any other `NICK` line, including another user's change, goes to `prtcl_NICK` like it does after registration.

After registration, `handle_znc_status_message` ([client_messages.py](../src/rudechat4/Client/client_messages.py)) handles `*status` messages. A message containing "disconnected" resets the `away_notify`, `extended_join` and `account_notify` flags to false. This lets the CAP `NEW` handler request them again when the bouncer reconnects upstream.

`znc_status_line` ([client_znc.py](../src/rudechat4/Client/client_znc.py)) also reads every `*status` line and notice. It warns when ZNC has no such network, no networks or no IRC connection, notes the network ZNC picked for a login that named none, and collects the `ListNetworks` table for `/znc import`. `znc_poll_loop` sends `ListNetworks` and `ListChans` to `*status` once a minute. `znc_poll_line` reads the answer without showing it and sets `znc_on_irc` (this network's "On IRC" column) and `detached_channels` (rows whose Status is `Detached`), which the server tree draws. `znc_detected` runs when `CAP LS` lists a `znc.in/` capability on a server that has `znc_connection` off.

## Capabilities

`prtcl_CAP` ([client_capabilities.py](../src/rudechat4/Client/client_capabilities.py)) handles `CAP`. The client always requests `away-notify`, `account-notify` and `extended-join`, and `sasl` when it is enabled. It also requests the extra capabilities below, but only when the server lists them in `CAP LS` or `CAP NEW`. The client records every listed capability in `server_caps` and every acknowledged one in `enabled_caps`. Both are cleared for each connection by `cap_reset`. The server settings `request_capabilities` adds names to the extras, and `disabled_capabilities` stops any capability except `sasl` from being requested.

| Capability | Requested | Flag | Behaviour change |
| --- | --- | --- | --- |
| `away-notify` | Always | `self.away_notify` | The server sends `AWAY` lines for users who share a channel. `prtcl_AWAY` updates `away_users_dict`, sets `who_user_data[nick]['status']` and highlights away users. The handler runs whether or not the flag is set. The flag only gates the CAP `NEW` re-request. |
| `account-notify` | Always | `self.account_notify` | The server sends `ACCOUNT` lines. `prtcl_ACCOUNT` updates `account_cache`. The flag also makes `send_who` use WHOX (below). |
| `extended-join` | Always | `self.extended_join` | `JOIN` carries the account name as a second parameter. `prtcl_JOIN` caches it. |
| `sasl` | Only if `sasl_enabled` | none (uses `sasl_enabled`) | Starts the SASL exchange above. |
| `server-time` | If listed | `enabled_caps` | Messages carry a `time` tag. `message_time` uses it for the timestamp of channel messages, private messages and actions, so bouncer playback shows the real time. Without the tag it uses the local clock. |
| `multi-prefix` | If listed | `enabled_caps` | A `353` entry carries every status symbol (`@+nick`). `prtcl_353` keeps the first, which is the highest, so the user list looks the same as without it. |
| `userhost-in-names` | If listed | `enabled_caps` | A `353` entry ends in `!user@host`. `prtcl_353` keeps the nick for the user list and stores `user@host` in `user_hostmasks`. `prtcl_JOIN`, `prtcl_PRIVMSG` and `CHGHOST` fill it too, so it also works on servers without this capability. |
| `chghost` | If listed | `enabled_caps` | `prtcl_CHGHOST` updates `username` and `host` in `who_user_data` and writes a line to the log. |
| `setname` | If listed | `enabled_caps` | `prtcl_SETNAME` updates the real name in `who_user_data` and writes a line to the log. |
| `account-tag` | If listed | `enabled_caps` | `read_account_tag` runs on every line and caches the `account` tag of a user's message, so the account is known without WHOX. A line with no tag changes nothing, because servers also send untagged lines. |
| `invite-notify` | If listed | `enabled_caps` | An `INVITE` for someone else in a channel you are in is shown in that channel as `X has invited Y to #chan`. `prtcl_INVITE` only joins or reports an invite whose target is your own nickname. |
| `message-tags` | If listed | `enabled_caps` | Lets the server send tags other than the ones asked for by name, and `TAGMSG`. `note_msgid` keeps the `msgid` tag of the last message in each channel or chat in `last_msgid` (by folded name), ready for `chathistory` and replies. Client tags are sent: `+draft/reply`, `+draft/react`, `+draft/unreact` and `+typing`, each only when `CLIENTTAGDENY` allows it (see [Replies, reactions and typing](#replies-reactions-and-typing)). |
| `echo-message` | If listed | `enabled_caps` | The server sends our own `PRIVMSG` back. While it is on, `local_echo()` is false and the places that send a line (`send_message_chunks`, `/me`, `/msg`, `/query`, `/mock`, `/mac`, `/broadcast`, `/cowsay`, `/fortune` and the pop-out `/me` and `/mac`) draw nothing themselves. `prtcl_PRIVMSG` sends a line from our own nick to `handle_echoed_privmsg`, and `show_own_message` shows, stores and logs it, in the pop-out if there is one. A private message goes in the tab of the other person. An echo does not highlight the tab or count as a mention. CTCP requests we sent, and any line to services or a `*` ZNC module (where a password is typed), are not drawn. An echoed `NOTICE` is ignored, because `/notice` already says it was sent. DCC chat lines are not IRC, so the sender still draws them. |
| `batch` | If listed | `enabled_caps` | `prtcl_BATCH` keeps each open batch in `batches` (reference, type, parameters, parent, and the nicks seen per channel). The table holds at most 64 batches and drops one after 5 minutes, and `cap_reset` clears it. Lines in a batch are handled at once, as if untagged, so nothing is delayed. A `JOIN` or `QUIT` in a `netsplit` or `netjoin` batch (also when nested in another batch) still updates the user lists, but is not shown on its own. When the batch closes, each channel gets one line such as `Netsplit a.net ⇄ b.net: 12 users left #x: u0, u1, u2, u3, u4 and 7 more`. The `show_join_part_quit_nick` setting turns that line off as well. Other batch types are only tracked. |
| `znc.in/self-message` | If listed | `enabled_caps` | ZNC also sends what our other clients send. `is_own_line` sends a `PRIVMSG` from our nick to `show_own_message`, so a private message lands in the other person's tab. A line from our nick to our nick is left as an ordinary one. |
| `znc.in/playback` | If listed (ZNC's `playback` module) | `enabled_caps` | ZNC stops replaying its buffers by itself. After registration, `request_playback` sends `PRIVMSG *playback :Play * <since>`, where `<since>` is just after the newest `time` tag in the saved history (`0` the first time). The time is kept in `<server_name>_playback.txt`, written with the history. |

| `labeled-response` | If listed | `enabled_caps` | See [Labeled responses](#labeled-responses). |
| `chathistory` (or `draft/chathistory`) | If listed, with `batch` and `server-time` | `enabled_caps` | See [Chat history](#chat-history). Only one of the two names is requested. |
| `sts` | Never requested | `server_caps` | It is a policy and not a capability. See [Strict transport security](#strict-transport-security). |
| `draft/read-marker` | If listed | `enabled_caps` | `MARKREAD`. The server sends each channel's marker on join, and a private chat's is asked for once per connection. A marker at or past the newest line we hold takes the tab's unread highlight off. Every 3 seconds `send_read_markers` sends the time of the newest server-stamped line of each tab in the active window, if it moved on. Scrolling is not looked at: a tab on screen counts as read. |
| `draft/message-redaction` | If listed | `enabled_caps` | `REDACT`. See [Deleting messages](#deleting-messages). |

### Labeled responses

With `labeled-response` on, `send_user_message` adds a `label=rc<hex>` tag to each line the user sends (`PRIVMSG`, `JOIN`, `WHOIS` and so on). `Labels` (in [rude_ircv3.py](../src/rudechat4/Client/rude_ircv3.py)) keeps the command and its target, never the text, for up to 120 seconds and 256 labels. A reply that carries the label, or a `BATCH` with the label, finishes it. An `ACK` with a label means the server did it and has nothing to say. When an error or `FAIL` comes back for a label, the message ends with the command that caused it, such as `(in reply to JOIN #secret)`. A line that holds a secret (`OPER`, `NS IDENTIFY` and similar) is labeled too, but only its verb is kept, because `hide_secrets` blanks the rest first.

### Strict transport security

`sts` in `CAP LS` is a policy. On a plaintext connection, a `port=` value makes the client close the connection and connect again with TLS on that port, and say so in the chat (`StsUpgrade`, once). On a TLS connection with a verified or pinned certificate (`ssl_enabled`, and either no `ignore_cert` or a `cert_fingerprint`), a `duration=` value is saved in `sts.json` under `G_CONFIG_DIR`. While a policy stands, `sts_apply` connects with TLS on the saved port even when the settings say plaintext. `duration=0` removes the policy. A policy is never saved over an unverified connection. On a plaintext connection the server password is not sent until the capability list shows no upgrade (see [First lines](#first-lines)); a server that takes more than 10 seconds to send that list gets it anyway.

### Chat history

With `chathistory` (or `draft/chathistory`), `batch` and `server-time`, the client asks for history in these cases:

- On joining a channel (`schedule_history`): `CHATHISTORY LATEST <channel> * <n>`, or `AFTER <channel> timestamp=<newest line seen>` when a time is known for the channel (`<server>_chathistory.json`). A full page asks for the next one, up to 5 pages. `n` is `chathistory_limit`, capped by the server's `CHATHISTORY` token.
- After registration (`request_history_targets`): `CHATHISTORY TARGETS` for the time since the newest line seen. Each private chat in the answer (`chathistory-targets` batch) gets `LATEST` or `AFTER` in the same way.
- On `/scrollback` and `/chathistory`.

A server that lists `MSGREFTYPES` without `timestamp` only gets `LATEST`. The lines come back in a `chathistory` batch. `collect_history_line` keeps them in the batch, and when it closes `apply_history` drops lines already seen (by `msgid`), lines from ignored users and unknown CTCP, shows them under a heading, and stores them in the tab. `BEFORE` lines go in front of what the tab holds and redraw it. History lines never beep, notify or count as a mention. `LATEST` and `AFTER` lines are also written to the chat log with their own time. A `FAIL CHATHISTORY` ends the wait for that request. Event playback (joins, parts) and `draft/channel-context` are not implemented.

### Deleting messages

`/delete [reason]` asks to delete your last message in the tab, `/deletefrom <nick> [reason]` the last one from someone else, and the right-click menu on a chat line any message. The server decides whether you may; a refusal is shown as a `FAIL`. A `REDACT` that arrives, live or inside a history batch, replaces the stored line with `(message deleted by <nick>: reason)`, drops it from `/mentions`, and redraws the tab (a pop-out gets a note instead). A `msgid` not seen this session is ignored, so a line saved by an earlier session stays. Chat log files keep the original and gain a line saying it was deleted. Replies and reactions already on screen keep their preview of it. `/delete` needs `echo-message`, which is how your own `msgid` is learned.

### Replies, reactions and typing

These are client tags and need `message-tags`. `client_tag_ok` also checks `CLIENTTAGDENY`.

- **Replies.** `+draft/reply=<msgid>` goes on the `PRIVMSG`. A reply is started with `/reply <text>` (the last message from someone else in the tab) or with the right-click menu on a chat line (the line is matched back to a stored message by nick and text). The first line sent in that tab carries the tag. The entry area says `Replying to ...` until then. A received reply is drawn as `(↪ nick: first words…)` before the text. The client keeps the last 300 messages with a `msgid` per tab for these lookups.
- **Reactions.** `/react <emoji> [nick]`, or React in the right-click menu, sends `TAGMSG <target>` with `+draft/react=<emoji>` and `+draft/reply=<msgid>`. `/unreact` sends `+draft/unreact`. A reaction is shown as one line in the tab, such as `* bob reacted 👍 to me: hello`, and is stored with the tab.
- **Typing.** `TypingSender` watches the entry box: `+typing=active` at most every 3 seconds while you type, `paused` after about 5 seconds without a change, `done` when the box is cleared, and nothing for text that starts with a single `/`. Sending a message ends it. Others' notices go on `TypingBoard`, which expires `active` after 6 seconds and `paused` after 30, and the entry area says `bob is typing…`. `send_typing` and `show_typing` turn each side off. Nothing is sent to services, `*` modules or info tabs.

### MONITOR

`MONITOR` is not a capability. It is listed in ISUPPORT (`MONITOR=100`, or empty for no stated limit). When it is there, `monitor_start` (called from the end of registration, and again on each reconnect) sends `MONITOR + nick,nick` for the friends in the watch list, in lines of at most 400 bytes. `/watch +nick` and `/watch -nick` send `MONITOR + ` and `MONITOR - ` as well. Friends beyond the server's limit are named in a message, and a `734` reply does the same if the server refuses some.

The server answers with `730` (online) and `731` (offline). A friend coming online is shown as `nick is online` with a desktop notification. A friend going offline is shown as `nick is offline` only if they had been online, so connecting does not list every friend who is away. Online state is cleared at the start of each connection. Before this, a friend counted as online only when seen joining a channel, so one with no channel in common was never noticed.

A ZNC connection does not use MONITOR, since ZNC passes the ISUPPORT token on but not the command. The join and quit notices still work there.

Notes from the code:

- The first three capabilities and `sasl` are requested on the last `CAP LS` line without checking what the server listed. A `*` continuation line only adds to `server_caps`. The extras are requested only when listed.
- An `ACK` that holds only extra capabilities sends nothing more. After any other `ACK`, if SASL is off, the client sends `CAP END`. Three separate `ACK` lines mean up to three `CAP END` lines. I expect servers to ignore the extras, but I haven't tested that.
- On `NAK`, the matching flag is set to false and a notice is printed. A `NAK` for `sasl` also turns `sasl_enabled` off.
- On `CAP NEW` the client records the capabilities and requests any extras that are now listed. When `znc_connection` is on, it also re-requests the main ones (1 s apart) and sends `CAP END`.
- On `CAP DEL` the client forgets the capability. It also clears the `away_notify`, `account_notify` or `extended_join` flag when that one is deleted.
- The client doesn't request `cap-notify`. `server-time` is requested, so the time of a line is the server's when it gives one, and the local receive time when it doesn't.
- `account_cache` is filled in three places (`ACCOUNT`, `JOIN` with extended-join, and WHOX `354`) but I found nothing that reads it besides the friend notices in `prtcl_ACCOUNT`. Under `extended-join` an account of `*` (not logged in) is cached as the string `*`.
- The `CAP ACK` handler runs with `tokens.params[2]` as the capability list. That matches the usual `CAP <nick> ACK :<caps>` layout. A server that sends `ACK` with a different parameter count would hit the `except` branch and log "Error1".

## ISUPPORT (005)

`prtcl_005` ([client_events.py](../src/rudechat4/Client/client_events.py)) runs only during registration. In the steady-state loop, `005` is `pass`, so a later `005` (some servers send one after a feature change) is ignored.

Each call first writes defaults, then overwrites them from the tokens it recognises:

| Token | Stored in | Default | Parsing |
| --- | --- | --- | --- |
| `PREFIX=(ov)@+` | `mode_to_symbol` (dict mode to symbol) | `{'o': '@', 'v': '+'}` | Splits on `)` and zips modes with symbols |
| `CHANTYPES=#&` | `chantypes` (list of characters) | `['#', '&']` | `list(value)` |
| `NICKLEN=` | `nicknamelen` | 16 | `int` |
| `CHANLIMIT=#&:10` | `chan_limit` | 250 | Splits on `:` and keeps the number only if there are exactly two parts |
| `CHANNELLEN=` | `channellen` | 50 | `int` |
| `TOPICLEN=` | `topiclen` | 390 | `int` |
| `CHANMODES=A,B,C,D` | `chanmodes` | see below | Needs exactly four comma-separated groups |
| `CASEMAPPING=` | `casemapping` | `rfc1459` | Lower-cased. `casefold` and `is_direct_message` use it, so `Nick[` and `nick{` match on an rfc1459 server. |
| `STATUSMSG=@+` | `statusmsg` | empty | `prtcl_PRIVMSG` strips these symbols from a target such as `@#channel`, so a message to a channel's operators lands in that channel |

Every token, with or without a value, is also kept in `isupport` (name to value). A token that starts with `-` removes the entry. Nothing reads `WHOX`, `MONITOR`, `TARGMAX`, `MODES`, `MAXLIST`, `EXCEPTS`, `INVEX` or `UTF8ONLY` yet.

`chanmodes` maps type names to lists of mode letters. The code's names don't follow the ISUPPORT A/B/C/D labels, so here is the mapping:

| Key in `chanmodes` | ISUPPORT group | Meaning |
| --- | --- | --- |
| `list` | A | List modes such as bans |
| `parameter` | B | Always take a parameter |
| `setting` | C | Take a parameter only when set |
| `no_parameter` | D | Never take a parameter |

After parsing, `get_mode_lists` fills `mode_values` from `mode_to_symbol`. `mode_values` (the prefix symbols, such as `@+`) is used all over the file to strip prefixes from nicknames.

Things to know:

- Any other token is ignored. That includes `NETWORK`, `MODES`, `TARGMAX`, `STATUSMSG`, `CASEMAPPING` and `WHOX`. The client doesn't check for `WHOX`. It picks WHOX syntax based on `account_notify` alone.
- The last parameter (the "are supported by this server" text) is dropped with `params[:-1]`. The first parameter, your nick, is passed through the token checks and matches nothing.
- Because the defaults are rewritten at the top of every call, a server that splits ISUPPORT over several `005` lines (common, since each line holds about 13 tokens) resets earlier values whenever a later line lacks that token. For example, a `PREFIX` seen on line one would be replaced with the default on line two.
- `chanmodes` is not set in `__init__`. Until the first `005`, `set_mode` would raise `AttributeError` on it, and `prtcl_MODE` would log an error.
- `reset_state` (used on reconnect) calls `mode_to_symbol.clear()`. The next `005` refills it.

## Commands and numerics

The steady-state dispatcher is `handle_incoming_message` ([client_dispatch.py](../src/rudechat4/Client/client_dispatch.py)). Each line goes through one `match tokens.command`. Every branch runs inside a `try` that logs and continues, so one bad line doesn't stop the loop. The tables below follow the order of the `match`.

Display targets: the **chat view** is the current channel's text area. A client writes to it through `show_text`, which only does so while that client's server is selected (`is_displayed`). The **server tab** is the server's own buffer (`add_server_message`, stored in `motd_dict[server_name]`, which also highlights the server in the server list, and draws the line at once while that tab is on screen).

Lines about the connection and the server go to the server tab only: connecting, TLS and certificate details, the capability lists, SASL, `001`, `005`, the MOTD (in the chat too after `/motd`), server counts, ZNC syncing and server errors. `show_server_alert` also puts a line in the chat when it changes whether you can chat: a disconnect, a refusal that is not retried, or a wrong NickServ password. Replies to commands you type stay in the chat, as does the `<server>: Connected` line.

### Handled by a small "to client" helper

`bprtcl_to_client` ([client_replies.py](../src/rudechat4/Client/client_replies.py)) writes to the chat view, except `ERROR`, and `250` and `266` when `/lusers` did not ask for them, which go to the server tab.

| Command or numeric | Meaning | Client action |
| --- | --- | --- |
| `ERROR` | Server closing the link | Shows `ERROR: <text>` |
| `250` | Highest connection count | Shows "Server Info: ..." |
| `266` | Global user count | Shows "Server Users Info: ..." |
| `305`, `306` | No longer away, now away | Updates `away_users_dict` and the users label, then shows a status line |
| `346`, `347` | Invite list entry, end | Shows channel, mask, setter and time (UTC), then "End of invite list" |
| `348`, `349` | Exception list entry, end | Same, for the exception list |
| `367`, `368` | Ban list entry, end of list | Same, for the ban list. A missing setter or time shows as "unknown". |
| `728`, `729` | Quiet list entry, end | Same, for the quiet list. `728` carries the mode letter before the mask. |
| `391` | Server time | Shows the time string |
| `431`, `461` | No nickname given, not enough parameters | Shows source plus params |
| `477` | Channel needs registered nick (or similar) | Shows "Cannot join channel ..." |

### Handled by a small "to server" helper

`bprtcl_to_server` ([client_replies.py](../src/rudechat4/Client/client_replies.py)) writes to the server tab.

| Command or numeric | Meaning | Client action |
| --- | --- | --- |
| `KILL` | You were killed | Source, target and reason |
| `WALLOPS` | Operator broadcast | Source and text |
| `263` | Rate limited, try again | Command and message. It also doubles the send interval (see [Send pacing](configuration.md#send-pacing)). |
| `307` | Nick is registered | Source and params |
| `324` | Channel modes | "Modes for #chan: ..." |
| `328` | Channel URL | Shows the URL |
| `329` | Channel creation time | Converts the epoch with `datetime.fromtimestamp(..., tz=timezone.utc)` and prints it as UTC |
| `341` | Invite sent | Params joined |
| `378`, `379` | Host and mode info from WHOIS-style replies | Params joined |
| `396` | Host now hidden | "Your host is now hidden as ..." |
| `403`, `404`, `442`, `443`, `482` | No such channel, cannot send, not on channel, already on channel, not operator | Reason text |
| `432` | Erroneous nickname | Params |
| `464` | Password incorrect | Params |
| `472` | Unknown mode | "Unknown mode for ..." |
| `487` | Server error text (meaning varies by server software) | Params |
| `716` | Target is in caller-ID mode | Params |
| `900` | Logged in | "Successfully authenticated as: <account>" (`params[3]`) |

### WHOIS and WHO replies

See [WHO and WHOIS](#who-and-whois) for the flow.

| Command or numeric | Meaning | Client action |
| --- | --- | --- |
| `301`, `310`, `311`, `312`, `313`, `317`, `318`, `319`, `320`, `330`, `335`, `338`, `275`, `276`, `671` | WHOIS replies: away text, helper, user info, server, operator, idle time, end, channels, special note, account, bot, actual IP, secure connection, certificate fingerprint | `bprtcl_whois_replies` fills `whois_data[nick]` |
| `315`, `352`, `354` | WHO end, WHO reply, WHOX reply | `bprtcl_who_replies` fills `who_user_data[nick]` |

### State changes

| Command or numeric | Meaning | Client action |
| --- | --- | --- |
| `ACCOUNT` | User logged in or out (account-notify) | `prtcl_ACCOUNT`: updates `account_cache`, tells you when a friend logs in or out |
| `AWAY` | User set or cleared away (away-notify) | `prtcl_AWAY`: updates `away_users_dict` and `who_user_data` status, then calls `gui.highlight_away_users` |
| `CAP` | Capability negotiation | `prtcl_CAP` (above) |
| `INVITE` | You were invited | `prtcl_INVITE`: calls `join_then_show` with the channel name if `auto_join_invite` is on, otherwise prints a notice. A name with whitespace or a control character is not joined, and is shown with those characters spelled out |
| `JOIN` | User joined | `prtcl_JOIN`: caches the account if `extended_join` is on, checks the friends list, records the join message, adds the nick to `channel_users`, refreshes the user list. For your own nick it first moves the channel to the server's spelling (`adopt_channel_spelling`, for when `/join #foo` comes back as `JOIN #Foo`: the list, history, users, mentions, highlight and topic follow), then handles the key and ZNC and returns. |
| `KICK` | User kicked | `prtcl_KICK`: records the kick, removes the user, and if it was you, rejoins after 1 s, 5 s, then 15 s, waiting in its own task (`rejoin:<channel>` in `tasks`) so the receive loop keeps reading, and cancelled by `reset_state` (`auto_rejoin`, at most three times in two minutes, nicknames compared without regard to case) or removes the channel from the list. Either way the channel's topic, mentions and WHO mark are dropped, as for a part. A kicked channel that is still on screen stays there, and `sendable_channel` refuses to send to it until it is joined again (`kicked_from`) |
| `MODE` | Mode change | `prtcl_MODE`: uses `chanmodes` to decide which letters consume a parameter. Prefix modes update `user_modes` and the user list. |
| `NICK` | Nick change | `prtcl_NICK`: updates every channel list the nick is in, DM tabs (`prtcl_NICK_dm_helper`) and colours. Updates `self.nickname` if it was you. |
| `PART` | User left | `prtcl_PART`: records the part message and removes the user |
| `QUIT` | User quit | `prtcl_QUIT`: removes the user from every channel list, drops them from `away_users_dict` and the online friends list |
| `TOPIC`, `331`, `332`, `333` | Topic changed, no topic, topic text, topic setter | `bprtcl_topic`: stores the topic in `gui.channel_topics` and updates the label if it's the current channel. `331` stores an empty topic. |
| `353`, `366` | Names list, end of names | `prtcl_353` adds users (with prefixes) and assigns nick colours. `prtcl_366` sorts and redraws the user list. |
| `433` | Nick in use | `prtcl_433`: shows the message, then sets `self.nickname` to `params[0]` (the nick the server reports, which is `*` during registration) without sending `NICK`. |
| `471`, `473`, `474`, `475` | Cannot join: full, invite only, banned, bad key | `m_prtcl_ChannelJoinUnable`: shows the reason and removes the channel from `joined_channels` |
| `476`, `479` | Bad channel mask, illegal channel name | `m_prtcl_BadChannelName`: shows the reason and sends `PART` if the channel was in the list |
| `401` | No such nick | `prtcl_401`: drops the nick from `away_users_dict` and prints a notice |

### Chat, notices and keep-alive

| Command or numeric | Meaning | Client action |
| --- | --- | --- |
| `PRIVMSG` | Chat message, DM or CTCP | `prtcl_PRIVMSG` (see [message-flow.md](message-flow.md) and [CTCP](#ctcp)) |
| `NOTICE` | Notice | `prtcl_NOTICE`: formats as `-<nick>- <text>` (a server notice uses the server's name), the same as a notice in server history. For a channel notice, the server tab, and the chat view when it is showing something else, name the channel: `-<nick>:#chan- <text>`. For a channel target (a status prefix such as `@` is dropped first) it appends the notice to that channel's history only, and only if you are in the channel (`add_notice_to_history`). It shows the notice once, in the channel's pop-out if it has one and otherwise in the chat view on screen, and adds it to the server tab. |
| `PING` | Server keep-alive | Replies `PONG <params[0]>` |
| `PONG` | Reply to your ping | `prtcl_PONG`: updates the ping label (see [keep-alive](#keep-alive-and-timeouts)) |

### Registration, MOTD and lists

| Command or numeric | Meaning | Client action |
| --- | --- | --- |
| `001` | Welcome | The text goes to the server tab. |
| `002`, `003`, `004`, `251`, `252`, `253`, `254`, `255`, `265` | Server info and counts | `server_message_handler` writes to the server tab |
| `005` | ISUPPORT | Shown in the server tab. Parsed during registration only. |
| `321` | List start | `pass` |
| `322` | One `/list` entry | `prtcl_322` stores it in `gui.download_channel_list` and passes it to the list window, only for the client the window was opened for |
| `323` | List end | `prtcl_323` writes `channel_list.txt` in the config folder |
| `372`, `375`, `376` | MOTD line, start, end | Collected in `motd_lines`. `376` appends the text to the server tab under "Message of the Day", and prints it in the chat after `/motd`. |
| `412` | No text to send | `pass` |

### Replies to the information commands

`prtcl_info_reply` handles `256` to `259` (`/admin`), `371` and `374` (`/info`), `351` (`/version`), the stats replies `211` to `219` and `241` to `249` (`/stats`), and `710` to `714` (`/knock`). `/admin`, `/info`, `/version`, `/stats`, `/lusers` and `/oper` call `expect_reply`, which opens a 20 second window in `solicited`. Replies show in the chat only inside that window, so the same numerics at connect time stay in the server tab. The `KNOCK` replies always show. `251` to `255` and `265` work the same way for `/lusers`. `381` (you are an operator) always shows. `464` and `482` go to the chat as well as the server tab, so a refused `OPER` or `MODE` is visible. `MOTD` replies need no window, because `376` already shows the message. The `005` lines that follow a remote `VERSION` are ignored after registration, so they can't overwrite the connection's ISUPPORT values.

### Standard replies and message tags

`FAIL` and `WARN` lines go to the chat and the server tab as `<server>: FAIL <command> <code> [<context>]: <text>`. `NOTE` goes to the server tab only. `TAGMSG` is handled by `prtcl_TAGMSG`: typing notices and reactions. `BATCH` is handled by `prtcl_BATCH`.

Not handled on purpose: the `MONITOR` numerics (`730` to `735`), because the client has no `MONITOR` feature. They reach the fallback below and show in the server tab. The same goes for server-info and stats replies such as `351`, `364`, `365`, `371`, `374` and `242`. `/invitelist`, `/exceptlist` and `/quietlist` request the invite, exception and quiet lists with `MODE <channel> +<letter>`. The letters come from `INVEX` and `EXCEPTS` in ISUPPORT (defaults `I` and `e`), and the quiet list is `q` only when `CHANMODES` lists it as a list mode.

### Anything else

The `case _` branch logs the unhandled line when `log_on` is true, then calls `prtcl_unhandled`. For a numeric, it shows the text after your nickname. An error numeric (400 to 599, plus the SASL failures `902`, `904`, `905` and `906`) goes to the chat and the server tab. Any other numeric goes to the server tab only. Other commands go to the server tab as raw text when their source has no `!`, which means a server and not a user. The check reads the source from the line itself, so it works when the server sends from another node name than the one in your config, and when the line has IRCv3 tags.

### Registration-only handlers

These appear in `_await_welcome_message` but not in the steady-state loop: `042`, `904`, `396` (sets `got_396`, shows nothing), `328` (shown in the server tab), `305` and `306` (`pass`), and the `NOTICE` return-value check. Other numerics with no handler here go to `prtcl_unhandled`, so they reach the server tab. Numeric `904` is covered above.

## WHO and WHOIS

### Which WHO to send

`send_who` ([rude_client.py](../src/rudechat4/rude_client.py)) picks the form:

- With `account_notify` on: `WHO <target> %nuhsrcdfa` (WHOX with the fields nick, user, host, server, realname, channel, hops, flags and account).
- Otherwise: plain `WHO <target>`.

The code does not test whether the server supports WHOX. It relies on `account-notify` as a stand-in. A server that grants `account-notify` but lacks WHOX would return an error for the `%` form. I haven't seen that case handled.

### When WHO is sent

| Trigger | Where | Notes |
| --- | --- | --- |
| A channel is on screen | `request_who_for_viewed_channels` ([client_tasks.py](../src/rudechat4/Client/client_tasks.py)) | Every 0.5 s it looks for a joined channel shown in the chat view, a pane or a pop-out that is not in `cap_who_for_chan`, and sends `WHO` for it. It waits 14 s after each one (some servers rate limit `WHO`). A channel that is never shown gets no `WHO`. It sets `who_for_chan_complete` after the first, waits while the client is not connected, and runs until `loop_running` is false or it is cancelled. |
| User Info opened | `open_user_info` | When `who_user_data` has nothing for the user, shows what is known (hostmask, account, real name, shared channels), sends `WHO <nick>` and fills in the window when the reply arrives. |
| `/who [mask]` | `cmd_who` | Sets `who_user_request` so the result prints to the chat view. No argument sends a bare `WHO`. |

`cap_who_for_chan` is the list of channels already queried. A part or kick (through `forget_channel_state`) or `/detach` removes the channel, so it is asked about again if it is shown after a rejoin. DM and `!` tabs are also added to it by the code that opens them, which has no effect.

### Reading WHO replies

`bprtcl_who_replies` ([client_replies.py](../src/rudechat4/Client/client_replies.py)) handles three numerics.

- `352` (plain WHO): reads channel, user, host, server, nick and flags from `params[1]` to `params[6]`, and `params[7]` as the "hops and realname" text.
- `354` (WHOX): same first fields, then `params[8]` as account and `params[9]` as realname. This fits the fixed field order that WHOX replies use (channel, user, host, server, nick, flags, hops, account, realname) when the request has no `t` field.
- `315` (end of WHO): joins the collected rows into text and prints them only if `who_user_request` is set.

The flags field starts with `H` (here) or `G` (gone). `G` becomes status "Away", anything else "Active". `_who_reply_data_handler` then adds or removes the nick in `away_users_dict`. This means a WHO result can set an away entry with an empty message, which `whois_worker` later fills.

Results are merged into `who_user_data[nick]`. A user seen in several channels gets a comma-separated `shared-channels` string and a `mode` string such as `#chan(@)`. With `354` the account goes into `account_cache` too. Nothing removes entries from `who_user_data` on `QUIT` or `NICK`; I found no deletion for it. The user info dialog (`RudeGui.open_user_info`) and the user list context menu read this dict.

`update_user_data` is a nested helper inside `bprtcl_who_replies` ([client_replies.py](../src/rudechat4/Client/client_replies.py)).

### WHOIS

| Trigger | Where |
| --- | --- |
| `/whois nick` | `command_parser` adds the nick to `whois_requested` and calls `cmd_whois`, which sends `WHOIS <nick>`. |
| First DM from a nick, `auto_whois` on | `get_direct_message_target` sends `WHOIS` once per nick (tracked in `whois_executed`) and also adds the nick to `whois_requested`. |
| Background pass | `the_worker` waits until `who_for_chan_complete` (the first channel `WHO`), then `whois_worker` sends `WHOIS` for each entry in `away_users_dict` with an empty message, 5 s apart. It runs once, then clears `whois_data` and sets `whois_gathering_complete`. Needs `auto_whois`. |
| Away DM | `_away_user_helper` calls `get_away_user_whois` when you message someone marked away with no text yet. |

`bprtcl_whois_replies` ([client_replies.py](../src/rudechat4/Client/client_replies.py)) builds `whois_data[nick]`:

| Numeric | Stored as |
| --- | --- |
| `301` | `Away` (also updates `away_users_dict` if the nick is there) |
| `311` | Starts a fresh dict: `Username`, `Hostname`, `Realname` |
| `312` | `Server` |
| `313` | `Operator` |
| `317` | `Idle Time` (formatted with `timedelta`) |
| `319` | `Channels` |
| `330` | `Logged In As` |
| `338` | `Actual IP` |
| `671`, `275` | `Secure Connection` |
| `276` | `Certificate Fingerprint` |
| `310` | `Helper` |
| `320` | `Note` |
| `335` | `Bot` |
| `318` | End. Removes the nick from `whois_requested`. If it was in the set and a `311` record exists, `whois_display` shows the result. Otherwise nothing is shown. |

`whois_display` puts the text into a `!WHOIS!` pseudo-channel tab. `save_whois_to_file` also writes it (the file name uses the sanitised nick, the lookup uses the real one) to `whois/whois_<nick>.txt` in the config folder. Both append a suggested ignore mask, `*!<user>@<host>`.

Gaps and oddities:

- Because `get_direct_message_target` adds the nick to `whois_requested`, the first DM from a new nick (with `auto_whois` on) also opens a `!WHOIS!` tab with the result.
- Replies other than `311`, `301` and `330` are ignored when no record exists yet. `301` and `330` start one. `401` drops the record and removes the nick from `whois_requested`.
- `311` replaces the whole dict, so a `301` that arrives before `311` loses its `Away` entry.
- Numerics for unknown servers (`402`) and WHOWAS (`406`, `369`) have no case and fall to the default branch.
- `whois_data` is never saved across a reconnect. `reset_state` clears it.

## CTCP

`prtcl_PRIVMSG` calls `is_ctcp_command` ([client_messages.py](../src/rudechat4/Client/client_messages.py)) on the raw message. It is true when the text starts and ends with `\x01`. Those messages go to `handle_ctcp` ([client_ctcp.py](../src/rudechat4/Client/client_ctcp.py)) and then return. Ignored senders are dropped before this step.

`handle_ctcp` does nothing unless `send_ctcp_response` is on. That switch covers `ACTION` too, so with it off, other people's `/me` lines are dropped as well. I think this is unintended, but I didn't find a comment that says so.

Only the upper and lower case forms of each name are matched (`VERSION` or `version`). Mixed case isn't. Replies go back as `NOTICE <sender> :\x01...\x01`, and each reply writes a "CTCP: sender target: command" line to the server tab.

| CTCP command | Reply |
| --- | --- |
| `VERSION` | `VERSION RudeChat<version>` (`<version>` is `__version__`) |
| `MOO` | `MoooOOO! Hi Cow!! RudeChat<version>` |
| `PING` | `PING <their payload>`, echoed unchanged so the sender can time the round trip. A PING with no payload gets a bare `PING`. |
| `FINGER` | `FINGER: <nick> <server_name> RudeChat<version>` |
| `CLIENTINFO` | `CLIENTINFO VERSION TIME PING FINGER`. It doesn't list `MOO` or `ACTION`. |
| `TIME` | `TIME <local date time>` using `pytz` and the `tzlocal` zone |
| `ACTION` | No reply. `handle_action_ctcp` ([client_ctcp.py](../src/rudechat4/Client/client_ctcp.py)) formats `* nick text`, stores it in `channel_messages`, and shows or pops it out. It files the line the way a normal message is filed: a status prefix such as the `@` in `@#channel` is dropped, and an action sent to you goes under the sender's name, opening the DM tab through `ensure_dm_tab` if it isn't open yet. |
| anything else | Logged (if `log_on`) and ignored |

Replies are only sent when `tokens.command == "PRIVMSG"`. The handler is never called for `NOTICE`, so CTCP replies you receive (for example from `/ctcp nick VERSION`) show up as plain notices through `prtcl_NOTICE`, control characters and all.

Sending: `/ctcp <nick> <command>` calls `send_ctcp_request`, which sends `PRIVMSG <nick> :\x01<COMMAND>\x01` with the command upper-cased. `/me` sends `PRIVMSG <channel> :\x01ACTION <text>\x01` ([`cmd_me`](../src/rudechat4/Client/client_commands.py)).

Neither a received `ACTION` nor your own `/me` calls `log_message`, so actions don't reach the plain-text chat logs. They do reach the saved history in `channel_messages`.

## Keep-alive and timeouts

Several things keep the link honest:

| Mechanism | Where | Behaviour |
| --- | --- | --- |
| Client `PING` | `keep_alive` ([client_tasks.py](../src/rudechat4/Client/client_tasks.py)) | Loop: sleep 60 s, then `ping_server` notes the time and sends `PING <token>`. The server's `PONG` reaches `prtcl_PONG`. |
| Server `PING` | `handle_incoming_message`, `prtcl_PING` | Replies `PONG <params[0]>` right away. |
| Read timeout | `handle_incoming_message` | Each read is wrapped in `wait_for(..., 256)`. A quiet link for 256 s counts as dead. |
| Empty read | same | `read` returns `b''` when the server closes the socket. |
| Send timeout | `send_message` | `drain()` waits at most 10 s. A failure prints "Connection Error" in the chat view. It doesn't trigger a reconnect. |

The ping label: `prtcl_PONG` ([client_events.py](../src/rudechat4/Client/client_events.py)) acts only on the `PONG` that returns the token of the latest ping (`ping_token`), so another `PONG` cannot stop the clock. It computes `time.monotonic() - ping_start_time`, converts it to milliseconds, rounds to a whole number, appends `ms` (a 45 ms round trip shows as `45ms`), and calls `gui.update_server_ping`, which matches the server list entry on its whole name, ignoring case. The time shown includes the client's own delay in handling the reply, about two passes of the 10 ms [asyncio timer](architecture.md#qt-and-asyncio-on-one-thread).


`prtcl_PONG` also hides `PONG` lines from servers whose name starts with `irc`, and (in ZNC mode) names with a dot.

### Reconnect

Three read failures call `reconnect` ([client_connection.py](../src/rudechat4/Client/client_connection.py)): a timeout, an `OSError`, and an empty read. Each first tries `send_message('QUIT :<reason>')`. The timeout case builds the reason from `e.strerror`. On Python 3.11 and later, `asyncio.TimeoutError` is the built-in `TimeoutError` and its `strerror` is `None`, so the text reads `QUIT :None`. On older Pythons the attribute doesn't exist. I didn't check which versions the project supports. `connect_to_server` closes the old socket (`close_connection`) before it opens the new one.

`reconnect` does this:

1. Return at once if `disconnect_requested` is set.
2. `reset_state`: clears `motd_dict`, `joined_channels`, `motd_lines`, `channel_users`, `user_modes`, `mode_to_symbol`, `whois_data`, the GUI's `/list` results and `whois_executed`. It also clears `who_user_data` and `away_users_dict`, drops channel names from `cap_who_for_chan` (direct-message and `!HELP!` style entries stay, so they're still skipped), and sets `who_for_chan_complete` and `whois_gathering_complete` back to false. It leaves the capability flags and `account_cache` as they are. After a successful reconnect, `restart_who_tasks` starts `auto_who` and `el_worker` again if they have finished, so rejoined channels are WHO'd again.
3. Set `reconnecting` and `is_connected = False`, then print "DISCONNECTED ... Auto Reconnecting" with the delay (15 s, or 5 s in ZNC mode). The notice goes to the chat view only if this server is the one on screen.
4. It tries until it succeeds. Each one sleeps for the delay, calls `connect(config_file)` (full registration again), then `replace_dms_in_gui` and `reselect_previous` (the tab that was selected before the drop is selected again: a private chat now, a channel when its rejoin is confirmed), sets `is_connected` and `loop_running`, and starts the WHO tasks again. It no longer changes the selected server. After each failure the delay doubles, up to 300 s, and stays there.
5. Only a refusal that another try would not change (`ZncLoginRefused`, `RegistrationRefused`, `CertificateRejected`) stops it: it shows the reason, stops this client's loops and closes its socket (`shutdown_connection`).
6. `reconnecting` is true for the whole time, so `/disconnect` can stop a reconnect in progress. `/connect` also works, because `create_tasks` cancels the old tasks first.

Because `reconnect` is awaited inside `handle_incoming_message`, the receive loop resumes with the new `reader` once it returns. `keep_alive` and the other tasks keep running through the reconnect. They read `self.writer` each time they send.

Two side effects of re-registering: `joined_channels` is emptied, so the rejoin happens through `automatic_join` (or ZNC replay), not through `auto_rejoin`. Channels you joined by hand are not restored unless they are in `auto_join_channels`.

### Disconnect and quit

`/disconnect <server>` ([`disconnect`](../src/rudechat4/Client/client_connection.py)) sends `QUIT`, sets `disconnect_requested` true and `is_connected` false, then calls `shutdown_connection`, which sets `loop_running` false, cancels that client's own tasks and closes that client's own socket. It clears the ping label and calls `reset_state`. `/connect` starts everything again through `RudeGui.client_connect`, which cancels any leftover tasks first and prints the reason if the connection fails.

Quitting the app (`/quit` or the tray menu) runs `client_shutdown`. For every client at the same time, `shutdown_clients` sends one `QUIT` through `send_quit` (1 s limit), cancels that client's own tasks, closes its socket and saves its history. `disconnect_requested` is set first, so the closing socket doesn't start a reconnect. The whole shutdown normally takes well under a second.
