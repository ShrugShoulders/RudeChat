# State and persistence

This page lists what `RudeChatClient` and `RudeGui` keep in memory, who changes it, who reads it, and what reaches the disk. It also lists every background task, how history is trimmed, and what happens when a server drops, a client reconnects or the app exits.

For the startup order and the Qt/asyncio bridge, see [architecture.md](architecture.md). For the files themselves, see [data-files.md](data-files.md). Slash commands are in [commands.md](commands.md). Terms are in [glossary.md](glossary.md). Bugs found while tracing this code are in [known-issues.md](known-issues.md).

Everything here comes from reading the source. Where a path was traced but not run, the text says so.

## Two names for one server

A client has two server identifiers, and different dictionaries use different ones.

| Attribute | Comes from | Used as the key for |
| --- | --- | --- |
| `server` | the server's `server` setting (a hostname) | `channel_messages` (outer key) |
| `server_name` | the server's `server_name` setting (a label) | `highlighted_channels`, `motd_dict`, GUI `clients`, `popped_out_channels`, `channel_topics`, and the file names `channel_messages_<server_name>.json`, `<server_name>_away_users.json`, `<server_name>_open_dms.txt` |

If `server_name` is empty, `read_config` uses the name the settings are saved under, before any of the server's files are read, and that is also the GUI key. `Server_1`, `Server_2` and so on remain only for a saved name that can't be a server name.

## RudeChatClient state

Attributes below are created in `RudeChatClient.__init__` ([`rude_client.py`](../src/rudechat4/rude_client.py)) unless the table says otherwise. "Saved" means written to a file in `~/.config/rudechat`.

### Wiring and runtime handles

| Attribute | Shape | Written by | Read by | Saved |
| --- | --- | --- | --- | --- |
| `master`, `entry_widget`, `server_text_widget`, `gui` | Qt objects passed to the constructor. Every client shares the same widgets. | `__init__`, `set_gui` | Everywhere that draws text | No |
| `loop` | The asyncio loop from `current_loop()` (`Util/event_loop.py`) | `__init__` | `loop.create_task(...)` calls in the client and GUI | No |
| `time_zone` | `tzlocal` zone | `__init__` | CTCP `TIME` reply | No |
| `reader`, `writer` | asyncio stream pair, `None` until connected | `connect_to_server`, `close_connection` | `handle_incoming_message`, `_await_welcome_message`, `send_message` | No. `close_connection` closes this client's socket on disconnect and before each new connection. |
| `tasks` | `{task key: asyncio.Task}` | `RudeGui.init_client_with_config` and `create_tasks` | `cancel_client_tasks`, called by `shutdown_connection` (on `/disconnect`) and `create_tasks` (on `/connect`). `stop_async_loop` still uses `asyncio.all_tasks` for a full quit. | No |
| `ping_threads` | `list[threading.Thread]` of notification sound threads | `trigger_beep_notification` | `trigger_beep_notification` (drops finished ones before adding) | No |
| `watcher` | `AutoAway` (created in `read_config`, replaced in `reload_config`; not in `__init__`) | `read_config`, `reload_config` | `handle_user_input`, `cmd_me`, `away_watcher` | No |

### Config values

`read_config` ([client_settings.py](../src/rudechat4/Client/client_settings.py)) copies every key of the `[IRC]` section onto the client: `server`, `port`, `ssl_enabled`, `nickname`, `server_name`, the NickServ, SASL and ZNC settings, `ignore_cert`, `auto_join_channels` (a list), the notification colours and the on/off switches such as `use_logging`, `use_emojis`, `green_text` and `replace_pronouns`. None of these exist before `read_config` runs. It also loads history, away users, the ignore list and the DM list, so reading a config touches the disk. `read_config` parses the whole file before it sets anything, so a bad or missing option raises `ValueError` and leaves the client unchanged. `RudeGui.init_client_with_config` then prints the reason in the chat view and does not add the server. `reload_config` works the same way: a bad file keeps the previous settings and prints a notice, and the other servers still reload.

`reload_config` runs after the server config window closes. It refreshes only the display and behaviour switches, the colours and `auto_join_channels`. It does not change a live connection's `server`, `port`, `ssl_enabled`, `ignore_cert`, `nickname`, passwords or SASL, ZNC and proxy settings. When the file differs from what the client is using, it tells the user which names changed and to type `/reconnect <server>`. `connect_to_server` calls `refresh_connection_settings`, which reads those options from the file again at every connect and automatic reconnect, so no restart is needed. Only `server_name` and `auto_connect_to_networks` need one. It then calls `join_new_channels`.

### Connection and protocol flags

| Attribute | Meaning | Written by | Read by |
| --- | --- | --- | --- |
| `is_connected` | The GUI thinks this client is connected | `create_tasks` sets it before `connect()` runs. `disconnect` clears it. | `client_connect`, `join_channel`, `disconnect` |
| `connecting` | A connect attempt is in progress for this client | `create_tasks` sets it for the whole attempt and clears it in a `finally` | `create_tasks`, which refuses a second `/connect` with "Already connecting to this server" instead of opening a second socket |
| `disconnect_requested` | The user asked to disconnect | `disconnect` sets it. `client_connect` clears it. | `reconnect` |
| `loop_running` | Shared on/off switch for every background loop | `disconnect`, `shutdown_clients`, the receive loop's `CancelledError` handler, `reconnect`, `client_connect` | Every `while self.loop_running` loop |
| `isupport_flag` | A `005` line was seen during registration | `_await_welcome_message` | The same function |
| `away_notify`, `extended_join`, `account_notify` | Capability acknowledged by the server | `prtcl_CAP`, `handle_znc_status_message` (clears all three when a `*status` message contains "disconnected") | `prtcl_JOIN`, `send_who`, `prtcl_CAP` |
| `who_for_chan_complete` | Every joined channel has had its WHO (set again after each reconnect) | `request_who_for_all_channels` | `the_worker` |
| `whois_gathering_complete` | The one-time WHOIS pass finished | `the_worker` | `away_updater` |
| `who_user_request` | The user typed `/who`, so show the reply | `command_parser`, `get_direct_message_target`, GUI user list menu | `bprtcl_who_replies`, `bprtcl_whois_replies`, `whois_display` |
| `whois_requested` | A set of folded nicknames whose `/whois` the user asked for, so only their reply is shown and a background WHOIS can't use it up | `command_parser`, `get_direct_message_target`, GUI user list menu | `bprtcl_whois_replies`, `prtcl_401` |
| `ping_start_time` | `time.monotonic()` when a ping went out, or `None` | `ping_server` | `prtcl_PONG` |
| `ping_token` | The token of that ping | `ping_server` | `prtcl_PONG` |
| `ping_reply_shown` | True while the ping in flight was typed (`/ping` with no argument), so its `PONG` is printed once. The keep-alive's `PONG` (token `rc` and digits) is never printed. | `ping_server` | `prtcl_PONG` |

None of these are saved. `reset_state` leaves all of them alone.

### Server limits

Set by `prtcl_005` from the `ISUPPORT` line during registration. Each call first resets them to defaults, then applies the parameters on that one line.

| Attribute | Shape | Default |
| --- | --- | --- |
| `nicknamelen`, `chan_limit`, `channellen`, `topiclen` | `int` (all `0` in `__init__`) | 16, 250, 50, 390 |
| `chantypes` | `list[str]` of channel prefixes | `['#', '&']` |
| `chanmodes` | `{'list': [...], 'parameter': [...], 'setting': [...], 'no_parameter': [...]}`. Not in `__init__`. | Built-in lists: `list` is `e I b q`, `parameter` is `k`, `setting` is `f l j`, the rest go in `no_parameter` |
| `mode_to_symbol` | `{mode letter: symbol}` in `PREFIX` order, so the first entry is the highest rank | `{'o': '@', 'v': '+'}` |
| `mode_values` | The values of `mode_to_symbol` as a list. It is what the code strips from nicknames. | `[]` |

`reset_state` clears `mode_to_symbol` but not `mode_values`, so `mode_values` keeps the old symbols until the next `005` line.

### Channels, DMs and users

| Attribute | Shape | Written by | Read by | Saved |
| --- | --- | --- | --- | --- |
| `current_channel` | `str`, `''` or `None` when nothing is selected | `RudeGui.switch_channel`, `on_server_change` | Almost every display path | No |
| `joined_channels` | `list[str]` of joined channels, open DM nicknames and bang channels such as `!HELP!` | `join_channel`, `open_dm`, `prepare_direct_message`, `auto_attach`, `whois_display`, `display_help`, `cmd_mentions`, removal in `leave_channel`, `close_dm`, `remove_kicked_channel` | `update_gui_channel_list`, `join_channel` (counts against `chan_limit`), `request_who_for_all_channels` | No |
| `detached_channels` | `list[str]`, ZNC channels the user detached | `detach_channel` | `notify_user_if_mentioned`. Nothing removes an entry. | No |
| `dm_list` | `list[str]` of nicknames with an open DM | `open_dm`, `close_dm`, `prepare_direct_message`, `prtcl_NICK_dm_helper`, `load_dm_list` | `replace_dms_in_gui`, `prtcl_QUIT` | `<server_name>_open_dms.txt`, by `save_dm_list` on every change |
| `cap_who_for_chan` | `list[str]` of channels and DMs where WHO was already sent. The name is not explained in the code. | `request_who_for_all_channels`, `/join`, `/who`, `open_dm`, `load_dm_list`, info tabs | `request_who_for_all_channels`, `RudeGui.highlight_who_channels` (greyed text means "not yet queried") | No |
| `channel_users` | `{channel: list[str]}`. Entries carry a mode symbol prefix such as `@nick`. | `prtcl_353` (raw names), `sort_users` (rewrites with prefixes), `prtcl_JOIN`, `prtcl_PART`, `prtcl_QUIT`, `prtcl_KICK`, `prtcl_NICK`, `prtcl_MODE` | `update_gui_user_list`, `color_message_mentions`, `request_who_for_missing_users`, pop-out windows, `update_users_label` | No |
| `user_modes` | `{channel: {nickname: set[mode letter]}}` | `sort_users`, `prtcl_MODE`, `prtcl_PART`, `prtcl_QUIT`, `leave_channel` | `get_user_mode`, `sort_users` | No |

### History

| Attribute | Shape | Written by | Read by | Saved |
| --- | --- | --- | --- | --- |
| `channel_messages` | `{server: {channel or nickname or bang channel: list[str]}}`. Each string is one finished display line ending in `\n`, with IRC control codes and 24-bit ANSI colour for nicknames already embedded. | `save_message`, `_log_channel_message`, `append_to_channel_history`, `user_input_*`, `query_msg_handler`, every `prtcl_*` join/part/quit/kick/nick/topic handler, `display_help`, `whois_display`, `cmd_mentions`, `load_channel_messages`; emptied for one channel by `RudeGui.clear_chat_window` | `RudeGui.display_last_messages` (last 800 lines), `RudePopout.load_channel_messages` (last 150), `save_channel_messages`, `trim_messages` | `channel_messages_<server_name>.json`. See below. |

`save_channel_messages` reads the existing file, replaces the top-level key for this client's `server` with the in-memory copy, and writes the result with `indent=2`. It holds a per-server `asyncio.Lock` (`RudeGui.save_lock`) so saves of one file never overlap. It writes a temporary file, flushes it to disk and swaps it in, in a worker thread, so a crash or a failed save leaves the old file intact. A save with nothing new since the last one does nothing. A history file that can't be read as one (at load or at save) is renamed to `…json.damaged` and a new one is started; the server's tab says so. If it can't be renamed it is not written over. The file belongs to one server, so history under an earlier address is merged into the one in use (`adopt_history`, after loading and when the address changes), older lines first, and the earlier key is dropped at the next save. A server with no `server_name` uses the name its settings are saved under. Earlier versions loaded its history from a shared `channel_messages_None.json`, so when it has no file of its own its lines are read from that one, which is left in place. Old `*.lock` files from earlier versions are no longer used and can be deleted.

Saves happen:

- every 30 s in `auto_save` while `loop_running` is true,
- in `shutdown_clients` (`/quit` and the tray menu), for every client at the same time,

`disconnect` does not save.

Bang channels (`!HELP!`, `!WHOIS!`, `!MENTIONS!`) live in `channel_messages` like any other channel. `remove_bang_channels` deletes every key that starts with `!` in `shutdown_clients` (`/quit` and the tray menu), and every close path now goes through it.

### Away, WHO and WHOIS

| Attribute | Shape | Written by | Read by | Saved |
| --- | --- | --- | --- | --- |
| `away_users_dict` | `{nickname: away message}`. An empty string means "away, message unknown yet". | `prtcl_AWAY`, `_who_reply_data_handler` (WHO flag `G`), `bprtcl_whois_replies` (301), `send_away_notification`, `away_watcher`, `remove_away_status`, `prtcl_401`, `prtcl_QUIT`, `load_away_users_from_file` | `RudeGui.highlight_away_users`, `whois_worker`, `update_away_status`, `_away_user_helper` | `<server_name>_away_users.json`, by `away_watcher` every 120 s (250 s when `use_auto_away` is off). Loaded in `read_config`. Your own nickname is removed on load. |
| `away_notified` | `set[str]` of nicknames already announced as away | `_away_user_helper` | The same function | No. `the_cleaner` empties it every 1200 s. |
| `who_user_data` | `{nickname: dict}` with keys `nickname`, `username`, `host`, `server`, `channel`, `status`, `mode`, `who_message`, `shared-channels`, and `account` when the reply carried it | The nested `update_user_data` in `bprtcl_who_replies`, `prtcl_AWAY`, `update_away_status` | `ignore_user_from_gui`, `unignore_user_from_gui`, `RudeGui.open_user_info`, the user list menu | No. `reset_state` does not clear it. |
| `solicited` | `{group: monotonic time}`, until when replies of that group (`admin`, `info`, `version`, `stats`, `lusers`, `oper`) show in the chat | `expect_reply`, from the server query commands and `/oper` | `expecting` reads it. Entries just lapse. | No |
| `channel_keys` | `{folded channel name: key}` for channels joined with a key | `join_channel` | `m_prtcl_ChannelJoinUnable` on a `475` reply | No. Kept across reconnects, so a rejoin can use it. |
| `user_hostmasks` | `{nickname: (username, host)}`, the last hostmask seen for each user | `note_hostmask`, called from `prtcl_353` (with `userhost-in-names`), `prtcl_JOIN`, `prtcl_PRIVMSG`, `prtcl_CHGHOST` and `prtcl_NICK` (moves the entry). `prtcl_QUIT` removes it. | `known_userhost` (ignore and unignore from the user list), `user_details` (the User Data window) | No |
| `who_details` | `list[dict]`. Not in `__init__`; created on the first WHO reply with `hasattr`. | `bprtcl_who_replies` | The `315` branch of the same function, which empties it | No |
| `whois_data` | `{nickname: dict}` using keys such as `Username`, `Hostname`, `Realname`, `Server`, `Channels`, `Away`, `Logged In As` | `bprtcl_whois_replies` | `whois_display`, `save_whois_to_file` | The text goes to `whois/whois_<nickname>.txt`. The dict is cleared once by `the_worker` and by `reset_state`. |
| `whois_executed` | `set[str]` of nicknames already sent a WHOIS from the DM path | `get_direct_message_target`, `get_away_user_whois` | The same two functions | No. `reset_state` clears it. |
| `account_cache` | `{nickname: account}` | `prtcl_ACCOUNT`, `prtcl_JOIN` (with `extended-join`), `bprtcl_who_replies` (WHOX) | Only the membership checks in `prtcl_ACCOUNT`. No other reader found. | No |
| `motd_dict` | `{server_name: str}`, the text of the "server" view | `add_server_message` (every server notice appends), `prtcl_376` | `display_server_motd` | No. `reset_state` clears it. Nothing trims it while connected. |
| `motd_lines` | `list[str]` while an MOTD arrives | `prtcl_372`, `prtcl_375` | `prtcl_376` | No |

### Highlights and mentions

| Attribute | Shape | Written by | Read by | Saved |
| --- | --- | --- | --- | --- |
| `highlighted_channels` | `{server_name: {channel: {'index': int, 'bg': colour string}}}` | `save_highlight`, `restore_channel_bg_colors`. Entries are removed by `detach_channel`, `leave_channel`, `close_dm`, `remove_kicked_channel` and `RudeGui.on_channel_click`. | `restore_channel_bg_colors`, which runs after every `update_gui_channel_list` | No |
| `mentions` | `{target: list[str]}`. Each string is `[time] <sender> text`. | `notify_user_if_mentioned` | `cmd_mentions`, the `/mentions` command | No. `/mentions clear` empties it. |

### Ignore list, friends, macros

| Attribute | Shape | Written by | Read by | Saved |
| --- | --- | --- | --- | --- |
| `ignore_list` | `list[str]`. Entries are `*!user@host` masks from the GUI menu, or whatever text you typed after `/ignore`. | `ignore_user`, `unignore_user`, `ignore_user_from_gui`, `unignore_user_from_gui`, `load_ignore_list` | `should_ignore_sender`, which matches with `rude_ircutil.mask_matches` against `nick!user@host` | `ignore_list.txt`. One file for all servers, rewritten in full on every change. |
| `friends` | `RudeFriends` with `friend_list` (`list[str]`) and `online_friends` (`list[str]`) | `/watch`, `prtcl_JOIN`, `prtcl_QUIT` | `prtcl_JOIN`, `prtcl_ACCOUNT` | `friend_list.txt`, shared by all servers, rewritten in full on every change. `online_friends` is memory only. |
| `ASCII_ART_MACROS` | `{file name without .txt: text}` | `load_ascii_art_macros`, `update_available_macros` | `cmd_mac`, `handle_pop_out_mac_command` | No. Reloaded from `Resources/Macros`. |
| `config` | Name of the server under `servers` (`''` until `read_config` finishes) | `read_config` | `AutoAway` | No |

Each client holds its own copy of `ignore_list` and its own `RudeFriends`, loaded once at startup. Two servers editing the shared files overwrite each other's later changes. See [known-issues.md](known-issues.md).

### Attributes created outside `__init__`

`chanmodes`, `who_details`, `watcher`, `current_server` (set by `RudeGui.on_server_change`, never read), and every config value from `read_config`. Code that touches them before the first `005` line or before `read_config` can raise `AttributeError`. Most callers catch that and log it.

## RudeGui state

`RudeGui` ([`rude_gui.py`](../src/rudechat4/rude_gui.py)) builds its state in this order: `__init__`, `read_config`, `init_layout`, `set_misc_variables`, `set_gui_theme`, `init_client`.

### App settings

`read_config` fills about 30 plain attributes (`window_bg`, `chat_font_size`, `list_user_away_fg`, `url_color` and so on). It runs at startup and again after app settings are saved (`apply_app_settings`). Nothing in `RudeGui` writes the file; `RudeConfigGui` does. Missing keys fall back to defaults in the code. The flags are:

| Attribute | Config key | Effect |
| --- | --- | --- |
| `minimize_to_tray` | `[Utility] minimize_to_tray` | Closing the window hides it instead of quitting |
| `log_on` | `[Utility] turn_logging_on` | GUI-side debug logging. The client has its own `log_on` from `[IRC] log_on`. |
| `generate_nickname_colors` | `[Utility] generate_nickname_colors` | Random colour per new nickname, or plain foreground |
| `main_nickname_color`, `tab_complete_terminator`, `scrollbar_bg`, `url_color` | `[Utility]` | Colour and tab-completion settings |

### Attributes from `set_misc_variables`

| Attribute | Shape | Written by | Read by | Saved |
| --- | --- | --- | --- | --- |
| `nickname_colors` | `{nickname: '#rrggbb'}` | `load_nickname_colors`, `reset_nick_colors`, `update_nickname_colors`, `prtcl_353` | `ansi_color_nickname`, `RudeColours` window | `nickname_colours` and `nickname_colours_backup` in `settings.json`. See below. |
| `clients` | `{server_name: RudeChatClient}` | `add_client` (refuses a name already taken, ignoring case) | `on_server_change`, `client_connect`, quit and away fan-out, the shutdown path | No |
| `channel_topics` | `{server_name: {channel: topic}}` | `bprtcl_topic`, `display_help` | `switch_channel`, `RudePopout.set_topic` | No |
| `entry_history` | `list[str]`, last 10 inputs | `on_enter_key` | `show_previous_entry`, `show_next_entry` | No |
| `history_index` | `int` position in `entry_history` | `on_enter_key`, arrow keys | Same | No |
| `popped_out_channels` | `{server_name: list[str]}` of channels shown in a pop-out window and hidden from the main list | `inform_gui`, `append_to_pop_out_dict`, `remove_from_pop_out_dict` | 40 or so checks in the client and GUI, mostly "display here or in the pop-out" | No |
| `pop_out_windows` | `{channel or nickname: [QWidget, RudePopout]}`. Not keyed by server. | `open_pop_out_window`, `remove_from_pop_out_dict` | `pip_to_pop_out`, `pipe_mode_to_pop_out`, `update_user_selector_list`, `handle_action_ctcp` | No |
| `server_colors` | `{combo box index: {'fg': colour, 'bg': colour}}` | `on_server_change`, `highlight_server` | `on_server_change` | No |
| `download_channel_list` | `{channel: {'user_count', 'topic'}}`, one server's, the client in `channel_list_client` | `prtcl_322`, cleared by `show_channel_list_window` and that client's `reset_state` | `ChannelListWindow`, `prtcl_323` | `channel_list.txt`, rewritten at the end of each `/list` |
| `previous_server_index` | `int` or `None` | `on_server_change` | `on_server_change` | No |
| `iconed` | `bool`, window is hidden in the tray | `send_to_tray`, `restore_from_tray` | Nothing outside those two | No |
| `rude_shutdown` | `RudeShutdown` window | `set_misc_variables`, replaced in `client_shutdown` | `destroy_client` | No |

`irc_colors` (a fixed table of IRC colour numbers `00` to `98`) is set in `__init__` and duplicated in `RudePopout`.

### Attributes created elsewhere

| Attribute | What it is |
| --- | --- |
| `irc_client` | The current client. `init_client` first creates a stray client with no server config. `on_server_change` replaces it with `clients[selected server]`. Code compares `self.gui.irc_client == self` to ask "is this the server on screen?". |
| `channel_window` | `ChannelListWindow`, created by `show_channel_list_window` for `/list`. Opening one closes the earlier one; `channel_list_client` is the client it was opened for, and `prtcl_322` adds its rows. |
| `tray_icon`, `tab_filter`, `arrow_key_filter` | Qt helpers created in `init_layout`. |
| `settings_window` | The settings window. Opening it while it is visible brings it forward instead of making a second. |
| `color_selector`, `user_info_window`, `user_info_ui` | The most recent colour or user-info window. Overwritten on each open. |

### Nickname colours on disk

`load_nickname_colors` runs at startup and on `reset_nick_colors`. Code that adds or renames a nickname calls `schedule_nickname_colors_save` (JOIN, NICK and each new name in `prtcl_353`). That marks the files out of date and starts a 2 second single-shot timer, so a burst of new names produces one write of `nickname_colours.json` and one of the backup. `flush_nickname_colors` does the write. It also runs from `destroy_client` and before the colour editor opens, so nothing is lost on exit and the editor reads a current file. A write only happens after the timer fires, so a hard crash can lose up to 2 seconds of new colours. `save_nickname_colors` still writes at once when called directly, as the Colors menu Save action does. When `generate_nickname_colors` is off, the loader returns every nickname with `window_fg` and the file is not rewritten from that path.

### Pop-out window state

`RudePopout` ([`GUI/rude_popout.py`](../src/rudechat4/GUI/rude_popout.py)) keeps `parentGui`, `channel`, `server_name`, `irc_client`, `form`, `entry_history` (10 lines) and `history_index`. It reads `channel_messages` (last 150 lines) when it opens and then receives new lines from client calls such as `pip_to_pop_out`. It saves nothing on its own.

## Background tasks

`RudeGui.create_tasks` ([`GUI/gui_servers.py`](../src/rudechat4/GUI/gui_servers.py)) starts these for a client. It runs once at startup when `auto_connect_to_networks` is on, and again from `client_connect` for `/connect` and the server list menu. It first awaits `connect()`, so the tasks start only after the welcome sequence ends. If `auto_connect_to_networks` is off, the client is created and configured but no tasks run.

All loops share `loop_running`. Cancelling one helper loop only ends that task: its `CancelledError` handler logs and re-raises, and leaves `loop_running` alone. The receive loop (`handle_incoming_message`) is the exception. When it is cancelled it sets `loop_running = False`, which stops its siblings at their next check.

| `tasks` key | Coroutine | What it does | Interval | Stops when |
| --- | --- | --- | --- | --- |
| `keep_alive` | `keep_alive` | Sleeps, then calls `ping_server` | 60 s | `loop_running` is false, or cancelled |
| `auto_save` | `auto_save` | `save_channel_messages` | 30 s | Same |
| `auto_trim` | `auto_trim` | `trim_messages` | 125 s | Same |
| `handle_incoming_message` | `handle_incoming_message` | Reads the socket, splits lines, dispatches by IRC command. Calls `reconnect` on EOF, `OSError` or a 256 s read timeout. | Continuous | `loop_running` is false after a read returns, or cancelled |
| `auto_who` | `request_who_for_all_channels` | After 4 s, sends WHO for the next channel (not a DM or info tab) not in `cap_who_for_chan`, 14 s apart, and sets `who_for_chan_complete` whenever every joined channel has been asked. It checks again every 5 s for new channels and waits while the client is not connected. | Runs until stopped | `loop_running` false or cancelled. `start_who_task` keeps one copy: `join_new_channels` starts it only if none is running, and `reconnect` replaces it. |
| `auto_away` | `away_watcher` | Marks you away after `auto_away_minutes` idle, and saves `away_users_dict` | 120 s (250 s when `use_auto_away` is off) | `loop_running` is false |
| `auto_clean` | `the_cleaner` | Clears `away_notified` | 1200 s | Same |
| `read_marker` | `read_marker_watcher` | Sends `MARKREAD` for the tabs on screen | 3 s | Same |
| `away_update` | `away_updater` | Copies away text into `who_user_data` through `update_away_status` once `whois_gathering_complete` is true | 300 s, or polls every 60 s before that | Same |
| `el_worker` (task name `la_worker`) | `the_worker` | Waits for `who_for_chan_complete`, runs `whois_worker` once, clears `whois_data`, sets `whois_gathering_complete`, ends | Polls every 60 s | Finishes on its own. It does not run again after a reconnect. |
| `who_missing_users` | `request_who_for_missing_users` | Sends WHO for users missing from `who_user_data`, 10 s apart | 600 s | `loop_running` is false |
| `load_ascii_art_macros` | `load_ascii_art_macros` | Reads `Resources/Macros/*.txt` into `ASCII_ART_MACROS` | Once, at client creation | Finishes on its own |

`whois_worker` is not a task of its own. It sends `WHOIS` for each away user with an empty message, 5 s apart, and only when `auto_whois` is on.

### Tasks that are not in a dictionary

Background work is started with `spawn` (`Util/background.py`) instead of a bare `create_task`. It keeps the task in a module-level set until it ends, because asyncio holds only a weak reference, and a done-callback logs any exception the task raised (`Background task <name> failed`) with its traceback. Cancelled tasks log nothing. This covers the Enter key handler, `handle_upload`, `away_client_task`, `save_dm_list`, `update_available_macros`, `connect_to_specific_server`, `leave_channel` from the channel menu, the user and server list actions, the pop-out entry box, and the long-running tasks in `tasks`. `stop_async_loop` spares tasks named `on_enter_key` and `quit_client_task` and cancels the rest. Three places still call `create_task` themselves: the startup connect (held in `startup_connects`), the shutdown task (stepped to its end by hand) and the DCC transfers (held by `DccManager`). A test fails if a new bare call appears elsewhere.

### Timers and threads outside asyncio

| Item | Where | What it does |
| --- | --- | --- |
| `qt_update` | [`__main__.py`](../src/rudechat4/__main__.py#L123) | Every 10 ms: `loop.stop()`, `loop.run_forever()`, reschedule. This is the only thing that runs asyncio. |
| `BatchDecoderWorker` | `decode_pool` (a one-thread `QThreadPool`) in [`GUI/gui_display.py`](../src/rudechat4/GUI/gui_display.py) | One per `insert_text_widget` call and per channel switch, all on the single-thread `decode_pool`. Decodes text off the main thread and emits a signal back. |
| Sound threads | `trigger_beep_notification` | One `threading.Thread` per mention with sound on. Daemon threads. The ones still running are in `ping_threads`. |
| `QTimer.singleShot` | `bind_return_key`, config window close, `destroy_client`, `on_channel_click` | Short delays only |

## History limits and trimming

| What | Limit | Where |
| --- | --- | --- |
| In-memory lines per channel, DM or bang channel | 800, enforced by `trim_messages` every 125 s. The comment in the code says 500. | `trim_messages` |
| Lines drawn when you switch to a channel | Last 800 | `RudeGui.display_last_messages` (`num=800`) |
| Lines on screen, in the main chat view and in each pop-out or split pane | 1000. The oldest drop off the top, and a reader scrolled up keeps their place. The server tab is a chat view too, so it shows at most this much. | `RudeTextBrowser.MAX_LINES`, `keeping_place` |
| Lines drawn in a pop-out window | Last 150 | `RudePopout.load_channel_messages` |
| Input history | Last 10 lines, in `RudeGui` and in each pop-out | `on_enter_key`, `save_entry_history` |
| Outgoing line length | 420 characters per chunk, 0.7 s between chunks | `handle_user_input`, `send_message_chunks` |
| Saved history file | Whatever is in memory at the next save. Trimming shrinks the file only after the next `auto_save`. | `save_channel_messages` |
| Text logs in `Logs/` | None. Files grow without a limit. | `log_message` |
| `RudeChat4.log` | Rolls over at 1 MB and keeps two older files. `PrivateRotatingFileHandler` writes at INFO. `enable_debug_logging` lowers it to DEBUG when `log_on` or `turn_logging_on` is set. | `configure_logging`, `enable_debug_logging` |
| `motd_dict`, `who_user_data`, `account_cache`, `mentions`, `nickname_colors` | None. They grow until restart (or until `/mentions clear`, or `reset_state` for `motd_dict`). | Various |

A freshly loaded history file is not trimmed until the first `auto_trim` tick, 125 s after startup, so a large file is held in full until then.

## Disconnect, reconnect and exit

### `reset_state`

`reset_state` ([client_connection.py](../src/rudechat4/Client/client_connection.py)) clears `motd_dict`, `joined_channels`, `motd_lines`, `channel_users`, `user_modes`, `mode_to_symbol`, `whois_data`, `whois_executed`, `who_user_data`, `user_hostmasks`, `away_users_dict`, and the GUI's `download_channel_list` if it holds this server's `/list`. It removes channel names from `cap_who_for_chan` (non-channel entries stay) and sets `who_for_chan_complete` and `whois_gathering_complete` to false. It leaves everything else, including `channel_messages`, `dm_list`, `detached_channels`, `highlighted_channels`, `mentions`, `account_cache` and the capability flags. `reconnect` then calls `restart_who_tasks`, which starts `auto_who` and `el_worker` again when they have finished. After `/disconnect` and `/connect`, `create_tasks` starts every task fresh.

### Connection drops

1. `handle_incoming_message` sees EOF, an `OSError` or a 256 s read timeout. It sends `QUIT` and awaits `reconnect(config_file)`.
2. `reconnect` returns at once if `disconnect_requested` is set. Otherwise it writes notices to the server view, calls `reset_state`, and tries until one succeeds (after a success it calls `restart_who_tasks`). Each attempt waits first (15 s, doubling after each failure, up to 300 s; 5 s to start for ZNC), then runs `connect`, which opens the socket, registers and waits for the welcome sequence.
3. `reconnect` sets `is_connected = False` while it works. `reset_state` clears `current_channel` but first keeps the folded name of the selected tab in `reselect_after_reconnect`. On success `reconnect` calls `replace_dms_in_gui`, then `reselect_previous`, which selects that tab again if it is a private chat; a channel is selected when the server confirms its rejoin (`switch_to_joined`). A tab the user picked meanwhile, or another server on screen, is left alone. It then sets `is_connected` and `loop_running` to true and starts the WHO tasks again. The selected server doesn't change. `connect_to_server` closes the old socket first, and raises `ConnectionError` (after printing the reason) if the new connection fails, which counts as a failed attempt.
4. Channels return through `automatic_join`, which uses `auto_join_channels` only. A channel you joined by hand is not rejoined, except that ZNC replays its own.
5. The background tasks are not recreated. They kept running through the drop. The WHO sweep and `the_worker` already finished, so they do not run again. This path was traced, not run.
6. Only a refused login, registration or certificate ends the retries. `reconnecting` is true throughout, so `/disconnect` can interrupt it.

The old `writer` is closed by `close_connection` before each new connection.

### You disconnect

`/disconnect <server>` or the server list menu calls `disconnect(server_name)` on the current client. For the target client it sets `disconnect_requested`, sends `QUIT`, sets `is_connected = False` and then calls `shutdown_connection()`. That sets `loop_running = False`, cancels only that client's tasks (`cancel_client_tasks`) and closes only that client's socket (`close_connection`). It then clears the ping label and calls `reset_state()` on the target client. It does not save history. The one-shot `load_ascii_art_macros` task is left alone.

`/connect <server>` goes through `client_connect`. It finds the client by name (or by the saved server it was loaded from) and finds the saved server without regard to case. If the client does not exist yet but the settings does, it loads it first. It then calls `create_tasks`, which cancels any leftover tasks, sets `disconnect_requested = False` and `loop_running = True`, and runs `connect`. If the connection fails, it prints the reason, starts no tasks and leaves `is_connected` false so you can try again. Because the old tasks are cancelled first, a quick disconnect and connect no longer leaves two copies of a loop running.

### Exit

| Path | What it does |
| --- | --- |
| Close button, `minimize_to_tray` on (off by default) | `Window.closeEvent` ignores the close and calls `send_to_tray`, which hides the window, or minimises it when there is no tray. Nothing is saved or stopped. |
| Tray menu Quit | `quit_from_tray` restores the window and calls `client_shutdown("Client Quit")` directly, so it works whichever server is selected, even none. |
| `/quit [message]` | Calls `client_shutdown(message)`. The message defaults to `RudeChat4`. A `/quit` typed in a pop-out takes the same path. |
| `client_shutdown` | Sets `shutting_down` (a second call is ignored) and `minimize_to_tray = False`, then schedules `run_shutdown` with `QTimer.singleShot(0, ...)`, so it runs from the Qt event loop and not inside the asyncio loop. `run_shutdown` shows the goodbye window, then steps the asyncio loop by hand, without the 100 ms wait, until `shutdown_clients` ends (at most 12 s). `shutdown_clients` removes the bang channels for every client, sets `loop_running = False` and `disconnect_requested`, then at the same time: saves every client's history, and for each client sends one `QUIT` (1 s limit), cancels its tasks and closes its socket (2 s limit). `destroy_client` then closes the main window. |
| Close button with `minimize_to_tray` off, or a quit from the application or desktop (Cmd+Q, Dock Quit, logoff) | `closeEvent` ignores the close and calls `client_shutdown`, the same path as `/quit`. |
| Signal or kill | No handler exists in the code. |

`destroy_client` closes the window at the end of the shutdown. `closeEvent` sees `shutting_down` and accepts that close. After `app.exec()` returns, `__main__` calls `exit_guard.start`: Python waits for every non-daemon thread when it exits, so a thread stuck in a DNS lookup or a sound player would leave the process running with no window. The guard is a daemon timer that logs the blocking threads and ends the process after 5 seconds if it is still there. The sound threads are daemons for the same reason. `stop_async_loop` is no longer called by any quit path.

## Sensitive data

The state above holds IRC nicknames, hostmasks (`user@host`, which can carry an IP address or hostname), account names, message text, away messages and WHOIS results. `settings.json` holds NickServ, SASL and ZNC passwords in plain text. Rules that likely apply if the data is shared or collected: GDPR and general PII handling for hostmasks and message content, and SOC 2 expectations for credentials at rest. FERPA and COPPA would apply only if the client is used for student or child chat, which the code does not indicate. Before sharing logs, history files or screenshots, redact them or use synthetic data. Security and Privacy review is worth considering for the plain-text credentials and for the upload command described in [known-issues.md](known-issues.md). See also the "Sensitive data" section of [data-files.md](data-files.md).

Files the client writes that [data-files.md](data-files.md) does not list: `<server_name>_open_dms.txt`, and `channel_messages_<server_name>.json.<random>.tmp` (only exists during a save).
