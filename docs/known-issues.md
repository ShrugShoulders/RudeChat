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

## Logic errors

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |

## Connection lifecycle

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| confirmed | [`reset_state`](../src/rudechat4/Client/client_connection.py) | It clears `current_channel`, and nothing selects a tab again after an automatic reconnect. Reproduced: after `reset_state` and `replace_dms_in_gui` no row is selected and typed text has no target, while the old chat is still on screen. | After a reconnect, typing gives "No channel selected" until a tab is clicked. |
| confirmed | [`prtcl_KICK`](../src/rudechat4/Client/client_events.py), [`auto_rejoin_channel`](../src/rudechat4/Client/client_channels.py) | With auto-rejoin on, the rejoin delay (up to 15 seconds) is awaited inside the KICK handler, and the dispatch loop awaits each handler before reading the next line. | Nothing from that server is handled during the delay, PING included. Messages arrive late, and repeated kicks add up. |

## Configuration

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |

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

## Crashes and lost data

Found by a second read of the whole of `src/rudechat4`. Rows marked confirmed were traced in the code. Rows marked suspected were traced by a reviewer and not run. Nothing here was run inside the live app.

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| confirmed | [`__main__.py`](../src/rudechat4/__main__.py), [`config_store.py`](../src/rudechat4/Util/config_store.py) | Nothing stops a second copy of RudeChat from running. Searched for `QLockFile`, `QSharedMemory`, `QLocalServer` and `flock`: none. Both copies use the same settings folder and the same history files, and both connect with the same nickname. | A second copy can overwrite the first one's settings and history (last writer wins) and gets a nickname collision on every server. Hitting the window's X with minimize to tray on, then starting the client again, does this. A guard was offered and not built. |
| accepted | [`error_hook.py`](../src/rudechat4/Util/error_hook.py) | A slot that raises is now logged (`Unhandled exception: the program keeps running.`) and the program carries on, in whatever state the slot left. | Better than losing the session, but a half-finished action (a window half built, a list half filled) can stay that way until the user repeats it. The log line names the error and its traceback. |

## Protocol handling

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| confirmed | [`prtcl_PRIVMSG`](../src/rudechat4/Client/client_events.py), [`bprtcl_topic`](../src/rudechat4/Client/client_replies.py), [`prtcl_PING`](../src/rudechat4/Client/client_events.py), [`prtcl_monitor_online`, `prtcl_monitor_offline`, `prtcl_monitor_full`](../src/rudechat4/Client/client_events.py) | They read `tokens.params[n]` without checking how many parameters came. Reproduced by feeding each handler a line with too few: `IndexError` for `PRIVMSG` with fewer than two parameters, `TOPIC`, `331`, `332`, `333`, `PING`, `730`, `731` and `734`. Fuzzing the other handlers (`JOIN`, `PART`, `QUIT`, `NICK`, `KICK`, `MODE`, `NOTICE`, the WHOIS, WHO and NAMES replies, `CHGHOST`, `ACCOUNT`, `AWAY`, `INVITE`, `BATCH`, `CAP`) with 0 to 4 odd parameters, and `PRIVMSG`, `NOTICE` and `JOIN` with 14 odd `time=`, `msgid=`, `batch=` and `+typing` tags, raised no shape errors. The test client is a stub, so a handler that stopped early on an attribute the stub lacks was not exercised to the end. | The dispatch loop catches the error: that line is dropped, the traceback goes to the log and the chat says once per command that it failed. Real servers don't send these lines, so only a broken server or bouncer triggers it. |
| confirmed | [`prtcl_PING`](../src/rudechat4/Client/client_events.py), [`client_dispatch.py`](../src/rudechat4/Client/client_dispatch.py) | The reply is `PONG {params[0]}`, with no colon. Reproduced: `PING :a b` gets `PONG a b`, which a server reads as two parameters (origin `a`, target `b`). | A server that sends a PING token with a space gets a reply it may refuse with `402 No such server`, and can time the client out. Servers use plain tokens, so this is rare. `PONG :{token}` is correct for every token. |

## GUI and formatting

| Status | Where | What is wrong | Likely impact |
| --- | --- | --- | --- |
| confirmed | [GUI/nick_editor.py](../src/rudechat4/GUI/nick_editor.py) | The nickname colour editor, the channel list editor (`ChannelExp`) and the User Info window never get `apply_window_theme`. | These windows use system colours whatever theme is set. |
| confirmed | [`open_client_config_window`](../src/rudechat4/GUI/rude_first_run.py) | Closing the first-run window without pressing Start Client still continues start-up. | The client connects to Libera with the template nickname and joins `#rudechat`, although the user backed out. |
| suspected | [`__main__.py`](../src/rudechat4/__main__.py), [`build-installers.yml`](../.github/workflows/build-installers.yml) | `app.setDesktopFileName("rudechat4")`, but the `.deb`, `.rpm` and Arch package install `rudechat.desktop`, and the notification code names `rudechat`. Qt gives Wayland the desktop file name as the window's `app_id`, which the shell matches to a `.desktop` file. Read from the code, not run on a desktop. | On Wayland the window may not match its launcher: a generic icon in the dock and the window list, and a second dock entry beside the pinned one. The two names should be the same. |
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

## What the 2026-12-18 scan checked and found clean

Run over all of `src/rudechat4` with the standard library's `ast` and `symtable` (no linter was installed) and a fuzzer that called the real handlers on a test client. These found nothing:

- **Undefined names:** no global read in any function is missing from its module and builtins.
- **Coroutines never awaited:** none (the `connect` and `accept` calls that look like them are Qt signals).
- **Attributes read but never set:** every `self.` attribute the code reads is assigned somewhere. The per-server settings are set from the table in [`client_settings.py`](../src/rudechat4/Client/client_settings.py).
- **Patterns:** no mutable default arguments, no bare `except:`, no `shell=True`, no `eval` or `exec`. The one `os.system` is the Linux terminal bell with a fixed string. Three `open()` calls have no encoding: the first-run file (ASCII only) and a binary one.
- **Tags and malformed lines:** see the Protocol handling rows for the only failures the fuzzer found.

Two defects the scan found are fixed and no longer listed: an error escaping a Qt slot aborted the whole program (`error_hook.py` now logs it and carries on), and Quit in the tray menu failed when no server was selected.
