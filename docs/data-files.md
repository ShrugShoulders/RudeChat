# Data files

RudeChat keeps its files in `~/.config/rudechat` (`G_CONFIG_DIR` in [`global_variables.py`](../src/rudechat4/global_variables.py)). At start-up `config_store.initialise` creates `settings.json` there if it is missing.

| File or folder | Written by | Contents |
| --- | --- | --- |
| `settings.json` | The settings window, `RudeGui` | All settings: the app settings, every server and the nickname colours. See [configuration.md](configuration.md#the-settings-file). Readable only by the owner where the system allows it. |
| `settings.json.bak` | `config_store` | The settings as they were before the last change to them |
| `old_config/` | `config_store` | The `gui_config.ini`, `.rudeserver` and nickname colour files of an earlier version, after they were converted |
| `themes/*.json` | The Appearance tab | Your own colour themes, one per file. See [configuration.md](configuration.md) |
| `layouts/*.json` | The Appearance tab | Your own window layouts, one per file. See [configuration.md](configuration.md) |
| `first_run.txt` | `FirstRun` | `1` once first-run setup is done |
| `rudechat.lock` | `single_instance` | The lock that keeps a second copy from running. It names the process that holds it, so one left behind by a crash is taken over at the next start. |
| `rudechat.port` | `single_instance` | The port of a loopback socket the running copy listens on, and a random token a second launch must send before the first shows its window. Readable only by the owner, replaced at every start, removed on a normal exit |
| `channel_messages_<server>.json` | `save_channel_messages` | Saved channel history for one server, loaded on startup |
| `<server>_away_users.json` | `save_away_users_to_file` | Users known to be away on one server |
| `<server_name>_open_dms.txt` | `save_dm_list` | DMs open on one server, restored on startup |
| `<server_name>_playback.txt` | `save_channel_messages` | Time of the newest line received, for ZNC playback |
| `<server_name>_chathistory.json` | `save_history_floors` (renamed with the server, like the other per-server files) | Time of the newest line seen in each tab, so the next join asks the server for `CHATHISTORY AFTER` that time |
| `sts.json` | `StsStore` | Strict transport security policies: the host, the TLS port and when the policy ends. Readable only by the owner |
| `ignore_list.txt` | `save_ignore_list` | Ignored nicknames or hostmasks, shared across servers |
| `friend_list.txt` | `RudeFriends` | One friend per line, shared across servers |
| `channel_list.txt` | Channel list handler | Cached result of the last `/list` |
| `Logs/irc_log_<server>.<channel>.txt` | `log_message`, `log_event` | Plain text chat logs, when `use_logging` is on. Your own join, part and quit are written as `[date time] --> nick has joined channel #chan`, `... has parted from channel #chan: reason` and `... has quit: reason` (a quit is written to every channel you were in). Characters other than letters, digits, brackets, braces, `-`, `^`, backtick and `_` are written as `%` plus the hex code, so `#general` is `%23general` and `#a.b` and `#a_b` get different files. Logs named the old way (`irc_log_<server>_<channel>.txt`) are not renamed or read. [`Util/rude_log_writer.py`](../src/rudechat4/Util/rude_log_writer.py) writes them from a background thread, in batches |
| `whois/` | `save_whois_to_file` | Saved WHOIS results |
| `RudeChat4.log`, `RudeChat4.log.1`, `RudeChat4.log.2` | `configure_logging` | Application log at INFO. Rolls over at 1 MB, keeps two older files, readable only by the owner where the system allows it. DEBUG lines appear when `log_on` or `turn_logging_on` is set. |

## Sensitive data

- `settings.json`, `settings.json.bak` and the files in `old_config/` can hold NickServ, SASL, server, proxy and ZNC passwords in plain text. Keep the folder private to your user account and don't commit it or attach it to bug reports. The upload confirmation warns when the chosen file is in this folder.
- Chat logs, saved history, WHOIS results and the log file can contain nicknames, hostmasks and message content from other people. Treat them as personal data before sharing them, and redact or use synthetic data in any bug report, screenshot or demo.
