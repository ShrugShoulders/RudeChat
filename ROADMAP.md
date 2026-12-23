# Roadmap

- [x] Complete / Has base function
- [ ] Needs to be done / all child goals need to be completed

## Done in 4.2
- [x] Channel keys: `/join <channel> [key]`, and `#channel key` in auto-join
- [x] Server connection password (`server_password`)
- [x] SOCKS5 and HTTP CONNECT proxies (`proxy_type` and friends), including `/upload`

## RudeChat 4 carry-overs (2 of 2 done)
- [x] Small bugfixes
	- [x] Make clicking on the app reopen the window (macOS)
- [x] OS builds

## Commands
- [x] Operator shortcuts: `/op`, `/deop`, `/voice`, `/devoice`, `/ban`, `/unban`, `/kickban`
- [x] `/oper` to log in as an IRC operator
- [x] `/knock` to ask for an invite to an invite-only channel
- [x] Server info commands: `/motd`, `/lusers`, `/admin`, `/info`, `/version <server>`, `/stats`
- [x] Search the chat history

## IRCv3
- [x] `echo-message`, so the server confirms your own messages
- [x] `message-tags` and `msgid` (requested, `msgid` kept per chat)
- [x] Replies, reactions and typing indicators, which build on `message-tags`
- [x] `batch`, with `netsplit` and `netjoin` shown as one line per channel
- [x] History playback through batches, which comes with `chathistory`
- [x] `chathistory`, for scrollback from the server (used where the server offers it, such as Ergo; ZNC plays history back its own way)
- [x] `MONITOR`, to drive online and offline notices in the friends list
- [x] `sts`, to upgrade a plain connection to TLS
- [x] `invite-notify` and `account-tag`
- [x] `labeled-response`
- [ ] `draft/read-marker`, so your read position follows you between devices
- [ ] `draft/message-redaction`, with a `/delete` command that removes a message for everyone
- [ ] `standard-replies` (`FAIL`, `WARN` and `NOTE`), shown as readable messages in place of raw codes
- [ ] `cap-notify`, to react when a server adds or drops a capability mid-session (check first whether `CAP NEW` and `CAP DEL` are already handled)

## Connection
- [x] SOCKS5 and HTTP CONNECT proxy support, for Tor, `.onion` servers and locked-down networks
- [x] SASL `ECDSA-NIST256P-CHALLENGE`
- [ ] `STARTTLS` and `WEBIRC`
- [x] Pin a server's certificate fingerprint on first connect, as a safer choice than Ignore Cert for self-signed servers

## ZNC
- [x] ZNC Network field, `/znc`, `/znc import` and `/attach`
- [x] Replay only the lines you missed with `znc.in/playback`, so a reconnect shows no overlap (already built: it needs the third-party playback module loaded in ZNC)
- [x] ZNC Client ID field (`user@client/network:password`), so each client gets its own backlog
- [x] Show each network's state in the server tree (not connected to IRC), and dim detached channels
- [x] Connect to every network on a ZNC after `/znc import` (`/znc import connect`, `/znc connectall`)
- [x] Notice a ZNC when ZNC Connection isn't ticked, and offer to switch it on (`/znc on`)

## File transfer
- [x] DCC send, receive and chat (`/dcc`, plain TCP, active and passive, resume). See [docs/dcc.md](docs/dcc.md)
- [ ] Secure DCC (`SSEND` and `SCHAT` over TLS)

## Interface
- [x] Clicking the chat window focuses the text entry box
- [x] Custom layouts and themes
- [x] Keep the side pane at a steady width, instead of resizing it to fit the longest nick of the focused channel
- [x] Channel tabs above or below the chat, in place of the channel list
- [x] Saved layouts: name a whole arrangement and switch between them, like themes
- [x] One server and channel tree, in place of the server drop-down and the channel list
- [x] Split chat: two or more channels side by side in one window (`/split`, `/unsplit`)
- [x] Tab completion offers recent speakers first
- [x] A separate sound for a mention and for a private message (there are no highlight words yet)
- [x] `/part` removes the channel from the auto-join list, and `/join` adds it
- [ ] Cap the number of lines kept in the chat view (tabled)
