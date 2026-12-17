#!/usr/bin/env python3
"""DCC transfers and chats: the part that opens sockets.

``DccManager`` belongs to one IRC client. It is told about each DCC offer that arrives, starts the ones
the user accepts, and makes the offers the user sends. It knows nothing about the GUI or the IRC
connection, only a ``host`` object that supplies these:

    await host.send_ctcp(nick, text, notice=False)   send ``\\x01text\\x01`` to nick
    host.say(text)                                   show a line to the user
    host.changed()                                   something in the transfer list changed
    host.chat_opened(nick)                           a DCC chat started
    host.chat_line(nick, text, action)               a line arrived in a DCC chat
    host.chat_closed(nick)                           a DCC chat ended
    host.local_address()                             the address the IRC connection uses, or None

What the rules in ``Util/dcc.py`` refuse is refused here before anything is opened. The manager never
overwrites a file: a download is written to ``<name>.part`` and moved to a free name when it is complete.
"""
import asyncio
from collections import deque
import contextlib
from dataclasses import dataclass, field
import json
import logging
import os
import random
import struct
import time

from rudechat4.Client import rude_ircutil
from rudechat4.Util import dcc

# Every DCC event goes to this logger. It has no handler of its own, so the lines reach the root logger's
# file handler and land in RudeChat4.log (INFO and above; DEBUG too when ``log_on`` is set). Chat text is never logged.
log = logging.getLogger("rudechat4.dcc")
from rudechat4.Util.dcc import DccError

BLOCK = 64 * 1024
CONNECT_TIMEOUT = 30
IDLE_TIMEOUT = 60          # Seconds with no data before a transfer is given up
FINAL_ACK_TIMEOUT = 30     # How long a sender waits to hear the receiver has everything
RESUME_WAIT = 8            # How long we wait for ACCEPT before downloading from the start instead
# Flood limits on offers waiting for an answer. Off unless ``dcc_offer_limits`` is on.
MAX_OFFERS_PER_NICK = 3    # Offers one user can have waiting for an answer
MAX_OFFERS_WAITING = 20
OFFER_RATE = (6, 60)       # At most 6 offers from one user in 60 seconds
MAX_CHAT_LINE = 400        # Bytes of one line we send, so a long message is several lines
CHAT_LINE_LIMIT = 2 * 1024   # Longest line we accept from the other side. We send at most 400 bytes, and IRC lines are 512
PROGRESS_INTERVAL = 0.25
STALE_OFFER = 45           # Seconds an incoming file offer can wait before the sender has probably closed its port

LIVE_STATES = ("offered", "queued", "resuming", "waiting", "connecting", "active")
BUSY_STATES = ("resuming", "waiting", "connecting", "active")  # Using a socket or a port


@dataclass
class Transfer:
    """One file coming in, one file going out, or one chat."""
    id: int
    kind: str                     # "receive", "send" or "chat"
    nick: str
    incoming: bool                # Did the other side make the offer?
    filename: str = ""            # The name we save under, or the name we send
    path: str = ""                # Where the file is: the source for a send, the finished download for a receive
    size: int = 0
    position: int = 0
    state: str = "offered"
    note: str = ""                # Why it failed, or a remark about how it ended
    host: str = ""                # Where the other side listens, for an incoming offer
    port: int = 0
    token: str = ""
    start_at: int = 0             # The byte a resumed transfer starts from
    waited: float = 0.0           # How long the offer waited before the download started, when that was long enough to matter
    created: float = field(default_factory=time.monotonic)
    started: float = 0.0
    finished: float = 0.0
    task: object = field(default=None, repr=False)
    timer: object = field(default=None, repr=False)
    server: object = field(default=None, repr=False)
    writer: object = field(default=None, repr=False)
    part_path: str = field(default="", repr=False)
    peer: object = field(default=None, repr=False)      # (host, port) a passive answer gave us
    event: object = field(default=None, repr=False)     # Set when a passive answer or an ACCEPT arrives
    accept_position: int = field(default=0, repr=False)
    last_report: float = field(default=0.0, repr=False)

    @property
    def live(self):
        return self.state in LIVE_STATES

    @property
    def speed(self):
        """Bytes a second since the transfer started, 0 while it hasn't."""
        if not self.started:
            return 0.0
        elapsed = (self.finished or time.monotonic()) - self.started
        done = self.position - self.start_at
        return done / elapsed if elapsed > 0 and done > 0 else 0.0

    @property
    def percent(self):
        return min(100, int(self.position * 100 / self.size)) if self.size else 0


def unique_path(folder, name):
    """Create an empty file for ``name`` in ``folder`` under a name nobody has used, and return its path.

    The file is created exclusively, so two downloads of the same name can't end up with one path.
    """
    stem, dot, extension = name.rpartition(".")
    if not dot or not stem:
        stem, extension = name, ""
    else:
        extension = "." + extension
    for number in range(0, 10000):
        candidate = os.path.join(folder, name if number == 0 else f"{stem} ({number}){extension}")
        try:
            descriptor = os.open(candidate, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
        except FileExistsError:
            continue
        os.close(descriptor)
        return candidate
    raise DccError("There are too many files with that name in the download folder.")


class DccManager:
    def __init__(self, host, settings, fold=str.lower, allow_loopback=False, bind_host=None):
        self.host = host
        self.settings = settings
        self.fold = fold
        self.allow_loopback = allow_loopback  # Tests connect to this machine. Real use never does.
        self.bind_host = bind_host            # None listens on every address
        self.transfers = {}
        self.next_id = 1
        self.disabled_reason = ""             # Set by the owner, such as "a proxy is in use"
        self._recent_offers = {}
        self._tasks = set()
        self.trusted = {}                     # folded nick -> nick, whose file offers are accepted at once (this session only)

    # ---- state ----

    @property
    def enabled(self):
        return self.settings.enabled and not self.disabled_reason

    def list(self):
        return sorted(self.transfers.values(), key=lambda transfer: transfer.id)

    def get(self, transfer_id):
        return self.transfers.get(transfer_id)

    def active_count(self):
        return sum(1 for transfer in self.transfers.values() if transfer.state in BUSY_STATES)

    def waiting_offers(self, nick=None):
        return [t for t in self.transfers.values()
                if t.state == "offered" and (nick is None or self.fold(t.nick) == self.fold(nick))]

    def queued(self):
        """Accepted downloads that are waiting for a free slot, oldest first."""
        return sorted((t for t in self.transfers.values() if t.state == "queued"), key=lambda t: t.id)

    def is_trusted(self, nick):
        return self.fold(nick) in self.trusted

    def chat_with(self, nick, states=("active",)):
        for transfer in self.transfers.values():
            if transfer.kind == "chat" and transfer.state in states and self.fold(transfer.nick) == self.fold(nick):
                return transfer
        return None

    def _log(self, level, message, *args):
        """Write one DCC line to the log, tagged with the server this manager belongs to."""
        log.log(level, "DCC [%s] " + message, getattr(self.host, "label", "") or "?", *args)

    def _describe(self, transfer):
        what = f" {transfer.filename!r}" if getattr(transfer, "filename", "") else ""
        size = f" ({dcc.format_size(transfer.size)})" if getattr(transfer, "size", 0) else ""
        return f"#{transfer.id} {transfer.kind} {transfer.nick}{what}{size}"

    def _new(self, **fields):
        transfer = Transfer(id=self.next_id, **fields)
        transfer.event = asyncio.Event()
        self.next_id += 1
        self.transfers[transfer.id] = transfer
        self._log(logging.INFO, "new %s", self._describe(transfer))
        self.host.changed()
        return transfer

    def _say(self, text):
        self._log(logging.INFO, "shown to user: %s", " ".join(str(text).split()))
        try:
            self.host.say(text)
        except Exception:
            log.exception("DCC: could not show a message")

    def _set_state(self, transfer, state, note=""):
        failed = state in ("failed", "rejected")
        self._log(logging.WARNING if failed else logging.INFO, "%s -> %s%s%s", self._describe(transfer), state,
                  f" ({note})" if note else "",
                  f", {dcc.format_size(transfer.position)} transferred" if state in ("done", "failed", "cancelled") and getattr(transfer, "position", 0) else "")
        transfer.state = state
        if note:
            transfer.note = note
        if state not in LIVE_STATES:
            transfer.finished = time.monotonic()
            if transfer.timer is not None:
                transfer.timer.cancel()
                transfer.timer = None
        self.host.changed()

    def _warn_if_stale(self, transfer):
        """Warn when an incoming file offer waited so long that the sender has probably closed its port.

        Senders (bots especially) listen for only a short time. The download is still tried, but if it fails
        the failure message says why, and the user knows to ask for the file again.
        """
        if transfer.kind != "receive":
            return
        waited = time.monotonic() - transfer.created
        if waited < STALE_OFFER:
            return
        transfer.waited = waited
        self._log(logging.WARNING, "%s waited %d seconds before it was started; the sender may have closed its port",
                  self._describe(transfer), waited)
        self._say(f"The offer from {transfer.nick} for {transfer.filename} waited {dcc.format_wait(waited)} before it started. "
                  "Senders usually close their port after about a minute, so it may fail. "
                  "If it does, ask them to send it again.\n")

    def _report(self, transfer, force=False):
        now = time.monotonic()
        if force or now - transfer.last_report >= PROGRESS_INTERVAL:
            transfer.last_report = now
            self.host.changed()

    def _spawn(self, transfer, work):
        """Run ``work()`` (a coroutine function) for ``transfer`` in the background."""
        task = asyncio.get_running_loop().create_task(self._run(transfer, work))
        transfer.task = task
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    # ---- offers that arrive ----

    def _slots_full(self):
        """True when ``dcc_max_transfers`` is set (not 0) and that many transfers are already running."""
        limit = self.settings.max_transfers
        return bool(limit) and self.active_count() >= limit

    def _rate_limited(self, nick):
        if not self.settings.offer_limits:
            return False
        count, seconds = OFFER_RATE
        now = time.monotonic()
        times = self._recent_offers.setdefault(self.fold(nick), deque())
        while times and now - times[0] > seconds:
            times.popleft()
        if len(times) >= count:
            return True
        times.append(now)
        if len(self._recent_offers) > 200:  # Forget users who have stopped
            for key in [k for k, v in self._recent_offers.items() if not v or now - v[-1] > seconds]:
                del self._recent_offers[key]
        return False

    async def offer_received(self, nick, text):
        """A DCC message from ``nick``. ``text`` is what follows ``DCC`` in the CTCP message."""
        self._log(logging.INFO, "received from %s: %s", nick, text)
        if not self.enabled:
            reason = self.disabled_reason or "DCC is turned off in the settings"
            self._say(f"DCC from {nick} ignored: {reason}.\n")
            return
        if not self.is_trusted(nick) and self._rate_limited(nick):
            self._log(logging.WARNING, "dropped an offer from %s: more than %d offers in %d seconds", nick, *OFFER_RATE)
            return
        try:
            offer = dcc.parse_offer(text)
        except DccError as e:
            self._log(logging.WARNING, "could not read an offer from %s: %s", nick, e)
            self._say(f"DCC from {nick} ignored: {e}\n")
            return
        try:
            match offer.kind:
                case "SEND": await self._send_offer_received(nick, offer)
                case "CHAT": await self._chat_offer_received(nick, offer)
                case "RESUME": await self._resume_received(nick, offer)
                case "ACCEPT": self._accept_received(nick, offer)
        except DccError as e:
            self._log(logging.WARNING, "refused %s from %s: %s", offer.kind, nick, e)
            self._say(f"DCC {offer.kind} from {nick} refused: {e}\n")

    def _check_address(self, host, port):
        problem = dcc.address_problem(host, port, self.settings.allow_private) if not self.allow_loopback else None
        if self.allow_loopback and not 1 <= port <= 65535:
            problem = "The port is not valid."
        return problem

    def _room_for_offer(self, nick):
        if not self.settings.offer_limits:
            return
        if len(self.waiting_offers(nick)) >= MAX_OFFERS_PER_NICK or len(self.waiting_offers()) >= MAX_OFFERS_WAITING:
            raise DccError("There are too many offers waiting for an answer.")

    def _expire_later(self, transfer):
        loop = asyncio.get_running_loop()
        transfer.timer = loop.call_later(self.settings.offer_timeout, self._expire, transfer)

    def _expire(self, transfer):
        transfer.timer = None
        if transfer.state == "offered":
            self._set_state(transfer, "expired", "Nobody answered the offer in time.")
            self._say(f"The DCC offer from {transfer.nick} expired.\n")

    async def _send_offer_received(self, nick, offer):
        # The answer to a passive offer of ours: the receiver tells us where to connect.
        for transfer in self.transfers.values():
            if (transfer.kind == "send" and transfer.state == "waiting" and transfer.token and offer.token == transfer.token
                    and offer.port and self.fold(transfer.nick) == self.fold(nick)):
                problem = self._check_address(offer.host, offer.port)
                if problem:
                    self._set_state(transfer, "failed", problem)
                    self._say(f"The DCC answer from {nick} was refused: {problem}\n")
                    return
                transfer.peer = (offer.host, offer.port)
                transfer.event.set()
                return

        name = dcc.safe_filename(offer.filename)
        if offer.size and self.settings.max_bytes and offer.size > self.settings.max_bytes:
            raise DccError(f"{name} is {dcc.format_size(offer.size)}, over the {self.settings.max_file_mb} MB limit.")
        if not offer.passive:
            problem = self._check_address(offer.host, offer.port)
            if problem:
                raise DccError(problem)
        size = f" ({dcc.format_size(offer.size)})" if offer.size else ""
        renamed = f" (saved as {name})" if name != offer.filename else ""
        if self.is_trusted(nick) and self.enabled:
            transfer = self._new(kind="receive", nick=nick, incoming=True, filename=name, size=offer.size,
                                 host=offer.host, port=offer.port, token=offer.token)
            self._queue(transfer)
            self._say(f"Accepted {offer.filename!r}{size}{renamed} from {nick} automatically.\n")
            self._start_queued()
            return
        self._room_for_offer(nick)
        transfer = self._new(kind="receive", nick=nick, incoming=True, filename=name, size=offer.size,
                             host=offer.host, port=offer.port, token=offer.token)
        self._expire_later(transfer)
        self._say(f"{nick} offers you the file {offer.filename!r}{size}{renamed}. "
                  f"Use /dcc accept {transfer.id} to take it, or /dcc reject {transfer.id}.\n")

    async def _chat_offer_received(self, nick, offer):
        for transfer in self.transfers.values():  # The answer to a passive chat of ours
            if (transfer.kind == "chat" and transfer.state == "waiting" and transfer.token and offer.token == transfer.token
                    and offer.port and self.fold(transfer.nick) == self.fold(nick)):
                problem = self._check_address(offer.host, offer.port)
                if problem:
                    self._set_state(transfer, "failed", problem)
                    self._say(f"The DCC chat answer from {nick} was refused: {problem}\n")
                    return
                transfer.peer = (offer.host, offer.port)
                transfer.event.set()
                return
        if self.chat_with(nick, LIVE_STATES):
            raise DccError("You already have a chat with them.")
        if not offer.passive:
            problem = self._check_address(offer.host, offer.port)
            if problem:
                raise DccError(problem)
        self._room_for_offer(nick)
        transfer = self._new(kind="chat", nick=nick, incoming=True, host=offer.host, port=offer.port, token=offer.token)
        self._expire_later(transfer)
        self._say(f"{nick} invites you to a DCC chat. Use /dcc accept {transfer.id} to start it, or /dcc reject {transfer.id}.\n")

    async def _resume_received(self, nick, offer):
        """The receiver wants to continue a file we are about to send. Answer ACCEPT when the position is fine."""
        for transfer in self.transfers.values():
            if (transfer.kind == "send" and transfer.state == "waiting" and self.fold(transfer.nick) == self.fold(nick)
                    and ((offer.port and transfer.port == offer.port) or (offer.token and transfer.token == offer.token))):
                if offer.position >= transfer.size:
                    raise DccError("The position to resume from is past the end of the file.")
                transfer.start_at = offer.position
                token = f" {offer.token}" if offer.token else ""
                await self.host.send_ctcp(nick, f"DCC ACCEPT {dcc.quote_filename(transfer.filename)} {offer.port} {offer.position}{token}")
                return
        raise DccError("There is no matching file to resume.")

    def _accept_received(self, nick, offer):
        for transfer in self.transfers.values():
            if (transfer.kind == "receive" and transfer.state == "resuming" and self.fold(transfer.nick) == self.fold(nick)
                    and (transfer.port == offer.port or (transfer.token and transfer.token == offer.token))):
                transfer.accept_position = offer.position
                transfer.event.set()
                return
        raise DccError("There is no matching resume request.")

    def peer_declined(self, nick, text):
        """A ``DCC REJECT`` notice: the other side said no to something we offered.

        ``REJECT SEND <name>`` and ``REJECT CHAT`` cancel the offer they name. A name that matches nothing still
        counts when only one offer of that kind is waiting, since some clients rewrite it. Never a guess between two.
        """
        words = dcc.split_arguments(text)[1:]
        waiting = [t for t in self.transfers.values()
                   if t.state == "waiting" and t.incoming is False and self.fold(t.nick) == self.fold(nick)]
        if words:
            chat = words[0].upper().endswith("CHAT")
            waiting = [t for t in waiting if (t.kind == "chat") == chat]
        if len(words) > 1 and words[0].upper().endswith("SEND"):
            name = " ".join(words[1:]).lower()
            named = [t for t in waiting if dcc.quote_filename(t.filename).strip('"').lower() == name]
            waiting = named[:1] or waiting
        if len(waiting) != 1:
            return
        transfer = waiting[0]
        self._finish_cancelled(transfer, "rejected", f"{nick} declined.")
        self._say(f"{nick} declined the DCC {transfer.kind}.\n")

    # ---- the user's answers ----

    def reject(self, transfer_id):
        transfer = self._find(transfer_id)
        if transfer.state != "offered":
            raise DccError(f"Transfer {transfer_id} is not waiting for an answer.")
        self._set_state(transfer, "rejected", "You declined.")
        what = "SEND " + dcc.quote_filename(transfer.filename) if transfer.kind == "receive" else "CHAT"
        self._spawn_quiet(self.host.send_ctcp(transfer.nick, f"DCC REJECT {what}", notice=True))

    def cancel(self, transfer_id):
        """Stop a transfer or chat that is waiting or running."""
        transfer = self._find(transfer_id)
        if not transfer.live:
            raise DccError(f"Transfer {transfer_id} is already over.")
        self._finish_cancelled(transfer, "cancelled", "You cancelled it.")

    def _finish_cancelled(self, transfer, state, note):
        task = transfer.task
        self._set_state(transfer, state, note)
        self._close_resources(transfer)
        if task is not None and not task.done():
            task.cancel()

    def _find(self, transfer_id):
        transfer = self.transfers.get(transfer_id)
        if transfer is None:
            raise DccError(f"There is no transfer number {transfer_id}.")
        return transfer

    def _spawn_quiet(self, coroutine):
        task = asyncio.get_running_loop().create_task(coroutine)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def clear_finished(self):
        for transfer_id in [t.id for t in self.transfers.values() if not t.live]:
            del self.transfers[transfer_id]
        self.host.changed()

    async def accept(self, transfer_id):
        """Take an offer. Starts the download or chat in the background and returns at once."""
        transfer = self._find(transfer_id)
        if transfer.state != "offered":
            raise DccError(f"Transfer {transfer_id} is not waiting for an answer.")
        if not self.enabled:
            raise DccError(self.disabled_reason or "DCC is turned off in the settings")
        if self._slots_full():
            raise DccError(f"There are already {self.settings.max_transfers} transfers running.")
        self._log(logging.INFO, "user accepted %s", self._describe(transfer))
        self._warn_if_stale(transfer)
        if transfer.timer is not None:
            transfer.timer.cancel()
            transfer.timer = None
        if transfer.kind == "chat":
            self._set_state(transfer, "connecting")
            self._spawn(transfer, lambda: self._chat_incoming(transfer))
        else:
            self._set_state(transfer, "connecting")
            self._spawn(transfer, lambda: self._receive(transfer))

    # ---- accepting many ----

    def _queue(self, transfer):
        """Mark an offer as accepted. It starts when there is a free slot (``dcc_max_transfers``)."""
        if transfer.timer is not None:
            transfer.timer.cancel()
            transfer.timer = None
        self._set_state(transfer, "queued")

    def accept_all(self, nick=None, only=None):
        """Accept every file offer waiting for an answer, or just those from ``nick``. Returns the transfers.

        ``only`` limits it to those transfer ids, for a caller that asked the user about a particular list.

        Chat invitations are left for the user to answer one by one. Downloads beyond ``dcc_max_transfers`` wait in
        the queue and start by themselves as others finish.
        """
        if not self.enabled:
            raise DccError(self.disabled_reason or "DCC is turned off in the settings")
        offers = sorted((t for t in self.waiting_offers(nick)
                         if t.kind == "receive" and (only is None or t.id in only)), key=lambda t: t.id)
        self._log(logging.INFO, "accept all%s: %d file(s)", f" from {nick}" if nick else "", len(offers))
        for transfer in offers:
            self._queue(transfer)
        self._start_queued()
        return offers

    def trust(self, nick):
        """Accept every file this user offers from now until the client closes, and take the ones waiting."""
        self.trusted[self.fold(nick)] = nick
        self._log(logging.INFO, "auto-accept turned on for %s", nick)
        return self.accept_all(nick) if self.enabled else []

    def untrust(self, nick):
        removed = self.trusted.pop(self.fold(nick), None) is not None
        if removed:
            self._log(logging.INFO, "auto-accept turned off for %s", nick)
        return removed

    def _start_queued(self):
        """Start queued downloads while there are free slots."""
        if not self.enabled:
            return
        for transfer in self.queued():
            if self._slots_full():
                break
            self._warn_if_stale(transfer)
            self._set_state(transfer, "connecting")
            self._spawn(transfer, lambda t=transfer: self._receive(t))

    # ---- sockets ----

    async def _listen(self, transfer, on_connection):
        """Listen for the one connection a send or chat offer expects. Returns the port."""
        ports = [0]
        if self.settings.port_min:
            ports = list(range(self.settings.port_min, self.settings.port_max + 1))
            random.shuffle(ports)
            ports = ports[:30]
        last_error = None
        for port in ports:
            try:
                transfer.server = await asyncio.start_server(on_connection, self.bind_host, port, limit=CHAT_LINE_LIMIT)
                opened = transfer.server.sockets[0].getsockname()[1]
                self._log(logging.INFO, "#%d listening on port %d", transfer.id, opened)
                return opened
            except OSError as e:
                last_error = e
        self._log(logging.WARNING, "#%d could not open a listening port: %s", transfer.id, last_error)
        raise DccError(f"Could not open a port to listen on: {last_error}")

    def _advertised_address(self):
        """The address to tell the other side to connect to, or None when we should offer passively."""
        address = self.settings.external_ip or self.host.local_address()
        if not address:
            return None
        try:
            problem = dcc.address_problem(address, 65535, self.settings.allow_private)
        except Exception:
            return None
        if problem and not self.allow_loopback:
            return None
        return address

    def _close_resources(self, transfer):
        if transfer.server is not None:
            transfer.server.close()
            transfer.server = None
        if transfer.writer is not None:
            with contextlib.suppress(Exception):
                transfer.writer.close()
            transfer.writer = None

    async def _connect(self, transfer, host, port):
        problem = self._check_address(host, port)
        if problem:
            self._log(logging.WARNING, "#%d refused to connect to %s:%s: %s", transfer.id, host, port, problem)
            raise DccError(problem)
        self._log(logging.INFO, "#%d connecting to %s:%s", transfer.id, host, port)
        try:
            reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port, limit=CHAT_LINE_LIMIT), CONNECT_TIMEOUT)
        except asyncio.TimeoutError as e:
            raise DccError(dcc.connect_failure(e, transfer.nick, host, port)) from None
        except OSError as e:
            raise DccError(dcc.connect_failure(e, transfer.nick, host, port)) from None
        transfer.writer = writer
        return reader, writer

    async def _wait_for_peer(self, transfer, connection):
        """Wait for the other side to connect to our listener (``connection`` is its future)."""
        try:
            return await asyncio.wait_for(connection, self.settings.offer_timeout)
        except asyncio.TimeoutError:
            raise DccError(f"{transfer.nick} did not connect in time.") from None

    async def _run(self, transfer, work):
        """Run one transfer's work, turning how it ends into a state and a message."""
        try:
            await work()
            if transfer.live:
                self._set_state(transfer, "done")
        except asyncio.CancelledError:
            if transfer.live:
                self._set_state(transfer, "cancelled", "Stopped.")
            raise
        except DccError as e:
            self._log(logging.WARNING, "%s failed: %s", self._describe(transfer), e)
            reason = str(e)
            if transfer.waited and transfer.position == 0:
                reason += f" The offer had waited {dcc.format_wait(transfer.waited)}, so the sender may have closed its port. Ask them to send it again."
            self._set_state(transfer, "failed", reason)
            self._say(f"DCC {transfer.kind} with {transfer.nick} failed: {reason}\n")
        except (OSError, asyncio.IncompleteReadError, ConnectionError) as e:
            reason = getattr(e, "strerror", None) or str(e) or type(e).__name__
            self._log(logging.WARNING, "%s failed: %s: %s", self._describe(transfer), type(e).__name__, reason)
            self._set_state(transfer, "failed", reason)
            self._say(f"DCC {transfer.kind} with {transfer.nick} failed: {reason}\n")
        except Exception as e:
            self._log(logging.ERROR, "%s crashed", self._describe(transfer))
            log.exception("DCC transfer crashed")
            self._set_state(transfer, "failed", f"{type(e).__name__}: {e}")
            self._say(f"DCC {transfer.kind} with {transfer.nick} failed: {e}\n")
        finally:
            self._close_resources(transfer)
            self._start_queued()

    # ---- receiving a file ----

    def _part_path(self, transfer, folder):
        path = os.path.join(folder, transfer.filename + ".part")
        in_use = any(other is not transfer and other.part_path == path and other.live for other in self.transfers.values())
        return os.path.join(folder, f"{transfer.filename}.{transfer.id}.part") if in_use else path

    def _resume_point(self, transfer, part_path):
        """How many bytes of an earlier attempt from this user we can keep, or 0."""
        meta_path = part_path + ".json"
        try:
            with open(meta_path, encoding="utf-8") as f:
                meta = json.load(f)
            have = os.path.getsize(part_path)
        except (OSError, ValueError):
            return 0
        if (isinstance(meta, dict) and meta.get("nick") == self.fold(transfer.nick) and meta.get("size") == transfer.size
                and transfer.size and 0 < have < transfer.size):
            return have
        return 0

    async def _receive(self, transfer):
        folder = self.settings.folder()
        os.makedirs(folder, exist_ok=True)
        transfer.part_path = part_path = self._part_path(transfer, folder)
        start = self._resume_point(transfer, part_path) if self.settings.auto_resume and not transfer.token else 0
        if transfer.token and not transfer.port:
            reader, writer = await self._receive_passive(transfer, folder)
            start = 0  # A passive offer can't be resumed: the sender is not listening for a RESUME
        else:
            if start:  # The sender is listening, and answers RESUME before we connect
                start = await self._ask_resume(transfer, start)
                self._set_state(transfer, "connecting")
            reader, writer = await self._connect(transfer, transfer.host, transfer.port)
        try:
            meta = {"nick": self.fold(transfer.nick), "size": transfer.size}
            with open(part_path + ".json", "w", encoding="utf-8") as f:
                json.dump(meta, f)
        except OSError:
            pass
        transfer.start_at = transfer.position = start
        transfer.started = time.monotonic()
        self._set_state(transfer, "active")
        mode = "r+b" if start else "wb"
        with open(part_path, mode) as out:
            if start:
                out.seek(start)
                out.truncate(start)
            await self._copy_in(transfer, reader, writer, out)
        final = unique_path(folder, transfer.filename)
        os.replace(part_path, final)
        with contextlib.suppress(OSError):
            os.remove(part_path + ".json")
        transfer.path = final
        if not transfer.size:
            transfer.size = transfer.position
        self._say(f"Received {os.path.basename(final)} from {transfer.nick} ({dcc.format_size(transfer.position)}). Saved in {folder}\n")

    async def _receive_passive(self, transfer, folder):
        """Answer a passive offer: listen, say where, and wait for the sender to connect."""
        address = self._advertised_address()
        if address is None:
            raise DccError("Can't tell the sender where to connect. Set dcc_external_ip in the DCC settings.")
        connection = asyncio.get_running_loop().create_future()

        async def on_connection(reader, writer):
            if connection.done():
                writer.close()
            else:
                connection.set_result((reader, writer))

        port = await self._listen(transfer, on_connection)
        self._set_state(transfer, "waiting")
        await self.host.send_ctcp(transfer.nick, f"DCC SEND {dcc.quote_filename(transfer.filename)} "
                                                 f"{dcc.ip_to_int(address)} {port} {transfer.size} {transfer.token}")
        reader, writer = await self._wait_for_peer(transfer, connection)
        transfer.writer = writer
        if transfer.server is not None:
            transfer.server.close()
            transfer.server = None
        return reader, writer

    async def _ask_resume(self, transfer, start):
        """Ask the sender to continue from ``start``. Returns where the download actually begins."""
        if transfer.token:
            return 0
        transfer.event.clear()
        self._set_state(transfer, "resuming")
        await self.host.send_ctcp(transfer.nick, f"DCC RESUME {dcc.quote_filename(transfer.filename)} {transfer.port} {start}")
        try:
            await asyncio.wait_for(transfer.event.wait(), RESUME_WAIT)
        except asyncio.TimeoutError:
            return 0
        return transfer.accept_position if 0 < transfer.accept_position <= start else 0

    async def _copy_in(self, transfer, reader, writer, out):
        limit = self.settings.max_bytes
        while True:
            if transfer.size and transfer.position >= transfer.size:
                break
            want = BLOCK if not transfer.size else min(BLOCK, transfer.size - transfer.position)
            try:
                data = await asyncio.wait_for(reader.read(want), IDLE_TIMEOUT)
            except asyncio.TimeoutError:
                raise DccError("The sender stopped sending data.") from None
            if not data:
                break
            if limit and transfer.position + len(data) > limit:
                raise DccError(f"The file went over the {self.settings.max_file_mb} MB limit.")
            out.write(data)
            transfer.position += len(data)
            self._report(transfer)
            try:
                writer.write(struct.pack("!I", transfer.position & 0xFFFFFFFF))
                await writer.drain()
            except (ConnectionError, OSError):
                pass  # The sender may close as soon as it has sent everything
        if transfer.size and transfer.position < transfer.size:
            raise DccError(f"The connection closed after {dcc.format_size(transfer.position)} of "
                           f"{dcc.format_size(transfer.size)}. Accept the offer again to continue.")
        self._report(transfer, force=True)

    # ---- sending a file ----

    async def send_file(self, nick, path):
        """Offer a file to ``nick``. Returns the transfer; the offer and the sending run in the background."""
        if not self.enabled:
            raise DccError(self.disabled_reason or "DCC is turned off in the settings")
        path = os.path.abspath(os.path.expanduser(path))
        if not os.path.isfile(path):
            raise DccError(f"{path} is not a file.")
        try:
            size = os.path.getsize(path)
            with open(path, "rb"):
                pass
        except OSError as e:
            raise DccError(f"Can't read {path}: {e.strerror or e}") from None
        if size == 0:
            raise DccError("The file is empty.")
        if self._slots_full():
            raise DccError(f"There are already {self.settings.max_transfers} transfers running.")
        name = os.path.basename(path)
        transfer = self._new(kind="send", nick=nick, incoming=False, filename=name, path=path, size=size)
        self._set_state(transfer, "waiting")
        self._spawn(transfer, lambda: self._send(transfer))
        return transfer

    async def _send(self, transfer):
        address = self._advertised_address()
        quoted = dcc.quote_filename(transfer.filename)
        connection = asyncio.get_running_loop().create_future()
        if address is None:  # Passive: the receiver listens, and we connect when they say where.
            transfer.token = dcc.new_token()
            await self.host.send_ctcp(transfer.nick, f"DCC SEND {quoted} 0 0 {transfer.size} {transfer.token}")
            self._say(f"Offered {transfer.filename} to {transfer.nick}. Waiting for them to accept.\n")
            try:
                await asyncio.wait_for(transfer.event.wait(), self.settings.offer_timeout)
            except asyncio.TimeoutError:
                raise DccError(f"{transfer.nick} did not accept in time.") from None
            host, port = transfer.peer
            self._set_state(transfer, "connecting")
            reader, writer = await self._connect(transfer, host, port)
        else:
            async def on_connection(reader, writer):
                if connection.done():
                    writer.close()
                else:
                    connection.set_result((reader, writer))

            transfer.port = await self._listen(transfer, on_connection)
            await self.host.send_ctcp(transfer.nick, f"DCC SEND {quoted} {dcc.ip_to_int(address)} {transfer.port} {transfer.size}")
            self._say(f"Offered {transfer.filename} to {transfer.nick}. Waiting for them to accept.\n")
            reader, writer = await self._wait_for_peer(transfer, connection)
            transfer.writer = writer
            transfer.server.close()
            transfer.server = None
        await self._copy_out(transfer, reader, writer)
        self._say(f"Sent {transfer.filename} to {transfer.nick} ({dcc.format_size(transfer.size)}).\n")

    async def _copy_out(self, transfer, reader, writer):
        transfer.started = time.monotonic()
        transfer.position = transfer.start_at
        self._set_state(transfer, "active")
        all_acked = asyncio.Event()

        async def read_acks():
            try:
                while True:
                    value = struct.unpack("!I", await reader.readexactly(4))[0]
                    if value == transfer.size & 0xFFFFFFFF:
                        all_acked.set()
            except (asyncio.IncompleteReadError, ConnectionError, OSError):
                all_acked.set()  # The receiver closed: it has what it wanted, or it is gone

        ack_task = asyncio.get_running_loop().create_task(read_acks())
        try:
            with open(transfer.path, "rb") as source:
                source.seek(transfer.start_at)
                while transfer.position < transfer.size:
                    block = source.read(min(BLOCK, transfer.size - transfer.position))
                    if not block:
                        raise DccError("The file got shorter while it was being sent.")
                    writer.write(block)
                    try:
                        await asyncio.wait_for(writer.drain(), IDLE_TIMEOUT)
                    except asyncio.TimeoutError:
                        raise DccError("The receiver stopped taking data.") from None
                    transfer.position += len(block)
                    self._report(transfer)
            self._report(transfer, force=True)
            try:
                await asyncio.wait_for(all_acked.wait(), FINAL_ACK_TIMEOUT)
            except asyncio.TimeoutError:
                transfer.note = "Sent, but the receiver never confirmed it."
        finally:
            ack_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await ack_task

    # ---- chat ----

    async def start_chat(self, nick):
        """Invite ``nick`` to a DCC chat."""
        if not self.enabled:
            raise DccError(self.disabled_reason or "DCC is turned off in the settings")
        if self.chat_with(nick, LIVE_STATES):
            raise DccError(f"You already have a DCC chat with {nick}.")
        if self._slots_full():
            raise DccError(f"There are already {self.settings.max_transfers} transfers running.")
        transfer = self._new(kind="chat", nick=nick, incoming=False)
        self._set_state(transfer, "waiting")
        self._spawn(transfer, lambda: self._chat_outgoing(transfer))
        return transfer

    async def _chat_outgoing(self, transfer):
        address = self._advertised_address()
        connection = asyncio.get_running_loop().create_future()
        if address is None:
            transfer.token = dcc.new_token()
            await self.host.send_ctcp(transfer.nick, f"DCC CHAT chat 0 0 {transfer.token}")
            try:
                await asyncio.wait_for(transfer.event.wait(), self.settings.offer_timeout)
            except asyncio.TimeoutError:
                raise DccError(f"{transfer.nick} did not accept in time.") from None
            reader, writer = await self._connect(transfer, *transfer.peer)
        else:
            async def on_connection(reader, writer):
                if connection.done():
                    writer.close()
                else:
                    connection.set_result((reader, writer))

            port = transfer.port = await self._listen(transfer, on_connection)
            await self.host.send_ctcp(transfer.nick, f"DCC CHAT chat {dcc.ip_to_int(address)} {port}")
            reader, writer = await self._wait_for_peer(transfer, connection)
            transfer.writer = writer
            transfer.server.close()
            transfer.server = None
        await self._chat_loop(transfer, reader, writer)

    async def _chat_incoming(self, transfer):
        if transfer.token and not transfer.port:
            address = self._advertised_address()
            if address is None:
                raise DccError("Can't tell them where to connect. Set dcc_external_ip in the DCC settings.")
            connection = asyncio.get_running_loop().create_future()

            async def on_connection(reader, writer):
                if connection.done():
                    writer.close()
                else:
                    connection.set_result((reader, writer))

            port = transfer.port = await self._listen(transfer, on_connection)
            self._set_state(transfer, "waiting")
            await self.host.send_ctcp(transfer.nick, f"DCC CHAT chat {dcc.ip_to_int(address)} {port} {transfer.token}")
            reader, writer = await self._wait_for_peer(transfer, connection)
            transfer.writer = writer
            transfer.server.close()
            transfer.server = None
        else:
            reader, writer = await self._connect(transfer, transfer.host, transfer.port)
        await self._chat_loop(transfer, reader, writer)

    async def _chat_loop(self, transfer, reader, writer):
        transfer.writer = writer
        transfer.started = time.monotonic()
        self._set_state(transfer, "active")
        self._say(f"DCC chat with {transfer.nick} is open.\n")
        self.host.chat_opened(transfer.nick)
        try:
            while True:
                try:
                    raw = await reader.readline()
                except ValueError:
                    raise DccError("The other side sent a line that was too long.") from None
                if not raw:
                    break
                text = raw.decode("utf-8", errors=rude_ircutil.LEGACY_FALLBACK).rstrip("\r\n")
                if not text.strip():
                    continue
                action = text.startswith("\x01ACTION ") and text.endswith("\x01")
                if action:
                    text = text[8:-1]
                self.host.chat_line(transfer.nick, text.replace("\x01", ""), action)
        finally:
            self.host.chat_closed(transfer.nick)
            self._say(f"DCC chat with {transfer.nick} closed.\n")

    async def chat_send(self, nick, text, action=False):
        """Send a line to an open chat. Returns False when there is no open chat with ``nick``."""
        transfer = self.chat_with(nick)
        if transfer is None or transfer.writer is None:
            return False
        if action:
            text = f"\x01ACTION {text}\x01"
        data = text.replace("\r", " ").replace("\n", " ").encode("utf-8")
        try:
            start = 0
            while start < len(data):
                end = start + MAX_CHAT_LINE
                while end < len(data) and data[end] & 0xC0 == 0x80:  # Inside a character: cut before it
                    end -= 1
                transfer.writer.write(data[start:end] + b"\n")
                start = end
            await transfer.writer.drain()
        except (ConnectionError, OSError) as e:
            self._say(f"DCC chat with {nick} lost: {e}\n")
            return False
        return True

    # ---- stopping ----

    def shutdown(self):
        """Stop everything: tasks, listeners, sockets and timers. Partial downloads stay on disk for a later resume."""
        self._log(logging.INFO, "shutting down with %d live transfer(s)", sum(1 for t in self.transfers.values() if t.live))
        for transfer in list(self.transfers.values()):
            if transfer.live:
                self._finish_cancelled(transfer, "cancelled", "The client was closed.")
            if transfer.timer is not None:
                transfer.timer.cancel()
        for task in list(self._tasks):
            task.cancel()
