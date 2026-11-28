# Known issues

Problems and oddities found by reading `src/rudechat4` at commit `70e2a2d` on the `RudeChat4.2` branch, plus the uncommitted edits to the GUI config reader (`rude_gui.py` and `Util/config_values.py`). Each item names the place in the code, what is wrong, and the likely effect. For how the pieces fit together, see [architecture.md](architecture.md) and [state-and-persistence.md](state-and-persistence.md). Terms are in [glossary.md](glossary.md).

## How to read this page

- **confirmed**: the code path was traced, and where a tool could check it (a parse, a `grep`, a `configparser` or `fnmatch` call) it was checked. Nothing here was run inside the live app, so "confirmed" describes the code, not an observed crash.
- **suspected**: the code points that way, but the trigger or the effect was not traced end to end.

Links use `file:line` and open the line in the file. Line numbers match the commit above and drift as the code changes.

## Security and data handling

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| confirmed | [rude_client.py:3616](../src/rudechat4/rude_client.py#L3616) | `handle_upload` sends the chosen file's text to `https://bpa.st` and then posts the returned link into the current channel. The only prompt is the file picker. The file contents leave the machine. | Easy to leak private files by accident. Worth a Privacy review and a confirmation dialog. |
| confirmed | [Util/rude_logger.py:20](../src/rudechat4/Util/rude_logger.py#L20) | `RudeChat4.log` always logs at DEBUG with no rotation. Error lines include message text and nicknames. | The file grows without limit and holds personal data. See the "Sensitive data" section of [data-files.md](data-files.md). |

## Logic errors

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| confirmed | [rude_client.py:2991](../src/rudechat4/rude_client.py#L2991) | `user_input_dm_message` tests `self.current_channel` against `channel_messages[server_name]` but then creates the list for `channel`. | If the two ever differ, the next line raises `KeyError`. It is normally masked because they match. |
| confirmed | [rude_client.py:585](../src/rudechat4/rude_client.py#L585) | In `_await_welcome_message`, the ZNC sync timeout inside the line loop sends every `NAMESTOKENS` entry to `prtcl_366`, including `353` replies. `replay_znc_sync` ([line 556](../src/rudechat4/rude_client.py#L556)) does it correctly, so the two paths disagree. | With ZNC and `use_auto_join` off, the user lists after a sync that ends on that path can be empty or wrong. The effect was not reproduced. |

## Connection lifecycle

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| confirmed | [rude_client.py:99](../src/rudechat4/rude_client.py#L99), [261](../src/rudechat4/rude_client.py#L261) | Every `RudeChatClient` deletes all `*.lock` files at construction. `RudeGui.init_client` builds one extra client with no server config ([rude_gui.py:586](../src/rudechat4/rude_gui.py#L586)), and servers are built one after another. | A client created while another is mid-save can remove its lock. The window is small. |
| confirmed | [rude_client.py:918](../src/rudechat4/rude_client.py#L918), [rude_popout.py:789](../src/rudechat4/GUI/rude_popout.py#L789) | `/quit` typed in a pop-out runs `command_parser` in an unnamed task. `stop_async_loop` only spares tasks named `on_enter_key` and `quit_client_task`, so it cancels and then awaits its own caller. | The shutdown never reaches `client_shutdown`. The loops stop but the window stays open and the connections are never closed. A run of the same pattern left the task stuck. Not run in the app. |
| suspected | [rude_gui.py:746](../src/rudechat4/rude_gui.py#L746), [rude_gui.py:846](../src/rudechat4/rude_gui.py#L846) | Nothing stops two connects at once for the same client. `is_connected` stays false until `001` arrives, so `/connect` twice, or `/connect` during the startup connect, runs `create_tasks` twice. The second socket replaces the first without closing it, and the second set of tasks overwrites the `tasks` entries. | A leaked socket and loops that can no longer be cancelled. Both welcome loops read the same reader. |
| confirmed | [rude_gui.py:740](../src/rudechat4/rude_gui.py#L740) | Startup connects one server at a time, and each can wait up to 256 s for TCP plus 60 s for the welcome. | One unreachable server delays adding and connecting every server after it. |
| confirmed | [rude_client.py:761](../src/rudechat4/rude_client.py#L761), [rude_gui.py:746](../src/rudechat4/rude_gui.py#L746) | If no `001` arrives within 60 s, `_await_welcome_message` returns without an error and `create_tasks` and `reconnect` still set `is_connected = True`. | The UI shows a server as connected and starts its loops on a socket that never registered. |
| confirmed | [rude_client.py:579](../src/rudechat4/rude_client.py#L579), [rude_client.py:728](../src/rudechat4/rude_client.py#L728) | `irctokens.tokenise(line)` is outside any `try` in the welcome loop. A blank line raises `IndexError` and `:a` raises `ValueError` (both run), which aborts the connect. The welcome `match` also has no case for `432`, `464`, `465` or `ERROR`, so a bad nickname, a wrong server password or a ban prints nothing for up to 60 s. | A bad line during registration fails the connection, and registration errors are silent. |
| confirmed | [rude_client.py:885](../src/rudechat4/rude_client.py#L885), [rude_gui.py:1562](../src/rudechat4/rude_gui.py#L1562), [rude_client.py:1032](../src/rudechat4/rude_client.py#L1032) | A client that isn't on screen still touches the shared widgets. `update_gui_channel_list` has no "is this the displayed client" check, `insert_text_widget` writes to whatever chat is shown, and the welcome `finish()` clears that chat. `reconnect` also calls `select_first_server`, and `reset_state` empties the GUI-wide `/list` results. | When server A joins or reconnects while server B is on screen, B's channel list and chat view can be replaced by A's, and the view jumps to the first server. |
| confirmed | [rude_client.py:973](../src/rudechat4/rude_client.py#L973) | `reset_state` doesn't reset `cap_who_for_chan`, `who_for_chan_complete`, `whois_gathering_complete`, `who_user_data` or `away_users_dict`. The WHO tasks run once and break, and a reconnect doesn't restart them. | After a reconnect or `/disconnect` then `/connect`, rejoined channels aren't WHO'd again, so user info and away flags fill in only through the slow missing-users sweep. |
| confirmed | [rude_client.py:768](../src/rudechat4/rude_client.py#L768) | `send_message` logs and swallows every failure, including a missing writer. Callers display the line as sent. | Text typed while disconnected or reconnecting shows in the chat and is dropped. |
| suspected | [rude_gui.py:706](../src/rudechat4/rude_gui.py#L706), [rude_client.py:105](../src/rudechat4/rude_client.py#L105) | A config that fails partway through `read_config` can leave a half-configured client. If it fails before `server_name` is set, the error handler itself fails and the server never appears. If it fails later, the client is added with no `config` and no watcher. | A server that is missing or broken in the list with no message. |
| confirmed | [rude_client.py:2316](../src/rudechat4/rude_client.py#L2316), [rude_client.py:2339](../src/rudechat4/rude_client.py#L2339) | The receive `buffer` is local to `handle_incoming_message` and isn't cleared after `reconnect`, so a partial line from the old socket joins the first line of the new one. The timeout branch sends `QUIT :None`, because `TimeoutError.strerror` is `None`. | Low. A garbled first line after a reconnect and a meaningless quit message. |

## Configuration

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| confirmed | [Util/server_defaults.py:40](../src/rudechat4/Util/server_defaults.py#L40), [GUI/rude_config_gui.py:30](../src/rudechat4/GUI/rude_config_gui.py#L30), [190](../src/rudechat4/GUI/rude_config_gui.py#L190), [rude_gui.py:263](../src/rudechat4/rude_gui.py#L263) | Every `ConfigParser` except the template reader uses the default interpolation, so a `%` in a value breaks it. Run: reading `pa%ss` raises `InterpolationSyntaxError`, and setting it raises `ValueError`. | A `%` in a password stops the server loading, because `read_config` reads `sasl_password` even when SASL is off. The editor can't save such a value or even open a file that holds one. A `%` in `tab_complete_terminator` breaks startup. Use `interpolation=None`. These files hold credentials, so SOC 2 and PII handling rules apply. |
| confirmed | [rude_gui.py:1238](../src/rudechat4/rude_gui.py#L1238), [GUI/rude_config_server.py:112](../src/rudechat4/GUI/rude_config_server.py#L112) | Switching files in the server editor calls `config.read()` on the parser that already holds the previous file, which merges instead of replacing. `reload_channels` doesn't clear `entries` or `labels`. | A key missing from file B takes file A's value, and the editor can show and then save A's NickServ, SASL or ZNC password into B. The first-run window has the same problem, plus stacked group boxes. |
| confirmed | [rude_gui.py:685](../src/rudechat4/rude_gui.py#L685) | `add_client` stores `clients[server_name]` without checking. Two files with the same `server_name` (a copied file) make the second replace the first. A file whose name differs from its `server_name` is never matched by `server_checker`, so each config window close can create another client. | The replaced client keeps its socket and tasks but can't be reached. Duplicates collide on nickname. |
| suspected | [rude_gui.py:1337](../src/rudechat4/rude_gui.py#L1337) | `server_name` isn't validated when a file loads. A name with a space makes `self.clients.get(...)` return nothing, and `irc_client` becomes `None`. The name is also used unchanged in file names such as `channel_messages_*.json` and `irc_log_*`. | A hand-edited name with a space or a slash breaks selection or writes outside the config folder. Only local files can cause it. |
| confirmed | [rude_gui.py:906](../src/rudechat4/rude_gui.py#L906) | `update_server_ping` matches with `item.startswith(server_name)`, so `Lib` can rename the entry for `Libera`. The ping is in seconds but formatted with an `ms` suffix, for example `.023ms`. | The wrong server entry can be renamed and then selected. The ping label is off by 1000. |

## Chat, ignore and pop-out behaviour

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| confirmed | [rude_client.py:1650](../src/rudechat4/rude_client.py#L1650) | `should_ignore_sender` uses `fnmatch.fnmatch` on the raw hostmask. `[` and `]` are character-class characters in `fnmatch`, and the match is case sensitive on macOS and Linux. Run: `[bot]!u@h` doesn't match `[bot]!*@*`, and `Bob!u@h` doesn't match `bob!*@*`. | An ignore for a nickname with brackets never matches, and a mask typed in different case doesn't match. Those users aren't ignored. |
| confirmed | [rude_gui.py:1989](../src/rudechat4/rude_gui.py#L1989) | The GUI copies of `get_mode_symbol` and `get_user_mode` weren't updated. `get_user_mode` returns `next(iter(user_modes))` from an unordered set and ignores `display_user_modes`. | The nick label can show `@` or `+` arbitrarily for a user with both, and shows a symbol when the option is off. The client versions sort by prefix order. |
| confirmed | [rude_popout.py:789](../src/rudechat4/GUI/rude_popout.py#L789), [rude_popout.py:113](../src/rudechat4/GUI/rude_popout.py#L113) | Pop-out slash commands other than `/me` and `/mac` go through `command_parser`, which uses the channel selected in the main window. Tab completion in a pop-out reads `mode_values` from the displayed client. | `/topic`, `/names` and `/banlist` can act on the wrong channel, and their output goes to the main chat box. |
| suspected | [rude_popout.py:744](../src/rudechat4/GUI/rude_popout.py#L744) | The pop-out send path has no empty-text guard, no 420 character chunking and no pronoun replacement or colour-code escaping, unlike the main window. | An empty Enter can send `PRIVMSG #chan :`, and long text is truncated by the server. |
| suspected | [rude_client.py:4407](../src/rudechat4/rude_client.py#L4407) | `prtcl_NICK_dm_helper` edits the shared channel list with no displayed-client check, never calls `save_dm_list`, and doesn't rename the pop-out key. `joined_channels.remove(old_nick)` raises if the nickname is only in `dm_list`. | The open DMs file keeps the old nickname, a pop-out for that DM stops receiving, and another server's list can be edited. |
| confirmed | [rude_client.py:1659](../src/rudechat4/rude_client.py#L1659) | `self.mentions` is cleared only by `/mentions clear`. `notify_user_if_mentioned` doesn't skip ZNC playback, so replayed old mentions also beep, highlight and call `auto_attach`. | Unbounded growth on busy channels, and noise after a ZNC reconnect. |

## State and display

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| suspected | [GUI/rude_popout.py:803](../src/rudechat4/GUI/rude_popout.py#L803) | The pop-out passes the already ANSI-coloured nickname to `save_message` as `sender`. `save_message` colours the sender again and looks the coloured string up in `nickname_colors`. | Saved pop-out lines may show the nickname in the fallback colour, with escape codes nested. |
| suspected | [rude_gui.py:1567](../src/rudechat4/rude_gui.py#L1567), [1476](../src/rudechat4/rude_gui.py#L1476) | Decoding runs in `QThreadPool` workers that all emit back to the main thread. Workers may finish in a different order from the one they started in. | A line could appear before an earlier one, for example a new message right after a channel switch redraws history. README lists "messages loading in the wrong order" as fixed. Not reproduced. |

## Blocking calls inside coroutines

All asyncio work shares the GUI thread (see [architecture.md](architecture.md#qt-and-asyncio-on-one-thread)), so anything below that waits freezes the window for the wait. There is no `time.sleep` anywhere in `src`.

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| confirmed | [rude_client.py:3637](../src/rudechat4/rude_client.py#L3637) | `requests.post(...)` runs in a coroutine with no `timeout`. | The whole UI waits on the network, indefinitely if the host never answers. |
| confirmed | [rude_client.py:3617](../src/rudechat4/rude_client.py#L3617), [3629](../src/rudechat4/rude_client.py#L3629), [3653](../src/rudechat4/rude_client.py#L3653) | `handle_upload` opens `QFileDialog` and `QMessageBox` windows from inside a coroutine. Both run their own nested Qt loop. | Asyncio stops while a dialog is open. |
| suspected | [__main__.py:123](../src/rudechat4/__main__.py#L123) | While that nested Qt loop runs, the 100 ms `qt_update` timer can fire. It calls `loop.run_forever()` on a loop that is already running, which raises `RuntimeError`. The function has a `finally` but no `except`, so the error leaves a Qt slot. PyQt6 may abort the process on an unhandled slot exception. | A possible crash on Chat > Upload File. Not run. |
| confirmed | [rude_client.py:314](../src/rudechat4/rude_client.py#L314), [324](../src/rudechat4/rude_client.py#L324) | `save_channel_messages` uses `aiofiles` for the file I/O, but `json.loads` and `json.dumps(..., indent=2)` of the whole history still run on the loop thread, every 30 s per client. | A pause that grows with history size. Not measured. |
| confirmed | [rude_client.py:2481](../src/rudechat4/rude_client.py#L2481) | `log_message` opens, appends to and closes a file for every message sent or received. | A small stall per message, worse on slow disks. |
| confirmed | [rude_client.py:4820](../src/rudechat4/rude_client.py#L4820), [4829](../src/rudechat4/rude_client.py#L4829), [4832](../src/rudechat4/rude_client.py#L4832), [rude_gui.py:2074](../src/rudechat4/rude_gui.py#L2074), [2083](../src/rudechat4/rude_gui.py#L2083) | `prtcl_353` calls `save_nickname_colors_bak()` and `save_nickname_colors()` for every new nickname in a NAMES list, and each call rewrites the whole JSON file. `update_nickname_colors` ([1876](../src/rudechat4/rude_client.py#L1876)) also calls `update_bak_file` ([rude_gui.py:2044](../src/rudechat4/rude_gui.py#L2044)), which reads and rewrites the backup, on each JOIN and nick change. | Joining a busy channel with many unseen nicknames writes the file hundreds of times on the GUI thread. |
| confirmed | [rude_client.py:238](../src/rudechat4/rude_client.py#L238), [2257](../src/rudechat4/rude_client.py#L2257), [4779](../src/rudechat4/rude_client.py#L4779), [3367](../src/rudechat4/rude_client.py#L3367), [5035](../src/rudechat4/rude_client.py#L5035), [Client/rude_friends.py:42](../src/rudechat4/Client/rude_friends.py#L42) | Plain `open()` calls in `save_away_users_to_file`, `save_whois_to_file` (an `async def`), `prtcl_323`, `fortune_cowsay`, `cmd_fortune` and `RudeFriends`. `load_away_users_from_file` ([246](../src/rudechat4/rude_client.py#L246)), `load_ignore_list` ([3236](../src/rudechat4/rude_client.py#L3236)) and `load_dm_list` ([3251](../src/rudechat4/rude_client.py#L3251)) do the same during `read_config`. | Small files, so short stalls. Listed for completeness. |

Sound playback runs in a `threading.Thread` and calls `subprocess.run` (plus `os.system` for the Linux terminal bell at [rude_client.py:1533](../src/rudechat4/rude_client.py#L1533)). The file manager launch uses `subprocess.Popen`. None of these block the loop.

## Stale and duplicate code

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| confirmed | [rude_gui.py:64](../src/rudechat4/rude_gui.py#L64), [GUI/rude_popout.py:81](../src/rudechat4/GUI/rude_popout.py#L81) | Two different classes named `TabEventFilter`. The pop-out copy has its own `command_list` and takes `(parent, gui)`. | A bug fixed in one copy stays in the other. Check the import path. |
| confirmed | [rude_gui.py:168](../src/rudechat4/rude_gui.py#L168), [GUI/rude_popout.py:142](../src/rudechat4/GUI/rude_popout.py#L142) | Two classes named `ArrowKeyEventFilter`. | Same. |
| confirmed | [Components/rude_user_list_widget.py:6](../src/rudechat4/Components/rude_user_list_widget.py#L6), [GUI/rude_popout.py:7](../src/rudechat4/GUI/rude_popout.py#L7) | Two classes named `RudeUserListWidget`. `rude_gui.py` star-imports the `Components` one ([line 12](../src/rudechat4/rude_gui.py#L12)). The pop-out copy takes the pop-out's client and channel. | The copies have already drifted apart. |
| confirmed | [rude_gui.py:1588](../src/rudechat4/rude_gui.py#L1588), [GUI/rude_popout.py:430](../src/rudechat4/GUI/rude_popout.py#L430) | `decoder`, `tag_text`, `configure_tag_based_on_attributes`, `tag_urls`, `find_urls` and the `irc_colors` table are duplicated between `RudeGui` and `RudePopout`. `escape_color_codes` is also in the client ([3089](../src/rudechat4/rude_client.py#L3089)) and the GUI ([1324](../src/rudechat4/rude_gui.py#L1324)). | Formatting fixes need to be made twice. |
| confirmed | [Components/rude_server_list_widget.py:6](../src/rudechat4/Components/rude_server_list_widget.py#L6), [rude_gui.py:355-362](../src/rudechat4/rude_gui.py#L355) | `RudeServerListWidget` is imported ([line 9](../src/rudechat4/rude_gui.py#L9)) but never created. The call sites are commented out, and the server picker is a `QComboBox` (`server_selector_box`). More commented-out styling for it is at [518](../src/rudechat4/rude_gui.py#L518) and [567](../src/rudechat4/rude_gui.py#L567). | Dead widget and dead comments. |

## Smaller defects

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| confirmed | [rude_client.py:576](../src/rudechat4/rude_client.py#L576), [rude_client.py:2339](../src/rudechat4/rude_client.py#L2339) | Each 4096 byte read is decoded on its own with `errors='ignore'`. A UTF-8 character split across two reads is dropped (run: 2049 `é` came back as 2048). | A character is occasionally lost. An incremental decoder fixes it. |
| suspected | [rude_client.py:2479](../src/rudechat4/rude_client.py#L2479) | The log file name uses `sanitize_save_text(channel)`, so `#a.b` and `#a_b`, or `#x` and `&x`, can map to the same file. | Different channels can share one log. |
| suspected | [rude_client.py:5026](../src/rudechat4/rude_client.py#L5026), [rude_client.py:3361](../src/rudechat4/rude_client.py#L3361) | `/fortune ../../something` joins the typed argument into a path, reads any `.txt` file it finds and posts it, and a missing file raises uncaught. | Local input only. A mistyped name raises and a crafted one reads outside the fortune folder. |
| confirmed | [GUI/rude_config_gui.py:256](../src/rudechat4/GUI/rude_config_gui.py#L256) | `save_config` opens the target with `O_TRUNC` and then writes, so a failed write can leave a truncated config. | Low. Writing to a temp file and calling `os.replace` fixes it. |

## Swallowed errors

About 160 `except Exception` blocks cover the code. Most log through `logging.error`, so a failure shows up only in `RudeChat4.log` and never in the chat window. The ones that hide the most:

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| confirmed | [GUI/rude_colours.py:182](../src/rudechat4/GUI/rude_colours.py#L182) | `except ValueError: pass` around re-selecting the edited row in the nickname colour list. | None in practice. It only means the row wasn't found. |
| confirmed | [rude_client.py:1390](../src/rudechat4/rude_client.py#L1390), [1398](../src/rudechat4/rude_client.py#L1398) | `except (AttributeError, Exception)`. `AttributeError` is already an `Exception`. | Redundant, and a sign the real error was never found. |
| confirmed | [rude_client.py:2429](../src/rudechat4/rude_client.py#L2429) | The main dispatch wraps every handler in one `except Exception` that logs and moves on. | One bad handler never stops the loop, but errors in a handler are easy to miss. |
| confirmed | [rude_gui.py:599](../src/rudechat4/rude_gui.py#L599), [rude_client.py:2494](../src/rudechat4/rude_client.py#L2494) and others | Fire-and-forget `loop.create_task(...)` calls keep no reference and no done-callback (see the task list in [state-and-persistence.md](state-and-persistence.md#tasks-nobody-tracks)). Exceptions inside them print "Task exception was never retrieved" at best. | Failures in `leave_channel`, `save_dm_list` and the context-menu actions are not logged by the app. |
