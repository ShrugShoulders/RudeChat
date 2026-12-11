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
| suspected | [rude_gui.py:1337](../src/rudechat4/rude_gui.py#L1337) | `server_name` isn't validated when a file loads. A name with a space makes `self.clients.get(...)` return nothing, and `irc_client` becomes `None`. The name is also used unchanged in file names such as `channel_messages_*.json` and `irc_log_*`. | A hand-edited name with a space or a slash breaks selection or writes outside the config folder. Only local files can cause it. |

## Chat, ignore and pop-out behaviour

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| confirmed | [rude_client.py:1650](../src/rudechat4/rude_client.py#L1650) | `should_ignore_sender` uses `fnmatch.fnmatch` on the raw hostmask. `[` and `]` are character-class characters in `fnmatch`, and the match is case sensitive on macOS and Linux. Run: `[bot]!u@h` doesn't match `[bot]!*@*`, and `Bob!u@h` doesn't match `bob!*@*`. | An ignore for a nickname with brackets never matches, and a mask typed in different case doesn't match. Those users aren't ignored. |
| suspected | [rude_client.py:4407](../src/rudechat4/rude_client.py#L4407) | `prtcl_NICK_dm_helper` edits the shared channel list with no displayed-client check, never calls `save_dm_list`, and doesn't rename the pop-out key. `joined_channels.remove(old_nick)` raises if the nickname is only in `dm_list`. | The open DMs file keeps the old nickname, a pop-out for that DM stops receiving, and another server's list can be edited. |
| confirmed | [rude_client.py:1659](../src/rudechat4/rude_client.py#L1659) | `self.mentions` is cleared only by `/mentions clear`. `notify_user_if_mentioned` doesn't skip ZNC playback, so replayed old mentions also beep, highlight and call `auto_attach`. | Unbounded growth on busy channels, and noise after a ZNC reconnect. |

## State and display

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| suspected | [GUI/rude_popout.py:803](../src/rudechat4/GUI/rude_popout.py#L803) | The pop-out passes the already ANSI-coloured nickname to `save_message` as `sender`. `save_message` colours the sender again and looks the coloured string up in `nickname_colors`. | Saved pop-out lines may show the nickname in the fallback colour, with escape codes nested. |

## Blocking calls inside coroutines

All asyncio work shares the GUI thread (see [architecture.md](architecture.md#qt-and-asyncio-on-one-thread)), so anything below that waits freezes the window for the wait. There is no `time.sleep` anywhere in `src`.

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| accepted | [rude_client.py:314](../src/rudechat4/rude_client.py#L314), [324](../src/rudechat4/rude_client.py#L324) | `save_channel_messages` uses `aiofiles` for the file I/O, but `json.loads` and `json.dumps(..., indent=2)` of the whole history still run on the loop thread, every 30 s per client. | A pause that grows with history size. Measured with synthetic 80 character lines: one save (`loads` of the old file plus `dumps`) took about 5 ms for 2 MB, 21 ms for 11 MB and 107 ms for 55 MB. Left as is. If histories grow into the tens of MB, take a shallow copy of `channel_messages` on the loop thread and run the merge and `dumps` in `asyncio.to_thread`. |
| accepted | [rude_client.py:238](../src/rudechat4/rude_client.py#L238), [2257](../src/rudechat4/rude_client.py#L2257), [4779](../src/rudechat4/rude_client.py#L4779), [3367](../src/rudechat4/rude_client.py#L3367), [5035](../src/rudechat4/rude_client.py#L5035), [Client/rude_friends.py:42](../src/rudechat4/Client/rude_friends.py#L42) | Plain `open()` calls in `save_away_users_to_file`, `save_whois_to_file` (an `async def`), `prtcl_323`, `fortune_cowsay`, `cmd_fortune` and `RudeFriends`. `load_away_users_from_file` ([246](../src/rudechat4/rude_client.py#L246)), `load_ignore_list` ([3236](../src/rudechat4/rude_client.py#L3236)) and `load_dm_list` ([3251](../src/rudechat4/rude_client.py#L3251)) do the same during `read_config`. | Small files, each touched once per user action, so the stall is far shorter than a frame. The reads in `read_config` must finish before the client starts, so they stay synchronous. Left as is. If this changes, a shared atomic write helper (temp file, then rename, fixed encoding) for the write sites is the safest fix. |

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
| suspected | [rude_client.py:4364](../src/rudechat4/rude_client.py#L4364), [rude_client.py:4377](../src/rudechat4/rude_client.py#L4377), [rude_client.py:2570](../src/rudechat4/rude_client.py#L2570) | WHOIS handling indexes `self.whois_data[nickname]` without a guard. A 401 then 318 for a missing nick raises `KeyError`, shows nothing and never resets `whois_user_request`. A 301 away reply creates an empty record that a later 318 trips over. 319, 338 and 671 raise if 311 hasn't arrived. `save_whois_to_file` sanitises the nick first, then indexes with the sanitised key, so a nick containing `\` raises and no file is written. | The error is only logged. The stuck flag makes later automatic WHOIS replies pop up in `!WHOIS!` and write files. |
| suspected | [rude_client.py:2887](../src/rudechat4/rude_client.py#L2887) | `open_dm` tests `nickname not in self.channel_messages[self.server]` without `setdefault`. `load_channel_messages` can leave no entry for the server. | `/query bob` on a server with no joined channel and no saved history raises `KeyError` after `joined_channels` and `dm_list` changed. The tab never appears, and a retry says the DM is already open. |
| suspected | [GUI/rude_colours.py:28](../src/rudechat4/GUI/rude_colours.py#L28), [rude_gui.py:143](../src/rudechat4/rude_gui.py#L143), [rude_client.py:338](../src/rudechat4/rude_client.py#L338) | Loaders catch only `FileNotFoundError` or nothing: the colour selector reads `nickname_colours.json`, `RudeGui.read_config` reads `gui_config.ini` (a bad `getboolean` value raises `ValueError`), and `load_away_users_from_file` reads `{server}_away_users.json`. `save_away_users_to_file` truncates before rewriting, every 120 to 250 s. | PyQt6 aborts the process when a slot raises. A truncated colours file or a hand-edited `gui_config.ini` can crash the app, and a corrupt away-users file stops that server from loading until the file is deleted. |
| suspected | [rude_gui.py:1310](../src/rudechat4/rude_gui.py#L1310), [rude_gui.py:1365](../src/rudechat4/rude_gui.py#L1365) | `open_client_config_window` and `open_gui_config_window` both assign `self.main_window = QWidget()`. The `close_window` callbacks close whatever `self.main_window` is at that moment. | Opening the second settings window drops the only reference to the first and its unsaved edits. Applying in the older window can close the wrong one. |
| suspected | [Util/rude_formatter.py:283](../src/rudechat4/Util/rude_formatter.py#L283) | `elif codes[j+1] == 2 and j + 4 <= len(codes):` then `codes[j+4]`: off by one. `char.isdigit()` is true for `²`, so `int('²')` raises. Characters other than digits, `;`, `:` and `m` are skipped, so `\x1b[2K` swallows text up to the next `m`. `\x1b[m` gives an empty code list and doesn't reset. | `BatchDecoderWorker.run` catches the error, so the whole line is dropped from the view. ANSI-art macros can lose text. |
| suspected | [rude_client.py:3680](../src/rudechat4/rude_client.py#L3680) | `textwrap.wrap(line, max_line_length - 4)` gets a width of 0 or less for a message of 4 characters or fewer with a space. A fortune chunk that is empty raises the same error or `IndexError` at `wrapped_lines[0]`. `cmd_cowsay` only logs it. | `/cowsay a b` does nothing and shows no error. |
| suspected | [rude_client.py:4973](../src/rudechat4/rude_client.py#L4973) | `if kicked_nickname == self.nickname:` runs even when a KICK has fewer than two parameters, so `kicked_nickname` was never assigned. | `UnboundLocalError`. The dispatcher catches it, so nothing is lost beyond a traceback. |

## Protocol handling

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| confirmed | [rude_client.py:2277](../src/rudechat4/rude_client.py#L2277) | `save_message` always uses `datetime.now()`. `handle_channel_message` and `prepare_direct_message` receive the `server-time` value from `message_time(tokens)` but don't pass it on. | Replayed ZNC lines are saved, shown and searched with the time of the reconnect. |
| suspected | [rude_client.py:3831](../src/rudechat4/rude_client.py#L3831), [rude_client.py:5655](../src/rudechat4/rude_client.py#L5655) | `change_nickname` sets `self.nickname = new_nick` right after sending `NICK`. Only 433 rolls it back. 432, 436, 437, 438, 447 and 484 don't. | A rejected `/nick` leaves a nickname the server never gave you. Mentions, own-message checks and the `prtcl_NICK` comparison are wrong until a reconnect. |
| suspected | [rude_client.py:742](../src/rudechat4/rude_client.py#L742) | `case "001": pass` at `rude_client.py:2727`: the nick the server actually assigned is never adopted. | If the server truncates your nick to NICKLEN or renames you, DM and mention checks use the configured name. |
| suspected | [rude_client.py:513](../src/rudechat4/rude_client.py#L513), [rude_client.py:819](../src/rudechat4/rude_client.py#L819) | The 433 handler does `self.nickname + str(random.randint(1, 99))` without checking `nicknamelen`. 432, 436 and 437 reuse it, and `reconnect` reuses the changed `self.nickname`. | A nick already at NICKLEN is truncated back to the same name, so the client loops NICK lines until the 60 s limit and can be kicked for flooding. |
| suspected | [rude_client.py:770](../src/rudechat4/rude_client.py#L770) | In the ZNC welcome loop, `zncnick` is a fresh local `0` on every pass, so `if self.znc_connection and self.nickname != tokens.hostmask.nickname and zncnick == 0:` is true for anyone's NICK change. | During ZNC sync, another user changing nick is taken as your own change. |
| suspected | [rude_client.py:5092](../src/rudechat4/rude_client.py#L5092) | `prtcl_NICK` rewrites `channel_users` but never `self.user_modes`. `sort_users` and `get_user_mode` read modes by bare nick. | A new user who takes a freed nick of an op or voiced user is shown with that badge. |
| suspected | [rude_client.py:5040](../src/rudechat4/rude_client.py#L5040) | `prtcl_MODE` advances `param_index` for type C modes (`l`, `f`, `j`) on removal as well as on addition. | In `MODE #c -l+o bob`, `-l` takes `bob`, the `+o` is skipped, and the user list and status symbols drift. |
| suspected | [rude_client.py:4931](../src/rudechat4/rude_client.py#L4931), [rude_client.py:5235](../src/rudechat4/rude_client.py#L5235), [rude_client.py:2587](../src/rudechat4/rude_client.py#L2587) | Nothing clears `channel_users[channel]` when you are kicked or part, and a KICK of yourself leaves `user_modes[channel]`. `prtcl_353` only appends, and `sort_users` only calls `.update(detected_modes)`. `/names` (`rude_client.py:3819`) clears only the widget. | After a rejoin or `/names`, users who left while you were away stay in the list and old op or voice flags remain. |
| suspected | [rude_client.py:3500](../src/rudechat4/rude_client.py#L3500), [rude_client.py:4672](../src/rudechat4/rude_client.py#L4672) | `known_userhost` prefers `who_user_data`, which `prtcl_NICK` and `prtcl_QUIT` never update. Only `user_hostmasks` is updated. | If user A quits and user B takes the nick, right-click Ignore saves `*!A_user@A_host`. B isn't ignored and A is. |
| suspected | [rude_client.py:720](../src/rudechat4/rude_client.py#L720) | The registration loop handles 904, 905 and 906 but not 902, which `_ERROR_NUMERICS` lists. | A 902 after AUTHENTICATE never sets `sasl_failed` or sends `CAP END`. Registration waits out `MAX_WAIT_TIME` and fails with "No welcome message". |
| suspected | [rude_client.py:2843](../src/rudechat4/rude_client.py#L2843) | `is_action = lines[0].startswith('* ')` is true for ordinary text. The continuation label is `<{sender if is_sent else self.nickname}>`, which is inverted. Real actions go through `handle_action_ctcp`, which never logs. | A message starting with `* ` is logged without a sender, extra lines of a received message are credited to you, and `/me` actions are missing from log files. |
| suspected | [rude_client.py:3121](../src/rudechat4/rude_client.py#L3121), [rude_client.py:6142](../src/rudechat4/rude_client.py#L6142) | The DM tab is keyed by the nick as typed. Incoming DMs use the sender's real case. There is no case-insensitive lookup for DM names. | `/msg nickserv identify ...` and the reply from `NickServ` make two tabs, each with its own history and log file. |
| suspected | [rude_client.py:1758](../src/rudechat4/rude_client.py#L1758) | `clean_item_name = item_text.split('-', 1)[0].strip()` cuts the server name at the first hyphen. The combo text is the name or `name - ping`. | A server called `my-net` never gets activity or mention highlights. |
| suspected | [rude_client.py:4832](../src/rudechat4/rude_client.py#L4832) | `if "away-notify" in tokens.params` compares against the parameter list, but `CAP * NEW` carries all names in one last parameter. | A `NEW` that lists several capabilities is ignored, so `away-notify`, `account-notify` and `extended-join` aren't requested. |
| suspected | [rude_client.py:4778](../src/rudechat4/rude_client.py#L4778), [rude_client.py:4806](../src/rudechat4/rude_client.py#L4806) | With `sasl_enabled` false, each ACK or NAK for a non-extra capability sends `CAP END`. Up to three are sent. | Extra `CAP END` lines after registration. Most servers ignore them, and strict ones answer with an error. |
| suspected | [rude_client.py:5461](../src/rudechat4/rude_client.py#L5461) | `modes, symbols = mappings[1:].split(")")` raises on an empty `PREFIX=`, and `params = tokens.params[:-1]` keeps your own nickname as `params[0]`, stored as an ISUPPORT key. | The `ValueError` skips the rest of that 005 line, including CHANMODES and CHANTYPES. |
| suspected | [rude_client.py:4985](../src/rudechat4/rude_client.py#L4985) | `prtcl_MODE` treats `MODE mynick +iw` as a channel mode and creates `user_modes[nick]` and `channel_users[nick]`. | Junk entries only. Low impact. |
| suspected | [rude_client.py:4323](../src/rudechat4/rude_client.py#L4323), [rude_client.py:4341](../src/rudechat4/rude_client.py#L4341), [rude_client.py:4435](../src/rudechat4/rude_client.py#L4435) | `cache_accountname` stores the WHOX account field as is, and WHOX returns `0` for not logged in. The cache treats any value as logged in. | A later `ACCOUNT *` prints that a watched friend "logged out" who was never logged in. |
| suspected | [rude_client.py:3588](../src/rudechat4/rude_client.py#L3588), [rude_client.py:3582](../src/rudechat4/rude_client.py#L3582) | `save_dm_list` opens the file with `"w"` and writes with awaits, and `open_dm` and `close_dm` fire it with `create_task`. `save_ignore_list` uses one fixed `.tmp` name. | Overlapping saves can leave the tail of a longer write in `_open_dms.txt`, or raise `FileNotFoundError` out of `/ignore`. |
| suspected | [rude_client.py:1004](../src/rudechat4/rude_client.py#L1004), [rude_client.py:924](../src/rudechat4/rude_client.py#L924) | `join_channel` ignores the result of `send_message`, stores the key before the join is confirmed, and checks `channel in self.joined_channels` case-sensitively. `send_message` returns `False` on a drain timeout after the data is already written. | A phantom channel after a failed write, a wrong key reused on rejoin, a duplicate `#Foo` and `#foo`, and a message that may arrive twice after a reported failure. |
| suspected | [rude_client.py:1264](../src/rudechat4/rude_client.py#L1264) | `replace_dms_in_gui` checks `get_channel_selector_items()`, which is whichever server is on screen, not `self.joined_channels`. | A background client can drop a DM that shares a name with a channel on another server, and the displayed client can lose its DMs after `reconnect`. |
| suspected | [rude_client.py:5978](../src/rudechat4/rude_client.py#L5978) | With `-a`, `/search` builds results channel by channel and `shown = results[-50:]` takes the last 50 of that list. | The "last 50" are from the last channels, not the newest overall. Cosmetic. |
| suspected | [rude_client.py:1583](../src/rudechat4/rude_client.py#L1583) | No rate limit on CTCP replies. `motd_dict[server_name] += data` grows for each one and `trim_messages` never touches it. | A flooder can make the client send replies until the server drops it, and the server tab grows without bound. |
| suspected | [Client/rude_sasl.py](../src/rudechat4/Client/rude_sasl.py) | A hostile server can send a SCRAM iteration count of `1000000`, and the PBKDF2 runs on the event loop (see `MAX_SCRAM_ITERATIONS`). | The window freezes for about 1 to 2 seconds. |

## GUI and formatting

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| suspected | [Util/rude_formatter.py:346](../src/rudechat4/Util/rude_formatter.py#L346) | `current_attr["colour"] = (1, fg if fg is not None else 0)`: a `\x03` with no digits sets colour 00 (white) instead of resetting. `Components/rude_message_entry.py:269` wraps a coloured selection as `\x03<code><text>\x03`. A foreground-only code at line 351 also clears the background. | Text after any selection coloured from the menu turns white, and is invisible on a light theme. |
| suspected | [Components/rude_message_entry.py:78](../src/rudechat4/Components/rude_message_entry.py#L78), [Components/rude_input_filters.py:40](../src/rudechat4/Components/rude_input_filters.py#L40) | Spell check, `apply_irc_format`, `apply_irc_color` and tab completion slice `self.text()` with Python offsets and give them to Qt cursor calls. Qt counts UTF-16 code units, Python counts code points. | With an emoji or other non-BMP character earlier in the line, a spelling fix or formatting code lands in the wrong place and corrupts what you typed. |
| suspected | [rude_gui.py:1571](../src/rudechat4/rude_gui.py#L1571), [rude_gui.py:1150](../src/rudechat4/rude_gui.py#L1150) | `switch_channel` and `clear_chat_window` call `self.chat_box.clear()` without bumping `display_generation`, which `clear_text_widget` does to discard stale decoder batches. | Cycling channels quickly while an 800-line batch is decoding can append lines from the old channel to the new view. |
| suspected | [Client/rude_friends.py:71](../src/rudechat4/Client/rude_friends.py#L71), [Client/rude_friends.py:102](../src/rudechat4/Client/rude_friends.py#L102), [rude_client.py:4439](../src/rudechat4/rude_client.py#L4439) | Friend matching uses `friend in self.friend_list` and `username in self.friend_list`, which are case sensitive. | After `/watch +Bob`, a user shown as `bob` is never flagged online, and `+bob` adds a duplicate. |
| suspected | [Client/rude_pronouns.py:91](../src/rudechat4/Client/rude_pronouns.py#L91), [Client/rude_pronouns.py:56](../src/rudechat4/Client/rude_pronouns.py#L56) | The noun replacement ignores the original case, and the `-ies` and `(...|o)es` rules mangle some verbs. It is applied to outgoing text (`rude_client.py:3409`). | "His wife" becomes "their spouse", "he dies" becomes "they dy". The wrong text is what gets sent. |

## Swallowed errors

About 160 `except Exception` blocks cover the code. Most log through `logging.error`, so a failure shows up only in `RudeChat4.log` and never in the chat window. The ones that hide the most:

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| confirmed | [GUI/rude_colours.py:182](../src/rudechat4/GUI/rude_colours.py#L182) | `except ValueError: pass` around re-selecting the edited row in the nickname colour list. | None in practice. It only means the row wasn't found. |
| confirmed | [rude_client.py:1390](../src/rudechat4/rude_client.py#L1390), [1398](../src/rudechat4/rude_client.py#L1398) | `except (AttributeError, Exception)`. `AttributeError` is already an `Exception`. | Redundant, and a sign the real error was never found. |
| confirmed | [rude_client.py:2429](../src/rudechat4/rude_client.py#L2429) | The main dispatch wraps every handler in one `except Exception` that logs and moves on. | One bad handler never stops the loop, but errors in a handler are easy to miss. |
| confirmed | [rude_gui.py:599](../src/rudechat4/rude_gui.py#L599), [rude_client.py:2494](../src/rudechat4/rude_client.py#L2494) and others | Fire-and-forget `loop.create_task(...)` calls keep no reference and no done-callback (see the task list in [state-and-persistence.md](state-and-persistence.md#tasks-nobody-tracks)). Exceptions inside them print "Task exception was never retrieved" at best. | Failures in `leave_channel`, `save_dm_list` and the context-menu actions are not logged by the app. |
