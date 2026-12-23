# Development

How to run RudeChat from source, where it keeps its files, and how to check a change by hand. For packaging, see [build-and-release.md](build-and-release.md). For how the code fits together, see [architecture.md](architecture.md).

## Python version

- The project requires Python 3.13 or newer, set by `requires-python` in `pyproject.toml`, `python-version` in `build-installers.yml` and a check in `macBuild.sh`. The code itself uses `match` statements (3.10), and `Client/client_commands.py` has f-strings that reuse the same quote character and put a backslash inside the braces, for example `{formatted_message.strip("\n")}` in `cmd_mac`, which only 3.12 and later accept. The container jobs in the workflow (Fedora, Arch, Alpine) use the image's own Python and fail with a clear message if it is older than 3.13.
- `qt_update()` in `__main__()` drives asyncio from a 10 ms Qt timer. [architecture.md](architecture.md) explains why a blocking call in a coroutine freezes the window.

## Set up from source

Clone the repo and work from its root. The commands below make a virtual environment inside the checkout. Use any name you like, but don't commit it.

### macOS

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
PYTHONPATH=src python -m rudechat4
```

On macOS only, `__main__.py` runs `from objc import lookUpClass` at import time. `pip install -e .` installs `pyobjc-core` there, which provides `objc`.

### Linux

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
PYTHONPATH=src python -m rudechat4
```

The CI installs these Debian and Ubuntu packages before it builds: `libegl1`, `libxkbcommon-x11-0`, `libxcb-cursor0`, `libdbus-1-3` and `libasound2-dev`. The repo doesn't say which of them a source run needs. If Qt fails to load its `xcb` plugin, start with that list. Some features call external programs: `xdg-open` for `/logs`, `/macros` and similar, and `paplay` for custom notification sounds.

### Windows

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e .
$env:PYTHONPATH = "src"
python -m rudechat4
```

### Installing into the environment instead

`-e` installs the dependencies and links the package to `src`, so your edits take effect without reinstalling. `pip install .` is the README's install command, and it copies the code, so reinstall after each change.

## Run the app

Any of these start the same code:

- `PYTHONPATH=src python -m rudechat4`
- `PYTHONPATH=src python src/rudechat4` (the folder has a `__main__.py`, so Python runs it)
- `rudechat`, after a `pip install .`

### VS Code

[`.vscode/launch.json`](../.vscode/launch.json) has one configuration, named "Python Debugger: Current File". It uses `debugpy` to launch `${workspaceFolder}/src/rudechat4` with `PYTHONPATH` set to `${workspaceFolder}/src` and the integrated terminal as the console. The name says "Current File", but the program path is fixed, so it always launches the app. `.vscode/settings.json` sets four-space indentation and hides `build/` from search.

## Where files live

RudeChat keeps everything in `~/.config/rudechat`. `G_CONFIG_DIR` in [`global_variables.py`](../src/rudechat4/global_variables.py) builds that path from `os.path.expanduser("~")`, and the module creates the folder on import. On Windows the same code produces `C:\Users\<you>\.config\rudechat`. [data-files.md](data-files.md) lists every file.

The ones you need while developing:

| File or folder | Use |
| --- | --- |
| `RudeChat4.log` | Application log. `configure_logging()` in `Util/rude_logger.py` sends INFO and above to this file (DEBUG too when `log_on` or `turn_logging_on` is set) and DEBUG to the console. The file rolls over at 1 MB and keeps two older copies. |
| `settings.json` | All settings. A new one holds the defaults and a `libera` server. |
| `first_run.txt` | Holds `1` after the first-run window is done. |
| `Logs/` | Plain text chat logs, when `use_logging` is on. |

Things that trip people up:

- A new key in `DefaultConfig/` reaches an existing `settings.json` only through its fallback default. It isn't added to the file until it is saved.
- Delete the folder, or move it aside, to see the first-run flow again. Deleting only `first_run.txt` should also reopen the first-run window, since `FirstRun.load_first_run` treats a missing file as a first run. The window needs at least one server in the settings or it shows a warning.
- The `log_on` option of a server and the app setting `turn_logging_on` turn on extra debug logging inside the client and the GUI. Both default to off.
- Resources (macros, fortunes, splashes, sounds, icons) are read from the package folder (`G_SOURCE_DIR`), not from the config folder. In a source run that's `src/rudechat4/Resources`.

### Sensitive data

`settings.json` holds NickServ, SASL and ZNC passwords in plain text. Logs, saved history, WHOIS files and `RudeChat4.log` contain nicknames, hostmasks and message text from other people, which counts as personal data. Don't commit the config folder, and don't paste its contents into issues. For the smoke test below, use a throwaway nickname and a test channel you control, and redact anything you share.

A message to a services bot or a ZNC module is not written to the debug log, the history or the chat log, because a password is typed there. `hide_secrets` decides that: the targets are `NickServ`, `ChanServ`, `AuthServ`, `UserServ`, `SaslServ`, `HostServ`, `MemoServ`, `BotServ`, `OperServ`, `GroupServ`, `NS`, `CS`, `Q`, `X`, any `*module`, and any `nick@server` target such as `Q@CServe.quakenet.org`. A direct message to a person whose nickname is `Q` or `X` is hidden too. To cover another network's bot, add its nickname to `_SERVICE_NICKS` in `Client/client_sending.py`. Such a line is also kept out of the saved history and the chat log, and the echo of it that comes back with `echo-message` is masked in the debug log (`hide_received`).

The config folder is created with mode `0700` and an existing one is tightened when the app starts. Chat logs, the history file, WHOIS records and the list files are created `0600`. Received text has its line-breaking characters (a bare CR, U+2028, U+2029, U+FDD0, U+FDD1) turned into spaces and its bidirectional overrides removed before it is drawn, so one message can't look like several (`neutralise` in `Util/rude_formatter.py`). Text that comes from the network is shown as plain text in the channel label and the User Data window, and desktop notifications have their markup escaped.

## Automated tests

`tests/` holds `unittest` tests. Run them from the repository root:

```bash
PYTHONPATH=src python -m unittest discover -b tests
```

`-b` prints a test's output only when that test fails.

GitHub runs the same tests on Linux, macOS and Windows for every push and pull request ([`tests.yml`](../.github/workflows/tests.yml)).

`test_sasl.py` covers the SASL module, including the RFC 5802 and RFC 7677 SCRAM examples. `test_sasl_client.py` drives the client's SASL handlers with scripted server lines and a small server-side SCRAM, with no network. It needs PyQt6 installed and skips itself if it can't import the client. `test_ircutil.py` covers the text helpers, and `test_capabilities.py` drives the `CAP`, `353`, `CHGHOST`, `SETNAME` and `005` handlers with scripted lines. `test_unhandled_lines.py` covers `prtcl_unhandled` and the `331` handler. Nothing else in the project has tests yet.

## Manual smoke test

Run it after a change that touches the area. Each item names the code that handles it so you know where to look when it fails. Check `RudeChat4.log` after every run.

**Startup and config**

- [ ] With an empty `~/.config/rudechat` (move the real one aside), the app writes `settings.json` with a `libera` server and shows the first-run server window. Applying it starts the client. (`config_store.initialise`, `FirstRun`)
- [ ] With the files of 4.2 in the folder, the settings carry over and the old files move to `old_config/`. (`config_store.initialise`)
- [ ] On the next launch the first-run window doesn't reappear. (`first_run.txt`)
- [ ] The main window shows the splash art, and each server's `<server>: Connected` line is added under it as that server connects, whichever server is selected. Nothing is cleared until you pick a server or a channel. The server's own text, including the MOTD, is in its tab. (`show_startup_screen`, `announce_connected`)
- [ ] With two servers, both connect, and the server combo box switches between them. (`initialize_clients`, `on_server_change`)
- [ ] A server with a bad address reports an error in the console or log and doesn't block the next server.

**Channels and messages**

- [ ] `/join #channel` adds the channel to the list and fills the user list. Channel and user counts in the labels update.
- [ ] Type a message. It appears with your nickname (and timestamp when `use_time_stamp` is on) and shows on a second client.
- [ ] A message over about 420 characters splits into chunks. (`handle_user_input`)
- [ ] Switching channels loads the saved history in order. (`load_channel_messages`)
- [ ] A line that contains your nickname marks the channel as mentioned, and plays a beep if `use_beep_noise` is on. `/mentions` lists it, and `/mentions clear` empties it.
- [ ] With the window minimised or hidden, a mention and a private message (one that doesn't say your nickname) each show a desktop notification. It disappears by itself after a few seconds and is not left in the notification list. Further messages from the same person or channel replace it. Clicking it shows the window on that server and channel. Check on GNOME (Ubuntu), KDE and on a desktop with no tray icon. With `notify_private_messages` off a private message makes no sound or notification.
- [ ] URLs in chat are clickable and open in the browser.
- [ ] `/part #channel` removes the channel.
- [ ] `/query nick` opens a DM, and `/cq nick` closes it.
- [ ] `/me waves` sends an action.

**Input box**

- [ ] Tab completes a nickname from the user list, with the `tab_complete_terminator` after it at the start of a line.
- [ ] With several matches (`al` with alice, alan, Albert), each Tab shows the next one and Shift+Tab the previous. Typing or moving the cursor starts over.
- [ ] Tab completes people who spoke last in the channel first.
- [ ] `/split #channel` shows it in a pane beside the main chat with its own entry box. Typing in the pane sends to that channel. Close, or `/unsplit`, puts it back in the list.
- [ ] A private message plays the Private Message Sound File, and a mention the Mention Sound File.
- [ ] `/part #channel` removes it from Auto-Join Channels. `/join #channel` adds it.
- [ ] Tab on `/jo` should complete to `/join `. (`COMMAND_LIST` in `Components/rude_input_filters.py`)
- [ ] Up and Down arrows walk the last ten entries. (`ArrowKeyEventFilter`)
- [ ] The formatting shortcuts (Ctrl+B, Ctrl+I, Ctrl+S, Ctrl+/ and Ctrl+N or Ctrl+U) wrap selected text, and a coloured message renders in the chat view.

**Commands**

- [ ] `/help` opens the `!HELP!` pseudo-channel with the full command list.
- [ ] `/mac` lists macros. `/mac shrug` sends one. Chat > Reload Macros picks up a new file.
- [ ] `/fortune`, `/fortune dadjoke`, `/cowsay hello` and `/mock hello world` each send output to the channel.
- [ ] `/away reason`, then `/back`. The away state shows in the user list.
- [ ] `/ignore nick` and `/unignore nick`.
- [ ] `/whois nick`, `/who mask`, `/names`, `/topic`, `/banlist`.
- [ ] `/list` opens the channel list window.
- [ ] `/logs`, `/macros`, `/fortunes`, `/swhois` and `/sounds` open the matching folder in the file manager.
- [ ] `/disconnect`, then `/connect <server_name>`.
- [ ] `/quote PING test` shows a raw reply.

**Windows and menus**

- [ ] Pop out a channel from the channel list's context menu. Send a message from the pop-out. `/sw #channel` brings it back. Slash commands in pop-outs behave differently. See [extending.md](extending.md).
- [ ] Config > Edit GUI (Ctrl+W) changes a colour. Save updates the main window without a restart.
- [ ] Config > Edit Servers (Ctrl+E) changes a setting. Save reloads it. Add Server shows an empty form; saving it with a required field empty is refused, and a filled-in server connects automatically. Changing Server Name asks Rename or Add a Copy, and a rename keeps the history. Delete Server asks, then disconnects and removes it.
- [ ] Colors > Color Selector opens, and Save Colors and Reset Colors work.
- [ ] With an unsaved change, switching tabs, switching servers, closing the settings window and quitting each ask to Save, Discard or Cancel.
- [ ] Chat > Clear Chat clears the view and the saved messages for the channel.
- [ ] Ctrl+] and Ctrl+[ (and PgUp and PgDown) cycle channels. Ctrl+Shift+\ cycles servers.
- [ ] Config > Edit GUI > Shortcuts: change a key, press Save, and the new key works with no restart and the old one stops. Setting two actions to one key is refused. Reset Shortcuts to Defaults restores the table.

**Tray and exit**

- [ ] With `minimize_to_tray` on, closing the window hides it. The tray icon's Show restores it, and Quit exits.
- [ ] With `minimize_to_tray` off, closing the window shows the shutdown window, exits, and updates the channel history file (`channel_messages_<server>.json`).
- [ ] With `minimize_to_tray` on, Cmd+Q (macOS) or Dock > Quit exits the app instead of hiding the window. On a desktop with no tray, the close button minimises the window.
- [ ] The app exits without a traceback in the console.

**Platform extras**

- [ ] macOS: the App > About menu opens the native About panel.
- [ ] ZNC: with a Client ID set, `/znc ListClients` shows that identifier for this connection.
- [ ] ZNC with the tree on: a network ZNC has disconnected from IRC is labelled (ZNC: not on IRC), and a detached channel appears dimmed. Clicking it attaches it. The poll answers don't appear in the `*status` tab.
- [ ] `/znc connectall` connects every server on the account. On a ZNC without ZNC Connection ticked, a hint appears once and `/znc on` ticks it.
- [ ] A TLS server with a self-signed certificate: connecting asks whether to trust it and shows the fingerprint. Trust saves it under Trusted Certificate and connects. The next connect asks nothing. Declining says nothing was saved. Changing one digit of the saved fingerprint stops the connection and shows both fingerprints.
- [ ] Linux with `custom_sounds` on: the built-in sound plays, and so does a WAV chosen in Custom Sound File.
- [ ] Windows: a mention produces a short beep, and with `custom_sounds` on a chosen WAV plays.

## Branches and history

The output below comes from `git branch -a` and `git log --oneline -15`, run at `174a20e`.

Branches:

| Branch | Where | Notes |
| --- | --- | --- |
| `RudeChat4.2` | local and `origin` | Current branch. Where this work happens. |
| `RudeChat4` | local and `origin` | `origin/HEAD` points here, so it's the remote's default. Local and remote are both at `5eb1535` ("ver change"), which is also what tag `v4.2.0` points to. |
| `RudeChat3` | `origin` only | The previous major version. |
| `old-main` | `origin` only | An early upload. |
| `feat_revampedconfigs` | `origin` only | Its last commit message is "trade ini for json, make config load into the gui." |
| `copilot/fix-build-fedora-rpm` | `origin` only | Merged into `RudeChat4.2` as pull request #13. |
| `copilot/fix-build-musl-alpine-job` | `origin` only | Merged into `RudeChat4.2` as pull request #14. |

The other tags are `v4.0.0`, `v4.1.0`, `v4.1.1`, and four older ones for version 3 (`RudeChat3.0.4-Linux`, `RudeChat3Win304`, `RudeChat3Win314`, `RudeChat_MacOS-rev34`).
