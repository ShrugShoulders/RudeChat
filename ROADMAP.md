# Roadmap

- [x] Complete / Has base function
- [ ] Needs to be done / all child goals need to be completed

## RudeChat 4.2.0 (2 of 3 done)
- [x] Fix messages loading in the wrong order
- [x] Fix nickname highlighting (use ANSI escape codes?)
- [ ] Implement updated GUI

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
- [ ] Replies, reactions and typing indicators, which build on `message-tags`
- [x] `batch`, with `netsplit` and `netjoin` shown as one line per channel
- [ ] History playback through batches, which comes with `chathistory`
- [ ] `chathistory`, for scrollback from the server (blocked: Libera does not offer it, and ZNC plays history back its own way)
- [x] `MONITOR`, to drive online and offline notices in the friends list
- [ ] `sts`, to upgrade a plain connection to TLS (blocked: Libera does not offer it)
- [x] `invite-notify` and `account-tag`
- [ ] `labeled-response`

## Connection
- [x] SOCKS5 and HTTP CONNECT proxy support, for Tor, `.onion` servers and locked-down networks
- [x] SASL `ECDSA-NIST256P-CHALLENGE`
- [ ] `STARTTLS` and `WEBIRC`

## File transfer
- [x] DCC send, receive and chat (`/dcc`, plain TCP, active and passive, resume). See [docs/dcc.md](docs/dcc.md)
- [ ] Secure DCC (`SSEND` and `SCHAT` over TLS)

## Interface
- [x] Clicking the chat window focuses the text entry box
- [x] Custom layouts and themes
- [x] Keep the side pane at a steady width, instead of resizing it to fit the longest nick of the focused channel
- [ ] Channel tabs above or below the chat, in place of the channel list
- [ ] Saved layouts: name a whole arrangement and switch between them, like themes
- [ ] One server and channel tree, in place of the server drop-down and the channel list
- [ ] Split chat: two or more channels side by side in one window
