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
| accepted | [Util/rude_logger.py](../src/rudechat4/Util/rude_logger.py) | `RudeChat4.log` now logs at INFO, rolls over at 1 MB and keeps two older files (about 3 MB in total). On macOS and Linux only the owner can read it. A `log_on` or `turn_logging_on` option turns DEBUG on. Error lines can still include message text and nicknames. | Personal data stays in the file until it rolls off, and DEBUG mode logs more of it. See the "Sensitive data" section of [data-files.md](data-files.md). A Privacy review should decide whether error lines need redaction. |
| confirmed | [rude_client.py:3482](../src/rudechat4/rude_client.py#L3482), [rude_client.py:3459](../src/rudechat4/rude_client.py#L3459), [rude_gui.py:1718](../src/rudechat4/rude_gui.py#L1718) | `/msg NickServ IDENTIFY pw` and `/quote PRIVMSG NickServ :identify pw` are echoed in chat, appended to `channel_messages` and written to the per-DM log. Only `/oper` is kept out of the entry history. The debug log is covered: `hide_secrets` ([line 1047](../src/rudechat4/rude_client.py#L1047)) masks lines to services bots and `*` modules. | The password sits in the chat window, in `channel_messages_*.json` and in the chat logs until they are deleted. |
| suspected | [Util/rude_log_writer.py:117](../src/rudechat4/Util/rude_log_writer.py#L117) | Channel and DM logs are opened with `open(path, "a")` and the folder with `os.makedirs`, both with default permissions. `RudeChat4.log` is 0600 (`Util/rude_logger.py:20`). | On a shared machine, other local users can usually read private chats. Personal data, so Privacy review applies. |

## Logic errors

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |

## Connection lifecycle

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |

## Configuration

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |

## Chat, ignore and pop-out behaviour

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| confirmed | [rude_client.py:2253](../src/rudechat4/rude_client.py#L2253) | `self.mentions` is cleared only by `/mentions clear`. `notify_user_if_mentioned` doesn't skip ZNC playback, so replayed old mentions also beep, highlight and call `auto_attach`. | Unbounded growth on busy channels, and noise after a ZNC reconnect. |
| accepted | [rude_client.py:3226](../src/rudechat4/rude_client.py#L3226) | `dm_name` keeps the capitalisation of the tab that was opened first, so a DM opened as `nickserv` shows the other user's lines as `nickserv`, not `NickServ`. | Cosmetic. Taking the server's capitalisation means renaming the tab on the first reply, which moves the history and splits the log file. Left as is. |

## State and display

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| confirmed | [rude_client.py:2707](../src/rudechat4/rude_client.py#L2707) | `sort_users` orders the names inside each status group with the plain string as the key, so it is case sensitive (run: `Alice, Zoe, apple, bob, zed`). | Capitalised nicknames come before every lowercase one in the user list. Cosmetic. |

## Blocking calls inside coroutines

All asyncio work shares the GUI thread (see [architecture.md](architecture.md#qt-and-asyncio-on-one-thread)), so anything below that waits freezes the window for the wait. There is no `time.sleep` anywhere in `src`.

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| accepted | [rude_client.py:420](../src/rudechat4/rude_client.py#L420), [436](../src/rudechat4/rude_client.py#L436) | `save_channel_messages` uses `aiofiles` for the file I/O, but `json.loads` and `json.dumps(..., indent=2)` of the whole history still run on the loop thread, every 30 s per client. | A pause that grows with history size. Measured with synthetic 80 character lines: one save (`loads` of the old file plus `dumps`) took about 5 ms for 2 MB, 21 ms for 11 MB and 107 ms for 55 MB. Left as is. If histories grow into the tens of MB, take a shallow copy of `channel_messages` on the loop thread and run the merge and `dumps` in `asyncio.to_thread`. |
| accepted | [rude_client.py:346](../src/rudechat4/rude_client.py#L346), [2867](../src/rudechat4/rude_client.py#L2867), [6162](../src/rudechat4/rude_client.py#L6162), [4102](../src/rudechat4/rude_client.py#L4102), [Client/rude_friends.py:69](../src/rudechat4/Client/rude_friends.py#L69) | Plain `open()` calls in `save_away_users_to_file`, `save_whois_to_file` (an `async def`), `prtcl_323`, `pick_fortune` (used by `/fortune` and `/cowsay`) and `RudeFriends`. `load_away_users_from_file` ([355](../src/rudechat4/rude_client.py#L355)), `load_ignore_list` ([3951](../src/rudechat4/rude_client.py#L3951)) and `load_dm_list` ([3968](../src/rudechat4/rude_client.py#L3968)) do the same during `read_config`. | Small files, each touched once per user action, so the stall is far shorter than a frame. The reads in `read_config` must finish before the client starts, so they stay synchronous. Left as is. If this changes, `write_text_atomically` in `Util/atomic_write.py` (one save at a time, temp file, then rename, fixed encoding) is the safest fix. It already saves the DM list and the ignore list. |

Sound playback runs in a `threading.Thread` and calls `subprocess.run` (plus `os.system` for the Linux terminal bell at [rude_client.py:2128](../src/rudechat4/rude_client.py#L2128)). The file manager launch uses `subprocess.Popen`. None of these block the loop.

## Stale and duplicate code

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| confirmed | [Components/rude_server_list_widget.py:6](../src/rudechat4/Components/rude_server_list_widget.py#L6), [rude_gui.py:282-289](../src/rudechat4/rude_gui.py#L282) | `RudeServerListWidget` is imported ([line 17](../src/rudechat4/rude_gui.py#L17)) but never created. The call sites are commented out, and the server picker is a `QComboBox` (`server_selector_box`). More commented-out styling for it is at [453](../src/rudechat4/rude_gui.py#L453) and [521](../src/rudechat4/rude_gui.py#L521). | Dead widget and dead comments. |

## Smaller defects

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |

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
| confirmed | [Client/rude_pronouns.py:91](../src/rudechat4/Client/rude_pronouns.py#L91), [Client/rude_pronouns.py:56](../src/rudechat4/Client/rude_pronouns.py#L56) | The noun replacement ignores the original case, and the `-ies` and `(...|o)es` rules mangle some verbs. It is applied to outgoing text (`rude_client.py:3409`). | Run against `_neutralize`: "His Wife is here" becomes "their spouse is here" (case lost), "he dies" becomes "they dy", "she lies" becomes "they ly" and "he ties it" becomes "they ty it". The wrong text is what gets sent. |

## Swallowed errors

About 160 `except Exception` blocks cover the code. Most log through `logging.error`, so a failure shows up only in `RudeChat4.log` and never in the chat window. The ones that hide the most:

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| confirmed | [GUI/rude_colours.py:198](../src/rudechat4/GUI/rude_colours.py#L198) | `except ValueError: pass` around re-selecting the edited row in the nickname colour list. | None in practice. It only means the row wasn't found. |
| confirmed | [rude_client.py:1984](../src/rudechat4/rude_client.py#L1984), [1992](../src/rudechat4/rude_client.py#L1992) | `except (AttributeError, Exception)`. `AttributeError` is already an `Exception`. | Redundant, and a sign the real error was never found. |
| confirmed | [rude_client.py:3039](../src/rudechat4/rude_client.py#L3039) | The main dispatch wraps every handler in one `except Exception` that logs and moves on. | One bad handler never stops the loop, but errors in a handler are easy to miss. |
