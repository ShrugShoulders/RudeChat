# Module reference

Paths are relative to `src/rudechat4`. "Docstrings" shows how many classes and functions had a docstring on 2026-11-21, before any inline documentation work. Update the column as modules are documented.

## Top level

| Module | Purpose | Docstrings |
| --- | --- | --- |
| `__main__.py` | Entry point. Defines `Window` (menu bar, close handling) and `__main__()` (startup, Qt and asyncio bridge). Installed as the `rudechat` command. | 3 / 9 |
| `rude_gui.py` | `RudeGui`, the main widget. Sets up the window; its methods are in the `GUI/gui_*.py` mixins. | 0 / 1 |
| `GUI/gui_display.py` | The chat view. Lines are decoded off the GUI thread and then appended here. | |
| `GUI/gui_entry.py` | The message box: sending, recalling earlier lines and uploads. | |
| `GUI/gui_layout.py` | Building the main window: its size, widgets and keyboard shortcuts. | |
| `GUI/gui_navigation.py` | Choosing the server and channel that are shown. | |
| `GUI/gui_nick_colors.py` | Nickname colours and the file that keeps them. | |
| `GUI/gui_servers.py` | Loading the servers, and starting and finding their clients. | |
| `GUI/gui_settings.py` | Reading the app settings and applying changes to the running window. | |
| `GUI/gui_shutdown.py` | Leaving the servers and closing down. | |
| `GUI/gui_theme.py` | Colours and fonts for the main window and the windows it opens. | |
| `GUI/gui_tray.py` | The system tray icon, `trigger_desktop_notification` and `open_conversation`. | |
| `GUI/gui_users.py` | The user list, the labels around it and who is away. | |
| `GUI/gui_windows.py` | The other windows: pop-outs, DCC, settings, colours, channel list and user info. | |
| `rude_client.py` | `RudeChatClient`, one IRC connection, put together from the mixins in `Client/client_*.py`. See [architecture.md](architecture.md#the-irc-client). | 52 / 209 |
| `global_variables.py` | `G_SOURCE_DIR`, `G_CONFIG_DIR`, IRC format and colour tables, ANSI to IRC colour maps. | none (constants) |

## Client/

Logic that belongs to an IRC connection but isn't protocol handling.

| Module | Purpose | Docstrings |
| --- | --- | --- |
| `init_clients.py` | `initialize_clients(app)` starts one client per server in the settings. | 0 / 1 |
| `rude_auto_away.py` | `AutoAway` tracks the last message time and reports when the `auto_away_minutes` threshold passes. | 0 / 7 |
| `rude_friends.py` | `RudeFriends` loads and saves `friend_list.txt` and tracks which friends are online. | 6 / 8 |
| `rude_pronouns.py` | `replace_pronouns(text, channel=None)` rewrites gendered pronouns to neutral wording. Used when `replace_pronouns` is on. | 0 / 7 |
| `rude_sasl.py` | SASL mechanisms (PLAIN, EXTERNAL, ECDSA-NIST256P-CHALLENGE, SCRAM-SHA-1/256/512) and the ECDSA key helpers, `AUTHENTICATE` chunking, SASLprep and mechanism choice. No socket or GUI code. | 11 / 26 |
| `rude_ircutil.py` | Case folding by `CASEMAPPING`, `353` entry parsing (multi-prefix, userhost-in-names), `server-time` parsing, `STATUSMSG` stripping, text for list timestamps and standard replies, formatting removal, history search and list chunking, line splitting for the receive loops (`split_line`, `drop_runaway`) and `has_params`, which a handler calls before it reads `tokens.params[n]`. No socket or GUI code. | 11 / 11 |
| `rude_mock.py` | `RudeMock.generate_mock()` returns text in alternating case. Backs `/mock`. | 0 / 3 |
| `rude_dcc.py` | `DccManager`, the DCC sockets: receiving, sending, resuming and chatting, with `Transfer` records. It knows nothing of the GUI or IRC. See [dcc.md](dcc.md). | 0 / 3 |
| `rude_dcc_client.py` | `DccClientMixin`, added to `RudeChatClient`: the `/dcc` command, the `=nick` chat tabs and the link to `DccManager`. | 0 / 2 |

## Components/

Small Qt widget subclasses used by `RudeGui`.

| Module | Class | Docstrings |
| --- | --- | --- |
| `rude_server_tree.py` | The tree of every server and its channels, mirroring the hidden list and drop-down. |
| `rude_channel_list_widget.py` | `RudeChannelListWidget` | 3 / 5 |
| `rude_user_list_widget.py` | `RudeUserListWidget`, used by the main window and the pop-outs | 3 / 9 |
| `rude_input_filters.py` | `TabEventFilter`, `ArrowKeyEventFilter` and `COMMAND_LIST`, shared by the main window and the pop-outs | 2 / 7 |
| `rude_server_selector.py` | `RudeServerSelector`, the server drop-down. Emits `reselected` when the user picks the entry that is already selected, so the main window reloads that server's page. | 1 / 5 |
| `rude_splitter.py` | `RudeSplitter`, the draggable dividers in the main window, which keep the chosen sizes when the window is resized. |
| `rude_text_browser.py` | `RudeTextBrowser`, the chat view | 1 / 11 |
| `rude_topic_label.py` | `RudeTopicLabel`, the topic label in the main window and pop-outs. `topic_to_html` strips IRC colour codes, escapes the text, links http, https, ftp and ftps addresses and links channel names. A click on a channel emits `channelClicked`. The text can be selected, and a click on a link calls `webbrowser.open`. | 2 / 2 |
| `rude_message_entry.py` | `RudeMessageEntry`, the input box | 0 / 6 |
| `rude_emoji_suggest.py` | `RudeEmojiSuggest`, the list of emoji names shown while typing `:name` | |
| `rude_format_bar.py` | `RudeFormatBar`, the row of formatting buttons under an entry | |
| `rude_color_picker.py` | `RudeColorPicker`, the popup grid of the 99 IRC colours with recent picks | |
| `rude_format_preview.py` | `RudeFormatPreview`, a highlighter that shows codes' effect in the entry while typing | |
| `rude_font_picker.py` | `RudeFontPicker`, the font button in the settings window, which opens `QFontDialog` and sets the family, size and style | |
| `rude_color_option.py` | `RudeColorOption`, a label with a colour picker (`pickColor`) | 0 / 5 |

## GUI/

Dialogs and secondary windows.

| Module | Purpose | Docstrings |
| --- | --- | --- |
| `rude_popout.py` | `RudePopout` and helpers for channel and DM pop-out windows | 4 / 49 |
| `rude_config_gui.py` | `RudeConfigGui`, base class for the config editors | 0 / 7 |
| `rude_config_server.py` | `RudeConfigServer`, the server editor. Extends `RudeConfigGui`. | 0 / 4 |
| `settings_window.py` | `SettingsWindow`, the tabbed window that holds all the settings | - |
| `rude_first_run.py` | `FirstRun`, first-launch detection and the setup window | 0 / 10 |
| `desktop_notify.py` | `DesktopNotifier`: desktop notifications over D-Bus on Linux (transient, replacing, self-closing, clickable), with the tray balloon as the fallback | 1 / 6 |
| `window_theme.py` | `apply_window_theme`: the configured colours and font for the DCC and settings windows | 0 / 0 |
| `dcc_window.py` | `DccWindow`, the table of every transfer and chat on every server, with Accept, Decline and Cancel | 0 / 1 |
| `rude_colours.py` | `RudeColours`, the nickname colour list on the settings window | 0 / 12 |
| `rude_shutdown.py` | `RudeShutdown`, a small window that shows a random goodbye message while the app closes | 0 / 5 |
| `channel_expand.py` | `ChannelExp`, a window with a channel name input | 0 / 7 |
| `list_window.py` | `ChannelListWindow`, results of `/list` | 0 / 10 |
| `nick_editor.py` | `NickEditor`, add or edit one nickname and colour entry. Takes a callback for the result. | 0 / 5 |
| `user_data_display.py` | `RudeUserData`, the user info form (Qt Designer style `setupUi`) | 2 / 6 |

## Util/

| Module | Purpose | Docstrings |
| --- | --- | --- |
| `rude_logger.py` | `configure_logging()` sets up console logging at DEBUG and rotating file logging at INFO, once. `enable_debug_logging()` lowers the file to DEBUG. Log file is `RudeChat4.log` in the config folder. | 0 / 1 |
| `digits.py` | `is_digits`: true only for the ASCII digits 0 to 9. Use it, not `str.isdigit`, before `int()` on text from a server or a user, since `isdigit` also accepts `²` and other digits that `int()` refuses. | - |
| `nick_cleaner.py` | `is_valid_nickname` and `clean_nicknames` filter out nicknames IRC wouldn't accept. | 0 / 2 |
| `config_store.py` | The one place `settings.json` is read and written, and where the files of earlier versions are converted. | - |
| `config_values.py` | `checked_color`, `checked_font_size` and `checked_font_style` check colours, font sizes and font styles from the app settings and fall back to the default with a logged warning. | 2 / 2 |
| `shortcuts.py` | The shortcut actions and their defaults. `read_shortcuts` reads the `[Shortcuts]` section of the app settings, and `problem_with`, `conflicts` and `problems_in` check keys for the editor. `help_lines` builds the Key Bindings part of `/help` from the keys in use. | 7 / 7 |
| `error_hook.py` | `install` sets `sys.excepthook` and `threading.excepthook` to log what nothing caught. PyQt6 aborts the process when an exception escapes a slot and the hook is still Python's own. | 3 / 3 |
| `single_instance.py` | `SingleInstance`: a `QLockFile` in the settings folder so only one copy runs, and a loopback socket (standard library only, no `QtNetwork`, whose PyInstaller hook needs the Kerberos library) so a second launch asks the first to show its window (`activated`). The port and a token are in `rudechat.port`. A lock whose process has died is stale and is taken over. `acquire` returns `STARTED`, `HANDED_OFF` or `BLOCKED`. | 10 / 10 |
| `exit_guard.py` | `start` runs when the Qt loop has ended. If Python hasn't exited 5 seconds later (a non-daemon thread is stuck in a connect, a DNS lookup or a sound player) it logs the threads that are holding it and ends the process with `os._exit`. `blocking_threads` lists them. | 4 / 4 |
| `event_loop.py` | `current_loop` returns the running loop, else the loop set for the thread, else makes and sets one. Python 3.14 no longer creates a loop on demand, so nothing calls `get_event_loop()` directly. | 1 / 1 |
| `dcc.py` | DCC without sockets: `parse_offer` reads an offer, `safe_filename` and `address_problem` decide what is acceptable, and `DccSettings` reads the `[DCC]` section. See [dcc.md](dcc.md). | 0 / 14 |
| `format_codes.py` | Colour and format codes without Qt: wrap, insert, strip, `scan` (what a line of codes looks like, for the preview) and `shorthand_to_codes`. | 
| `emoji_filter.py` | Smileys and `:alias:` names to emoji (`convert`) and `suggest` for the name being typed. | 
| `preset_files.py` | `PresetStore`: built-in and user presets (themes, layouts), one JSON file each for the user's own. |
| `layouts.py` | The built-in window layouts and what a layout file may hold. |
| `themes.py` | The built-in colour themes (`THEMES`, `matching_theme`) and `readable_colour`, which darkens a colour for a light background. |
| `fonts.py` | Loads the bundled Hack font, checks that a chosen font is installed (`usable_family`, `font_problem`), and builds the font lists (`css_family`, `family_list`, `mono_font`) that end in a monospace face. |
| `send_limiter.py` | `SendLimiter`, a token bucket that paces the lines the user types (burst 4, then one a second), with cancel and a slowdown after a `263` reply. | 0 / 1 |
| `background.py` | `spawn` starts a coroutine as a task, keeps it until it ends and logs any exception it raises, so fire-and-forget work cannot fail silently. | 0 / 1 |
| `upload_check.py` | The text of the upload confirmation (`upload_question`) and `looks_secret`, which flags file names that usually hold keys or passwords. | 0 / 3 |
| `proxy.py` | `connect_through_proxy` opens a tunnel through a SOCKS5 or HTTP CONNECT proxy and returns the socket. The proxy resolves the server name. `check_proxy_settings` validates the options. | 4 / 7 |
| `server_defaults.py` | `default_server_options`, `server_default` and `layered_server_config` read `DefaultConfig/libera.rudeserver`, the single source of server defaults. | 3 / 3 |
| `rude_formatter.py` | `RudeFormatter` decodes IRC and ANSI text into Qt format runs, caches the formats and marks URLs and channel names as links (`find_channels`, `JOIN_PREFIX`). `escape_color_codes` and the `IRC_COLORS` table live here. Used by the main window, the pop-outs and the client. | 3 / 5 |
| `rude_log_writer.py` | `write_line`, `log_file_path` and `flush_and_stop`: a background thread that appends chat log lines in batches. | 3 / 4 |

## Non-code resources

- `DefaultConfig/` holds the default app settings (`gui_config.ini`) and server settings (`libera.rudeserver`).
- `Resources/Macros` has ASCII art for `/mac`. `Fortunes` feeds `/fortune` and `/cowsay`. `Splashes` has the startup art. `Icons` and `Sounds` hold app icons and the notification sound.

## Outside the package

| File | Purpose |
| --- | --- |
| `setup.py`, `pyproject.toml`, `RudeChat.spec`, `macBuild.sh` | Packaging and build scripts (setuptools, PyInstaller, py2app) |
| `.github/workflows/build-installers.yml` | CI that builds the installers |

## Documentation priority

Suggested order for adding inline docs: `Util/`, `Client/`, `Components/`, `GUI/` (which now holds what was `rude_gui.py`). `rude_popout.py` is large, so work through them in sections (connection, receive loop, commands, display).
