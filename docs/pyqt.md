# PyQt6 in RudeChat

This page covers only the Qt side of the code: widgets, layouts, signals, threads, styling and platform quirks. For the IRC side, see [architecture.md](architecture.md).

RudeChat uses PyQt6. Each module imports the Qt classes it uses from `PyQt6.QtWidgets`, `PyQt6.QtCore` and `PyQt6.QtGui`.

## Window structure

```
QApplication                      __main__.py
└─ Window (QMainWindow)           __main__.py: menu bar, close handling
   └─ RudeGui (QWidget)           rude_gui.py and GUI/gui_*.py: central widget, QGridLayout
      ├─ topic_label              RudeTopicLabel (QLabel)
      ├─ chat_box                 RudeTextBrowser
      ├─ id_label                 QLabel ("Nickname | #Channel")
      ├─ text_field               RudeMessageEntry
      ├─ user_selector_label      QLabel
      ├─ user_selector_list       RudeUserListWidget
      ├─ channel_selector_label   QLabel
      ├─ channel_selector_list    RudeChannelListWidget
      └─ server_selector_box      QComboBox
```

`RudeGui.init_layout` places these in one `QGridLayout`. Rows and columns are `(row, column, row span, column span)`:

| Widget | Position |
| --- | --- |
| `topic_label` | 0, 0, 1 x 2 |
| `chat_box` | 1, 0, 3 x 2 |
| `id_label` | 4, 0 |
| `text_field` | 4, 1 |
| `user_selector_label` | 0, 2 |
| `user_selector_list` | 1, 2 |
| `channel_selector_label` | 2, 2 |
| `channel_selector_list` | 3, 2 |
| `server_selector_box` | 4, 2 |

Rows 1 and 3 have stretch 1, so the chat area and the two lists share the spare height.

`Window` owns the menu bar (Chat, Colors, Config, plus an App menu on macOS). `RudeGui.__init__` connects those actions to its own methods, for example `chat_clear_chat_action.triggered` to `clear_chat_window`.

## Custom widgets

| Class | Base | File | Notes |
| --- | --- | --- | --- |
| `RudeTextBrowser` | `QTextBrowser` | `Components/rude_text_browser.py` | Turns off `setOpenLinks` and opens links with `webbrowser.open` on left click. Emits `plainClicked` for a left click that is off any link and selects nothing |
| `RudeMessageEntry` | `QPlainTextEdit` locked to one line | `Components/rude_message_entry.py` | Spell check, formatting shortcuts, a Colors and Formatting context menu, a live preview of the codes (`RudeFormatPreview`), a colour picker popup (`RudeColorPicker`) and an optional button row (`RudeFormatBar`, which attaches itself as `entry.format_bar`). Its `cursorPosition`, `setCursorPosition` and `selectionStart` use Python string indices, and convert to Qt's UTF-16 positions at each cursor call, so emoji earlier in the line don't shift edits |
| `RudeUserListWidget` | `QListWidget` | `Components/rude_user_list_widget.py` | Context menu: DM, whois, ignore, unignore, kick, and user data in the main window. A pop-out passes its own client and channel, so its menu acts on its own server. |
| `RudeChannelListWidget` | `QListWidget` | `Components/rude_channel_list_widget.py` | Context menu: leave or close, pop out |
| `RudeServerSelector` | `QComboBox` | `Components/rude_server_selector.py` | `reselected` signal when the current entry is picked again |
| `RudeColorOption` | `QWidget` | `Components/rude_color_option.py` | Line edit plus a button that opens `QColorDialog` |

The list widgets all take the `RudeGui` as `parent`, store it as `self.gui`, and reach the IRC client through `self.gui.irc_client`. They use `Qt.ContextMenuPolicy.CustomContextMenu` and connect `customContextMenuRequested` to their own `show_context_menu`.

`RudePopout` in `GUI/rude_popout.py` is a `QObject`, not a widget. It builds a Designer-style UI into a plain `QWidget` through `setupUi(Form)`. `RudeGui.open_pop_out_window` creates the `QWidget`, creates the `RudePopout`, calls `setupUi`, and stores `[window, ui]` in `self.pop_out_windows` so Python keeps them alive. If you drop that reference, the window is garbage collected.

## Signals and slots

Where the code uses Qt signals:

- **Widget signals:** `itemClicked` on the channel list calls `on_channel_click`, which also moves the keyboard focus to the message box (as does switching with the channel shortcuts). A `plainClicked` from the chat view does the same, in the main window and in pop-outs. `currentIndexChanged` on the server combo box calls `on_server_change`. `returnPressed` on the input box starts the async handler (see below). `triggered` on menu and tray `QAction`s calls GUI methods.
- **Custom signals:** `BatchDecoderWorkerSignals` in `GUI/gui_display.py` defines `decoded = pyqtSignal(list, int)` (decoded runs and the display generation) and `finished = pyqtSignal()`. They are on a separate `QObject` because a `QRunnable` can't carry signals itself.
- **Auto-connect:** `RudePopout.setupUi` calls `QMetaObject.connectSlotsByName(Form)`, the standard Designer call that connects slots named `on_<objectName>_<signal>`. I didn't check whether any slot in the pop-out relies on it.

## Threads

The GUI runs on the main thread. There are two ways work leaves it.

**Asyncio on the main thread.** Network code is `async` and runs on the asyncio loop that `__main__` pumps from a `QTimer` every 10 ms. See [architecture.md](architecture.md). GUI code starts coroutines with `loop.create_task(...)`. For example, `RudeGui.bind_return_key` connects `text_field.returnPressed` to a lambda that creates a task for `on_enter_key`. Because both run on one thread, Qt calls and `await`ed code can touch widgets directly.

**Text decoding in a thread pool.** Turning IRC control codes into formatted Qt text is slow for long histories, so `BatchDecoderWorker` (a `QRunnable`) does it off the main thread:

1. `display_last_messages` and `insert_text_widget` call `start_decoder`, which builds a `BatchDecoderWorker` with the messages, `self.formatter.decode_message` and the current `display_generation`.
2. `worker.signals.decoded` is connected to `self.handle_decoded_text`.
3. The worker goes to `self.decode_pool`, a `QThreadPool` limited to one thread, so work runs in the order it was started.
4. The worker emits `decoded(runs, generation)` once per 100 messages, and once more for the remainder. Because the receiver lives on the main thread, Qt queues the call, and `handle_decoded_text` runs there.
5. `handle_decoded_text` drops the runs if `clear_text_widget` ran since the worker started (it adds one to `display_generation`). Otherwise `tag_text` inserts the group in one edit block.

Rule: only the main thread touches widgets. The worker only builds data (lists of text and `QTextCharFormat` runs, with links already marked) and emits it.

## Event filters

Event filters are `QObject`s installed on the input box with `installEventFilter`. Returning `True` from `eventFilter` swallows the event.

| Filter | Purpose |
| --- | --- |
| `TabEventFilter` | Tab completes `/commands` (if the cursor is in the first word) and nicknames from the user list. Uses `gui.tab_complete_terminator` after a nickname at the start of a line. With several matches each further Tab shows the next one (wrapping round) and Shift+Tab the one before, until the text or cursor changes. `handle_tab_complete` keeps the matches in `last`. Nicknames come in the order of who spoke last in the channel on screen (`client.recent_speakers`, filled by `note_speaker`), then the user list order. |
| `ArrowKeyEventFilter` | Up and Down walk through `entry_history` |
| `EnterFilter` (pop-out only) | Handles Enter in a pop-out input box |

`TabEventFilter` and `ArrowKeyEventFilter` live in `Components/rude_input_filters.py`. The main window and each pop-out build their own instance, passing their input box, user list and a function that returns their client.

The tab-complete command list, `COMMAND_LIST` in `Components/rude_input_filters.py`, is a hard-coded copy. Add new slash commands there as well as in `command_parser`. See [commands.md](commands.md).

## Shortcuts

Registered with `QShortcut` in `RudeGui.set_shortcuts` and `RudeMessageEntry.set_format_shortcuts`. Both read their keys from the `Shortcuts` app settings (see [configuration.md](configuration.md#shortcuts)), so the table shows the defaults. Applying the GUI settings window re-registers them with no restart.

| Default keys | Action | Where |
| --- | --- | --- |
| Ctrl+] / PgDown | Next channel | `RudeGui` |
| Ctrl+[ / PgUp | Previous channel | `RudeGui` |
| Ctrl+Shift+\ | Next server | `RudeGui` |
| Ctrl+W | Open the settings window on Appearance | `RudeGui` |
| Ctrl+E | Open server config window | `RudeGui` |
| Ctrl+B / Ctrl+I | Bold, italic | `RudeMessageEntry` |
| Ctrl+U (macOS, Windows) or Ctrl+N (Linux) | Underline | `RudeMessageEntry` |
| Ctrl+S | Strike-through | `RudeMessageEntry` |
| Ctrl+/ | Inverse | `RudeMessageEntry` |

Formatting shortcuts only act on selected text. They wrap it in the IRC control code and add a reset (`\x0F`) after it.

## Styling and theming

Theme values come from the app settings, which `RudeGui.read_config` reads. `RudeGui.set_gui_theme` then builds Qt style sheets from f-strings and applies them with `setStyleSheet` on the main window, `chat_box`, `text_field`, `user_selector_list`, `channel_selector_list` and the labels.

- Font family and sizes come from the `[GUI]` section. Widget colours come from `[WIDGETS]`.
- `ChannelListWindow` and `RudePopout` build their own style sheets from values on the parent `RudeGui`, such as `gui.scrollbar_bg`.
- The selected-channel colour is appended to the channel list style sheet as `selection-background-color`.

`IRC_COLORS` in `Util/rude_formatter.py` maps IRC colour codes `00` to `98` to hex values. The decoder uses it when it builds `QTextCharFormat` objects.

**Split panes** are pop-outs that sit inside the main window. `open_split_pane` calls `open_pop_out_window(docked=True)`, which adds the pop-out's widget to `RudeGui.chat_columns`, a `QSplitter` that holds the chat and every pane. A docked `RudePopout` has a title row with a Close button, hides its user list, and leaves the splitter through `pop_in_window` (which `setParent(None)`s the widget instead of closing a window). Messages reach it the same way as a floating pop-out, through `gui.pop_out_windows`. `split_panes` lists them and `close_split_panes` closes them.

**Pop-out windows** are themed by `RudePopout.set_theme`, piece for piece as the main window is: `window_*` for the window, topic and user labels, `chat_*` for the chat, `entry_*` (with `entry_selected_bg` and the entry font) for the message box, the format preview and the Pop In button, `list_*` for the user list, `scrollbar_bg` and `url_color` for scroll bars and topic links. `apply_font_change` runs it again for every open pop-out whenever the settings are applied, so a changed theme shows at once.

**Separate windows.** The DCC transfers window, the settings window, the User Info window, the nickname colour editor, the channel list editor (and the first-run window) have no parent to inherit the main window's style sheet from, so on their own they draw with the operating system's theme. `GUI/window_theme.py` gives them the configured colours: `apply_window_theme(window, gui)` sets a `QPalette` (for check marks, arrows and anything a style sheet misses) and one style sheet covering labels, fields, combo boxes, buttons, tables, lists, headers, scroll bars, tooltips and the dialogs they open. It uses `window_*` for the window and its font, `entry_*` for fields and buttons, `list_*` for tables and lists, `list_channel_current_bg` for selections (with black or white text, whichever reads better), `scrollbar_bg` and `url_color`. Check boxes and radio buttons are drawn by the sheet (an outline in a mix of `window_fg` and `window_bg`, a `list_channel_current_bg` fill when checked, and the tick from `Resources/Icons/check_dark.png` or `check_light.png`, with an `@2x` copy of each), because on a dark window some styles, such as Ubuntu's, draw an empty box in almost the window colour. A missing or invalid colour falls back to the default. `RudeGui.set_gui_theme` ends with `apply_window_themes`, so saving in the settings window restyles windows that are already open. A new separate window should call `apply_window_theme` when it is made and, if it is kept in an attribute, be added to `RudeGui.THEMED_WINDOWS` so a theme change reaches it. The kept ones are `dcc_window`, `settings_window` and `user_info_window`. The nickname editor and the channel list editor are short-lived and have no `RudeGui` to ask, so they call `apply_window_theme(self, theme_from_settings())` and read the saved settings when they open. The `/list` window styles its own scroll bars and takes the rest from the main window, so it is left alone. The first-run window runs before `RudeGui` exists, so it reads the file with `theme_from_file`.

## System tray

`create_tray_icon` builds a `QSystemTrayIcon` with a Show and Quit menu.

- `tray_icon_image` gives it the installed theme icon `rudechat` when there is one (the `.deb` installs it), and otherwise the app icon at 16, 22, 24, 32, 48, 64 and 128 pixels. Linux tray hosts choose their own size, and some show a generic gear for an icon with a single size and no name.

- `send_to_tray` hides the main window and shows a notification ("Minimized to tray"). With no tray (`tray_available` is false) it minimises the window instead. It does nothing when `minimize_to_tray` is false.
- `restore_from_tray` shows, raises and activates the window.
- `trigger_desktop_notification` sends mentions, private messages and contacts coming online to `self.notifier`, a `DesktopNotifier` ([`desktop_notify.py`](../src/rudechat4/GUI/desktop_notify.py)). It skips the notification when `QApplication.activeWindow()` is not None, meaning the app is in focus. On Linux and the BSDs, `DesktopNotifier` talks to `org.freedesktop.Notifications` over QtDBus: each notification is transient, carries a default action, replaces the previous one from the same `(server, channel)`, and is closed with `CloseNotification` by a timer 500 ms after its timeout, so it goes even where the desktop ignores timeouts. `ActionInvoked` calls `open_conversation`, which shows the window, selects the server and clicks the channel. Where there is no service (macOS, Windows, or a Linux desktop without one), or a D-Bus call fails (one error line goes to `RudeChat4.log` and the service isn't used again), the notification is a `tray_icon.showMessage` balloon, and `messageClicked` also calls `open_conversation`. The D-Bus arguments are typed by hand (`QDBusArgument` for the unsigned id and the array of strings), because the service rejects the wrong type.
- `Window.closeEvent` calls `send_to_tray()` for a close-button click when `minimize_to_tray` is on, so the button hides the window instead of quitting. Any other close, and the button with `minimize_to_tray` off, runs `client_shutdown`.

## Config and secondary windows

- **`RudeConfigGui`** is a `QScrollArea` that builds a form from `label_map`. Each entry maps a config key to a label and a type (`color`, `string`, `int` and so on). `RudeConfigServer` extends it for servers.
- **`SettingsWindow`** (`GUI/settings_window.py`) is a `QTabWidget` of pages, each with Save and Revert buttons. `RudeGui.open_settings(tab)` opens it or brings it forward. `tab_changed` and `closeEvent` ask about unsaved changes through `leave`, and `ShutdownMixin.run_shutdown` calls `settle` before quitting. After a save, a `QTimer.singleShot(100, ...)` applies the settings.
- **`FirstRun`** shows the server config window before the main window is created. It calls `self.app.exec()` itself, so it runs a nested Qt event loop at startup.
- **`ChannelListWindow`** is a `QDialog` with a `QTreeWidget` of `/list` results. A `QTimer` fires every 100 ms to refill the tree while results arrive.

## Platform notes

- **macOS:** `__main__.py` imports `lookUpClass` from `objc` only when `platform.system() == "Darwin"`. The package that provides it, `pyobjc-core`, is in the dependency lists for macOS. `Window.show_mac_about_panel` uses it to show the native About panel. The menu bar uses `setNativeMenuBar(True)`. The app builds as a `.app` with py2app. Clicking the app's Dock icon brings back a window hidden in the tray: `Window.app_state_changed` is connected to `applicationStateChanged` on macOS only.
- **Windows and Linux:** the underline shortcut differs (Ctrl+U or Ctrl+N), and `ICON_FILE` in `global_variables.py` picks an `.ico` or `.png` by platform.
- **Window size:** `RudeGui.set_screen_size` starts the window at half the primary screen's width and height, falling back to 800 x 600.

## Pitfalls

- Keep references to top-level widgets you create (pop-outs, config windows, dialogs). Qt doesn't keep Python objects alive for you.
- Don't block inside a coroutine. The Qt event loop and the asyncio loop share one thread, so a blocking call freezes the whole UI.
- Don't touch widgets from `BatchDecoderWorker.run`. Emit a signal instead.
