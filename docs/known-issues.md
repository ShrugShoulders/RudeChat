# Known issues

Problems and oddities found by reading `src/rudechat4` at commit `70e2a2d` on the `RudeChat4.2` branch, plus the uncommitted edits to the GUI config reader (`rude_gui.py` and `Util/config_values.py`). A second read of the whole package at commit `629c99d` added the rows in the security table and the sections "Crashes and lost data", "Protocol handling" and "GUI and formatting". Line numbers in those rows match that commit. Each item names the place in the code, what is wrong, and the likely effect. For how the pieces fit together, see [architecture.md](architecture.md) and [state-and-persistence.md](state-and-persistence.md). Terms are in [glossary.md](glossary.md).

## How to read this page

- **confirmed**: the code path was traced, and where a tool could check it (a parse, a `grep`, a `configparser` or `fnmatch` call) it was checked. Nothing here was run inside the live app, so "confirmed" describes the code, not an observed crash.
- **suspected**: the code points that way, but the trigger or the effect was not traced end to end.
- **accepted**: the code does what the row says, and the effect is small enough that the project leaves it as is.

Links use `file:line` and open the line in the file. Line numbers match the commit above and drift as the code changes.

## Security and data handling

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| confirmed | [rude_client.py:3889](../src/rudechat4/rude_client.py#L3889) | `handle_upload` sends the chosen file's text to `https://bpa.st` and then posts the returned link into the current channel. The only prompt is the file picker. The post now runs in a worker thread with a 5 s connect and 15 s read timeout. The file contents leave the machine. | Easy to leak private files by accident. Worth a Privacy review and a confirmation dialog. |
| accepted | [Util/rude_logger.py](../src/rudechat4/Util/rude_logger.py) | `RudeChat4.log` now logs at INFO, rolls over at 1 MB and keeps two older files (about 3 MB in total). On macOS and Linux only the owner can read it. A `log_on` or `turn_logging_on` option turns DEBUG on. Error lines can still include message text and nicknames. | Personal data stays in the file until it rolls off, and DEBUG mode logs more of it. See the "Sensitive data" section of [data-files.md](data-files.md). A Privacy review should decide whether error lines need redaction. |
| confirmed | [rude_client.py:842](../src/rudechat4/rude_client.py#L842), [rude_client.py:913](../src/rudechat4/rude_client.py#L913) | `send_message` hides `AUTHENTICATE`, `PASS`, `OPER` and channel keys in the debug log, but not `PRIVMSG NickServ :IDENTIFY <password>`, which the registration loop sends. `MODE #c +k secret` from `/mode` is logged too. | With `log_on` or `turn_logging_on`, the NickServ password is written in plain text to `RudeChat4.log`. Credential data, so Security and Privacy review applies. |
| suspected | [rude_client.py:3123](../src/rudechat4/rude_client.py#L3123), [rude_client.py:3098](../src/rudechat4/rude_client.py#L3098), [rude_gui.py:1611](../src/rudechat4/rude_gui.py#L1611) | `/msg NickServ IDENTIFY pw` and `/quote PRIVMSG NickServ :identify pw` are echoed in chat, appended to `channel_messages` and written to the per-DM log. Only `/oper` is kept out of the entry history and masked in the debug log. | The password sits in the chat window, in `channel_messages_*.json` and in log files until they are deleted. |
| confirmed | [Components/rude_text_browser.py:81](../src/rudechat4/Components/rude_text_browser.py#L81) | `webbrowser.open(url)` runs for any link. `URL_PATTERN` (`Util/rude_formatter.py:42`) matches `\w+://`. `Components/rude_topic_label.py:11` already restricts to http, https, ftp and ftps. | Another user can post a `file://`, `smb://` or app-scheme link, and a click makes the OS open it. |
| suspected | [Util/rude_log_writer.py:117](../src/rudechat4/Util/rude_log_writer.py#L117) | Channel and DM logs are opened with `open(path, "a")` and the folder with `os.makedirs`, both with default permissions. `RudeChat4.log` is 0600 (`Util/rude_logger.py:20`). | On a shared machine, other local users can usually read private chats. Personal data, so Privacy review applies. |

## Logic errors

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| confirmed | [rude_client.py:2991](../src/rudechat4/rude_client.py#L2991) | `user_input_dm_message` tests `self.current_channel` against `channel_messages[server_name]` but then creates the list for `channel`. | If the two ever differ, the next line raises `KeyError`. It is normally masked because they match. |

## Connection lifecycle

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| confirmed | [rude_client.py:2316](../src/rudechat4/rude_client.py#L2316), [rude_client.py:2339](../src/rudechat4/rude_client.py#L2339) | The receive `buffer` is local to `handle_incoming_message` and isn't cleared after `reconnect`, so a partial line from the old socket joins the first line of the new one. The timeout branch sends `QUIT :None`, because `TimeoutError.strerror` is `None`. | Low. A garbled first line after a reconnect and a meaningless quit message. |

## Configuration

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |

## Chat, ignore and pop-out behaviour

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| suspected | [rude_client.py:4407](../src/rudechat4/rude_client.py#L4407) | `prtcl_NICK_dm_helper` edits the shared channel list with no displayed-client check, never calls `save_dm_list`, and doesn't rename the pop-out key. `joined_channels.remove(old_nick)` raises if the nickname is only in `dm_list`. | The open DMs file keeps the old nickname, a pop-out for that DM stops receiving, and another server's list can be edited. |
| confirmed | [rude_client.py:1659](../src/rudechat4/rude_client.py#L1659) | `self.mentions` is cleared only by `/mentions clear`. `notify_user_if_mentioned` doesn't skip ZNC playback, so replayed old mentions also beep, highlight and call `auto_attach`. | Unbounded growth on busy channels, and noise after a ZNC reconnect. |
| confirmed | [rude_client.py:2953](../src/rudechat4/rude_client.py#L2953) | `log_message` stamps every line with `datetime.now()`. `prtcl_PRIVMSG` has the `server-time` value but doesn't pass it on, as it now does for `save_message`. | Replayed ZNC lines are written to the log files with the time of the reconnect. |
| accepted | [rude_client.py:2996](../src/rudechat4/rude_client.py#L2996) | `dm_name` keeps the capitalisation of the tab that was opened first, so a DM opened as `nickserv` shows the other user's lines as `nickserv`, not `NickServ`. | Cosmetic. Taking the server's capitalisation means renaming the tab on the first reply, which moves the history and splits the log file. Left as is. |
| confirmed | [rude_client.py:5605](../src/rudechat4/rude_client.py#L5605), [rude_client.py:5445](../src/rudechat4/rude_client.py#L5445), [rude_client.py:5078](../src/rudechat4/rude_client.py#L5078) | The ignore list is checked only in `prtcl_PRIVMSG`. `prtcl_NOTICE` and `prtcl_INVITE` never call `should_ignore_sender` (run: a NOTICE from an ignored `spam!u@h` was shown, and an INVITE from them ran `/join` with `auto_join_invite` on). | An ignored user's notices still show and are kept in the server tab, and with auto-join on invite they can still pull you into any channel. |
| confirmed | [rude_client.py:6397](../src/rudechat4/rude_client.py#L6397) | `/query <nick> <text>` when that chat is already open only prints "You already have a DM open". The text is never sent (run: nothing was written to the socket). | A message typed after `/query` is silently lost whenever the tab exists. |
| confirmed | [rude_client.py:6360](../src/rudechat4/rude_client.py#L6360), [rude_client.py:3943](../src/rudechat4/rude_client.py#L3943), [rude_client.py:3918](../src/rudechat4/rude_client.py#L3918), [rude_client.py:6043](../src/rudechat4/rude_client.py#L6043) | `/mock`, `/cowsay` and `/fortune` send to `self.command_channel` without the `sendable_channel()` check that `/me` and plain text use (run: `/mock` with no channel sent `PRIVMSG  :hElLo wOrLd`, and in `!HELP!` it sent `PRIVMSG !HELP! :...`). | The server answers with an error for every line, and nothing tells the user why. Cowsay and fortune send many lines, so there are many errors. |
| confirmed | [rude_client.py:3330](../src/rudechat4/rude_client.py#L3330), [rude_client.py:6307](../src/rudechat4/rude_client.py#L6307), [rude_client.py:6387](../src/rudechat4/rude_client.py#L6387), [rude_client.py:6397](../src/rudechat4/rude_client.py#L6397), [rude_client.py:6360](../src/rudechat4/rude_client.py#L6360) | These commands rebuild the text with `" ".join(args[n:])`, and `args` comes from `user_input.split()`, so every run of spaces or tabs becomes one space (run: `/msg bob   a    b<tab><tab>c` sent `a b c`). The same goes for `/topic`, `/part`, `/kick` and `/away` reasons. | Spaced text and ASCII art sent through a command is squashed, while a plain typed line keeps its spacing. |
| confirmed | [rude_client.py:3287](../src/rudechat4/rude_client.py#L3287) | `/join` always runs `send_who` and adds the name to `cap_who_for_chan` after `join_channel`, even when `join_channel` refused (already joined, invalid name, limit reached, write failed). Run: `/join #x` while in `#x` sent `WHO #x`. | A needless WHO, and a WHO for a channel the client is not in after a failed join. Low. |

## State and display

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| suspected | [GUI/rude_popout.py:803](../src/rudechat4/GUI/rude_popout.py#L803) | The pop-out passes the already ANSI-coloured nickname to `save_message` as `sender`. `save_message` colours the sender again and looks the coloured string up in `nickname_colors`. | Saved pop-out lines may show the nickname in the fallback colour, with escape codes nested. |
| confirmed | [rude_client.py:2589](../src/rudechat4/rude_client.py#L2589) | `sort_users` orders the names inside each status group with the plain string as the key, so it is case sensitive (run: `Alice, Zoe, apple, bob, zed`). | Capitalised nicknames come before every lowercase one in the user list. Cosmetic. |
| suspected | [rude_client.py:1303](../src/rudechat4/rude_client.py#L1303), [rude_client.py:109](../src/rudechat4/rude_client.py#L109) | `reset_state` clears the user lists and WHO data but not `account_cache`. | After a reconnect a nick can keep an account from the old connection until the next WHO, JOIN or ACCOUNT for it. Low. |
| suspected | [rude_client.py:1035](../src/rudechat4/rude_client.py#L1035), [rude_client.py:5095](../src/rudechat4/rude_client.py#L5095), [rude_client.py:5794](../src/rudechat4/rude_client.py#L5794) | `join_channel` stores the channel as typed, but JOIN, NAMES, MODE and TOPIC key their data by the spelling the server sends. A server that answers `/join #foo` with `#Foo` leaves the history, user list and topic under `#Foo` while the channel list holds `#foo`. Not run against a live server. | An empty user list or topic for a channel typed in another case. |

## Blocking calls inside coroutines

All asyncio work shares the GUI thread (see [architecture.md](architecture.md#qt-and-asyncio-on-one-thread)), so anything below that waits freezes the window for the wait. There is no `time.sleep` anywhere in `src`.

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| accepted | [rude_client.py:314](../src/rudechat4/rude_client.py#L314), [324](../src/rudechat4/rude_client.py#L324) | `save_channel_messages` uses `aiofiles` for the file I/O, but `json.loads` and `json.dumps(..., indent=2)` of the whole history still run on the loop thread, every 30 s per client. | A pause that grows with history size. Measured with synthetic 80 character lines: one save (`loads` of the old file plus `dumps`) took about 5 ms for 2 MB, 21 ms for 11 MB and 107 ms for 55 MB. Left as is. If histories grow into the tens of MB, take a shallow copy of `channel_messages` on the loop thread and run the merge and `dumps` in `asyncio.to_thread`. |
| accepted | [rude_client.py:238](../src/rudechat4/rude_client.py#L238), [2257](../src/rudechat4/rude_client.py#L2257), [4779](../src/rudechat4/rude_client.py#L4779), [3367](../src/rudechat4/rude_client.py#L3367), [5035](../src/rudechat4/rude_client.py#L5035), [Client/rude_friends.py:42](../src/rudechat4/Client/rude_friends.py#L42) | Plain `open()` calls in `save_away_users_to_file`, `save_whois_to_file` (an `async def`), `prtcl_323`, `fortune_cowsay`, `cmd_fortune` and `RudeFriends`. `load_away_users_from_file` ([246](../src/rudechat4/rude_client.py#L246)), `load_ignore_list` ([3236](../src/rudechat4/rude_client.py#L3236)) and `load_dm_list` ([3251](../src/rudechat4/rude_client.py#L3251)) do the same during `read_config`. | Small files, each touched once per user action, so the stall is far shorter than a frame. The reads in `read_config` must finish before the client starts, so they stay synchronous. Left as is. If this changes, `write_text_atomically` in `Util/atomic_write.py` (one save at a time, temp file, then rename, fixed encoding) is the safest fix. It already saves the DM list and the ignore list. |

Sound playback runs in a `threading.Thread` and calls `subprocess.run` (plus `os.system` for the Linux terminal bell at [rude_client.py:1533](../src/rudechat4/rude_client.py#L1533)). The file manager launch uses `subprocess.Popen`. None of these block the loop.

## Stale and duplicate code

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| confirmed | [Components/rude_server_list_widget.py:6](../src/rudechat4/Components/rude_server_list_widget.py#L6), [rude_gui.py:355-362](../src/rudechat4/rude_gui.py#L355) | `RudeServerListWidget` is imported ([line 9](../src/rudechat4/rude_gui.py#L9)) but never created. The call sites are commented out, and the server picker is a `QComboBox` (`server_selector_box`). More commented-out styling for it is at [518](../src/rudechat4/rude_gui.py#L518) and [567](../src/rudechat4/rude_gui.py#L567). | Dead widget and dead comments. |

## Smaller defects

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| confirmed | [rude_client.py:576](../src/rudechat4/rude_client.py#L576), [rude_client.py:2339](../src/rudechat4/rude_client.py#L2339) | Each 4096 byte read is decoded on its own with `errors='ignore'`. A UTF-8 character split across two reads is dropped (run: 2049 `é` came back as 2048). | A character is occasionally lost. An incremental decoder fixes it. |
| suspected | [rude_client.py:5026](../src/rudechat4/rude_client.py#L5026), [rude_client.py:3361](../src/rudechat4/rude_client.py#L3361) | `/fortune ../../something` joins the typed argument into a path, reads any `.txt` file it finds and posts it, and a missing file raises uncaught. | Local input only. A mistyped name raises and a crafted one reads outside the fortune folder. |
| confirmed | [GUI/rude_config_gui.py:256](../src/rudechat4/GUI/rude_config_gui.py#L256) | `save_config` opens the target with `O_TRUNC` and then writes, so a failed write can leave a truncated config. | Low. Writing to a temp file and calling `os.replace` fixes it. |

## Crashes and lost data

Found by a second read of the whole of `src/rudechat4`. Rows marked confirmed were traced in the code. Rows marked suspected were traced by a reviewer and not run. Nothing here was run inside the live app.

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| suspected | [GUI/rude_colours.py:28](../src/rudechat4/GUI/rude_colours.py#L28), [rude_gui.py:143](../src/rudechat4/rude_gui.py#L143), [rude_client.py:338](../src/rudechat4/rude_client.py#L338) | Loaders catch only `FileNotFoundError` or nothing: the colour selector reads `nickname_colours.json`, `RudeGui.read_config` reads `gui_config.ini` (a bad `getboolean` value raises `ValueError`), and `load_away_users_from_file` reads `{server}_away_users.json`. `save_away_users_to_file` truncates before rewriting, every 120 to 250 s. | PyQt6 aborts the process when a slot raises. A truncated colours file or a hand-edited `gui_config.ini` can crash the app, and a corrupt away-users file stops that server from loading until the file is deleted. |
| suspected | [rude_client.py:3680](../src/rudechat4/rude_client.py#L3680) | `textwrap.wrap(line, max_line_length - 4)` gets a width of 0 or less for a message of 4 characters or fewer with a space. A fortune chunk that is empty raises the same error or `IndexError` at `wrapped_lines[0]`. `cmd_cowsay` only logs it. | `/cowsay a b` does nothing and shows no error. |

## Protocol handling

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| suspected | [rude_client.py:4969](../src/rudechat4/rude_client.py#L4969) | The `CAP * NEW` handler requests `away-notify`, `account-notify` and `extended-join` only when `znc_connection` is true, then sends `CAP END`. The `LS` handler requests them on every connection. | On a normal server that announces them later they are never requested. That `CAP END` goes out after registration is over, and it is not covered by the once-per-connection check. |
| confirmed | [rude_client.py:4567](../src/rudechat4/rude_client.py#L4567) | `prtcl_ACCOUNT` updates `account_cache` only. The User Data window reads the `account` field of `who_user_data`, which a WHOX reply sets and nothing else changes. | After a user logs in, out or to another account, the window keeps showing the account from the last WHOX reply. |
| confirmed | [rude_client.py:2827](../src/rudechat4/rude_client.py#L2827), [rude_client.py:2834](../src/rudechat4/rude_client.py#L2834) | `QUIT :{e.strerror}` is sent for a read timeout and for a `ConnectionError`. Both have `strerror` None (run: `QUIT :None`), and the message shown before it, `TimeoutError Caught In handle_incoming_message: ...`, ends with an empty reason because `str(e)` is empty. | The server shows `None` as the quit reason, and the user is not told why the connection was dropped. Cosmetic. |
| confirmed | [rude_client.py:3615](../src/rudechat4/rude_client.py#L3615), [rude_client.py:3594](../src/rudechat4/rude_client.py#L3594) | `handle_user_input` splits only when the first line is over 420 characters, and it counts characters, not bytes. Run: a short first line followed by a 2000 character line sent one 2012 character `PRIVMSG`, and 420 `é` (852 bytes) went out as one line. A relayed line is limited to 512 bytes, with the sender's prefix included. | The server cuts the rest of a long later line or of non-ASCII text, and the recipients never see it. |
| confirmed | [rude_client.py:5445](../src/rudechat4/rude_client.py#L5445), [rude_client.py:4061](../src/rudechat4/rude_client.py#L4061) | A reply to our own CTCP request (`/ctcp`, `/ping <nick>`) arrives as a NOTICE wrapped in `\x01`. `prtcl_NOTICE` doesn't look for it, so the raw control characters are shown (run: `NOTICE bob!u@h rude: \x01PING 1765400000.123\x01`), and `ping_user` never gets a round trip time. The next server `PONG` clears `ping_start_time` and shows an unrelated time. | `/ping <nick>` can't report a latency, and CTCP replies look broken. |
| confirmed | [rude_client.py:6068](../src/rudechat4/rude_client.py#L6068), [rude_client.py:6387](../src/rudechat4/rude_client.py#L6387) | `cmd_invite` and `cmd_notice` end the line with `\n`, and `send_message` adds `\r\n` (run: `'INVITE bob #x\n'`). The server gets the command, then an empty line that holds a lone `\r`. | Most servers ignore it, and a strict one may answer with an error. Low. |
| suspected | [rude_client.py:783](../src/rudechat4/rude_client.py#L783), [rude_client.py:793](../src/rudechat4/rude_client.py#L793), [rude_client.py:4792](../src/rudechat4/rude_client.py#L4792), [rude_client.py:5072](../src/rudechat4/rude_client.py#L5072), [rude_client.py:5936](../src/rudechat4/rude_client.py#L5936) | The SASL paths (`907`, a failed `902`-`906`, `sasl_give_up`, `prtcl_903`) and the CAP NEW block send `CAP END` directly and never set `cap_end_sent`, so a later ACK or NAK that goes through `cap_end()` sends a second one. | An extra `CAP END` after registration. Most servers ignore it. Low. |
| confirmed | [rude_client.py:4455](../src/rudechat4/rude_client.py#L4455) | The `mode` field in `who_user_data` only grows. A user with no modes is stored as `#a()`, and a changed status is appended, not replaced (run: WHO answers `H`, `H@`, `H+` for `bob` gave `#a(), #b(@), #a(+)`). | The User Data window shows stale and empty `()` entries. Cosmetic. |

## GUI and formatting

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| suspected | [Client/rude_pronouns.py:91](../src/rudechat4/Client/rude_pronouns.py#L91), [Client/rude_pronouns.py:56](../src/rudechat4/Client/rude_pronouns.py#L56) | The noun replacement ignores the original case, and the `-ies` and `(...|o)es` rules mangle some verbs. It is applied to outgoing text (`rude_client.py:3409`). | "His wife" becomes "their spouse", "he dies" becomes "they dy". The wrong text is what gets sent. |

## Swallowed errors

About 160 `except Exception` blocks cover the code. Most log through `logging.error`, so a failure shows up only in `RudeChat4.log` and never in the chat window. The ones that hide the most:

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| confirmed | [GUI/rude_colours.py:182](../src/rudechat4/GUI/rude_colours.py#L182) | `except ValueError: pass` around re-selecting the edited row in the nickname colour list. | None in practice. It only means the row wasn't found. |
| confirmed | [rude_client.py:1390](../src/rudechat4/rude_client.py#L1390), [1398](../src/rudechat4/rude_client.py#L1398) | `except (AttributeError, Exception)`. `AttributeError` is already an `Exception`. | Redundant, and a sign the real error was never found. |
| confirmed | [rude_client.py:2429](../src/rudechat4/rude_client.py#L2429) | The main dispatch wraps every handler in one `except Exception` that logs and moves on. | One bad handler never stops the loop, but errors in a handler are easy to miss. |
| confirmed | [rude_gui.py:599](../src/rudechat4/rude_gui.py#L599), [rude_client.py:2494](../src/rudechat4/rude_client.py#L2494) and others | Fire-and-forget `loop.create_task(...)` calls keep no reference and no done-callback (see the task list in [state-and-persistence.md](state-and-persistence.md#tasks-nobody-tracks)). Exceptions inside them print "Task exception was never retrieved" at best. | Failures in `leave_channel`, `save_dm_list` and the context-menu actions are not logged by the app. |
