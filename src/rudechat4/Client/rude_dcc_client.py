#!/usr/bin/env python3
"""The IRC client's side of DCC: its commands, its chat tabs, and the link to ``DccManager``.

``DccClientMixin`` is added to ``RudeChatClient``. The manager (``rude_dcc.py``) does the sockets;
this file turns what it reports into chat text and what the user types into calls on it.

A DCC chat has a tab named ``=nick``. A nickname can't start with ``=``, so it never clashes with a user
or a channel. The tab is not saved in the DM list, since a chat can't be reopened without the other side.
"""
from datetime import datetime
import logging

from rudechat4.Util.digits import is_digits
from rudechat4.Client import rude_ircutil
from rudechat4.Client.rude_dcc import DccManager, LIVE_STATES
from rudechat4.Util import dcc
from rudechat4.Util.dcc import DccError, DccSettings
from rudechat4.Util.proxy import PROXY_NONE

CHAT_PREFIX = "="


class DccHost:
    """What ``DccManager`` needs from its owner, kept apart so the client's own names stay clear of it."""

    def __init__(self, client):
        self.client = client

    @property
    def label(self):
        """The server name, put in front of each DCC line in the log."""
        return getattr(self.client, "server_name", None) or getattr(self.client, "server", "")

    async def send_ctcp(self, nick, text, notice=False):
        command = "NOTICE" if notice else "PRIVMSG"
        text = text.replace("\r", " ").replace("\n", " ")
        logging.getLogger("rudechat4.dcc").info("DCC [%s] sent to %s via %s: %s", self.label, nick, command, text)
        await self.client.send_message(f"{command} {nick} :\x01{text}\x01")

    def say(self, text):
        self.client.show_text(text)

    def changed(self):
        notify = getattr(self.client.gui, "dcc_changed", None)
        if notify is not None:
            notify(self.client)

    def chat_opened(self, nick):
        self.client.dcc_chat_opened(nick)

    def chat_line(self, nick, text, action):
        self.client.dcc_chat_line(nick, text, action)

    def chat_closed(self, nick):
        self.client.dcc_chat_closed(nick)

    def local_address(self):
        writer = self.client.writer
        sockname = writer.get_extra_info("sockname") if writer is not None else None
        return sockname[0] if sockname else None


class DccClientMixin:
    dcc = None  # Set by init_dcc. A client made without it simply has no DCC.

    def init_dcc(self):
        self.dcc = DccManager(DccHost(self), self.dcc_settings(), fold=self.casefold)
        self.refresh_dcc()

    def dcc_settings(self):
        return getattr(self.gui, "dcc_settings", None) or DccSettings()

    def refresh_dcc(self):
        """Take up changed settings, and turn DCC off while a proxy is in use.

        DCC connects straight to the other user. Through a proxy that would show your real address, which
        is the thing the proxy is there to hide, so nothing is opened until the proxy is turned off.
        """
        if self.dcc is None:
            return
        self.dcc.settings = self.dcc_settings()
        self.dcc.disabled_reason = ("a proxy is in use and DCC would bypass it"
                                    if getattr(self, "proxy_type", PROXY_NONE) != PROXY_NONE else "")

    # ---- offers from other users ----

    async def dcc_offer(self, sender, text):
        """A CTCP ``DCC ...`` message from ``sender``."""
        if self.dcc is not None:
            self.refresh_dcc()
            await self.dcc.offer_received(sender, text)

    def dcc_notice(self, sender, text):
        """A ``DCC REJECT`` notice from ``sender``."""
        if self.dcc is not None and text.upper().startswith("REJECT"):
            self.dcc.peer_declined(sender, text)

    # ---- chat tabs ----

    @staticmethod
    def dcc_chat_name(nick):
        return CHAT_PREFIX + nick

    def dcc_chat_tab_open(self, name):
        return self.dcc is not None and name.startswith(CHAT_PREFIX) and self.dcc.chat_with(name[1:]) is not None

    def _dcc_chat_write(self, tab, line):
        """Add a line to the chat tab's history, and show it when that tab is on screen."""
        self.history_for(tab).append(line)
        if self.echoes_here(tab):
            self.show_text(line, store=False)

    def _dcc_stamp(self):
        return datetime.now().strftime('[%H:%M:%S] ') if self.use_time_stamp else ""

    def dcc_chat_opened(self, nick):
        tab = self.dcc_chat_name(nick)
        self.history_for(tab)
        if tab not in self.cap_who_for_chan:
            self.cap_who_for_chan.append(tab)  # There is no WHO for a chat. This only keeps its list entry from looking pending.
        if tab not in self.joined_channels:
            self.joined_channels.append(tab)
            self.update_gui_channel_list()
        self._dcc_chat_write(tab, f"{self._dcc_stamp()}DCC chat with {nick} started. Lines you type here go straight to them.\n")

    def dcc_chat_line(self, nick, text, action):
        tab = self.dcc_chat_name(nick)
        if tab not in self.joined_channels:  # A reconnect to the server clears the tab list, but the chat goes on
            self.joined_channels.append(tab)
            self.update_gui_channel_list()
        colored = self.ansi_color_nickname(nick)
        body = self.color_message_mentions(tab, text)
        line = f"{self._dcc_stamp()}* {colored} {body}\n" if action else f"{self._dcc_stamp()}<{colored}> {body}\n"
        self._dcc_chat_write(tab, line)
        self.log_message(self.server_name, tab, nick, text, is_sent=False, is_action=action)
        if tab != self.current_channel:
            self.highlight_channel_if_not_current(tab, nick, False)

    def dcc_chat_closed(self, nick):
        tab = self.dcc_chat_name(nick)
        if tab in self.joined_channels:
            self._dcc_chat_write(tab, f"{self._dcc_stamp()}DCC chat with {nick} closed.\n")

    async def send_dcc_chat_line(self, tab, text, action=False):
        """Send a line typed in a chat tab. Says so and returns False when the chat is no longer open."""
        nick = tab[len(CHAT_PREFIX):]
        if self.dcc is not None and await self.dcc.chat_send(nick, text, action=action):
            return True
        self.show_text(f"The DCC chat with {nick} is closed. Use /dcc chat {nick} to start another.\n", store=False)
        self.user_send_failed = True
        return False

    def close_dcc_chat_tab(self, tab):
        """Closing a chat tab ends the chat."""
        nick = tab[len(CHAT_PREFIX):]
        chat = self.dcc.chat_with(nick, LIVE_STATES) if self.dcc is not None else None
        if chat is not None:
            try:
                self.dcc.cancel(chat.id)
            except DccError as e:
                logging.getLogger("rudechat4.dcc").debug(f"DCC chat already over: {e}")

    # ---- /dcc ----

    async def dcc_send(self, nick, path):
        """Offer a file to ``nick`` and say so. Says why in the chat when it can't."""
        if self.dcc is None:
            return
        self.refresh_dcc()
        try:
            transfer = await self.dcc.send_file(nick, path)
        except DccError as e:
            self.show_text(f"DCC: {e}\n")
            return
        self.show_text(f"DCC send {transfer.id}: offering {transfer.filename} ({dcc.format_size(transfer.size)}) to {nick}.\n")

    DCC_USAGE = ("Usage: /dcc send <nick> <file>, /dcc chat <nick>, /dcc list, /dcc accept [number], "
                 "/dcc accept all [nick], /dcc auto [nick|nick off], /dcc reject [number], /dcc cancel <number>, "
                 "/dcc clear, /dcc folder\n")

    def dcc_pick(self, args, what):
        """The offer a command means: the number given, or the only one waiting. Raises DccError otherwise."""
        if len(args) > 2:
            if not is_digits(args[2]):
                raise DccError(f"{args[2]!r} is not a transfer number.")
            return int(args[2])
        waiting = self.dcc.waiting_offers()
        if len(waiting) == 1:
            return waiting[0].id
        raise DccError(f"Say which one to {what}: /dcc {what} <number>. See /dcc list." if waiting
                       else "There is nothing waiting for an answer.")

    def dcc_accepted_text(self, taken):
        """One line for a batch of accepted offers: how many, how big, and how many wait for a free slot."""
        total = sum(t.size for t in taken)
        waiting = sum(1 for t in taken if t.state == "queued")
        size = f", {dcc.format_size(total)} in all" if total else ""
        queue = f" {waiting} wait for a free slot (at most {self.dcc.settings.max_transfers} run at once)." if waiting and self.dcc.settings.max_transfers else ""
        return f"Accepted {len(taken)} file{'s' if len(taken) != 1 else ''}{size}.{queue}\n"

    def dcc_auto(self, args):
        """``/dcc auto`` lists the users whose files are accepted at once. ``/dcc auto <nick>`` adds one, and
        ``/dcc auto <nick> off`` removes it. Only this session; nothing is saved."""
        if len(args) < 3:
            nicks = sorted(self.dcc.trusted.values(), key=str.lower)
            self.show_text(("Files are accepted automatically from: " + ", ".join(nicks) + ".\n") if nicks
                           else "No one is set to be accepted automatically. Use /dcc auto <nick>.\n")
            return
        nick = args[2]
        if len(args) > 3 and args[3].lower() in ("off", "stop", "no"):
            self.show_text(f"No longer accepting files from {nick} automatically.\n" if self.dcc.untrust(nick)
                           else f"{nick} was not set to be accepted automatically.\n")
            return
        taken = self.dcc.trust(nick)
        extra = " " + self.dcc_accepted_text(taken).strip() if taken else ""
        self.show_text(f"Every file {nick} offers will be accepted automatically until you quit "
                       f"(/dcc auto {nick} off to stop).{extra}\n")

    async def cmd_dcc(self, args):
        if self.dcc is None:
            self.show_text("DCC is not available on this connection.\n")
            return
        self.refresh_dcc()
        sub = args[1].lower() if len(args) > 1 else "list"
        try:
            match sub:
                case "send" | "file":
                    if len(args) < 4:
                        self.show_text("Usage: /dcc send <nick> <file>\n")
                        return
                    await self.dcc_send(args[2], rude_ircutil.text_after(args, 3).strip().strip('"'))
                case "chat":
                    if len(args) != 3:
                        self.show_text("Usage: /dcc chat <nick>\n")
                        return
                    waiting = [t for t in self.dcc.waiting_offers(args[2]) if t.kind == "chat"]
                    if waiting:  # They invited us first: answering with the same command accepts it
                        await self.dcc.accept(waiting[0].id)
                        self.show_text(f"Accepted the DCC chat from {args[2]}.\n")
                        return
                    transfer = await self.dcc.start_chat(args[2])
                    self.show_text(f"DCC chat {transfer.id}: inviting {args[2]}. Waiting for them to accept.\n")
                case "accept" | "get" if len(args) > 2 and args[2].lower() == "all":
                    nick = args[3] if len(args) > 3 else None
                    taken = self.dcc.accept_all(nick)
                    if not taken:
                        raise DccError("There are no file offers waiting." if nick is None
                                       else f"There are no file offers waiting from {nick}.")
                    self.show_text(self.dcc_accepted_text(taken))
                case "auto":
                    self.dcc_auto(args)
                case "accept" | "get":
                    transfer_id = self.dcc_pick(args, "accept")
                    await self.dcc.accept(transfer_id)
                    transfer = self.dcc.get(transfer_id)
                    what = transfer.filename if transfer.kind == "receive" else f"the chat with {transfer.nick}"
                    self.show_text(f"DCC {transfer_id}: accepted {what}.\n")
                case "reject" | "decline":
                    transfer_id = self.dcc_pick(args, "reject")
                    self.dcc.reject(transfer_id)
                    self.show_text(f"DCC {transfer_id}: declined.\n")
                case "cancel" | "close":
                    if len(args) < 3:
                        self.show_text("Usage: /dcc cancel <number>, or /dcc close <nick> for a chat\n")
                        return
                    if is_digits(args[2]):
                        self.dcc.cancel(int(args[2]))
                    else:
                        chat = self.dcc.chat_with(args[2], LIVE_STATES)
                        if chat is None:
                            raise DccError(f"No DCC chat with {args[2]}.")
                        self.dcc.cancel(chat.id)
                    self.show_text("Cancelled.\n")
                case "clear":
                    self.dcc.clear_finished()
                    self.show_text("Cleared the finished transfers.\n")
                case "folder":
                    self.show_text(f"DCC downloads go to {self.dcc.settings.folder()}\n")
                case "list" | "status":
                    self.show_text(self.dcc_listing())
                case "window" | "transfers":
                    show = getattr(self.gui, "show_dcc_window", None)
                    if show:
                        show()
                case _:
                    self.show_text(self.DCC_USAGE)
        except DccError as e:
            self.show_text(f"DCC: {e}\n")

    def dcc_listing(self):
        transfers = self.dcc.list()
        if not transfers:
            return "No DCC transfers.\n"
        lines = []
        for t in transfers:
            what = {"receive": f"from {t.nick}: {t.filename}", "send": f"to {t.nick}: {t.filename}",
                    "chat": f"chat with {t.nick}"}[t.kind]
            detail = f"{t.percent}% of {dcc.format_size(t.size)}" if t.size else dcc.format_size(t.position)
            note = f" - {t.note}" if t.note else ""
            lines.append(f"  {t.id}. [{t.state}] {what}" + (f" ({detail})" if t.kind != "chat" else "") + note)
        return "DCC transfers:\n" + "\n".join(lines) + "\n"
