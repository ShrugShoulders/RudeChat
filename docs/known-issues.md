# Known issues

Problems and oddities found by reading `src/rudechat4` at commit `70e2a2d` on the `RudeChat4.2` branch, plus the uncommitted edits to the GUI config reader (`rude_gui.py` at the time, now `GUI/gui_settings.py`, and `Util/config_values.py`). A second read of the whole package at commit `629c99d` added the rows in the security table and the sections "Crashes and lost data", "Protocol handling" and "GUI and formatting". The client has since been split into `Client/client_*.py`, so rows about it name the function and carry no line number. A third pass at commit `1cc2744`, after settings moved into `settings.json`, added the rows that say "reproduced" or name the new settings code. It covered the settings store and windows, connecting and reconnecting, the server event handlers, channel and private-chat handling, message history and pop-outs. A fourth pass at commit `6854c8b` covered what the third left out (DCC, SASL and capability negotiation, CTCP, the text formatter and the message entry box), the typed commands, and that commit's own changes. It did not re-read the DCC, theme, colour, nickname editor, channel expand and first-run windows, the proxy code, the send limiter, the logger, the spell checker or the emoji filter. A fifth pass at commit `72208fe`, plus the uncommitted server and channel tree, read the whole source tree again, including the parts the fourth left out. Its rows say "fifth pass", and "reproduced" there means run offscreen with stand-in connections. Each item names the place in the code, what is wrong, and the likely effect. For how the pieces fit together, see [architecture.md](architecture.md) and [state-and-persistence.md](state-and-persistence.md). Terms are in [glossary.md](glossary.md).

## How to read this page

- **confirmed**: the code path was traced, and where a tool could check it (a parse, a `grep`, a `configparser` or `fnmatch` call) it was checked. A row that says "reproduced" was also run, by calling the code with a temporary config folder. Nothing here was run against a real server, so "confirmed" describes the code, not something seen in daily use.
- **suspected**: the code points that way, but the trigger or the effect was not traced end to end.
- **accepted**: the code does what the row says, and the effect is small enough that the project leaves it as is.

Links open the file, and some open the line. Line numbers match the commit above and drift as the code changes.

## Security and data handling

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| accepted | [Util/rude_logger.py](../src/rudechat4/Util/rude_logger.py) | `RudeChat4.log` now logs at INFO, rolls over at 1 MB and keeps two older files (about 3 MB in total). On macOS and Linux only the owner can read it. A `log_on` or `turn_logging_on` option turns DEBUG on. Error lines can still include message text and nicknames. | Personal data stays in the file until it rolls off, and DEBUG mode logs more of it. See the "Sensitive data" section of [data-files.md](data-files.md). A Privacy review should decide whether error lines need redaction. |

## Logic errors

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |

## Connection lifecycle

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| confirmed | [`reset_state`](../src/rudechat4/Client/client_connection.py) | Fifth pass. It clears `current_channel`, and nothing selects a tab again after an automatic reconnect. Reproduced: after `reset_state` and `replace_dms_in_gui` no row is selected and typed text has no target, while the old chat is still on screen. | After a reconnect, typing gives "No channel selected" until a tab is clicked. |
| confirmed | [`prtcl_KICK`](../src/rudechat4/Client/client_events.py), [`auto_rejoin_channel`](../src/rudechat4/Client/client_channels.py) | Fifth pass. With auto-rejoin on, the rejoin delay (up to 15 seconds) is awaited inside the KICK handler, and the dispatch loop awaits each handler before reading the next line. | Nothing from that server is handled during the delay, PING included. Messages arrive late, and repeated kicks add up. |
| confirmed | [`grab_server_name`](../src/rudechat4/Client/client_connection.py) | It still treats its argument as a file path and cuts at the first dot. It is now given the server's name. Reproduced: `irc.example` became `irc`. | For a name with a dot, the reconnect messages show the wrong name and suggest a `/connect` that fails. |

## Configuration

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |

## Chat, ignore and pop-out behaviour

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| confirmed | [`is_it_a_mention`](../src/rudechat4/Client/client_messages.py) | Fifth pass. It tests the raw line, so the digits of an mIRC colour code count as part of the nick after them. Reproduced: `\x0304connor: hi` is not a mention. | A mention written straight after a colour code is not highlighted, notified or added to `/mentions`. |
| confirmed | [`prtcl_QUIT`](../src/rudechat4/Client/client_events.py) | Fifth pass. The quit line for an open private chat is written inside the loop over shared channels. Reproduced: two shared channels give two lines, none gives no line. | The private chat shows the quit repeatedly or not at all. Friend offline status is updated only when a channel is shared. |
| confirmed | [`close_dm`](../src/rudechat4/Client/client_channels.py), [`leave_channel`](../src/rudechat4/Client/client_channels.py) | Fifth pass. Both call `force_click()` with no channel, whichever tab or server is on screen. Reproduced: closing another chat, or leaving a channel on another server, moved the view from `#c` to the first channel. | The view jumps away from what is being read. |
| confirmed | [`command_parser`](../src/rudechat4/Client/client_input.py) (`msg`), [`open_dm`](../src/rudechat4/Client/client_channels.py) | Fifth pass. `/msg #channel text` opens a private chat for the channel unless that exact spelling is already joined. Reproduced with an unjoined channel and with `#Python` while in `#python`. | A channel appears as a private chat, is saved in the open chats list and comes back on every start. |
| confirmed | [`prepare_direct_message`](../src/rudechat4/Client/client_messages.py) | Fifth pass. A `*status` message is saved there and again in `handle_znc_status_message`. Reproduced: one line stored twice. A "disconnected" notice is saved once. | ZNC status messages are doubled in the history. |
| confirmed | [`bprtcl_topic`](../src/rudechat4/Client/client_replies.py) (`TOPIC`) | Fifth pass. A live topic change prints `Topic: Topic has been changed to: ...`, and a popped-out channel window is not sent it. | A doubled prefix in the main window, and no notice in the pop-out. |
| confirmed | [`insert_and_scroll`](../src/rudechat4/GUI/rude_popout.py) | Fifth pass. Every new line moves the cursor to the end, whether or not the user has scrolled up. | A busy channel cannot be read back in its pop-out window. |
| accepted | [`notify_user_if_mentioned`](../src/rudechat4/Client/client_messages.py) | `self.mentions` is cleared only by `/mentions clear`. `notify_user_if_mentioned` doesn't skip ZNC playback, so replayed old mentions also beep, highlight and call `auto_attach`. | Unbounded growth on busy channels, and noise after a ZNC reconnect. |
| accepted | [`dm_name`](../src/rudechat4/Client/client_channels.py) | `dm_name` keeps the capitalisation of the tab that was opened first, so a DM opened as `nickserv` shows the other user's lines as `nickserv`, not `NickServ`. | Cosmetic. Taking the server's capitalisation means renaming the tab on the first reply, which moves the history and splits the log file. Left as is. |

## State and display

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| confirmed | [`prtcl_PART`](../src/rudechat4/Client/client_events.py) | Fifth pass. For our own nick it forgets the users and returns, leaving the channel in `joined_channels`. | After another client on the same bouncer parts a channel, it stays in the list and sends to it fail. |
| confirmed | [`prtcl_322`](../src/rudechat4/Client/client_events.py) | Fifth pass. `download_channel_list` is cleared only when the displayed client resets, not before a new `/list`. | The list window mixes in channels from earlier `/list` runs and other servers, and Join acts on the server on screen. |
| confirmed | [`add_client`](../src/rudechat4/GUI/gui_servers.py) | Fifth pass. It refills the server drop-down and selects the first server. Reproduced: adding a third server moved the view from the second to the first. | Connecting to a new server at runtime switches the view. |
| confirmed | [`update_users_label`](../src/rudechat4/GUI/gui_users.py) | Fifth pass. It replaces the label's style sheet with a text colour only, dropping the background and font set by the theme. | The users label does not match the rest of the side pane. |
| accepted | [`sort_users`](../src/rudechat4/Client/client_messages.py) | `sort_users` orders the names inside each status group with the plain string as the key, so it is case sensitive (run: `Alice, Zoe, apple, bob, zed`). | Capitalised nicknames come before every lowercase one in the user list. This is the wanted order. |

## Blocking calls inside coroutines

All asyncio work shares the GUI thread (see [architecture.md](architecture.md#qt-and-asyncio-on-one-thread)), so anything below that waits freezes the window for the wait. There is no `time.sleep` anywhere in `src`.

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| accepted | [`save_channel_messages`](../src/rudechat4/Client/client_history.py) | `save_channel_messages` uses `aiofiles` for the file I/O, but `json.loads` and `json.dumps(..., indent=2)` of the whole history still run on the loop thread, every 30 s per client. | A pause that grows with history size. Measured with synthetic 80 character lines: one save (`loads` of the old file plus `dumps`) took about 5 ms for 2 MB, 21 ms for 11 MB and 107 ms for 55 MB. Left as is. If histories grow into the tens of MB, take a shallow copy of `channel_messages` on the loop thread and run the merge and `dumps` in `asyncio.to_thread`. |
| accepted | [`client_history.py`](../src/rudechat4/Client/client_history.py), [`client_channels.py`](../src/rudechat4/Client/client_channels.py), [`client_events.py`](../src/rudechat4/Client/client_events.py), [`client_extras.py`](../src/rudechat4/Client/client_extras.py), [`client_lists.py`](../src/rudechat4/Client/client_lists.py), [`rude_friends.py`](../src/rudechat4/Client/rude_friends.py) | Plain `open()` calls in `save_away_users_to_file`, `save_whois_to_file` (an `async def`), `prtcl_323`, `pick_fortune` (used by `/fortune` and `/cowsay`) and `RudeFriends`. `load_away_users_from_file`, `load_ignore_list` and `load_dm_list` do the same during `read_config`. | Small files, each touched once per user action, so the stall is far shorter than a frame. The reads in `read_config` must finish before the client starts, so they stay synchronous. Left as is. If this changes, `write_text_atomically` in `Util/atomic_write.py` (one save at a time, temp file, then rename, fixed encoding) is the safest fix. It already saves the DM list and the ignore list. |

Sound playback runs in a `threading.Thread` and calls `subprocess.run`, plus `os.system` for the Linux terminal bell ([`client_alerts.py`](../src/rudechat4/Client/client_alerts.py)). The file manager launch uses `subprocess.Popen`. None of these block the loop.

## Stale and duplicate code

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |

## Smaller defects

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| confirmed | [`display_help`](../src/rudechat4/Client/client_commands.py) | Fifth pass. It deletes the `!HELP!` history, then writes it only if the tab is not already open. Reproduced: 118 lines after the first `/help`, none after the second. It also raises `KeyError` when the server has no topics yet, which skips the redraw. | A second `/help` leaves the tab empty, and before any topic has arrived the tab is not drawn. |
| confirmed | [`chat_send`](../src/rudechat4/Client/rude_dcc.py) | Fifth pass. A long DCC chat line is split every 400 bytes, which can fall inside a UTF-8 character. | A character at the split arrives as garbage. |
| confirmed | [`peer_declined`](../src/rudechat4/Client/rude_dcc.py) | Fifth pass. A `DCC REJECT` cancels the first waiting offer to that nick, ignoring the file named in it. | With two offers pending, the wrong one can be cancelled. |
| confirmed | [`accept_all`](../src/rudechat4/GUI/dcc_window.py) | Fifth pass. The offers are read again after the question is answered. | A file offered while the question is open is accepted without having been listed. |
| confirmed | [`bprtcl_to_server`](../src/rudechat4/Client/client_replies.py) (`404`) | Fifth pass. The line has no newline and goes only to the server tab. | The next server line runs on from it, and the chat being typed in shows no error. |
| confirmed | [`bprtcl_whois_replies`](../src/rudechat4/Client/client_replies.py) | Fifth pass. A second `319` line replaces the first. | `/whois` lists only part of the channels of someone who is in many. |
| suspected | [`bprtcl_whois_replies`](../src/rudechat4/Client/client_replies.py) | Fifth pass. One `whois_user_request` flag covers every WHOIS in flight, the background ones included. | A background reply that ends first can be printed in place of the one asked for. |
| confirmed | [`cmd_kick`](../src/rudechat4/Client/client_commands.py) | Fifth pass. With no reason the confirmation ends `for None`. Reproduced. | Wrong text on screen. |
| confirmed | [`cmd_cq`](../src/rudechat4/Client/client_commands.py) | Fifth pass. The nickname is matched with its exact capitals. Reproduced: `/cq Bob` left the chat with `bob` open. | `/cq` can refuse to close an open chat. |
| confirmed | [`_conjugate`](../src/rudechat4/Client/rude_pronouns.py) | Fifth pass. Verbs ending `-uses` lose only the `s`. Reproduced: `focuses` became `focuse`. | A misspelled word in text sent with pronouns replaced. |
| accepted | [`write_nickname_colors`](../src/rudechat4/Util/config_store.py) | Every nickname ever seen is kept, twice (colours and backup), in the same file as the settings and passwords, and each change rewrites it on the window thread. Measured with 20,000 nicknames: 1.1 MB and 16 ms per save. | The file grows without limit. The pause is not noticeable at these sizes. Kept this way (decided 16 December 2026): a separate colours file would end the one-file setup, and a cap would forget colours set by hand. |
| suspected | [`request_who_for_missing_users`](../src/rudechat4/Client/client_tasks.py) | It loops over the live channel and user lists and pauses 10 s between requests. | Joins and parts during a pause can make it skip users until the next round. |

## Crashes and lost data

Found by a second read of the whole of `src/rudechat4`. Rows marked confirmed were traced in the code. Rows marked suspected were traced by a reviewer and not run. Nothing here was run inside the live app.

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |

## Protocol handling

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |

## GUI and formatting

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| confirmed | [GUI/nick_editor.py](../src/rudechat4/GUI/nick_editor.py) | Fifth pass. The nickname colour editor, the channel list editor (`ChannelExp`) and the User Info window never get `apply_window_theme`. | These windows use system colours whatever theme is set. |
| confirmed | [`filter_list`](../src/rudechat4/GUI/rude_colours.py) | Fifth pass. An empty search result is an empty dictionary, which `update_list` treats as no filter. | A search with no matches shows every entry. |
| confirmed | [`open_client_config_window`](../src/rudechat4/GUI/rude_first_run.py) | Fifth pass. Closing the first-run window without pressing Start Client still continues start-up. | The client connects to Libera with the template nickname and joins `#rudechat`, although the user backed out. |

## Swallowed errors

About 175 `except Exception` blocks cover the code. Most log through `logging.error`, so a failure shows up only in `RudeChat4.log` and never in the chat window. The main receive loop is the exception: a failing handler is logged with its command, the line and a traceback, and the chat says once per command and connection that it failed. No single block here is known to hide a bug.

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
