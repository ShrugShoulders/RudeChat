# Configuration

This page lists every setting RudeChat reads, what each one does and where the code reads it. For where the files live, see [data-files.md](data-files.md). For how the settings window is built in Qt, see [pyqt.md](pyqt.md).

Settings are read and written only through [`Util/config_store.py`](../src/rudechat4/Util/config_store.py). Server defaults come from one place: the shipped template [`DefaultConfig/libera.rudeserver`](../src/rudechat4/DefaultConfig/libera.rudeserver), read by [`Util/server_defaults.py`](../src/rudechat4/Util/server_defaults.py). The client, the idle timer (`AutoAway`) and the server editor all use it, so a key missing from a server gets the template's value everywhere. App setting defaults come from the `fallback=` values in `RudeGui.read_config`, and the README sometimes disagrees with both.

> **Warning: `settings.json` holds passwords in plain text.** `nickserv_password`, `sasl_password`, `server_password`, `proxy_password` and `znc_password` are stored as written. The file, its backup `settings.json.bak` and anything in `old_config/` are credential data: don't commit them, and redact those five keys before you paste settings into a bug report or a chat. If you handle them for other people, your organisation's security and privacy rules apply.

## The settings file

Everything is in `~/.config/rudechat/settings.json`:

```json
{
  "version": 1,
  "app": {"Chat": {}, "Entry": {}, "Lists": {}, "Utility": {}, "DCC": {}, "Shortcuts": {}},
  "nickname_colours": {},
  "nickname_colours_backup": {},
  "servers": {
    "libera": {"server": "irc.libera.chat", "port": 6697, "ssl_enabled": true, "nickname": "Rude"}
  }
}
```

The groups under `app` are the sections in the tables below. Each entry under `servers` is one network; the keys in [Server keys](#server-keys) go directly in it. Settings whose default is true/false or a whole number are stored as such, and everything else as text. In a hand-edited file, text such as `"yes"` is read as well. So is a list, such as `["#a", "#b"]`, which counts as comma-separated text.

- **Edit it with the app closed.** The app reads the file again whenever it needs a setting. JSON has no comments.
- **Missing settings** take the built-in default. A server needs `server`, `port`, `ssl_enabled` and `nickname`; without them `read_config` raises `ValueError` naming the option, the chat view prints it and the server is not added. The credentials (`nickserv_password`, `sasl_username`, `sasl_password`, `znc_user`, `znc_password`) and `auto_join_channels` have no default either, but a missing one is treated as empty.
- **A damaged file is never overwritten.** At start-up the app says what is wrong and closes. While it is running, saving is refused. Fix the file, or copy `settings.json.bak` over it. The backup is the file as it was before the last change to the app or server settings.
- **Order.** `initialize_clients` in `Client/init_clients.py` loads the servers sorted by name.

### Coming from 4.2 or earlier

At the first start, `gui_config.ini`, every `.rudeserver` file and the two nickname colour files are read into `settings.json` and moved to `old_config/`. Comments are not carried over. A file that can't be read is named in a warning and left where it is. A `gui_config.ini` that could not be read is tried again at every start until it can be, or is removed; its values then replace only the settings still at their defaults. A `.rudeserver` file put into the folder later is taken in at the next start, under its file name. If a server of that name already exists, the file is ignored: a warning says so once, and the file is moved to `old_config/`.

## Server keys

`RudeChatClient.read_config` (`Client/client_settings.py`) reads them at startup. `RudeChatClient.reload_config` re-reads a subset after you edit the file. The "Reload" column says whether a key takes effect without a restart. See [Reload after editing](#reload-after-editing).

### Connection

| Key | Type | Default | What it does | Read at | Reload |
| --- | --- | --- | --- | --- | --- |
| `server_name` | string | none (falls back to the name the settings are saved under) | Display name of the server. It is the key in `RudeGui.clients`. The config editor also uses it, lower-cased, as the file name. A file whose name is empty after trimming is read as no name. A name with a space, a path separator, a control character, any of `: * ? " < > |`, a leading or trailing dot, more than 64 characters, or a Windows device name (`CON`, `PRN`, `AUX`, `NUL`, `COM1` to `COM9`, `LPT1` to `LPT9`, with or without an extension) is refused when the file loads, and the editor refuses it too. Avoid dots. | `read_config`, used by `inform_gui`, `display_server_motd`, `highlight_server`, `show_batch_summary` | No |
| `server` | string | required | Host name passed to `asyncio.open_connection`. | `read_config`, used by `join_channel`, `adopt_channel_spelling`, `history_for`, `open_search_channel` | No |
| `port` | int | required | TCP port. | `read_config`, used by `open_stream`, `connect_to_server`, `handle` | No |
| `ssl_enabled` | bool | required | Wraps the connection in TLS. | `read_config`, used by `sasl_start_next`, `connect_to_server` | No |
| `ignore_cert` | bool | `False` | Skips certificate and host name checks on a TLS connection. Anyone in between can then answer, so trusting one certificate with `cert_fingerprint` is the safer choice for a self-signed server. A `cert_fingerprint` wins over this. | `read_config`, used by `connect_to_server` | No |
| `cert_fingerprint` | text | empty | The SHA-256 fingerprint of the one certificate you trust for this server (`AA:BB:...`; any case, with or without colons, and the `SHA256 Fingerprint=` line from `openssl x509 -fingerprint -sha256` is read). With it set, the certificate chain and host name are not checked, and RudeChat connects only when the server shows exactly this certificate. A different one stops the connection and shows both fingerprints, and it is not retried. When it is empty and a certificate fails the normal checks (self-signed, wrong name, expired), RudeChat shows the fingerprint and asks whether to trust it. Trust saves the fingerprint here. Clear it to stop trusting, or after the server renews its certificate. The settings field is greyed out while `ssl_enabled` is off. | `read_config`, used by `open_trusted`, `trust_or_refuse` | No |
| `nickname` | string | required | Nickname for `NICK` and `USER`. If the server answers 433 while connecting, the client tries `fallback_nicknames`, then adds a random number from 1 to 99. | `read_config`, used by `is_own_nick`, `cmd_broadcast`, `cmd_cowsay`, `cmd_fortune` | No |
| `fallback_nicknames` | list | empty | Nicknames to try in order, separated by commas or spaces, when `nickname` is refused while connecting. After the last one, a number is added to `nickname`. A name with characters no server allows is skipped. Each connect starts from `nickname` again. Not used with ZNC, which holds the nickname. | `handle_nickname_conflict` | No |
| `auto_connect_to_networks` | bool | `True` | When `False`, the server is added to the server list but the client doesn't connect on startup. | `read_config` | No |

### Joining channels

| Key | Type | Default | What it does | Read at | Reload |
| --- | --- | --- | --- | --- | --- |
| `auto_join_channels` | comma-separated list | empty | Channels to join after connecting. The value is split on `,` and each entry is trimmed, so `#a,#b` and `#a, #b` both work. For a channel with a key, add a space and the key: `#secret hunter2,#open`. The key is sent with `JOIN`. A missing key means no channels. A channel you join with `/join` is added to this list, with its key if you gave one, once the server confirms the join (a refused join is never saved), and taken out again when you leave it, unless the server is a ZNC connection. | `read_config`, used by `automatic_join`, `join_new_channels` | Yes. New channels are joined, unless `use_auto_join` is off or the entry is a ZNC connection. Removed ones aren't left. |
| `use_auto_join` | bool | `True` | `True`: the client sends `JOIN` for each auto-join channel. `False`: it joins nothing by itself. Ignored with ZNC, which keeps your channels joined. See [ZNC setup](#znc-setup). | `read_config`, used by `automatic_join` | No |
| `auto_rejoin` | bool | `True` | Rejoin a channel after you're kicked, after 1 s, then 5 s, then 15 s. The wait does not hold up anything else from that server. A fourth kick within two minutes is not followed by a rejoin, and the chat says so (`/join` tries again). If `False`, the kicked channel is removed from your list. | `read_config`, used by `prtcl_KICK` | No |
| `auto_join_invite` | bool | `False` | Join a channel when someone invites you. Off by default: an invite is only shown, so nobody can pull you into a channel. Set `True` to join automatically. An invite to a name with a space or control character in it is never joined. | `read_config`, used by `prtcl_INVITE` | Yes |

### Authentication

| Key | Type | Default | What it does | Read at | Reload |
| --- | --- | --- | --- | --- | --- |
| `use_nickserv_auth` | bool | `False` | Send `IDENTIFY` to NickServ after the MOTD. | `read_config`, used by `handle`, `auth_done` | No |
| `nickserv_password` | string | required when `use_nickserv_auth` is true, otherwise ignored | NickServ password. | `read_config`, used by `handle` | No |
| `sasl_enabled` | bool | `False` | Request the `sasl` capability and authenticate with SASL. See [SASL setup](#sasl-setup). | `read_config`, used by `load_sasl_client_cert`, `sasl_try_next`, `prtcl_AUTHENTICATE`, `prtcl_CAP` | No |
| `sasl_username` | string | `None` | SASL account name. The client sends it as both the authorisation and authentication identity. | `read_config`, used by `sasl_start`, `sasl_start_next` | No |
| `sasl_password` | string | `None` | SASL password. | `read_config`, used by `sasl_start`, `sasl_start_next` | No |
| `sasl_mechanism` | string | `auto` | `auto`, `PLAIN`, `EXTERNAL`, `ECDSA-NIST256P-CHALLENGE`, `SCRAM-SHA-1`, `SCRAM-SHA-256` or `SCRAM-SHA-512`. The editor shows a drop-down. | `Client/client_settings.py` (`_STARTUP_SETTINGS`) | No |
| `sasl_cert` | string | empty | PEM client certificate for `EXTERNAL`. Also holds the key when `sasl_key` is empty. | `Client/client_capabilities.py` (`load_sasl_client_cert`) | No |
| `sasl_key` | string | empty | PEM private key file, when it isn't in `sasl_cert`. No passphrase. | `Client/client_capabilities.py` (`load_sasl_client_cert`) | No |
| `sasl_ecdsa_key` | string | empty | PEM private key file (NIST P-256, no passphrase) for `ECDSA-NIST256P-CHALLENGE`. `sasl_username` is the account name it logs in as. | `Client/client_capabilities.py` (`load_sasl_ecdsa_key`) | No |
| `request_capabilities` | list | empty | Extra IRCv3 capabilities to ask for, separated by commas or spaces. Each is asked for only when the server offers it. RudeChat does nothing with lines a capability adds unless it already supports it. | `cap_extras_wanted` | No |
| `disabled_capabilities` | list | empty | Capabilities never to ask for, including ones RudeChat asks for by itself. This wins over `request_capabilities`. `sasl` is not affected: use `sasl_enabled`. | `cap_request` | No |
| `znc_connection` | bool | `False` | Treat the server as a ZNC bouncer. | `read_config`, used by `connect_to_server`, `send_initial_commands`, `reconnect`, `monitor_supported` | No |
| `znc_user` | string | `None` | Sent as the `NICK` and `USER` name when `znc_connection` is true. | `read_config`, used by `send_initial_commands` | No |
| `znc_network` | string | empty | The ZNC network this entry connects to. Sent as part of `PASS`, as `user/network:password`. | `Client/client_connection.py`, `znc_login` | No |
| `znc_client_id` | string | empty | A name for this copy of RudeChat, so ZNC can tell your clients apart and keep a separate backlog for each (ZNC's `clientbuffer` module uses it). Sent as `user@id/network:password`, or `user@id:password` with no network. ZNC takes letters, digits, `-` and `_`. Anything else stops the connection with a message and isn't retried. | `Client/client_connection.py`, `znc_login` | No |
| `server_password` | string | empty | Sent as `PASS <value>` right after the socket opens, for a server or bouncer that wants a connection password. Ignored when `znc_connection` is true, which sends `znc_password` instead. Blank means no `PASS` line. A missing key is blank. | `Client/client_connection.py`, `connect_to_server` | No |
| `proxy_type` | string | `none` | `none`, `socks5` or `http` (HTTP CONNECT). Anything else stops the file from loading. See [Proxy setup](#proxy-setup). | `Client/client_connection.py`, `open_stream` | No |
| `proxy_host` | string | empty | Proxy address. Required when `proxy_type` is not `none`. | `Client/client_connection.py`, `open_stream` | No |
| `proxy_port` | int | `9050` | Proxy port, 1 to 65535. | `Client/client_connection.py`, `open_stream` | No |
| `proxy_username` | string | empty | Proxy login. For SOCKS5 it is offered only when this or the password is set. | `Util/proxy.py` | No |
| `proxy_password` | string | empty | Proxy password. Stored in plain text. | `Util/proxy.py` | No |
| `znc_password` | string | `None` | Sent as `PASS <value>` right after the socket opens when `znc_connection` is true. | `read_config`, used by `connect_to_server` | No |

Step-by-step setup is in [SASL setup](#sasl-setup), [NickServ setup](#nickserv-setup), [Proxy setup](#proxy-setup) and [ZNC setup](#znc-setup).

### Display and behaviour

| Key | Type | Default | What it does | Read at | Reload |
| --- | --- | --- | --- | --- | --- |
| `use_time_stamp` | bool | `True` | Prefix chat lines, and join, part, kick, quit, nick, mode and netsplit lines, with `[HH:MM:SS]`. Event lines use the server's time when it gives one, with the date for an earlier day. | `read_config`, used by `cmd_broadcast`, `cmd_fortune`, `cmd_mac`, `cmd_me` and `event_stamp` | Yes |
| `show_hostmask` | bool | `True` | Join, part and quit lines show the full `nick!user@host` mask. If `False` they show the coloured nickname only. Stored as `show_full_hostmask`. | `read_config` | Yes |
| `show_join_part_quit_nick` | bool | `True` | Show join, part, quit and nick-change lines at all. | `read_config`, used by `show_batch_summary`, `prtcl_JOIN`, `prtcl_NICK`, `prtcl_PART` | Yes |
| `display_user_modes` | bool | `True` | Show the mode symbol (`@`, `+` and so on) next to nicknames in chat. | `read_config`, used by `get_mode_symbol`, `get_user_mode` | Yes |
| `mention_note_color` | colour string | `#ff0000` | Background of a channel or server entry when someone mentions you. Converted to lowercase `#rrggbb` on read and on reload, so names such as `red` and capitals in hex values are accepted. | `read_config`, used by `highlight_channel`, `highlight_server`, `restore_channel_bg_colors`, `save_highlight` | Yes, but see note below |
| `activity_note_color` | colour string | `#008000` | Background of a channel or server entry that has new activity. | `read_config`, used by `highlight_server`, `handle_action_ctcp`, `_highlight_channel_by_name`, `save_highlight` | Yes, but see note below |
| `use_irc_colors` | bool | `True` | When `False`, the receive loop strips `\x03` colour codes from incoming data before parsing. Bold, italic and the other control codes stay. See [text-formatting.md](text-formatting.md). | `read_config` | Yes |
| `use_emojis` | bool | `True` | Master switch for emoji replacement (smileys such as `:)` and `:name:` aliases). When `False` nothing is converted. | `Client/client_settings.py` `_RELOADABLE_SETTINGS` | Yes |
| `emoji_smileys` | bool | `True` | Convert text smileys. Turn off to keep only `:name:` aliases. | same | Yes |
| `emoji_outgoing` | bool | `True` | Convert in the lines you send (and your own lines shown back to you). | same | Yes |
| `emoji_incoming` | bool | `False` | Convert in lines other people send. Off by default so their text appears as they typed it. | same | Yes |
| `green_text` | bool | `False` | Wrap lines that start with `>` or another arrow symbol in green. | `read_config`, used by `green_texter` | Yes |
| `replace_pronouns` | bool | `False` | Rewrite gendered pronouns in your outgoing messages, in channels listed in `pronoun_channels`. | `read_config`, used by `handle_user_input` | Yes |
| `pronoun_channels` | comma separated list | empty | Channels where `replace_pronouns` applies. Edited with the **Pronoun Channels** button in the server config window. If empty, nothing is filtered. | `Client/client_input.py`, used in `handle_user_input` | Yes |
| `send_ctcp_response` | bool | `True` | Answer incoming CTCP requests such as VERSION and PING. | `read_config`, used by `handle_ctcp` | Yes |
| `auto_whois` | bool | `False` | Send `WHOIS` for users who message you, and for tracked away users. | `read_config`, used by `whois_worker`, `get_direct_message_target` | Yes |

`read_config` and `reload_config` use the same conversion for both colours (`normalize_note_color`) and the same template defaults. An invalid colour value falls back to the template's colour. The highlight code compares these strings with `QColor.name()`, which is lowercase hex, so they have to be in that form.

### IRCv3

| Key | Type | Default | What it does | Read at | Reload |
| --- | --- | --- | --- | --- | --- |
| `chathistory_limit` | int | `100` | Lines to ask the server for when you join a channel or open a private chat, and per `/scrollback`. 0 turns it off. The server's own `CHATHISTORY` limit caps it. Used only when the server offers `chathistory` with `batch` and `server-time`. | `Client/client_ircv3.py`, `history_limit` | Yes |
| `send_typing` | bool | `True` | Tell others in the tab that you are typing (`+typing`). Needs `message-tags`, and the server must not list `typing` in `CLIENTTAGDENY`. Nothing is sent for slash commands, services or info tabs. | `Client/client_ircv3.py`, `entry_changed` | Yes |
| `show_typing` | bool | `True` | Show who is typing in the tab, under the entry box. | `Client/client_ircv3.py`, `typing_label_text` | Yes |

To turn a capability off, add its name to `disabled_capabilities`: `chathistory`, `labeled-response` and `sts` are requested or used only when they are not listed there.

### Away, sound and logging

| Key | Type | Default | What it does | Read at | Reload |
| --- | --- | --- | --- | --- | --- |
| `use_auto_away` | bool | `True` | Mark you away after you've been idle for `auto_away_minutes`. Sending a message or `/me` resets the timer and clears away. | `read_config`, used by `register_user_activity`, `away_watcher` | Yes |
| `auto_away_minutes` | int (1 to 1440 in the editor) | `30` | Idle minutes before auto away. Read by `AutoAway`, not by the client. A non-numeric value logs an error and uses the template's value. The check runs every 120 seconds, so the real delay can be up to two minutes longer. | `read_config` | Yes |
| `send_burst` | int (1 to 50) | `4` | How many lines you type or paste go out at once before pacing starts. See [Send pacing](#send-pacing). Reloads with `/reload`. | `rude_client.py` |
| `send_interval_ms` | int (0 to 60000) | `1000` | Milliseconds between lines after the burst. `0` turns pacing off. Reloads with `/reload`. | `rude_client.py` |
| `use_beep_noise` | bool | `True` | Play a sound and show a desktop notification when you're mentioned, and when `notify_private_messages` applies. A private chat that is the tab on screen makes no sound. The notification closes itself after a few seconds, and clicking it opens the conversation. | `read_config`, used by `notify_user_of_mention` | Yes |
| `notify_private_messages` | bool | `True` | Sound and notification for every private message, not only the ones that say your nickname. It needs `use_beep_noise` on. Ignored users and your own lines stay silent. A missing key counts as on. | `reload_config`, used by `notify_user_if_mentioned` | Yes |
| `custom_sounds` | bool | `False` | Play your own sound for a ping instead of the system sound. It plays `custom_sound_file`, or the built-in `Resources/Sounds/Notification4.wav` when that is blank. Works on macOS, Linux and Windows. | `read_config`, used by `custom_sound_path` | Yes |
| `custom_sound_file` | path | empty | The sound file to play for a mention when `custom_sounds` is on (the form calls it Mention Sound File). It is also the sound for a private message when `private_sound_file` is blank. Pick it with Browse in the server settings, and press Play to hear it. WAV works everywhere. macOS also plays MP3, OGG, FLAC, AIFF and M4A. Linux plays what the first player found can read, tried in this order: `paplay`, `pw-play`, `ffplay`, `play`, `aplay` (WAV only). Windows plays WAV only. A file that is missing or can't be played is logged once and the built-in sound plays instead. The settings window refuses to save a file that doesn't exist or has an unsupported type. | `reload_config`, used by `custom_sound_path` | Yes |
| `private_sound_file` | path | empty | The sound file for a private message when `custom_sounds` is on. Blank, or a file that can't be played, uses `custom_sound_file`, and then the built-in sound. Same formats and checks as `custom_sound_file`. | `reload_config`, used by `custom_sound_path` | Yes |
| `highlight_words` | list | empty | Words or phrases that alert you like your nickname does, separated by commas. Whole words only, ignoring case. Your own lines never count. The form calls it Highlight Words. | `reload_config`, used by `is_it_a_mention` | Yes |
| `use_logging` | bool | `True` | Write plain text chat logs to `Logs/irc_log_<server>.<channel>.txt`. | `read_config`, used by `log_message` | Yes |
| `log_on` | bool | `False` | Turn on verbose client debug logging. This also lets DEBUG lines into `RudeChat4.log`, which is otherwise INFO and above. Don't confuse it with `use_logging`. | `read_config`, used by `whois_worker`, `handle_ctcp`, `handle_incoming_message`, `prtcl_unhandled` | Yes |

### Auto away in detail

`AutoAway` in `Client/rude_auto_away.py` keeps a timestamp of your last activity. `away_watcher` in `Client/client_tasks.py`, `Client/client_settings.py` wakes every 120 seconds. If the idle time is past `auto_away_minutes` and you aren't already away, it sends `AWAY :Auto Away @ <time>`. When `use_auto_away` is `False` the loop only saves the away-users file every 250 seconds. `reload_config` builds a fresh `AutoAway`, which also resets the idle timer.

## App setting keys

`RudeGui.read_config` (in [`GUI/gui_settings.py`](../src/rudechat4/GUI/gui_settings.py)) reads the file. If the file, a section or a key is missing, the default in the code is used. The sections are `[Chat]`, `[Entry]`, `[Lists]` and `[Utility]`. The README documents `[GUI]` and `[WIDGETS]` instead. See [Mismatches with the README](#mismatches-with-the-readme).

Colour values go to Qt style sheets and `QColor`, so any CSS-style name or `#rrggbb` value works. Font sizes go into style sheets as pixels.

**ZNC.** `self-message` and `playback` need no setting: they are used whenever ZNC offers them. For playback, load ZNC's [playback module](https://github.com/jpnurmi/znc-playback) (`/msg *status LoadMod playback`). Each connect then fetches only what arrived since the last line RudeChat saved.

**Theme preview.** The Appearance tab draws a made-up chat window from what the colour and font fields hold, before anything is saved. The activity and mention highlights in it are the default ones, as those are set per server. It is hidden while the settings window is short.

**Themes.** The Theme drop-down at the top of the Appearance tab (`RudeChat Dark`, `Light`, `Solarized Dark`, `High Contrast`, `Solarized Light`, `Dracula`, `Nord`, `Gruvbox Dark`, `Gruvbox Light`, `Monokai`, `Tokyo Night`, `Amber Terminal`, `Green Terminal`, in [`Util/themes.py`](../src/rudechat4/Util/themes.py)) fills in every colour field; nothing changes until Save, and Revert puts the old colours back. The settings don't record a theme's name: the drop-down shows one the fields match, or `Custom`. `Save as...` keeps the colours in the fields as your own theme, one JSON file each in `~/.config/rudechat/themes/` (`{"name": "Mine", "colours": {"chat_bg": "#000000", ...}}`, keyed by the setting names). To share one, send the file; to use one you were sent, put it in that folder (`Open Folder`) and reopen the tab. A colour a file leaves out takes the `RudeChat Dark` value, and a file with a bad name or colour is skipped with a warning in the log. `Delete` removes your own theme's file. Fonts are not part of a theme. After a change, chat already on screen is repainted (links and nickname colours; IRC colours are left as sent). On a light `chat_bg`, 24-bit text colours without a background, which includes nickname colours, are darkened when drawn so they can be read; the saved colours don't change.

**Any installed font can be used.** RudeChat ships the Hack font (`Resources/Fonts`, MIT licence), loads it at start-up and uses it by default. Chat art and aligned columns only line up in a monospace font. Each `*_font_family` key is checked when the file is read (`usable_family` in [`Util/fonts.py`](../src/rudechat4/Util/fonts.py)): a font that isn't installed is replaced by Hack and one warning goes to `RudeChat4.log`. In the settings window each font is a button that opens Qt's font dialog. The dialog sets every font value. The family goes in the font field, the size in the size field beside it (4 to 96), and the style in the `*_font_style` field beside that: the words `bold`, `italic`, `underline` and `strikeout` (the dialog's weight, slant and two effects), separated by spaces, in any case, empty for plain text. The dialog starts from all three fields, and the style field can also be typed in. An unknown word is dropped with one warning that names the key (`checked_font_style`). Each of the four fonts (window, chat, entry, list) has its own style. Chat text starts from the chat style and bold, italic, underline or strikethrough in a message is added to it, so with a bold chat font bold text no longer stands out. Turning a style off reaches new lines only; lines already shown keep it until the chat is redrawn. The list of fonts is made only when the dialog is opened, so it doesn't slow the settings window. Every style sheet lists the chosen font, then `Hack`, then a real monospace font the system has (`Menlo`, `Consolas`, `DejaVu Sans Mono` and similar; the generic name `monospace` only if none is found, because asking Qt for it logs a font-alias warning and slows start-up), and chat text carries the same list, so a font that fails to load still gives a monospace face. The system's colour emoji font (`Apple Color Emoji`, `Segoe UI Emoji`, `Twemoji Mozilla`, `Noto Color Emoji` and a few others, found by `emoji_family`; Noto Color Emoji ranks below Twemoji because it comes with the system and can be broken, as on a Fedora 45 test where its files had no glyph data) is added last, so emoji draw from it and letters never do. If none is installed, one warning goes to the log; on Linux install `fonts-noto-color-emoji`. Setting `window_font_family` also styles the topic bar, the nickname and channel label and the list headings.

The DCC transfers window and the settings window use the same colours, so they match the configuration instead of the operating system's theme (see [pyqt.md](pyqt.md#styling-and-theming)): `window_bg`, `window_fg` and `window_font_*` for the window, `entry_bg` and `entry_fg` for fields and buttons, `list_bg` and `list_channel_fg` for tables, `list_channel_current_bg` for selections and `scrollbar_bg` for scroll bars. Applying the GUI settings updates windows that are open.

Values are checked when the file is read (`checked_color` and `checked_font_size` in [`Util/config_values.py`](../src/rudechat4/Util/config_values.py)). A colour Qt can't parse, such as `#ff00zz`, or a font size that isn't a whole number from 4 to 96, is replaced by its default and one warning naming the key goes to `RudeChat4.log`. Without the check Qt would draw an unreadable colour as black with no error. Valid colours are used as written.

### `[Chat]`

| Key | Type | Default | What it does | Read at |
| --- | --- | --- | --- | --- |
| `window_bg` | colour | `#1b1e20` | Main window, labels and topic bar background. Also the default background in the text decoder. | `read_config`, used in `set_gui_theme` |
| `window_fg` | colour | `#C0FFEE` | Text colour for the same widgets. Also the colour given to nicknames when nickname colours are off. | `read_config`, used in `load_nickname_colors`, `set_gui_theme` |
| `window_font_family` | string | `Hack` | Font for the topic bar. | `read_config`, used in `set_gui_theme` |
| `window_font_size` | int | `12` | Font size (px) for the topic bar. | `read_config`, used in `set_gui_theme` |
| `window_font_style` | string | empty | Style words for the window font: any of `bold`, `italic`, `underline`, `strikeout`. | `read_config`, used in `set_gui_theme`, `window_stylesheet` |
| `chat_bg` | colour | `#1b1e20` | Chat view background. | `read_config`, used in `set_gui_theme` |
| `chat_fg` | colour | `#C0FFEE` | Default chat text colour. | `read_config`, used in `set_gui_theme` |
| `chat_font_family` | string | `Hack` | Chat view font. Also used by pop-out windows and by the text decoder. | `read_config`, used in `apply_font_change`, `set_gui_theme``GUI/rude_popout.py` |
| `chat_font_size` | int | `12` | Chat view font size. Used as pixels in the style sheet and as points in the decoder. | `read_config`, used in `apply_font_change`, `set_gui_theme` |
| `chat_font_style` | string | empty | Style words for the chat font. Messages add their own formatting to it. | `read_config`, used in `apply_font_change`, `set_gui_theme`, `RudeFormatter` |
| `emoji_font_family` | string | empty | The font for emoji, chosen in the settings window from a drop-down of Automatic, the installed emoji fonts and Other font... (any font), tried after the chat font and the fallbacks. Empty picks one: Apple Color Emoji, Segoe UI Emoji, Twemoji Mozilla, EmojiOne Color, JoyPixels, Noto Color Emoji, Symbola, then Noto Emoji. A name that is not installed is logged once and the automatic choice is used. | `read_config`, used in `set_emoji_choice`, `family_list` |

### `[Entry]`

| Key | Type | Default | What it does | Read at |
| --- | --- | --- | --- | --- |
| `entry_bg` | colour | `#1b1e20` | Input box background. | `read_config`, used in `apply_format_settings`, `set_gui_theme` |
| `entry_fg` | colour | `#C0FFEE` | Input box text. | `read_config`, used in `apply_format_settings`, `set_gui_theme` |
| `entry_selected_bg` | colour | `#C0FFEE` | Selection highlight in the input box. | `read_config`, used in `set_gui_theme` |
| `entry_font_family` | string | `Hack` | Input box font. | `read_config`, used in `set_gui_theme` |
| `entry_font_size` | int | `12` | Input box font size. | `read_config`, used in `set_gui_theme` |
| `entry_font_style` | string | empty | Style words for the input box font. | `read_config`, used in `set_gui_theme` |
| `format_bar` | bool | `false` | Show the row of buttons under the input box (bold, italic, underline, strike-through, inverse, colour, last colour, clear). Applies to pop-outs too. The **Colors > Show Formatting Buttons** menu item and the `toggle_format_bar` shortcut change it and save the new value here. | `read_config`, used in `apply_format_settings` |
| `format_preview` | bool | `true` | Show colours and formats in the input box as you type. The codes are dimmed and the text they affect is drawn as it will look in chat. Only the display changes. | `read_config`, used in `apply_format_settings` |
| `emoji_autocomplete` | bool | `true` | While you type `:smi` at the start of a word, list matching emoji names under the cursor. Tab takes the highlighted one; the arrow keys then Enter pick another; Esc closes the list; a plain Enter still sends. The emoji itself is inserted, so it works whatever the server's emoji settings. | `read_config`, used in `apply_format_settings` |
| `format_shorthand` | bool | `false` | Turn `*bold*`, `_italic_`, `__underline__` and `~~strike~~` into formatting when a line is sent. Web addresses and file paths are sent as typed. | `read_config`, used in `on_enter_key` |

**Formatting the text you type.** Select text and press a button or shortcut and the selection is wrapped in the code. With nothing selected the code goes at the cursor and applies to what you type next. `Ctrl+K` (or the Colour button) opens a grid of the 99 colours with a Text/Background switch and your last eight picks. `Ctrl+Shift+K` repeats the last colour. Clear removes the codes from the selection, or the whole line. Every change is one undo step.

**Shorthand rules (off by default).** A mark opens at the start of the line or after a space or punctuation, closes before a space, punctuation or the end, and has no space just inside it, so `snake_case`, `2*3*4`, `*.txt` and web addresses are left alone. Put a backslash before a mark (`\*`) to keep it as typed; the backslash is removed. Commands are never converted, except the text of `/me`. The history keeps what you typed, not the codes.

### `[Lists]`

| Key | Type | Default | What it does | Read at |
| --- | --- | --- | --- | --- |
| `list_bg` | colour | `#1b1e20` | Background of the user and channel lists. Also the background for server entries that aren't highlighted. | `read_config`, used in `on_server_change`, `on_channel_click` |
| `list_font_family` | string | `Hack` | Font for the lists. | `read_config`, used in `set_gui_theme` |
| `list_font_size` | int | `12` | Font size for the lists. | `read_config`, used in `set_gui_theme` |
| `list_font_style` | string | empty | Style words for the lists. | `read_config`, used in `set_gui_theme` |
| `list_user_fg` | colour | `#C0FFEE` | User list text. | `read_config`, used in `set_gui_theme`, `highlight_away_users` |
| `list_user_away_fg` | colour | `#4c6c3b` | Text colour for users who are away. | `read_config`, used in `highlight_away_users` |
| `list_channel_fg` | colour | `#C0FFEE` | Channel list text. | `read_config`, used in `set_gui_theme`, `highlight_who_channels` |
| `list_channel_needwho_fg` | colour | `#a4a4a4` | Text colour for detached channels in the server tree. | `read_config`, used by `RudeServerTree.detached_channels` |
| `list_channel_current_bg` | colour | `blue` | Selection colour in the channel list, and the server-box highlight for the selected server. | `read_config`, used in `on_server_change`, `on_channel_click`, `set_gui_theme` |
| `list_channel_select_bg` | colour | `blue` | Background set on a channel item when you click it. Not in the shipped defaults and not in the editor's label map, so it only works if you add it by hand. | `read_config`, used in `the_force_click` |
| `list_server_fg` | colour | `#C0FFEE` | Text colour for server entries when they're highlighted. | `read_config`

### `[Layout]`

The choices and switches are on the Appearance tab; the sizes are written when you drag a divider in the main window, and no tab shows them. Delete the section to go back to the defaults.

The Layout drop-down on the Appearance tab (`Classic`, `Split`, `Tabs`, `Tree`, `Minimal`, in [`Util/layouts.py`](../src/rudechat4/Util/layouts.py)) fills in the layout choices and checkboxes; like themes, nothing changes until Save, and `Save as...` keeps your own as a file in `~/.config/rudechat/layouts/` that can be shared. Divider positions are not part of a layout.

| Key | Type | Default | What it does |
| --- | --- | --- | --- |
| `side_pane` | choice | `right` | Where the user and channel lists sit: `right`, `left`, `split` (channels and server drop-down left, users right) or `hidden`. Hidden, you still change channel and server with the shortcuts. The `toggle_side_pane` shortcut hides and shows them. Pop-outs follow it for their user list (`split` is on the right). |
| `last_side_pane` | choice | `right` | Written by the shortcut: where to bring the lists back. |
| `show_topic` | bool | `true` | The topic bar, here and in pop-outs. |
| `show_nick_label` | bool | `true` | The `Nickname \| #Channel` label beside the entry box. |
| `show_menu_bar` | bool | `true` | The menu bar, on Windows and Linux (the macOS one is at the top of the screen and stays). Kept while `open_gui_config` has no shortcut, so the settings can still be opened. |
| `channel_list` | choice | `side` | `side`: the channel list sits with the user list. `above` or `below`: it is a row of tabs above or below the chat, with the same highlights and right-click menu; when they don't all fit, a scroll bar appears under the row, and the wheel scrolls it too. With tabs, the user list has the whole side pane, `split` is the same as `right`, and the tabs stay when the lists are hidden. `tree`: every server with its channels under it, in place of both the channel list and the server drop-down; click a server to show it, or its arrow to fold its channels away. |
| `top_list` | choice | `users` | Which list is above the other: `users` or `channels`. |
| `side_width` | int | unset | Width of the side pane in pixels. Unset, it is 16 characters of the list font. |
| `left_width` | int | unset | Width of the left pane when the lists are split. |
| `popout_width` | int | unset | Width of a pop-out's user list. |
| `users_percent` | int | `50` | The user list's part of the side pane's height. |

### `[Utility]`

| Key | Type | Default | What it does | Read at |
| --- | --- | --- | --- | --- |
| `main_nickname_color` | colour | `#39ff14` | Colour of your own nickname when nickname colouring is on. It always wins over a saved colour for your nick, and a change applies to new lines as soon as you apply the settings. Lines already in the history keep the colour they were written with. | `read_config`
| `generate_nickname_colors` | bool | `True` | `True`: give each new nickname a random colour. `False`: every nickname uses `window_fg`. See [text-formatting.md](text-formatting.md#nickname-colouring). | `read_config`
| `minimize_to_tray` | bool | `False` | Close button hides the window to the tray instead of quitting. Starting RudeChat again then shows that window and does not start a second copy. With no tray available it minimises the window instead. Cmd+Q, Dock Quit and logging off still quit. | `read_config`, used in `send_to_tray``__main__.py` |
| `turn_logging_on` | bool | `False` | GUI debug logging. Stored as `RudeGui.log_on`. Also lets DEBUG lines into `RudeChat4.log`. | `read_config`, used in `the_force_click` |
| `tab_complete_terminator` | string | `:` | Text added after a nickname that you tab-complete at the start of a line. | `read_config`, used in `init_layout` |
| `scrollbar_bg` | colour | `#2a2e32` | Scrollbar background and handle. | `read_config`, used in `set_gui_theme``GUI/list_window.py` |
| `url_color` | colour | `#3d85c6` | Colour of detected links. | `read_config`, used in `set_gui_theme` |

### `[Shortcuts]`

Edit these on the Shortcuts tab of the settings window (Ctrl+W by default). Click a field and press the new keys. The clear button in the field turns that action off, and **Reset Shortcuts to Defaults** puts every field back. Nothing changes until you press Apply, and Apply applies them with no restart.

A key that is missing from the file uses its default. A key that is present and blank turns the action off. The file is read with [`Util/shortcuts.py`](../src/rudechat4/Util/shortcuts.py). A value Qt can't read, a key with no Ctrl or Alt that would stop you typing it (function keys, PgUp and PgDown are fine alone), or a copy, paste or undo key (Ctrl+C, V, X, Z, Y, A) is logged and replaced by the default. If two actions share a key, the first one in the table keeps it and the other goes back to its default, or off if that is taken as well. The editor refuses to save any of these and says why. Key names are Qt's portable text, such as `Ctrl+Shift+B`. On macOS, `Ctrl` means the Command key.

| Key | Default | Action |
| --- | --- | --- |
| `next_channel` | `Ctrl+]` | Next channel |
| `next_channel_alt` | `PgDown` | Next channel, second key |
| `previous_channel` | `Ctrl+[` | Previous channel |
| `previous_channel_alt` | `PgUp` | Previous channel, second key |
| `next_server` | `Ctrl+Shift+\` | Next server |
| `open_gui_config` | `Ctrl+W` | Open the settings window on Appearance |
| `open_server_config` | `Ctrl+E` | Open the settings window on Servers |
| `format_bold` | `Ctrl+B` | Bold the selected text |
| `format_italic` | `Ctrl+I` | Italicise the selected text |
| `format_underline` | `Ctrl+U` on macOS and Windows, `Ctrl+N` elsewhere | Underline the selected text |
| `format_strike` | `Ctrl+S` | Strike through the selected text |
| `format_inverse` | `Ctrl+/` | Swap the text colours |
| `format_color` | `Ctrl+K` | Open the colour picker |
| `format_last_color` | `Ctrl+Shift+K` | Use the last colour again |
| `toggle_format_bar` | `Ctrl+Shift+F` | Show or hide the formatting buttons, from the main window or a pop-out |
| `toggle_side_pane` | `Ctrl+Shift+L` | Show or hide the user and channel lists, from the main window or a pop-out |

`/help` lists the keys you have set, not the defaults. It reads them when you run it, so a change shows as soon as you press Save. An action that is turned off is left out.

The shipped defaults have no `Shortcuts` group. The Shortcuts tab shows the defaults, and `settings.json` gets a shortcut when you change it and press Save.

### `[DCC]`

Read by `DccSettings.from_config` in [`Util/dcc.py`](../src/rudechat4/Util/dcc.py). A missing or invalid value is logged and the default is used. They are on the **DCC** tab of the settings window. See [dcc.md](dcc.md) for what each one protects.

| Key | Type | Default | What it does |
| --- | --- | --- | --- |
| `dcc_enabled` | bool | `true` | Turns DCC off completely when `false`. Offers are ignored and `/dcc send` refuses. |
| `dcc_download_folder` | path | empty | Where downloads go. Empty means `~/Downloads/RudeChat`. |
| `dcc_max_file_mb` | int | `0` | Largest file you will accept, in MB. `0` means no limit. Otherwise 1 to 1000000: an offer over it is refused, and a download that grows past it stops. |
| `dcc_allow_private` | bool | `false` | Allow offers from private addresses (`192.168.x.x`, `10.x.x.x`) for transfers inside one network. This machine's own address is always refused. |
| `dcc_auto_resume` | bool | `true` | Continue a partial `.part` download from the same sender when the same file is offered again. |
| `dcc_max_transfers` | int | `0` | Most transfers and chats running or waiting for a connection at once. `0` means no limit. Otherwise 1 to 1000, and downloads you accept beyond it queue. |
| `dcc_offer_limits` | bool | `false` | Turn on the flood limits for offers waiting for an answer: 3 per user, 20 in all, 6 a minute per user. |
| `dcc_external_ip` | address | empty | The address you tell the other side to connect to. Empty uses the address of your IRC connection. Set it when you are behind NAT and have forwarded a port. |
| `dcc_port_range` | `low-high` | empty | Ports to listen on, such as `50000-50100`, both 1024 or above. Empty lets the system choose. |
| `dcc_offer_timeout` | seconds | `300` | How long an offer waits for an answer, either way, 10 to 3600. |

### Other readers of the app settings

| Reader | Keys | Notes |
| --- | --- | --- |
| `GUI/rude_shutdown.py:20` | `[Chat] window_bg`, `window_fg` | Same defaults as above.

When a key is missing, it takes the default from `read_config`. The shipped `DefaultConfig/gui_config.ini`, which fills a new `settings.json`, differs from that in one key: `entry_bg` is `#2a2e32` there and `#1b1e20` in the code.

## SASL setup

1. Set `sasl_enabled = True`, `sasl_username` and `sasl_password`. Leave `use_nickserv_auth` off. If both are on, the NickServ branch is skipped when SASL is enabled. Ticking SASL in the server editor also unticks `znc_connection`.
2. Pick a mechanism with `sasl_mechanism`. The default `auto` tries the strongest one both sides support, in this order: `EXTERNAL` (only when a certificate is set), `ECDSA-NIST256P-CHALLENGE` (only when a key file is set), `SCRAM-SHA-512`, `SCRAM-SHA-256`, `SCRAM-SHA-1`, `PLAIN`. A fixed value (`PLAIN`, `EXTERNAL`, `ECDSA-NIST256P-CHALLENGE` or one of the SCRAM names) tries only that one. The client reads the server's list from the `sasl=` value of `CAP LS`, and from numeric 908 if the server sends one. A fixed mechanism the server doesn't list isn't tried, and the chat view says why.
3. For `EXTERNAL`, set `sasl_cert` to a PEM file. Set `sasl_key` as well when the key is in a separate file. The key must have no passphrase, and `ssl_enabled` must be on. The client presents the certificate during the TLS handshake, and the server has to know its fingerprint for your account. A leading `~` in the path is expanded.
4. If the server rejects a mechanism before it starts the exchange (it doesn't support it), the client tries the next one. After a server has started a password exchange, a failure stops SASL, because it may be a wrong password and a second try counts as a second failed login. A failed `EXTERNAL` still falls back to the next mechanism, since no password was involved.
5. On numeric 903 the client sends `CAP END` and writes "SASL authentication successful with <mechanism>" to `RudeChat4.log`. The same log records each mechanism it tries ("Trying SASL mechanism ..."), the server's list from numeric 908, and "SASL was not started" or "skipped" reasons. The chat view shows only failures, warnings and certificate errors. If every mechanism fails, it prints the failure and still sends `CAP END` so registration can finish.

`PLAIN` over a connection without TLS sends the password in the clear, and the client says so when it happens. The SCRAM mechanisms don't send the password, and the client checks the server's proof, but `settings.json` still stores `sasl_password` in plain text. A client certificate's private key is also a credential, so keep it readable by your account only.

### ECDSA-NIST256P-CHALLENGE

This mechanism logs you in with a key pair instead of a password. Only Atheme services implement it, so check that your network does (`/msg NickServ HELP SET PUBKEY`) before relying on it.

1. Make a key: `/saslkey new ~/.config/rudechat/libera-ecdsa.pem`. This writes a NIST P-256 private key that only your account can read, never overwrites a file, and prints the line to register it. To use an existing key instead, make one with `openssl ecparam -genkey -name prime256v1 -noout -out key.pem`. It must be PEM and have no passphrase.
2. Log in to your account some other way (a password, for the first time) and run the printed line: `/msg NickServ SET PUBKEY <base64>`. The value is the compressed public point, base64. `/saslkey` with no argument prints it again for the key file you have set.
3. Set `sasl_enabled`, `sasl_username` (your account name) and `sasl_ecdsa_key` (the file). The mechanism then comes first in `auto`, or set `sasl_mechanism` to `ECDSA-NIST256P-CHALLENGE`.

The exchange: the client sends your account name, the server answers with a 32 byte challenge, and the client signs those bytes directly, without hashing them again, and sends the DER signature. This follows what other clients document for Atheme and has not been tried against a live server. A failure moves on to the next mechanism, since no password was involved. The private key is a credential like a password, so keep the file readable by your account only. It needs the `cryptography` package, which is a dependency of RudeChat. Without it only this mechanism is unavailable.

Not implemented: `SCRAM-SHA-256-PLUS` and the other channel-binding variants, and `OAUTHBEARER`. The mechanisms live in [`Client/rude_sasl.py`](../src/rudechat4/Client/rude_sasl.py).

## NickServ setup

1. Set `use_nickserv_auth = True` and `nickserv_password`. Keep `sasl_enabled = False` and `znc_connection = False`. The NickServ branch only runs when both are off.
2. After the MOTD ends (numeric 376) the client sends `PRIVMSG NickServ :IDENTIFY <nickname> <nickserv_password>` and notes "Sent NickServ authentication".
3. The client then waits. Numeric 900 (logged in) triggers auto-join. A NickServ notice containing "invalid password" also releases the wait, so the client still joins channels. A separate handler for numeric 042 sends `IDENTIFY <password>` (without the nickname) and joins.
4. If your network never sends 900 or 042, I couldn't find another path that joins channels in this mode. Test it on your network before relying on it.

Use the nickname you registered. The `IDENTIFY` line uses the client's current nickname, which changes if the server forced a 433 suffix.

## Proxy setup

Set `proxy_type` to `socks5` or `http` and fill in `proxy_host` and `proxy_port`. The proxy opens the connection to the server and looks up the server name itself, so nothing about the server is resolved on your machine. TLS runs end to end through the tunnel, and certificate checks and SASL behave as they do without a proxy.

- **Tor:** `proxy_type = socks5`, `proxy_host = 127.0.0.1`, `proxy_port = 9050` (Tor Browser uses 9150). Tor puts each distinct SOCKS username and password on its own circuit, so set `proxy_username` to any label to keep servers apart. `.onion` servers usually run without TLS, since Tor already encrypts the path. Set `ssl_enabled = False` for those, or keep it on if the server has a certificate.
- **SSH tunnel:** `ssh -D 1080 host`, then `socks5` on `127.0.0.1` port 1080.
- **HTTP proxy:** `proxy_type = http`. The proxy must allow `CONNECT` to the IRC port. Login uses Basic authentication.
- **I2P:** point at the I2P client tunnel's SOCKS or HTTP port.

The proxy is never skipped. If it is down or refuses the connection, RudeChat reports that and does not connect directly, and a reconnect behaves the same way. `/upload` goes through the proxy too. Other proxy types (SOCKS4) and proxy settings from the environment (`ALL_PROXY`) are not supported. The proxy sees the server name and port. Proxy credentials are sent in plain text on a SOCKS5 login and Basic authentication, so use a proxy you trust or reach it over localhost.

## ZNC setup

> **One server entry for each ZNC network.** To have RudeChat connect to several networks automatically, add a separate server in the settings for each one, and give each its own **ZNC Network** name. One entry connects to one network only. Entries with no network name log in alike, so ZNC can put them all on the same network.

### Setting up

In **Config > Edit Servers**, enter your ZNC's address and port, tick **Use ZNC Connection**, and fill in **ZNC Username** and **ZNC Password**. Fill in **ZNC Network** too if your account has more than one network. Auto Join is greyed out, because ZNC keeps your channels joined.

### Several networks on one ZNC account

The quickest way: connect one entry, then type `/znc import`. RudeChat asks ZNC for its networks, adds a server entry for each one that has none, copied from the entry you are on, and connects those set to auto-connect. If the current entry has no **ZNC Network**, it is filled in with the one ZNC picked for it. `/znc import connect` also connects every entry on the account, and `/znc connectall` does just that at any time: it loads and connects each saved server with the same address, port and ZNC username that isn't connected yet, one after the other, whether or not it is set to auto-connect.

To add them by hand instead: the networks must already exist in ZNC. `/msg *status ListNetworks` shows their names in the `Network` column. Then, in **Config > Edit Servers**, add one server per network:

| Setting | First entry | Second entry |
| --- | --- | --- |
| Server Name | `Libera` | `OFTC` |
| Server Address and Port | your ZNC's | the same |
| Use ZNC Connection | ticked | ticked |
| ZNC Username and ZNC Password | your ZNC account's | the same |
| **ZNC Network** | `libera` | `oftc` |

Copy each network name exactly as `ListNetworks` spells it. The names above are examples. Leave **Turn Server auto-connect on/off** ticked on every entry that should connect at start-up. After changing an entry that is already connected, run `/reconnect <server name>`. `/msg *status ListClients` shows which network each connection is on.

### Commands

| Command | What it does |
| --- | --- |
| `/znc <command>` | Sends a command to `*status`, for example `/znc ListNetworks`, `/znc Connect` or `/znc JumpNetwork oftc` |
| `/znc *module <command>` | Sends a command to a module |
| `/znc import` | Adds a server entry for each network on your account. `/znc import connect` connects them as well |
| `/znc connectall` | Connects every saved server on this ZNC account that isn't connected |
| `/znc on` | On a server that is a ZNC but isn't set up as one: ticks ZNC Connection (and unticks SASL and NickServ, which the ZNC login replaces) and says what is left to fill in. Then `/reconnect` |
| `/detach #channel`, `/attach #channel` | Stops and resumes a channel without leaving it |

### What the tree shows

With the server tree on, RudeChat asks `*status` every minute for `ListNetworks` and `ListChans`, and the answer is not shown in the `*status` tab. A server whose network ZNC has not connected to IRC is labelled **(ZNC: not on IRC)**. Channels ZNC has detached, from this client or another, are listed dimmed as **#chan (detached)**. Click one, or right-click it and choose Attach, to attach it. The same list lets a mention in a detached channel attach it again.

When a server that isn't set up as ZNC lists one of the capabilities only a ZNC has (`znc.in/...`), RudeChat says once per connection that it looks like a ZNC and that `/znc on` switches ZNC Connection on.

The ZNC `znc.in/playback` capability comes from the third-party playback module, not ZNC itself. When it is loaded, RudeChat asks for only the lines newer than the last one it holds, and nothing overlaps. Without it ZNC replays its buffer itself. A Client ID is what lets ZNC keep one backlog per client when you use `clientbuffer`.

### When something is wrong

- **Login rejected.** RudeChat says so and does not retry, since repeated failures can get your address blocked. Check the username (capitals matter), password and network, then `/connect <server name>`.
- **ZNC has no IRC connection, or no such network.** A line starting `ZNC:` says what happened and what to type.

### Settings and behaviour

1. Set `znc_connection = True`, `znc_user`, `znc_password` and, when the ZNC account has more than one network, `znc_network`.
2. `use_auto_join` and `auto_join_channels` are ignored. ZNC keeps your channels, and the client sends no `JOIN` lines of its own.
3. On connect the client sends `PASS` first, then `NICK` and `USER` with `znc_user`. With `znc_network` set, `PASS` is `<znc_user>/<znc_network>:<znc_password>`, which is how ZNC picks the network. With `znc_client_id` set it is `<znc_user>@<id>/<network>:<password>`. Without it, `znc_password` is sent exactly as written.
4. The client queues topics, name lists and replayed messages until the stream goes quiet for 0.3 seconds, or 60 seconds pass, then processes them in one batch and prints "Syncing with ZNC" and "Processing Tokens".
5. Reconnect waits 5 seconds for ZNC and 15 seconds for other servers before the first try, doubles the wait after each failure, and gives up after 5 tries (`reconnect`). A refusal that trying again can't change (ZNC login, wrong server password 464, ban 465, bad nickname 432, a rejected certificate) stops at once with a message and is not retried.
6. NickServ identification at numeric 376 is skipped when `znc_connection` is true. Let ZNC's own modules identify you.

## The config editor windows

All settings are in one window, `SettingsWindow` in `GUI/settings_window.py`, with a tab for each subject:

| Tab | What it edits |
| --- | --- |
| Servers | One server at a time, picked from a drop-down |
| Appearance | The colours and fonts in `app` |
| Chat & Entry | The rest of `app`, apart from the two sections below |
| Shortcuts | `[Shortcuts]` |
| DCC | `[DCC]` |
| Nickname Colours | `nickname_colours` |

Config > Edit Servers (Ctrl+E), Config > Edit GUI (Ctrl+W) and Colors > Color Selector open the window on the matching tab. The first-run window shows the server form on its own, with a "Start Client" button.

**Unsaved changes.** Each tab has its own Save and Revert buttons, enabled only while something differs, and a `•` marks its title. Changing tabs, picking another server, closing the window or quitting with unsaved changes asks whether to Save, Discard or Cancel. A save that is refused keeps you where you are. Saving while quitting stores the settings without applying them.

**What a save writes.** Only the fields you changed on that tab, over the file as it is now, so other tabs and changes made meanwhile are kept. Nickname colour changes are held until Save too, and nicknames that were given a colour meanwhile are kept.

The forms are `QScrollArea` widgets built from a label map (`RudeConfigGui`, and `RudeConfigServer` for servers).

How they work:

- **Label map.** Each key maps to a label and a widget type: `bool` (checkbox), `string` (line edit), `password` (line edit with hidden text), `font` (`RudeFontPicker`, a button that opens `QFontDialog` and fills the size and style fields beside it), `port` (whole number 1 to 65535), `minutes` (whole number 1 to 1440), `int` (line edit with a two-digit mask, used for font sizes, which must be 4 to 96), `color` (`RudeColorOption`, a line edit plus a colour picker) and `channels` (a button that opens `ChannelExp`, the list editor for `auto_join_channels`).
- **Every known key is shown.** The server editor lists all keys from its label map, in groups: Connection, Authentication, ZNC, Channels, Display, Notifications, Behaviour and Logging. If a server lacks a key, the field shows the template's value (blank for credentials and channels), and it is written only when you change it. The app settings tabs show the keys in `app`, plus the newer options it lacks.
- **Unknown keys.** A key the editor doesn't know is shown as a plain text field in an "Other" group and is written back unchanged.
- **Dependent fields.** A field is greyed out while its checkbox is off: the NickServ password with `use_nickserv_auth`, the SASL fields with `sasl_enabled`, the ZNC fields with `znc_connection`, `auto_join_channels` with `use_auto_join` (both are also greyed out while `znc_connection` is on), `ignore_cert` with `ssl_enabled` and `auto_away_minutes` with `use_auto_away`. The values are still saved. Ticking `znc_connection` in the editor also unticks `sasl_enabled` and `use_nickserv_auth`, because the ZNC login handles authentication. Ticking `sasl_enabled` unticks `znc_connection`. Ticking `use_nickserv_auth` leaves ZNC alone.
- **Validation.** A port or minutes value that isn't a whole number in range, a font size outside 4 to 96, or a colour Qt can't parse shows a message and nothing is saved. Other save failures also show a message instead of only writing to the log.
- **Saving.** `save_config` reads the settings again, sets the changed fields and writes them through `config_store.write_file`.
- **Server name unchanged: update the server.** The values go back into the server you opened, whatever its name under `servers` is.
- **Adding a server.** **Add Server** on the Servers tab shows an empty form (Server Name, Server Address and Nickname blank, the rest at their defaults). **Save Server** stores it and connects it; **Cancel** goes back to the server you were on.
- **Required fields.** Server Name, Server Address, Port and Nickname are marked `*` and outlined while empty. A save with any of them empty names them and writes nothing.
- **Server name changed.** Save asks what you mean: **Rename**, **Add a Copy** or **Cancel**. The name can't be empty, start with a dot, or contain spaces or any of `\ / : * ? " < > |`. If another server already has that name, as its entry or its `server_name`, nothing is saved. Changing only the capitals updates the same server without asking, and takes effect after a restart.
  - **Rename** disconnects the server, moves its history, away, ignore, friend and DM files to the new name, and connects it again. A file already there under the new name is left alone, and you are told. If another saved server uses the old `server_name`, the files stay with it. Chat logs are not renamed.
  - **Add a Copy** saves all the values as `<new name, lowercase>` and leaves the server you opened as it was.
- **Deleting a server.** **Delete Server** asks first, then disconnects it and removes its settings. History, list and log files stay in the config folder. A server that is still connecting can't be renamed or deleted until it has finished.
- **Editing channels.** "Edit Channels..." opens the list editor even when the list is empty.

## Reload after editing

The window stays open after a save. 100 ms later the saved settings are applied.

**After saving app settings:** `RudeGui.apply_app_settings` calls `read_config()` and then `apply_settings()`. That re-reads every key in the tables above, rebuilds the style sheets (`set_gui_theme`), reloads the nickname colours and re-highlights away users. `apply_font_change` then gives the chat font family and size to the text already in the chat view and in every open pop-out (`restyle_font` in `Util/rude_formatter.py`), keeping each run's colour, bold and links, and each pop-out re-applies its own style sheet (`RudePopout.apply_font_change`). A font change therefore shows at once and needs no restart. Chat colours already drawn in old lines are not rebuilt: new lines use the new colours.

**After saving a server:** `RudeGui.apply_server_settings` does two things.

1. Each client is reloaded with `reload_config` from the settings it was loaded from. Keys that reload: `auto_join_channels` (and new channels are joined), `mention_note_color`, `activity_note_color`, `use_time_stamp`, `show_hostmask`, `show_join_part_quit_nick`, `use_beep_noise`, `notify_private_messages`, `auto_whois`, `custom_sounds`, `custom_sound_file`, `private_sound_file`, `highlight_words`, `use_logging`, `use_irc_colors`, `replace_pronouns`, `display_user_modes`, `send_ctcp_response`, `green_text`, `use_auto_away`, `auto_join_invite`, `use_emojis`, `log_on` and `auto_away_minutes`.
2. `new_server_config_connect` looks for servers that no client was loaded from and starts a new client for each. That's how a new server connects without a restart. A new client still respects `auto_connect_to_networks`. A server is never loaded twice, and one whose `server_name` is already taken (ignoring case) is skipped with a message in the chat view, so give each server its own `server_name`. A server that failed to load or was skipped isn't retried until its settings change; `/connect <name>` tries it again at once.

**Applies at the next connect, no restart:** `server`, `port`, `ssl_enabled`, `ignore_cert`, `cert_fingerprint`, `nickname`, `server_password`, `use_nickserv_auth`, `nickserv_password`, `sasl_*`, `znc_*`, `proxy_*`, `use_auto_join` and `auto_rejoin`. The client reads them from the settings again at the start of every connect and every automatic reconnect. A live connection keeps what it has, so after a save the chat says which of them changed and how to apply them now: `/reconnect <server>` disconnects and connects again (`/disconnect <server>` then `/connect <server>` does the same). The chat also lists the names that changed, never the values. If the settings can't be read or have a bad value, the connect goes ahead with the settings already loaded and says so.

**Needs a restart of RudeChat:** only `server_name` (it names the client and its files) and `auto_connect_to_networks` (it is only used at start-up).

If you edit a file by hand in a text editor, nothing watches the file. Save a change in the Servers tab to trigger the reload, or restart the app. Saving rewrites the file, so it also strips your comments.

## Send pacing

A server can't tell the client how fast it will take lines. Some let a burst through and queue the rest, and some close the connection for flooding. So the client paces the lines you type or paste with a limit of its own, a token bucket in [`Util/send_limiter.py`](../src/rudechat4/Util/send_limiter.py).

- The bucket holds `send_burst` lines (4) and gains one every `send_interval_ms` (1000 ms). A line takes one. A 10 line paste sends 4 lines at once, then about one a second.
- It covers everything you type: messages, `/me`, `/msg`, `/notice`, `/mac`, `/cowsay` and the rest. It does not cover what the client sends for itself (`PONG`, `CAP`, `JOIN`, `WHO`, CTCP replies), which is never held back.
- Lines go out in the order they were typed, including a second paste while the first is still going.
- A paste that will take two seconds or more says so: `Sending 20 lines, about 16 seconds. /cancel stops the rest.` `/cancel` drops the lines still waiting. The line being sent right then is dropped too, and nothing is put back in the entry box.
- If the server answers with `263` (try again later), the interval doubles, up to 8 times as long, and the chat says so. It goes back to normal after two minutes without another `263`.
- `send_interval_ms = 0` turns pacing off. The old fixed pauses between the lines of one `/mac`, `/cowsay` or multi-line send are used then.
- Each connection starts with a full bucket. Changes to the two options apply from the next line after `/reload`.
- Libera's own limits aren't published. The defaults are a guess that stays under common server limits. Raise `send_interval_ms` if you are disconnected for flooding, or raise `send_burst` if you want larger pastes to start faster.
