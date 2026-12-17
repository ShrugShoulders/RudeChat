# DCC: direct file transfers and chats

DCC lets two users send a file, or chat, over a direct connection between them. The IRC server only carries the offer. This page says how to use it, what RudeChat refuses and why, and how it works on the wire.

## Using it

| You want to | Do this |
| --- | --- |
| Send a file | `/dcc send <nick> <file>`, or right-click the user and pick **DCC Send File...**, or **DCC > Send File...** in the menu bar |
| Receive a file | An offer shows in the chat as `bob offers you the file 'photo.jpg' (2.0 MB)...`. Type `/dcc accept` (or `/dcc accept <number>` when several are waiting), or press **Accept** in the transfers window |
| Accept many | **Accept All** in the transfers window, or `/dcc accept all [nick]`. It takes every file offer waiting, after one question that names who is offering how much. Chat invitations are not included |
| Accept everything from one user | Select one of their rows and press **Auto-Accept From <nick>**, or type `/dcc auto <nick>`. Every file they offer from then on is accepted at once, until you quit RudeChat. `/dcc auto` lists who is set, and `/dcc auto <nick> off` stops |
| Decline | `/dcc reject [number]`. The sender is told |
| Chat | `/dcc chat <nick>`, or right-click the user and pick **DCC Chat**. If they invited you first, the same command accepts. The chat opens in a tab named `=nick`. Closing the tab ends the chat |
| See everything | `/dcc list`, or **DCC > Transfers...** |
| Stop one | `/dcc cancel <number>`. For a chat, `/dcc close <nick>` also works |

A new offer opens the transfers window the first time one arrives. Nothing is accepted without your answer, except files from a user you set to auto-accept.

**Many files at once.** There is no limit by default: every download you accept starts at once. To cap it, set `dcc_max_transfers` to a number. Then at most that many run at the same time, and the others you accepted are shown as **Queued** and start by themselves as slots free up, with no limit on the queue's length. A queued download no longer expires. A sender that gives up waiting in the meantime makes it fail with the connection error, and you can ask them again.

**Stale offers.** A sender listens on its port for a short time, often under a minute. If an incoming file offer waited 45 seconds or more before its download started (you answered late, or it sat in the queue), RudeChat says so when it starts and logs a warning. The download is still tried. If it fails, the failure message adds that the sender may have closed its port and to ask them to send the file again.

**Auto-accept is per server, lasts until you quit, and is not saved.** It still applies every rule in the next section (addresses, the ignore list, and the file size and download count if you set them). It also skips the optional limits on offers waiting for an answer, because an accepted file never waits. A chat invitation from the same user is still asked about.

Downloads go to `~/Downloads/RudeChat` unless `dcc_download_folder` says otherwise. A file is written as `name.part` and moved to its final name when it is complete. A name that is already taken gets ` (1)`, ` (2)` and so on, so a download never replaces a file.

If a download breaks, accept the same offer again later. The `.part` file is kept, and when the same user offers the same file the download continues from where it stopped (`dcc_auto_resume`). A `.part` file that came from someone else, or from a file of another size, is not continued.

Chats are not saved in the history file, because a chat can't be reopened. They are written to the chat log like other conversations when logging is on.

## What is refused

Every offer is untrusted input, and it decides where your machine connects and what it writes.

| Rule | Why |
| --- | --- |
| **DCC is off while a proxy is set** (`proxy_type` is not `none`) | DCC connects straight to the other user, which would show your real address. That is what a proxy or Tor is there to hide. Turn the proxy off to use DCC |
| File names lose any folder part, control characters and `\ / : * ? " < > \|`, leading dots, trailing dots and spaces, and Windows device names get a `_` in front | `../../.ssh/authorized_keys` becomes `authorized_keys` and stays in the download folder |
| An address that is this machine, link-local, multicast or reserved is always refused | A hostile offer could otherwise aim you at a service on your own computer |
| A private address (`192.168.x.x`, `10.x.x.x`, `172.16.x.x`) is refused unless `dcc_allow_private` is on | Same reason. Turn it on for a transfer inside one network |
| Ports below 1024 | Those are other services |
| A file over `dcc_max_file_mb`, only when that is set (it is `0`, no limit, by default) | Refused up front. A download with no size, or one that lies, stops when it passes the limit |
| More than 3 offers waiting from one user, 20 in all, or 6 offers in a minute from one user, only when `dcc_offer_limits` is on (off by default) | Stops a flood of prompts |
| An offer nobody answers within `dcc_offer_timeout` | Expires |
| Offers sent as a NOTICE, to a channel, or replayed by a bouncer more than 10 minutes late | Not an offer meant for you now |
| Offers from ignored users | Dropped like their messages |
| `SSEND` and `SCHAT` (DCC over TLS) | Not supported yet. The offer is refused with that reason |

Sending is limited the same way. Your listening port accepts one connection and is closed after it, or after the timeout. The sender can't tell who connects, so with active DCC the first connection to your port gets the file. Use passive DCC (below) or a short `dcc_offer_timeout` when that matters.

## Active and passive

- **Active:** the sender listens and tells the receiver where. This needs the receiver to reach the sender's address and port. RudeChat uses the address of your IRC connection, or `dcc_external_ip`, and the ports in `dcc_port_range` (or any port the system gives). Behind NAT, forward a range of ports to this machine and set both settings.
- **Passive (reverse):** the offer carries port 0 and a token. The receiver listens and tells the sender where to connect. This works when only the receiver is reachable. RudeChat sends a passive offer whenever it has no public address to give. It answers a passive offer whenever it can tell the sender where to connect, which needs a public address as well. The token makes the answer hard for a stranger to forge.

## On the wire

Offers are CTCP messages in a PRIVMSG:

```
\x01DCC SEND "my file.txt" 3232235777 50000 123456\x01      filename, IPv4 as one number, port, size
\x01DCC SEND "my file.txt" 0 0 123456 abc123\x01            passive: size and token
\x01DCC CHAT chat 3232235777 50000\x01                       chat
\x01DCC RESUME "my file.txt" 50000 4096\x01                  receiver asks to continue from byte 4096
\x01DCC ACCEPT "my file.txt" 50000 4096\x01                  sender agrees
```

A refusal is a NOTICE: `\x01DCC REJECT SEND "my file.txt"\x01`.

The data connection carries the raw file. The receiver sends back the number of bytes it has so far as a 4-byte big-endian number after each block. A sender finishes when it has sent everything and has heard the total back (or the connection closes, or 30 seconds pass). A chat is lines of UTF-8 ending in `\n`, with `\x01ACTION text\x01` for `/me`. Lines you send are cut at 400 bytes.

## When a connection fails

A failed download says why and what to try. `Connect call failed ('2603:...', 1026, 0, 0)` on its own only says where, so the message adds the cause:

| Cause | What it means | What to do |
| --- | --- | --- |
| Refused | The address answered but nothing listens on that port. The sender cancelled, or their firewall or client rejected you | Ask them to send again, or to use passive DCC |
| No answer | The connection timed out. Usually a router or firewall is blocking inbound connections to the sender. Home routers often block inbound IPv6 even when IPv4 works | Ask them to send with passive (reverse) DCC, open the port, or offer an IPv4 address |
| No route | This computer can't reach that kind of address | Ask for the other kind of address, or passive DCC |

The receiver can't switch an offer to passive: only the sender can choose that, and how depends on their client. Look for a "passive" or "reverse" DCC option, or an option to send an IPv4 address.

## Log

Every DCC event is written with the `logging` module to the `rudechat4.dcc` logger, so it lands in `RudeChat4.log` (in the config folder, rotated at 1 MB, keeping two old files, readable only by you) next to everything else. Lines start with `DCC [<server>]`. They are INFO, so they are always written; `log_on` adds DEBUG lines. Refusals, dropped floods and failed transfers are WARNING, and a crash is ERROR with the traceback.

What is logged: each offer as it arrives (with the sender's address and port), every state a transfer goes through with the reason and size, the ports opened and the addresses connected to, the CTCP lines sent, Accept All and auto-accept changes, shutdown, and every message shown to you. Chat text is never logged, only that a chat opened and closed. Because file names and addresses are in the log, treat it like the downloads themselves.

## Settings

The `DCC` group of the app settings. See [configuration.md](configuration.md#dcc) for every key. They are on the **DCC** tab of the settings window.

## Code

| File | What it does |
| --- | --- |
| [`Util/dcc.py`](../src/rudechat4/Util/dcc.py) | Reads offers, decides what is acceptable, reads the settings. No sockets |
| [`Client/rude_dcc.py`](../src/rudechat4/Client/rude_dcc.py) | `DccManager`: the sockets, the transfers and the chats. One per server |
| [`Client/rude_dcc_client.py`](../src/rudechat4/Client/rude_dcc_client.py) | `/dcc`, the chat tabs, and the link to the manager |
| [`GUI/dcc_window.py`](../src/rudechat4/GUI/dcc_window.py) | The transfers window |

`handle_ctcp` in `Client/client_ctcp.py` passes `DCC` messages to the client. They are handled even when `send_ctcp_response` is off, since they are offers for you to answer and not automatic replies.

Tests: `test_dcc_parse.py` (rules and settings), `test_dcc_transfer.py` (two managers over loopback), `test_dcc_client.py` (commands, chat tabs, and two clients with a file between them) and `test_dcc_window.py`.

## Not done

- DCC over TLS (`SSEND`, `SCHAT`).
- Checking that the machine that connects to your port is the user you offered the file to. IRC doesn't give a reliable address for them.
- Sending a folder, and several files in one offer. Send them one at a time.
