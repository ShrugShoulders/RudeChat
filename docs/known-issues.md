# Known issues

Open problems found by reading `src/rudechat4`: what is wrong, where, and the likely effect. Fixed items are removed. For how the pieces fit together, see [architecture.md](architecture.md) and [state-and-persistence.md](state-and-persistence.md). Terms are in [glossary.md](glossary.md).

## How to read this page

- **confirmed**: the code path was traced, and where a tool could check it (a parse, a `grep`, a `configparser` or `fnmatch` call) it was checked. A row that says "reproduced" was also run, by calling the code with a temporary config folder. Nothing here was run against a real server, so "confirmed" describes the code, not something seen in daily use.
- **suspected**: the code points that way, but the trigger or the effect was not traced end to end.
- **accepted**: the code does what the row says, and the effect is small enough that the project leaves it as is.

Links open the file.

## Security and data handling

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| accepted | [Util/rude_logger.py](../src/rudechat4/Util/rude_logger.py) | `RudeChat4.log` now logs at INFO, rolls over at 1 MB and keeps two older files (about 3 MB in total). On macOS and Linux only the owner can read it. A `log_on` or `turn_logging_on` option turns DEBUG on. Error lines can still include message text and nicknames. | Personal data stays in the file until it rolls off, and DEBUG mode logs more of it. See the "Sensitive data" section of [data-files.md](data-files.md). A Privacy review should decide whether error lines need redaction. |
| confirmed | [`on_enter_key`](../src/rudechat4/GUI/gui_entry.py) | The input history (the last 10 lines, recalled with the Up arrow) leaves out only lines that start with `/oper `. A line such as `/msg NickServ IDENTIFY secret`, `/ns identify secret`, `/quote PASS secret` or a message to a ZNC module is kept, although `hide_secrets` in [`client_sending.py`](../src/rudechat4/Client/client_sending.py) already knows these. | Pressing Up puts the password back in the entry box, in the open. It is kept in memory only and never written to disk. |

## Logic errors

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| confirmed | [`remember_channel`](../src/rudechat4/Client/client_channels.py), [`m_prtcl_ChannelJoinUnable`](../src/rudechat4/Client/client_events.py) | `/join` saves the channel to `auto_join_channels` as soon as the `JOIN` is sent, before the server answers. When the server refuses (invite only, banned, wrong key, bad name), the channel is dropped from the channel list but not from the saved list, and only `/part` takes a channel out of it. | A typo or a channel you can't enter is joined again on every connect, and the refusal is shown each time. |

## Connection lifecycle

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |

## Configuration

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| confirmed | [`server_files`](../src/rudechat4/Client/client_lists.py), [`history_floor_path`](../src/rudechat4/Client/client_ircv3.py) | `server_files` names the files kept for a server and so the ones renamed with it, but not `<name>_chathistory.json`, the saved time of the newest line in each chat. After a server is renamed the file stays under the old name, and a change of capitals in the name is not followed either. | The first chat history catch-up after a rename has no starting point and may show lines the saved history already holds. The old file stays in the config folder. |

## Chat, ignore and pop-out behaviour

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| accepted | [`notify_user_if_mentioned`](../src/rudechat4/Client/client_messages.py) | `self.mentions` is cleared only by `/mentions clear`. `notify_user_if_mentioned` doesn't skip ZNC playback, so replayed old mentions also beep, highlight and call `auto_attach`. | Unbounded growth on busy channels, and noise after a ZNC reconnect. |
| accepted | [`dm_name`](../src/rudechat4/Client/client_channels.py) | `dm_name` keeps the capitalisation of the tab that was opened first, so a DM opened as `nickserv` shows the other user's lines as `nickserv`, not `NickServ`. | Cosmetic. Taking the server's capitalisation means renaming the tab on the first reply, which moves the history and splits the log file. Left as is. |

## State and display

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| accepted | [`sort_users`](../src/rudechat4/Client/client_messages.py) | `sort_users` orders the names inside each status group with the plain string as the key, so it is case sensitive (run: `Alice, Zoe, apple, bob, zed`). | Capitalised nicknames come before every lowercase one in the user list. This is the wanted order. |

## Blocking calls inside coroutines

All asyncio work shares the GUI thread (see [architecture.md](architecture.md#qt-and-asyncio-on-one-thread)), so anything below that waits freezes the window for the wait. There is no `time.sleep` anywhere in `src`.

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| accepted | [`save_channel_messages`](../src/rudechat4/Client/client_history.py) | `save_channel_messages` uses `aiofiles` for the file I/O, but `json.loads` and `json.dumps(..., indent=2)` of the whole history still run on the loop thread, every 30 s per client. | A pause that grows with history size. Measured with synthetic 80 character lines: one save (`loads` of the old file plus `dumps`) took about 5 ms for 2 MB, 21 ms for 11 MB and 107 ms for 55 MB. Left as is. If histories grow into the tens of MB, take a shallow copy of `channel_messages` on the loop thread and run the merge and `dumps` in `asyncio.to_thread`. |
| accepted | [`client_history.py`](../src/rudechat4/Client/client_history.py), [`client_channels.py`](../src/rudechat4/Client/client_channels.py), [`client_events.py`](../src/rudechat4/Client/client_events.py), [`client_extras.py`](../src/rudechat4/Client/client_extras.py), [`client_lists.py`](../src/rudechat4/Client/client_lists.py), [`rude_friends.py`](../src/rudechat4/Client/rude_friends.py) | Plain `open()` calls in `save_away_users_to_file`, `save_whois_to_file` (an `async def`), `prtcl_323`, `pick_fortune` (used by `/fortune` and `/cowsay`) and `RudeFriends`. `load_away_users_from_file`, `load_ignore_list` and `load_dm_list` do the same during `read_config`. | Small files, each touched once per user action, so the stall is far shorter than a frame. The reads in `read_config` must finish before the client starts, so they stay synchronous. Left as is. If this changes, `write_text_atomically` in `Util/atomic_write.py` (one save at a time, temp file, then rename, fixed encoding) is the safest fix. It already saves the DM list and the ignore list. |
| confirmed | [`prtcl_353`](../src/rudechat4/Client/client_events.py) | Each name in a `NAMES` reply is tested with `raw_user not in self.channel_users[channel]`, a scan of a list, so a reply takes time in proportion to the square of the channel size (run: that test alone takes about 12 ms for 2,000 names, 240 ms for 10,000 and 2 s for 30,000). | Joining a very large channel freezes the window for the length of the reply. Ordinary channels are not affected. A set kept beside the list would end it. |

Sound playback runs in a `threading.Thread` and calls `subprocess.run`, plus `os.system` for the Linux terminal bell ([`client_alerts.py`](../src/rudechat4/Client/client_alerts.py)). The file manager launch uses `subprocess.Popen`. None of these block the loop.

## Stale and duplicate code

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |

## Smaller defects

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| suspected | [`bprtcl_whois_replies`](../src/rudechat4/Client/client_replies.py) | One `whois_user_request` flag covers every WHOIS in flight, the background ones included. | A background reply that ends first can be printed in place of the one asked for. |
| accepted | [`write_nickname_colors`](../src/rudechat4/Util/config_store.py) | Every nickname ever seen is kept, twice (colours and backup), in the same file as the settings and passwords, and each change rewrites it on the window thread. Measured with 20,000 nicknames: 1.1 MB and 16 ms per save. | The file grows without limit. The pause is not noticeable at these sizes. Kept this way (decided 16 December 2026): a separate colours file would end the one-file setup, and a cap would forget colours set by hand. |
| suspected | [`request_who_for_missing_users`](../src/rudechat4/Client/client_tasks.py) | It loops over the live channel and user lists and pauses 10 s between requests. | Joins and parts during a pause can make it skip users until the next round. |
| reproduced | [`parse_offer`](../src/rudechat4/Util/dcc.py) | `int_to_ip` and `_number` test the text with `str.isdigit`, which accepts digits such as `²`, and then `int()` raises a plain `ValueError`, not a `DccError` (run: `DCC SEND f ² 1234`). `offer_received` catches only `DccError`. | The offer is dropped with a line in the log and nothing in the chat, where every other bad offer says why. It also counts toward the offer rate limit. |
| suspected | [`linux_trigger_sound`](../src/rudechat4/Client/client_alerts.py) | The built-in ping on Linux is `os.system("echo -e '\a'")`. The bell goes to the standard output of the program, which has no terminal when it is started from a menu or launcher, and where `/bin/sh` is dash its `echo` prints `-e` instead of taking it as an option. | The ping may be silent unless RudeChat was started from a terminal. A sound file, set with Custom Sounds, is not affected. |

## Crashes and lost data

Found by a second read of the whole of `src/rudechat4`. Rows marked confirmed were traced in the code. Rows marked suspected were traced by a reviewer and not run. Nothing here was run inside the live app.

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| accepted | [`error_hook.py`](../src/rudechat4/Util/error_hook.py) | A slot that raises is now logged (`Unhandled exception: the program keeps running.`) and the program carries on, in whatever state the slot left. | Better than losing the session, but a half-finished action (a window half built, a list half filled) can stay that way until the user repeats it. The log line names the error and its traceback. |
| accepted | [`single_instance.py`](../src/rudechat4/Util/single_instance.py) | The guard is per settings folder, and a lock is stale only when its process is gone, which Qt can tell only on the machine that made it. A copy started with a different `HOME` runs on its own. The first copy listens on a loopback port, so a firewall that blocks loopback makes a second launch see "didn't answer". Where the settings folder is shared between computers, a lock left by a crash on the other one is never stale. | Rare. The user sees "RudeChat seems to be running already, but it didn't answer" and the path of `rudechat.lock` to delete. |

## Protocol handling

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| confirmed | [`prtcl_PING`](../src/rudechat4/Client/client_events.py), [`client_dispatch.py`](../src/rudechat4/Client/client_dispatch.py) | The reply is `PONG {params[0]}`, with no colon. Reproduced: `PING :a b` gets `PONG a b`, which a server reads as two parameters (origin `a`, target `b`). | A server that sends a PING token with a space gets a reply it may refuse with `402 No such server`, and can time the client out. Servers use plain tokens, so this is rare. `PONG :{token}` is correct for every token. |
| reproduced | [`handle_incoming_message`](../src/rudechat4/Client/client_dispatch.py) | With Use Colors off, the colour codes are removed from each block read from the socket, not from each line. A code cut by a read boundary (`\x03` at the end of one block, `04` at the start of the next) loses the `\x03` and leaves the digits in the text (run: `...hi \x03` then `04red` gives `hi 04red`). | A stray number in front of a word, now and then, on a busy connection. |
| confirmed | [`cmd_mac`](../src/rudechat4/Client/client_commands.py), [`handle_pop_out_mac_command`](../src/rudechat4/Client/client_input.py), [`send_message`](../src/rudechat4/Client/client_sending.py) | Each ASCII art line goes through `format_message`, which adds `\n`, and is sent as `PRIVMSG #chan :line\n` followed by the usual `\r\n`. `send_message` doesn't refuse a CR or LF in a line. A blank line of art is a `PRIVMSG` with no text, which the server answers with 412 and `handle_incoming_message` drops. | Every macro line is followed by an empty line, which a flood limit counts. Any other caller that passed text with a line break would send a second raw command. |
| confirmed | [`_run_command`](../src/rudechat4/Client/client_input.py), [`cmd_me`](../src/rudechat4/Client/client_commands.py), [`cmd_notice`](../src/rudechat4/Client/client_commands.py), [`cmd_broadcast`](../src/rudechat4/Client/client_commands.py) | `/msg`, `/notice`, `/me` and `/broadcast` send their text as one line. A normal line is cut to the bytes a server relays (`text_byte_limit`) and sent as several. `/msg`, `/notice` and `/broadcast` also don't call `register_user_activity`, so they don't clear away or reset auto away. | A long line is cut by the server at about 512 bytes with no warning, and the copy shown here is longer than what arrived. Using only these commands leaves you marked away. |

## GUI and formatting

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| accepted | [`style_of`](../src/rudechat4/Util/fonts.py), [`restyle_font`](../src/rudechat4/Util/rude_formatter.py) | A `*_font_style` holds bold, italic, underline and strikeout, so the dialog's other weights (Light, Medium, Black) are saved as plain or bold, whichever is nearer. Turning a style off reaches new lines only: lines already on screen keep it, because they can't be told from bold or italic that came with the message. A bold chat font hides message bold. | Choosing "Light" in the font dialog gives the regular face. Redraw the chat (switch channels) to see an old line in the new style. |
| accepted | [`trigger_desktop_notification`](../src/rudechat4/GUI/gui_tray.py) | No notification is shown while any RudeChat window is the active window, the settings and DCC windows included (`QApplication.activeWindow() is not None`). The "Minimized to tray" notice is shown every time. A private message that ZNC replays also alerts. | A mention that arrives while the settings window has focus makes no pop-up. The tray notice cannot be turned off. |
| accepted | [`emoji_family`](../src/rudechat4/Util/fonts.py) | The emoji font is chosen by name from the families Qt lists. A font that is installed but empty or broken (a Fedora 45 test had Noto emoji files with no glyph data) is chosen like a good one. Fonts installed on purpose, such as Twemoji Mozilla, now rank above Noto Color Emoji. | Emoji draw as blanks until the broken font is removed or a working one is installed. The README troubleshooting section explains how. |

## Packaging and CI

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| suspected | [`build-installers.yml`](../.github/workflows/build-installers.yml), job `build-fedora-rpm` | The Fedora job smoke-tests the bundle with Qt's offscreen platform (`smoke_test.py`), which never loads the X11 or Wayland plugin. A system library the window needs and the `.rpm` doesn't require shows up only on a real desktop. | A missing `Requires:` line passes CI and fails for a user. |
| suspected | [`build-installers.yml`](../.github/workflows/build-installers.yml), job `build-debian-ubuntu` | The one Linux bundle is built on Debian 12 and shared by the `.deb` and `.rpm`. Nothing prints or checks the newest `GLIBC_` symbol the bundle needs, so the oldest distribution it runs on is not recorded. Built on glibc 2.36, it will not run on a distribution with an older glibc (Ubuntu 20.04, Debian 11, RHEL 8). | A user on an older release gets "version GLIBC_x not found". A CI step that lists the highest `GLIBC_` version used would make the minimum known and keep it from rising unnoticed. |

## Swallowed errors

About 175 `except Exception` blocks cover the code. Most log through `logging.error`, so a failure shows up only in `RudeChat4.log` and never in the chat window. The main receive loop is the exception: a failing handler is logged with its command, the line and a traceback, and the chat says once per command and connection that it failed. No single block here is known to hide a bug.

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| Open | `connect()` with `sts` | The `sts` policy is read from `CAP LS`, so on the first plaintext connection to a server a `server_password` (`PASS`) goes out before the upgrade to TLS. | The password is sent in the clear once, only when the settings say plaintext. Use `ssl_enabled` for such a server. |
| Open | `chathistory` | Event playback (`JOIN`, `PART` and the like in history) and `draft/channel-context` are not implemented. | History shows messages only. |
