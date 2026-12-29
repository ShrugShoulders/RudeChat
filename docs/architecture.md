# Architecture

## The big pieces

```
__main__.py            Qt app, main window, event loop bridge
  └─ rude_gui.RudeGui   The main widget: layout, lists, chat view, input box
       ├─ Components/   Small Qt widget subclasses used by RudeGui
       ├─ GUI/          Dialogs and secondary windows (config, colours, pop-outs)
       └─ one rude_client.RudeChatClient per server
            ├─ Client/  Helpers: auto away, friends list, pronouns, mock text
            └─ Util/    Config copy, logging setup, nickname validation
```

`RudeGui` owns the windows and widgets. Each `RudeChatClient` owns one IRC connection, and holds that server's channels, users, history and settings. The client calls back into the GUI (`self.gui`) to draw text and update lists, so the two classes depend on each other.

## Startup sequence

`__main__.__main__()` in [`__main__.py`](../src/rudechat4/__main__.py) runs these steps in order:

1. A `QApplication` is created and named. The error hook is installed, and `single_instance` takes the lock in the settings folder (`rudechat.lock`). If another copy already holds it, that copy is asked to show its window and this one exits quietly, so two copies never share the settings and history.
2. `config_store.initialise()` creates `settings.json`, converting the files of an earlier version. If the settings can't be read, a message is shown and the app closes.
3. `FirstRun` checks `first_run.txt`. If the setup hasn't been done, it opens the server config window. Pressing Start Client saves it and carries on. Closing the window any other way quits the program and records nothing, so the window comes back at the next launch.
4. A new asyncio event loop is created and set as current. Python 3.14 no longer creates one implicitly.
5. `Window` (a `QMainWindow`) and `RudeGui` are built, and the GUI becomes the central widget.
6. `initialize_clients(gui)` is scheduled on the loop. It takes every server in the settings, sorted by name, and calls `gui.init_client_with_config(..., wait=False)` for each one. Each client is read and added to the GUI in turn, but its connect runs as a background task (`startup_connects`), so an unreachable server delays no other. A failure on one server is logged and the next server still connects.
7. The Qt event loop starts with `app.exec()`.

## Qt and asyncio on one thread

Qt wants to own the main thread, and the IRC code is `async`. RudeChat avoids a second thread with a timer. `qt_update()` fires every 10 ms (`PUMP_SECONDS` in `Util/event_loop.py`), calls `loop.stop()` then `loop.run_forever()` so asyncio runs any ready tasks, then stops again and reschedules itself with `QTimer.singleShot`.

What this means in practice:

- Async work only progresses while the Qt loop is idle and the timer fires, so a long blocking call inside a coroutine freezes the GUI.
- GUI code starts async work with `loop.create_task(...)`. The input box does this in `RudeGui.bind_return_key`.
- Input and timing latency is bounded by the 10 ms tick: a reply that has arrived waits about two ticks to be handled.
- `LoopWatch` (`Util/event_loop.py`) times each tick. If the window thread is held up for over 0.3 s outside asyncio, or one pass takes over 0.3 s, it logs a warning saying which, with the calls that were running (`StallSampler`, a second thread that looks at the window thread's stack; file, line and function only). Each kind is logged at most once in 5 s. `watch_latency` in the client also logs a handler over 0.25 s, and chat that arrives more than 5 s after the server stamped it. Together they show whether a delay in incoming chat comes from RudeChat or from the network or server.

## The IRC client

`RudeChatClient` is defined in [`rude_client.py`](../src/rudechat4/rude_client.py). Its behaviour is split by subject into mixin classes in `Client/`, so every method is still reached through `self`. Registration is the exception: it is a separate `Registration` object in `client_registration.py`, made new for each connection.

| File | What is in it |
| --- | --- |
| [`client_alerts.py`](../src/rudechat4/Client/client_alerts.py) | Mention highlighting, notifications and sounds. |
| [`client_capabilities.py`](../src/rudechat4/Client/client_capabilities.py) | CAP negotiation, SASL, batches and the other IRCv3 pieces. |
| [`client_ircv3.py`](../src/rudechat4/Client/client_ircv3.py) | `labeled-response`, `sts`, `chathistory`, replies, reactions and typing |
| [`rude_ircv3.py`](../src/rudechat4/Client/rude_ircv3.py) | The pure parts of those: tags, labels, the `sts` store, `CHATHISTORY` lines, typing timers |
| [`client_channels.py`](../src/rudechat4/Client/client_channels.py) | Joining and leaving channels, DM tabs, and the lists shown beside the chat. |
| [`client_commands.py`](../src/rudechat4/Client/client_commands.py) | The slash commands and their help. |
| [`client_common.py`](../src/rudechat4/Client/client_common.py) | Small helpers shared by the client and its mixins. |
| [`client_connection.py`](../src/rudechat4/Client/client_connection.py) | Opening, closing and reopening the connection. |
| [`client_ctcp.py`](../src/rudechat4/Client/client_ctcp.py) | CTCP requests and replies, and the notices and server lines that go with them. |
| [`client_dispatch.py`](../src/rudechat4/Client/client_dispatch.py) | Reading each server line and passing it to its handler. |
| [`client_events.py`](../src/rudechat4/Client/client_events.py) | Handlers for what users and the server do: JOIN, PART, MODE, PRIVMSG and the rest. |
| [`client_extras.py`](../src/rudechat4/Client/client_extras.py) | Cowsay, fortune and paste uploads. |
| [`client_history.py`](../src/rudechat4/Client/client_history.py) | Saving and loading message history, away users and the chat logs. |
| [`client_input.py`](../src/rudechat4/Client/client_input.py) | What the user types, and running slash commands. |
| [`client_ignored.py`](../src/rudechat4/Client/client_ignored.py) | Hides ignored users' lines. Stored lines are `ChatLine` strings that carry the sender, kept in the history and filtered by `visible_lines` when drawn. |
| [`client_lists.py`](../src/rudechat4/Client/client_lists.py) | The ignore list, the DM list and ASCII art macros. |
| [`client_marks.py`](../src/rudechat4/Client/client_marks.py) | Read markers and deleted messages. |
| [`client_messages.py`](../src/rudechat4/Client/client_messages.py) | Showing and storing chat messages, nickname colours and user order. |
| [`client_registration.py`](../src/rudechat4/Client/client_registration.py) | What happens between the socket opening and the channels being joined. |
| [`client_replies.py`](../src/rudechat4/Client/client_replies.py) | Server replies about topics, WHO, WHOIS and channel lists. |
| [`client_sending.py`](../src/rudechat4/Client/client_sending.py) | Writing lines to the server, and keeping secrets out of what is shown or logged. |
| [`client_settings.py`](../src/rudechat4/Client/client_settings.py) | Reading a server's settings, at start and on reload. |
| [`client_tasks.py`](../src/rudechat4/Client/client_tasks.py) | The loops that run for the life of a connection. |

A test that patches a module-level name, such as `G_CONFIG_DIR`, has to patch it in the file that holds the method being tested.

Its main areas are:

- **Connection:** `connect`, `connect_to_server`, `reconnect`, `disconnect`, `keep_alive`. It reads the server's settings with `read_config`.
- **Receive loop:** `handle_incoming_message` reads lines, decodes them with `irctokens`, and dispatches by IRC command (PRIVMSG, JOIN, MODE, numerics and so on).
- **Send path:** `handle_user_input` takes what the user typed. Lines starting with `/` go to `command_parser`. Everything else is split into chunks and sent as a message to the current channel or DM.
- **Channels, users and DMs:** `joined_channels`, `channel_users`, `dm_list`, `detached_channels`, plus the `update_gui_*` methods that push state to the GUI.
- **Display:** `display_message`, `format_message`, `ansi_color_nickname` and `green_texter` prepare text for the chat view.
- **Background tasks:** `auto_save`, `auto_trim`, `the_worker`, `away_watcher`, `whois_worker` and similar coroutines run for the life of the connection and are tracked in `self.tasks`.
- **Fun and utilities:** `cowsay`, `fortune_cowsay`, ASCII art macros, ignore list handling.

IRC capabilities the client tracks include `away-notify`, `extended-join` and `account-notify`. Server limits (`NICKLEN`, `CHANLIMIT`, `CHANNELLEN`, `TOPICLEN`, `PREFIX`, `CHANTYPES`, `CHANMODES`) are read from the ISUPPORT reply and stored on the client.

## The GUI

`RudeGui` in [`rude_gui.py`](../src/rudechat4/rude_gui.py), with its methods grouped by subject in the `GUI/gui_*.py` mixins, builds the main window: server list, channel list, user list, topic label, chat view and input box. It also:

- reads the app settings for fonts and colours,
- keeps a dictionary of clients (`self.clients`, keyed by server name) and switches between them when you pick a server,
- handles tab completion and arrow-key history through event filters,
- stores per-nickname colours in the settings file,
- shows a tray icon and hides to the tray when `minimize_to_tray` is on.

Pop-out windows for channels and DMs live in [`GUI/rude_popout.py`](../src/rudechat4/GUI/rude_popout.py).

## Shared imports and globals

Each module imports the names it uses, grouped as standard library, third party and then `rudechat4`. There are no star imports. `global_variables.py` defines paths (`G_SOURCE_DIR`, `G_CONFIG_DIR`), shared constants and the colour tables for IRC and ANSI rendering.

## Cleanup on exit

`Window.closeEvent` tells the close button (a spontaneous event) from a quit the application or desktop asks for (Cmd+Q, Dock Quit, logging off). The close button hides the window to the tray when `minimize_to_tray` is on, and minimises it instead when there is no tray to restore it from. Every other close, and the close button with `minimize_to_tray` off, ignores the event and starts `client_shutdown`, which sends QUIT, saves the history, closes the window again and quits.

## Things worth knowing

- `build/lib/` holds a stale copy of the source from a past build. Edit `src/`, not `build/`.
- The main window and the pop-outs share `RudeUserListWidget`, `TabEventFilter` and `ArrowKeyEventFilter` (in `Components/`) and `RudeFormatter` (in `Util/rude_formatter.py`). In the main window two `RudeSplitter`s divide the chat from the side pane and the user list from the channel list. Their positions are saved in the `[Layout]` app settings (`side_width` in pixels, `users_percent`), and nothing listed resizes a pane; until the side divider is dragged the pane is 16 characters of the list font wide (`MAX_NICK_CHARS`). A pop-out's user list is held at that width. A longer nickname keeps its full text and the list scrolls sideways to reach it. A split pane keeps its own list hidden; while the pane has the focus `show_users_of` moves that list into the main side pane (`follow_focus`, on `QApplication.focusChanged`). A pop-out passes `RudeGui` to its list as `gui`, so menu actions reach the main window with the pop-out's own client: User Info and Send File use that server, Open Query brings up the chat if that server is off screen (`open_query_from_pane`), and a WHOIS reply is also written in the window that asked (`note_whois_request`).
