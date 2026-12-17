# Known issues

Problems and oddities found by reading `src/rudechat4` at commit `70e2a2d` on the `RudeChat4.2` branch, plus the uncommitted edits to the GUI config reader (`rude_gui.py` at the time, now `GUI/gui_settings.py`, and `Util/config_values.py`). A second read of the whole package at commit `629c99d` added the rows in the security table and the sections "Crashes and lost data", "Protocol handling" and "GUI and formatting". The client has since been split into `Client/client_*.py`, so rows about it name the function and carry no line number. A third pass at commit `1cc2744`, after settings moved into `settings.json`, added the rows that say "reproduced" or name the new settings code. It covered the settings store and windows, connecting and reconnecting, the server event handlers, channel and private-chat handling, message history and pop-outs. It did not re-read DCC, SASL and capability negotiation, CTCP, the text formatter or the message entry box. Each item names the place in the code, what is wrong, and the likely effect. For how the pieces fit together, see [architecture.md](architecture.md) and [state-and-persistence.md](state-and-persistence.md). Terms are in [glossary.md](glossary.md).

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
| confirmed | [`grab_server_name`](../src/rudechat4/Client/client_connection.py) | It still treats its argument as a file path and cuts at the first dot. It is now given the server's name. Reproduced: `irc.example` became `irc`. | For a name with a dot, the reconnect messages show the wrong name and suggest a `/connect` that fails. |

## Configuration

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| confirmed | [`save_config`](../src/rudechat4/GUI/rude_config_gui.py) | Changing only the capitals of a Server Name (`libera` to `Libera`) is treated as a new server whose name is taken. Reproduced. | The save is refused with "There is already a server named 'libera'". The capitalisation can't be changed from the app. |
| confirmed | [`ServerPage`](../src/rudechat4/GUI/settings_window.py) | The app has no way to delete or rename a server. A changed Server Name adds a copy and keeps the original. | Removing a network means editing `settings.json` by hand with the app closed. After a "rename", both entries connect, with the same nickname. |
| confirmed | [`save_config`](../src/rudechat4/GUI/rude_config_gui.py) | A new server's name is checked against the other entry names, not their `server_name` settings, which can differ. | The server is saved and then skipped at connect with "a server named ... is already loaded". |
| confirmed | [`initialise`](../src/rudechat4/Util/config_store.py) | A `.rudeserver` file whose name matches a saved server is reported and left in the folder. Reproduced: the warning came back on the next start. | The same warning appears at every start until the file is moved away. |
| confirmed | [`initialise`](../src/rudechat4/Util/config_store.py) | If `gui_config.ini` can't be read during conversion, `settings.json` is written with the defaults. The file is left in place but never read again. | Repairing it afterwards has no effect. |
| confirmed | [`_server_parser`](../src/rudechat4/Util/config_store.py) | A JSON list in a hand-edited file is turned into its Python text. Reproduced: `["#a", "#b"]` for `auto_join_channels` reads as `['#a', '#b']`. | The app then tries to join channels with brackets and quotes in their names. Channel lists must be written as one comma-separated string. |

## Chat, ignore and pop-out behaviour

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| accepted | [`notify_user_if_mentioned`](../src/rudechat4/Client/client_messages.py) | `self.mentions` is cleared only by `/mentions clear`. `notify_user_if_mentioned` doesn't skip ZNC playback, so replayed old mentions also beep, highlight and call `auto_attach`. | Unbounded growth on busy channels, and noise after a ZNC reconnect. |
| accepted | [`dm_name`](../src/rudechat4/Client/client_channels.py) | `dm_name` keeps the capitalisation of the tab that was opened first, so a DM opened as `nickserv` shows the other user's lines as `nickserv`, not `NickServ`. | Cosmetic. Taking the server's capitalisation means renaming the tab on the first reply, which moves the history and splits the log file. Left as is. |
| confirmed | [`_highlight_channel_by_name`](../src/rudechat4/Client/client_messages.py), [`client_ctcp.py`](../src/rudechat4/Client/client_ctcp.py) | To avoid overwriting a mention highlight they compare the item's colour with `#ff0000`, not with the configured mention colour. Reproduced with a mention colour of `#ff00ff`: the next ordinary message replaced it. | With a custom mention colour, a mention stops being marked as soon as anyone else speaks. |

## State and display

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| accepted | [`sort_users`](../src/rudechat4/Client/client_messages.py) | `sort_users` orders the names inside each status group with the plain string as the key, so it is case sensitive (run: `Alice, Zoe, apple, bob, zed`). | Capitalised nicknames come before every lowercase one in the user list. This is the wanted order. |
| confirmed | [`switch_channel`](../src/rudechat4/GUI/gui_navigation.py), [`load_channel_messages`](../src/rudechat4/Client/client_history.py) | History is stored under the server's host name, not the server's name. | After changing a server's address (another node, or a new bouncer host) its earlier history no longer appears, though it is still in the file. |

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
| confirmed | [`write_nickname_colors`](../src/rudechat4/Util/config_store.py) | Every nickname ever seen is kept, twice (colours and backup), in the same file as the settings and passwords, and each change rewrites it on the window thread. Measured with 20,000 nicknames: 1.1 MB and 16 ms per save. | The file grows without limit. The pause is not noticeable at these sizes. |
| suspected | [`request_who_for_missing_users`](../src/rudechat4/Client/client_tasks.py) | It loops over the live channel and user lists and pauses 10 s between requests. | Joins and parts during a pause can make it skip users until the next round. |

## Crashes and lost data

Found by a second read of the whole of `src/rudechat4`. Rows marked confirmed were traced in the code. Rows marked suspected were traced by a reviewer and not run. Nothing here was run inside the live app.

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| confirmed | [`load_channel_messages`](../src/rudechat4/Client/client_history.py) | Only a missing file or bad JSON is caught. Reproduced: bytes that are not text raise `UnicodeDecodeError`. | A damaged history file stops that server from being added. |
| confirmed | [`save_channel_messages`](../src/rudechat4/Client/client_history.py) | A history file that isn't valid JSON is logged, treated as empty and written over. | Whatever could have been recovered from the damaged file is lost at the first save, within 30 seconds. |

## Protocol handling

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |

## GUI and formatting

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |

## Swallowed errors

About 175 `except Exception` blocks cover the code. Most log through `logging.error`, so a failure shows up only in `RudeChat4.log` and never in the chat window. The main receive loop is the exception: a failing handler is logged with its command, the line and a traceback, and the chat says once per command and connection that it failed. No single block here is known to hide a bug.

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
