# Slash commands

Type these in the input box. `command_parser` in [`Client/client_input.py`](../src/rudechat4/Client/client_input.py) handles them. The names below come from its `match` statement; the in-app `/help` output is the authority on arguments.

Anything that doesn't start with `/` is sent as a message to the current channel or DM.

## Channels

| Command | Purpose |
| --- | --- |
| `/join <channel> [key]` | Join a channel and request its user list. When the server lets you in, the channel is shown, unless you have moved to another server by then. A join that an invite triggers, or a start-up auto-join, doesn't take the view. The key is remembered for a rejoin after a kick, and forgotten if the server refuses it (`475`). |
| `/part <channel> [reason]` | Leave a channel. The name can be in any capitals. When you are not connected, the channel is only closed here and nothing is sent. Its topic, mentions and WHO mark are dropped, and the chat history stays. The channel is also taken out of `auto_join_channels` in the settings, so it isn't joined again at the next connect. A ZNC connection keeps its own list. |
| `/detach <channel>` | Detach from a channel |
| `/list` | Send `LIST` and open the channel list window |
| `/sw <channel>` | Return a popped-out channel to the main window. It reports an error if you aren't in the channel or it isn't popped out |
| `/names` | Refresh the user list for the current channel |
| `/topic [new topic]` | Request the topic for the current channel, or set it when you give text |
| `/mode [target] [+\|-]<flags> [parameters...]` | Set modes, for example `/mode #channel +o nickname` or `/mode +ov alice bob` (the channel on screen). With no flags, `/mode #channel` or `/mode` shows the current modes. A mode that needs a parameter and gets none is refused with a message, except list modes such as `+b`, which list the entries. |
| `/banlist` | Show the ban list for the channel |
| `/invitelist [channel]` | Show the invite exception list (`+I`). The channel defaults to the current one. |
| `/exceptlist [channel]` | Show the ban exception list (`+e`) |
| `/quietlist [channel]` | Show the quiet list (`+q`). Servers that use `q` for channel owners don't have this list. |
| `/kick <user> <channel> [message]` | Kick a user |
| `/op`, `/deop`, `/voice`, `/devoice [channel] <nick> [nick...]` | Give or take channel operator (`o`) or voice (`v`). Several nicknames go out in one `MODE` line, split at the server's `MODES` limit (3 when it doesn't say). |
| `/ban`, `/unban [channel] <nick or mask> [...]` | Set or remove bans. A nickname becomes `*!*@host` when its host is known from WHO, names, joins or messages, and `nick!*@*` when it isn't (the client says so). A mask is used as given, and `user@host` becomes `*!user@host`. |
| `/kickban <nick> [channel] [reason]` | Ban the user's host, then kick them |
| `/knock <channel> [message]` | Ask to be invited to an invite-only channel. The `710` to `714` replies show in the chat. |
| `/scrollback [count]` | Load older lines for this tab from the server, before the oldest one shown. Needs `chathistory`, `batch` and `server-time`. |
| `/chathistory <latest\|before\|after\|around\|between\|targets> ...` | The server's `CHATHISTORY`, for this tab. A reference is `msgid=<id>`, `timestamp=<time>` or a time such as `2026-12-19T12:00:00Z`. `latest`, `before` and `after` are shown and saved. `around` and `between` are shown only. `targets <from> <to>` fetches the latest lines of every private chat active in that time. |
| `/reply <text>` | Send text as a reply to the last message from someone else in this tab. With no text, drop a reply started from the right-click menu. |
| `/react <emoji> [nick]` | React to the last message in this tab, or the last one from `nick`. `/unreact` takes it back. |
| `/delete [reason]` | Delete your last message in this tab. Needs a server with `draft/message-redaction` and `echo-message`. |
| `/deletefrom <nick> [reason]` | Delete the last message from `nick`, where the server lets you (channel operators). |
| `/search [-a] <text>` | Search the saved history of the channel, or of every channel on the server with `-a`. It ignores case and formatting, and keeps the newest 50 matches. Results go to a `!SEARCH!` tab in the channel list, like `!HELP!`, and each new search is added below the last. The chat you typed in gets a one line summary. Close the tab with "Close Info" in its right-click menu. The tab is not saved when you quit. |
| `/invite <user> <channel>` | Invite a user to a channel |
| `/clear` | Clear the chat window and remove the saved messages for the current channel |

## Messaging

| Command | Purpose |
| --- | --- |
| `/msg <nickname> [message]` | Send a private message. A long text is sent as several lines, as typed text is |
| `/query <nickname> [message]` | Open a DM with a user, and send the message if you give one. If they change nickname, the chat, its open window or pane and its history follow them. The server only reports the change when you share a channel with them or it is watching their nickname. |
| `/cq <nickname>` | Close a DM with a user |
| `/me <action text>` | Send an action to the current channel or private chat. In a pop-out it goes to the pop-out's channel. In a `!HELP!`, `!SEARCH!`, `!WHOIS!` or `!MENTIONS!` tab it is refused with a message, as is typed text and `/mac`. |
| `/notice <target> [message]` | Send a notice to a user or channel. A long text is sent as several lines |
| `/ctcp <nickname> <command>` | Send a CTCP request |
| `/dcc send <nick> <file>` | Offer a file straight to a user. They must accept it. See [dcc.md](dcc.md) |
| `/dcc chat <nick>` | Invite a user to a DCC chat in a `=nick` tab. If they invited you first, this accepts it |
| `/dcc list` | Show every transfer and the offers waiting for you (`/dcc` alone does the same) |
| `/dcc accept [number]`, `/dcc reject [number]` | Answer an offer. The number can be left out when only one is waiting |
| `/dcc accept all [nick]` | Accept every waiting file offer, or just those from `nick`. With `dcc_max_transfers` set, downloads beyond it queue and start as others finish; by default they all start at once |
| `/dcc auto [nick]`, `/dcc auto <nick> off` | Accept every file `nick` offers from now until you quit. With no nick, list who is set. Not saved |
| `/dcc cancel <number>`, `/dcc close <nick>` | Stop a transfer, or end a chat |
| `/dcc clear`, `/dcc folder`, `/dcc window` | Remove finished transfers, show the download folder, open the transfers window |
| `/broadcast #a,#b <message>` | Send a message to every listed channel. A long text is sent as several lines to each |
| `/mentions` | List mentions of your nickname. `/mentions clear` empties the list |
| `/ignore`, `/unignore` | Add or remove a user from the ignore list, by nickname (their hostmask is looked up) or by a `nick!user@host` mask. Their messages leave the chat, and come back in the order they arrived when you unignore them, including those sent meanwhile. Ignored messages are not logged, highlighted or notified. Lines saved by an earlier version don't record who sent them. Those are matched by the nickname they show and the address last seen for it, so a mask with a host can't hide them if that person has not been seen since RudeChat started. |

## Users and status

| Command | Purpose |
| --- | --- |
| `/whois <nickname>` | Show information about a user |
| `/who [channel or mask]` | List users in a channel or matching a mask |
| `/nick <new nickname>` | Send `NICK`. Your nickname changes when the server's `NICK` message comes back, so a rejected nick (in use, erroneous, too fast, and so on) leaves the old one |
| `/away [message]`, `/back` | Set or clear away status |
| `/watch +nick`, `/watch -nick` | Add or remove a nickname from the watch list. Nicknames match the way the server matches them, so `Bob` and `bob` are the same friend. On a server with `MONITOR`, you are told when a friend comes online or goes offline, even with no channel in common |
| `/time` | Send `TIME` to the server |
| `/ping [user]` | Ping the selected server, or a user if you give one |

## Servers

| Command | Purpose |
| --- | --- |
| `/connect <server_name>` | Connect to a configured server |
| `/reconnect [server]` | Disconnect and connect again, reading the server's settings file afresh, so address, port, SSL, certificate, proxy and login changes apply. Without a name, the current server. |
| `/disconnect <server_name>` | Disconnect from one server. Without a name it prints "Please Enter a Server Name". |
| `/quit [message]` | Close the connection and the client, with an optional quit message |
| `/motd [server]`, `/admin [server]`, `/info [server]`, `/version [server]` | Ask the server for its message of the day, admin details, info or version |
| `/lusers` | Ask for user and server counts |
| `/stats <letter> [server]` | Ask for statistics, for example `/stats u` for the uptime. Which letters work depends on the server. |
| `/cancel` | Drop the lines still waiting to be sent, such as the rest of a large paste. See [Send pacing](configuration.md#send-pacing). |
| `/caps [name]` | Show which IRCv3 capabilities the server offers, which are enabled, and which were asked for but not answered. `/caps echo-message` says where one stands: enabled, waiting, offered, or not offered. |
| `/saslkey [new <file>]` | Show the line that registers your SASL ECDSA key with services (`/msg NickServ SET PUBKEY ...`), or make a new key file. See [configuration.md](configuration.md#ecdsa-nist256p-challenge). |
| `/oper <name> <password>` | Log in as an IRC operator. The password is not shown, is hidden in the debug log, and the line is kept out of the up-arrow history. |
| `/quote <IRC command>` | Send a raw IRC line, for example `/quote MODE #chan +m` |
| `/<anything else>` | A word RudeChat doesn't know, such as `/cs help` or `/ns info`, is sent to the server as typed. Networks with services aliases answer it, and others reply `Unknown command`. Something that isn't a plain word, such as `/usr/bin`, is not sent, and RudeChat says so. |

## Fun and utilities

| Command | Purpose |
| --- | --- |
| `/mac` | Send an ASCII art macro from `Resources/Macros`. Blank lines of art are skipped |
| `/cowsay` | Send text in a cow speech bubble |
| `/fortune [list]` | Send a random entry from a fortune list, or from a random list. The name must be one of the lists in the Fortunes folder. Anything else is reported with the names that exist |
| `/mock` | Send text in alternating case |
| `/split <channel>` | Show a channel or open chat you are in, on the server on screen, in a pane beside the main chat. It has its own entry box, topic and chat, and no user list. Panes and pop-outs are headed with the server name, as in `#chat (Libera)`. The user list beside the main chat shows the users of whichever of the two you are in: click a pane to list its users, and click the main chat or a channel to go back. While it is in a pane the main view doesn't list it. The tree and channel list menus have the same thing as Open Beside. |
| `/unsplit [channel]` | Close that pane, or every pane of this server, and put the channel back in the main list. A pane's Close button does the same. |
| `/logs`, `/macros`, `/fortunes`, `/swhois`, `/sounds` | Open the matching folder in your file manager |
| `/help` | Print the command list |

## Adding a command

1. Add a `case "yourcommand":` to `command_parser`.
2. Put longer logic in a `cmd_yourcommand` method so the match block stays short.
3. Add a line to `help_categories`, which `display_help` shows. `tests/test_capabilities.py` fails if a command in `_run_command` has no `/help` line, or if `/help` lists a command the parser lacks.
4. Add the command to this page.
