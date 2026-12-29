"""IRCv3 features that sit on top of ``message-tags``: ``labeled-response``, ``sts``, ``chathistory``, replies,
reactions and typing. The pure parts are in ``rude_ircv3.py``. Mixed into ``RudeChatClient``."""
from rudechat4.Util.digits import is_digits
import json
import logging
import os
import re
import time
from datetime import datetime

from rudechat4.Client import rude_ircutil, rude_ircv3
from rudechat4.Util.atomic_write import write_text_atomically_sync
from rudechat4.Util.background import spawn
from rudechat4.global_variables import G_CONFIG_DIR


class IrcV3Mixin:
    """The client side of the IRCv3 extensions that need state."""

    # --- labeled-response ---------------------------------------------------------------------------------------

    current_label = None   # The label of the line being handled: its own, or the one of the batch it is in.

    @property
    def label_table(self):
        table = self.__dict__.get('_label_table')
        if table is None:
            table = self.__dict__['_label_table'] = rude_ircv3.Labels()
        return table

    def ircv3_reset(self):
        """Forget the IRCv3 state of the last connection. Called for every new connection."""
        self._label_table = rude_ircv3.Labels()
        self.current_label = None
        self._history_pending = {}   # Requests sent on the old connection will never be answered
        self._typing_board = rude_ircv3.TypingBoard()
        self._typing_sender = rude_ircv3.TypingSender()
        self.marks_reset()

    def label_for_send(self, message):
        """The tags for a line the user typed: a ``label`` when the server does ``labeled-response``, else None.

        The label remembers the command and its target, never the text, so a password stays out of it.
        """
        if 'labeled-response' not in getattr(self, 'enabled_caps', ()):
            return None
        words = self.hide_secrets(message).split(' ', 2)
        verb = words[0].upper()
        target = words[1] if len(words) > 1 and words[1] != '<hidden>' else None
        label = self.label_table.new(f"{verb} {target}" if target else verb, target)
        return {'label': label}

    def label_of_batch(self, reference):
        """The label a batch was opened with, looking through the batches it is nested in."""
        batches = getattr(self, 'batches', None) or {}
        for _ in range(8):
            batch = batches.get(reference)
            if batch is None:
                return None
            if batch.get('label'):
                return batch['label']
            reference = batch.get('parent')
        return None

    def note_label(self, tokens):
        """Before a line is handled: remember which labeled command, if any, it answers."""
        tags = tokens.tags or {}
        label = tags.get('label')
        if not label and tags.get('batch'):
            label = self.label_of_batch(tags['batch'])
        self.current_label = label or None

    def finish_label(self, tokens):
        """After a line is handled: a line that carries its own label is the whole answer. A labeled batch is
        finished when it closes, and an ``ACK`` by ``prtcl_ACK``."""
        if tokens.tags and tokens.tags.get('label') and tokens.command not in ('BATCH', 'ACK'):
            self.label_table.done(tokens.tags['label'])
        self.current_label = None

    def prtcl_ACK(self, tokens):
        """``ACK``: the server did what a labeled command asked and has nothing to say about it."""
        if tokens.tags and tokens.tags.get('label'):
            self.label_table.done(tokens.tags['label'])

    def reply_context(self):
        """`` (in reply to JOIN #chan)`` while handling the answer to a labeled command, else an empty string."""
        info = self.label_table.get(self.current_label) if self.current_label else None
        return f" (in reply to {info['command']})" if info else ""

    # --- sts ------------------------------------------------------------------------------------------------------

    sts_upgrade_port = None    # Set when a plaintext connection must be redone over TLS on this port.
    _sts_configured = None     # (ssl_enabled, port) as the settings have them, while a policy overrides them.

    def sts_store(self):
        """The saved policies, read fresh from the file so every server sees what the others saved."""
        return rude_ircv3.StsStore(getattr(self, 'sts_path', None) or os.path.join(G_CONFIG_DIR, 'sts.json'))

    def sts_enabled(self):
        """False when ``sts`` is in ``disabled_capabilities``."""
        return self.cap_allowed('sts')

    def sts_undo(self):
        """Put back the address settings a policy changed, before they are read from the file again."""
        if self._sts_configured is not None:
            self.ssl_enabled, self.port = self._sts_configured
            self._sts_configured = None

    def sts_apply(self):
        """Before connecting: a host with a policy, or one that just asked for an upgrade, is reached over TLS.

        This changes only what is used for this connection. The settings file is untouched, and a policy that has
        ended or been removed leaves the configured address in use.
        """
        upgrade, self.sts_upgrade_port = self.sts_upgrade_port, None
        if self.ssl_enabled or not self.sts_enabled():
            return
        port, why = upgrade, "the server asked for it"
        if not port:
            policy = self.sts_store().policy(self.server)
            port, why = (policy['port'], "saved policy") if policy else (None, "")
        if not port:
            return
        self._sts_configured = (self.ssl_enabled, self.port)
        self.ssl_enabled, self.port = True, port
        self.add_server_message(f"Strict transport security ({why}): connecting to {self.server} with TLS on port {port}.\n")

    async def sts_check(self):
        """After the capability list: act on ``sts``.

        On a plaintext connection a ``port`` means this connection must be closed and redone over TLS (no
        registration is finished and no password sent in the clear beyond what was already sent), and ``duration`` is
        ignored. On a TLS connection ``duration`` saves, refreshes or (at 0) removes the policy, but only when the
        certificate was checked: with ``ignore_cert`` on, anyone could have answered, so nothing is saved.
        """
        value = self.server_caps.get('sts')
        if value is None or not self.sts_enabled():
            return
        policy = rude_ircv3.parse_sts(value)
        if not self.ssl_enabled:
            if policy['port'] and getattr(self, 'registering', False):
                self.sts_upgrade_port = policy['port']
                raise StsUpgrade(f"{self.server} requires TLS on port {policy['port']} (sts)")
            return
        if policy['duration'] is None:
            return
        if self.ignore_cert and not (getattr(self, 'cert_fingerprint', '') or '').strip():
            logging.info(f"{self.server_name}: sts policy not saved, the certificate is not being checked.")
            return
        store = self.sts_store()
        before = store.policy(self.server)
        if policy['duration'] == 0:
            if store.forget(self.server):
                self.add_server_message(f"Strict transport security for {self.server} was removed by the server.\n")
            return
        store.remember(self.server, self.port, policy['duration'])
        if before is None or before['port'] != self.port:
            days = max(1, round(policy['duration'] / 86400))
            self.add_server_message(f"Strict transport security saved for {self.server}: TLS only, for about {days} day{'s' if days != 1 else ''}.\n")


    # --- chathistory ----------------------------------------------------------------------------------------------

    HISTORY_PAGES = 5           # Pages fetched to catch up on a long absence, at most
    HISTORY_MAX_LINES = 5000    # Lines kept from one batch. A server that never ends one must not fill memory.
    HISTORY_TARGETS = 50

    @property
    def history_floor(self):
        """Folded tab name -> the time (Unix) of the newest line seen there. Saved with the history."""
        table = self.__dict__.get('_history_floor')
        if table is None:
            table = self.__dict__['_history_floor'] = {}
        return table

    @property
    def history_ceiling(self):
        """Folded tab name -> the time of the oldest line loaded from the server's history this session."""
        table = self.__dict__.get('_history_ceiling')
        if table is None:
            table = self.__dict__['_history_ceiling'] = {}
        return table

    @property
    def history_pending(self):
        """Folded target -> requests sent and not yet answered, oldest first."""
        table = self.__dict__.get('_history_pending')
        if table is None:
            table = self.__dict__['_history_pending'] = {}
        return table

    @property
    def seen_msgids(self):
        """Folded target -> the msgids seen there, so a line the server repeats is shown once."""
        table = self.__dict__.get('_seen_msgids')
        if table is None:
            table = self.__dict__['_seen_msgids'] = {}
        return table

    SEEN_LIMIT = 2000

    def history_cap(self):
        """The name of the chathistory capability the server acknowledged, or None."""
        enabled = getattr(self, 'enabled_caps', ())
        return next((cap for cap in rude_ircv3.CHATHISTORY_CAPS if cap in enabled), None)

    def history_active(self):
        """True when history can be asked for: the capability and the two it needs (``batch``, ``server-time``)."""
        enabled = getattr(self, 'enabled_caps', ())
        return self.history_cap() is not None and 'batch' in enabled and 'server-time' in enabled

    def history_limit(self, wanted=None):
        """How many lines to ask for: the setting (or ``wanted``), cut to the server's ``CHATHISTORY`` limit."""
        limit = int(wanted if wanted is not None else getattr(self, 'chathistory_limit', 100) or 0)
        server_max = self.isupport.get('CHATHISTORY', '')
        if limit > 0 and is_digits(server_max) and int(server_max) > 0:
            limit = min(limit, int(server_max))
        return max(limit, 0)

    def history_timestamps(self):
        """False when the server says it takes only ``msgid`` references (``MSGREFTYPES``)."""
        kinds = self.isupport.get('MSGREFTYPES', '')
        return not kinds or 'timestamp' in kinds.lower().split(',')

    def history_key(self, target):
        return self.casefold(target)

    def history_tab(self, target):
        """The name of the tab for a history target: the channel as we know it, or the private chat's tab."""
        key = self.casefold(target)
        for name in self.joined_channels:
            if self.casefold(name) == key:
                return name
        if self.is_channel(target):
            return target
        return self.dm_name(target)

    def note_history_time(self, target, when):
        """Remember the time of a line seen in ``target``: the newest is where the next catch-up starts."""
        stamp = when.timestamp()
        key = self.history_key(target)
        if stamp > self.history_floor.get(key, 0):
            self.history_floor[key] = stamp
        if stamp < self.history_ceiling.get(key, float('inf')):
            self.history_ceiling[key] = stamp   # Scrollback starts before the oldest line seen this session

    def note_seen_msgid(self, target, msgid):
        """True when ``msgid`` is new for ``target``. Remembers it."""
        seen = self.seen_msgids.setdefault(self.history_key(target), {})
        if msgid in seen:
            return False
        seen[msgid] = True
        while len(seen) > self.SEEN_LIMIT:
            del seen[next(iter(seen))]
        return True

    async def request_history(self, kind, target, *refs, limit=None, on_page=None, pages=1):
        """Ask the server for history. ``kind`` is latest, before, after, around or between.

        The answer arrives as a batch and ``apply_history`` shows it. Returns False when nothing was sent.
        """
        if not self.history_active():
            return False
        count = self.history_limit(limit)
        if count <= 0:
            return False
        request = {'kind': kind.lower(), 'target': target, 'limit': count, 'pages': pages,
                   'prepend': kind.lower() in ('before',), 'sent': time.monotonic()}
        line = rude_ircv3.chathistory_line(kind, target, *refs, limit=count)
        self.history_pending.setdefault(self.history_key(target), []).append(request)
        if not await self.send_message(line):
            self.drop_history_request(request)
            return False
        return True

    def drop_history_request(self, request):
        queue = self.history_pending.get(self.history_key(request['target']), [])
        if request in queue:
            queue.remove(request)

    def pop_history_request(self, target):
        queue = self.history_pending.get(self.history_key(target))
        return queue.pop(0) if queue else None

    async def fetch_channel_history(self, channel):
        """After we join ``channel``: everything since the newest line we have, or the latest lines the first time."""
        if self.history_limit() <= 0 or not self.history_active():
            return
        floor = self.history_floor.get(self.history_key(channel))
        if floor and self.history_timestamps():
            await self.request_history('after', channel, rude_ircv3.timestamp_ref(floor), pages=self.HISTORY_PAGES)
        else:
            await self.request_history('latest', channel, '*')

    def schedule_history(self, channel):
        """Start the history fetch for a channel without holding up the line that triggered it."""
        if self.history_active() and self.history_limit() > 0:
            spawn(self.fetch_channel_history(channel), name=f"history:{channel}")

    async def request_history_targets(self):
        """After registering: ask which private conversations had news while we were away, and fetch them."""
        if not self.history_active() or self.history_limit() <= 0 or not self.history_timestamps():
            return
        now = time.time()
        since = max(self.history_floor.values(), default=0) or now - 7 * 86400
        await self.send_message(rude_ircv3.chathistory_line(
            'targets', None, rude_ircv3.timestamp_ref(since), rude_ircv3.timestamp_ref(now + 3600), limit=self.HISTORY_TARGETS))

    def collect_history_line(self, tokens):
        """A line inside a chathistory batch is kept for ``apply_history`` and not handled as live. True when it was."""
        reference = tokens.tags.get('batch') if tokens.tags else None
        batch = self.batches.get(reference) if reference else None
        if batch is None or batch['type'] not in (*rude_ircv3.CHATHISTORY_BATCHES, *rude_ircv3.CHATHISTORY_TARGETS_BATCHES):
            return False
        if len(batch['lines']) < self.HISTORY_MAX_LINES:
            batch['lines'].append(tokens)
        return True

    def history_batch_done(self, batch):
        """``BATCH -ref`` for a chathistory batch: show what it held."""
        if batch['type'] in rude_ircv3.CHATHISTORY_TARGETS_BATCHES:
            spawn(self.apply_history_targets(batch), name="history-targets")
        else:
            spawn(self.apply_history(batch), name=f"history-apply:{batch['target']}")

    async def apply_history_targets(self, batch):
        """The conversations the server listed. Channels come through their own JOIN, so only private chats are fetched."""
        for tokens in batch['lines']:
            if tokens.command != 'CHATHISTORY' or len(tokens.params) < 2 or tokens.params[0].upper() != 'TARGETS':
                continue
            target = tokens.params[1]
            if self.is_channel(target) or self.is_own_nick(target) or self.is_info_tab(target):
                continue
            floor = self.history_floor.get(self.history_key(target))
            if floor and self.history_timestamps():
                await self.request_history('after', target, rude_ircv3.timestamp_ref(floor), pages=self.HISTORY_PAGES)
            else:
                await self.request_history('latest', target, '*')

    def history_entries(self, tokens_list, tab):
        """The messages of a batch as ``(when, sender, text, action, notice, msgid)``, oldest first, with the ones
        already shown (same msgid), ignored, or not plain text left out."""
        entries = []
        for tokens in tokens_list:
            if tokens.command not in ('PRIVMSG', 'NOTICE') or len(tokens.params) < 2 or not tokens.hostmask:
                continue
            msgid = tokens.tags.get('msgid') if tokens.tags else None
            self.note_source(tokens)   # An ignored sender's lines are kept, and hidden when drawn
            text, action = tokens.params[1], False
            if text.startswith('\x01'):
                if text[1:7].upper() != 'ACTION':
                    continue   # A CTCP request or reply is not chat
                text, action = text[7:].rstrip('\x01').lstrip(' '), True
            if msgid and not self.note_seen_msgid(tab, msgid):
                continue
            entries.append((self.message_time(tokens), tokens.hostmask.nickname, text, action,
                            tokens.command == 'NOTICE', msgid))
        entries.sort(key=lambda entry: entry[0].timestamp())   # Servers send oldest first. This only guards against one that does not.
        return entries

    @staticmethod
    def history_stamp(when):
        """``[HH:MM:SS] `` for a line from today and ``[MM-DD HH:MM:SS] `` for an older one, in local time."""
        when = when.astimezone() if when.tzinfo else when
        same_day = when.date() == datetime.now().date()
        return when.strftime('[%H:%M:%S] ' if same_day else '[%m-%d %H:%M:%S] ')

    def history_line(self, tab, when, sender, text, action, notice):
        stamp = self.history_stamp(when) if self.use_time_stamp else ''
        colored = self.ansi_color_nickname(sender)
        body = self.color_message_mentions(tab, self.green_texter(self.replace_incoming_emojis(text)))
        if action:
            return self.chat_line(sender, f"{stamp}* {colored} {body}\n")
        if notice:
            return self.chat_line(sender, f"{stamp}-{colored}- {body}\n")
        return self.chat_line(sender, f"{stamp}<{colored}> {body}\n")

    async def apply_history(self, batch):
        """Put the lines of a chathistory batch in the tab: after the lines already there, or before them for scrollback."""
        request = self.pop_history_request(batch['target'])
        tab = self.history_tab(batch['target'])
        entries = self.history_entries(batch['lines'], tab)
        kind = request['kind'] if request else 'latest'
        prepend = bool(request and request['prepend'])
        quiet = bool(request and request.get('quiet'))
        hidden = [self.should_ignore_sender(self.source_of(entry[1])) for entry in entries]
        shown = hidden.count(False)
        if shown and not self.is_channel(tab) and not self.is_info_tab(tab) and tab != self.nickname:
            await self.ensure_dm_tab(tab)
        transient = bool(request and request['kind'] in ('around', 'between'))   # A window into the middle: shown, not stored
        for when, sender, text, action, notice, msgid in entries:
            self.note_history_time(tab, when)
        lines = [self.history_line(tab, when, sender, text, action, notice) for when, sender, text, action, notice, _ in entries]
        if lines:
            heading = self.history_heading(kind, shown)
            if not transient:
                stored = self.history_for(tab)
                added = [heading, *lines] if shown else list(lines)
                for line, unseen in zip(lines, hidden):
                    line.unseen = unseen
                if prepend:
                    stored[0:0] = added
                else:
                    stored.extend(added)
                self.remember_history(tab, entries, lines, prepend)
            if kind in ('latest', 'after') and self.use_logging:
                for (when, sender, text, action, notice, _), unseen in zip(entries, hidden):
                    if unseen:
                        continue
                    self.log_message(self.server_name, tab, sender, text, is_sent=self.is_own_nick(sender),
                                     is_action=action, when=when)
            if shown:
                self.show_history(tab, heading, self.visible_lines(lines), prepend and not transient)
        elif request and not quiet and kind in ('before', 'around', 'between'):
            self.show_text(f"No more history for {tab} from the server.\n", store=False)
        for tokens in batch['lines']:
            if tokens.command == 'REDACT':   # History lists a deletion after the message it deletes
                self.prtcl_REDACT(tokens)
        # A catch-up that filled its page may have more behind it.
        if request and kind == 'after' and request['pages'] > 1 and len(batch['lines']) >= request['limit'] and batch['lines']:
            last = batch['lines'][-1].tags.get('time') if batch['lines'][-1].tags else None
            if last:
                await self.request_history('after', batch['target'], f"timestamp={last}", pages=request['pages'] - 1)

    def remember_history(self, tab, entries, lines, prepend):
        """Remember lines from history as live ones are, so they can be replied to and deleted."""
        records = [{'msgid': msgid, 'nick': sender, 'text': text, 'line': line}
                   for (_, sender, text, _, notice, msgid), line in zip(entries, lines) if msgid and not notice]
        room = self.recent_messages.setdefault(self.casefold(tab), [])
        if prepend:
            room[0:0] = records
        else:
            room.extend(records)
        del room[:-self.RECENT_MESSAGES]

    @staticmethod
    def history_heading(kind, count):
        plural = 's' if count != 1 else ''
        if kind == 'after':
            return f"\x0314--- {count} message{plural} from while you were away ---\x0F\n"
        if kind in ('around', 'between'):
            return f"\x0314--- {count} message{plural} from the server (not saved) ---\x0F\n"
        if kind == 'before':
            return f"\x0314--- {count} earlier message{plural} from the server ---\x0F\n"
        return f"\x0314--- {count} message{plural} from the server's history ---\x0F\n"

    def show_history(self, tab, heading, lines, prepend):
        """Draw history that has just been stored. Scrollback goes before what is on screen, so the tab is redrawn."""
        window = self.pop_out_window(tab)
        if window is not None:
            if not prepend:
                for line in (heading, *lines):
                    window.insert_text(line.rstrip("\n"))
            return
        if not self.is_displayed() or self.casefold(tab) != self.casefold(self.current_channel or ''):
            return
        if prepend:
            self.gui.redraw_chat(tab)
        else:
            for line in (heading, *lines):
                self.show_text(line, store=False)

    def history_failed(self, tokens):
        """``FAIL CHATHISTORY ...``: the request was refused, so it no longer waits for a batch."""
        if len(tokens.params) < 1 or tokens.params[0].upper() != 'CHATHISTORY':
            return
        names = {self.history_key(param) for param in tokens.params[1:-1]}
        for key, queue in list(self.history_pending.items()):
            if queue and (key in names or not names):
                queue.pop(0)
                return

    def load_history_floors(self):
        """Read the saved newest-line times for this server."""
        try:
            with open(self.history_floor_path(), encoding='utf-8') as f:
                data = json.load(f)
        except (OSError, ValueError):
            return
        if isinstance(data, dict):
            for key, stamp in data.items():
                if isinstance(key, str) and isinstance(stamp, (int, float)):
                    self.history_floor[key] = max(self.history_floor.get(key, 0), float(stamp))

    def history_floor_path(self):
        return os.path.join(G_CONFIG_DIR, f'{self.server_name}_chathistory.json')

    def save_history_floors(self):
        if self.history_floor:
            write_text_atomically_sync(self.history_floor_path(), json.dumps(self.history_floor, sort_keys=True), private=True)


    # --- commands -----------------------------------------------------------------------------------------------

    def history_command_target(self):
        """The tab a history command is for, or None after saying why not."""
        tab = self.command_channel
        if not tab or self.is_info_tab(tab) or tab.startswith('='):
            self.show_text("Pick a channel or a private chat first.\n", store=False)
            return None
        if not self.history_active():
            self.show_text("This server does not offer chathistory, so there is no history to fetch.\n", store=False)
            return None
        return tab

    @staticmethod
    def history_ref(text):
        """A message reference as the user typed it: ``*``, ``msgid=...``, ``timestamp=...`` or a bare ISO time."""
        if text and text[0].isdigit() and 'T' in text:
            text = f"timestamp={text}"
        return text if rude_ircv3.valid_msgref(text) else None

    async def cmd_scrollback(self, args):
        """/scrollback [count]: load older lines from the server, before the oldest this tab has."""
        tab = self.history_command_target()
        if tab is None:
            return
        if len(args) > 1 and not is_digits(args[1]):
            self.show_text("Usage: /scrollback [count]\n", store=False)
            return
        count = int(args[1]) if len(args) > 1 else None
        key = self.history_key(tab)
        before = self.history_ceiling.get(key) or time.time()
        if not await self.request_history('before', tab, rude_ircv3.timestamp_ref(before), limit=count or self.history_limit() or 100):
            self.show_text("Could not ask the server for history.\n", store=False)

    HISTORY_USAGE = ("Usage: /chathistory latest [count] | before <ref> [count] | after <ref> [count] | around <ref> [count] | "
                     "between <ref> <ref> [count] | targets <ref> <ref> [count]\n"
                     "A ref is msgid=<id>, timestamp=<time> or a time such as 2026-12-19T12:00:00Z. latest, before, after: shown "
                     "and saved. around, between: shown only.\n")

    async def cmd_chathistory(self, args):
        """/chathistory <subcommand> ...: the server's CHATHISTORY, for the current tab."""
        if len(args) < 2:
            self.show_text(self.HISTORY_USAGE, store=False)
            return
        kind, rest = args[1].lower(), args[2:]
        refs_needed = {'latest': 0, 'before': 1, 'after': 1, 'around': 1, 'between': 2, 'targets': 2}
        if kind not in refs_needed:
            self.show_text(self.HISTORY_USAGE, store=False)
            return
        count = None
        if len(rest) > refs_needed[kind] and is_digits(rest[refs_needed[kind]]):
            count = int(rest[refs_needed[kind]])
        refs = [self.history_ref(ref) for ref in rest[:refs_needed[kind]]]
        if len(refs) < refs_needed[kind] or None in refs:
            self.show_text(self.HISTORY_USAGE, store=False)
            return
        if kind == 'targets':
            if not self.history_active():
                self.show_text("This server does not offer chathistory, so there is no history to fetch.\n", store=False)
                return
            await self.send_message(rude_ircv3.chathistory_line('targets', None, *refs, limit=self.history_limit(count) or self.HISTORY_TARGETS))
            return
        tab = self.history_command_target()
        if tab is None:
            return
        if kind == 'latest':
            refs = ['*']
        if not await self.request_history(kind, tab, *refs, limit=count or self.history_limit() or 100):
            self.show_text("Could not ask the server for history.\n", store=False)


    # --- replies, reactions and typing ----------------------------------------------------------------------------

    RECENT_MESSAGES = 300     # Messages kept per tab, so a reply or reaction can name the one it is about
    PREVIEW_CHARS = 40

    @property
    def recent_messages(self):
        """Folded tab -> the last messages seen there, newest last: ``{'msgid', 'nick', 'text', 'when'}``."""
        table = self.__dict__.get('_recent_messages')
        if table is None:
            table = self.__dict__['_recent_messages'] = {}
        return table

    @property
    def typing_board(self):
        board = self.__dict__.get('_typing_board')
        if board is None:
            board = self.__dict__['_typing_board'] = rude_ircv3.TypingBoard()
        return board

    @property
    def typing_sender(self):
        sender = self.__dict__.get('_typing_sender')
        if sender is None:
            sender = self.__dict__['_typing_sender'] = rude_ircv3.TypingSender()
        return sender

    pending_reply = None   # {'tab', 'msgid', 'nick', 'text'}: the next line sent in that tab replies to this one

    def tags_enabled(self):
        return 'message-tags' in getattr(self, 'enabled_caps', ())

    def client_tag_ok(self, tag):
        """True when ``+tag`` can be sent: the server relays message tags and does not deny this one."""
        return self.tags_enabled() and rude_ircv3.client_tag_allowed(self.isupport.get('CLIENTTAGDENY'), tag)

    @staticmethod
    def plain(text):
        return rude_ircutil.strip_formatting(text or '')

    def remember_message(self, tab, tokens):
        """Keep a PRIVMSG so a later reply or reaction can find it by its msgid or by what was on screen."""
        if tokens.command != 'PRIVMSG' or not tokens.hostmask or len(tokens.params) < 2:
            return
        text = tokens.params[1]
        if text.startswith('\x01'):
            if text[1:7].upper() != 'ACTION':
                return
            text = text[7:].rstrip('\x01').lstrip(' ')
        msgid = tokens.tags.get('msgid') if tokens.tags else None
        room = self.recent_messages.setdefault(self.casefold(tab), [])
        self._unlinked = {'msgid': msgid, 'nick': tokens.hostmask.nickname, 'text': text}
        room.append(self._unlinked)
        del room[:-self.RECENT_MESSAGES]
        self.typing_board.clear(self.casefold(tab), tokens.hostmask.nickname)   # A message ends the typing

    def find_message(self, tab, msgid=None, nick=None, text=None, own=None):
        """The newest remembered message in ``tab`` that matches, or None.

        ``msgid`` is exact. Otherwise ``nick`` and the plain ``text`` must match, which is how a line on screen is
        tied back to its msgid. ``own`` True or False keeps only our own messages, or only those of others.
        """
        for message in reversed(self.recent_messages.get(self.casefold(tab), [])):
            if not message['msgid']:
                continue
            if msgid is None and self.is_hidden(message.get('line')):
                continue   # Not on screen, so it can't be the one meant
            if msgid is not None and message['msgid'] != msgid:
                continue
            if nick is not None and self.casefold(message['nick']) != self.casefold(nick):
                continue
            if text is not None and self.plain(message['text']).strip() != text.strip():
                continue
            if own is not None and self.is_own_nick(message['nick']) != own:
                continue
            return message
        return None

    def message_from_line(self, tab, block_text):
        """The remembered message a line of the chat view shows, from its text (``[12:00:00] <@bob> hello``)."""
        line = re.sub(r'^\[[^\]]*\]\s+', '', (block_text or '').strip())
        match = re.match(r'^<[^\w<>\[\]\\`_^{|}]*([^<>\s]+)>\s?(.*)$', line) or re.match(r'^\*\s(\S+)\s(.*)$', line)
        if not match:
            return None
        return self.find_message(tab, nick=match.group(1), text=match.group(2))

    def preview(self, message):
        text = ' '.join(self.plain(message['text']).split())
        return text if len(text) <= self.PREVIEW_CHARS else text[:self.PREVIEW_CHARS - 1] + '…'

    def reply_prefix(self, tab, msgid):
        """``(↪ amy: hello there…) `` for a line that replies to ``msgid``, else an empty string."""
        if not msgid:
            return ''
        original = self.find_message(tab, msgid=msgid)
        if original is None or self.is_hidden(original.get('line')):
            return '\x0314(↪ a message)\x0F '
        return f"\x0314(↪ {original['nick']}: {self.preview(original)})\x0F "

    def start_reply(self, tab, message):
        """The next line sent in ``tab`` is a reply to ``message``."""
        self.pending_reply = {'tab': tab, 'msgid': message['msgid'], 'nick': message['nick'], 'text': self.preview(message)}

    def cancel_reply(self):
        self.pending_reply = None

    def take_reply_tags(self, tab):
        """The tags that make the line about to be sent a reply, once. Empty when no reply is waiting for this tab."""
        pending = self.pending_reply
        if not pending or self.casefold(pending['tab']) != self.casefold(tab) or not self.client_tag_ok('draft/reply'):
            return None
        self.pending_reply = None
        return {'+draft/reply': pending['msgid']}

    def reply_status(self):
        """Text for the reply notice under the entry box, or an empty string."""
        pending = self.pending_reply
        if not pending or self.casefold(pending['tab']) != self.casefold(self.current_channel or ''):
            return ''
        return f"Replying to {pending['nick']}: {pending['text']}"

    async def send_tagmsg(self, target, tags):
        """``TAGMSG`` carrying client tags. False when the server does not take them."""
        if not self.tags_enabled():
            return False
        return await self.send_message(f"TAGMSG {target}", tags=tags)

    async def react_to(self, tab, message, emoji, remove=False):
        key = '+draft/unreact' if remove else '+draft/react'
        if not (self.client_tag_ok('draft/react') and self.client_tag_ok('draft/reply')):
            self.show_text("This server does not pass on reactions.\n", store=False)
            return False
        return await self.send_tagmsg(tab, {key: emoji, '+draft/reply': message['msgid']})

    # Who may be told we are typing: not services, not ZNC modules, not our own tabs.
    def typing_target(self):
        tab = self.current_channel
        if not tab or self.is_info_tab(tab) or tab.startswith('=') or tab.startswith('*'):
            return None
        if not self.is_channel(tab) and self.casefold(tab) in self._SERVICE_NICKS:
            return None
        return tab

    def entry_changed(self, text):
        """The entry box changed. Tells the others in the tab we are typing, when that is on and the server relays it."""
        if not getattr(self, 'send_typing', True) or not self.client_tag_ok('typing'):
            return
        actions = self.typing_sender.text_changed(self.typing_target() or '', text)
        self.send_typing_actions(actions)

    def typing_tick(self):
        """Called every second or so: ``paused`` once typing has stopped for a while."""
        if getattr(self, 'send_typing', True) and self.client_tag_ok('typing'):
            self.send_typing_actions(self.typing_sender.tick())

    def typing_message_sent(self):
        self.typing_sender.message_sent()

    def send_typing_actions(self, actions):
        for target, state in actions:
            spawn(self.send_tagmsg(target, {'+typing': state}), name="typing", loop=self.loop)

    def typing_label_text(self):
        """What the entry area says about others typing in the tab on screen."""
        if not getattr(self, 'show_typing', True):
            return ''
        return rude_ircv3.typing_text(self.typing_board.names(self.casefold(self.current_channel or '')))

    def prtcl_TAGMSG(self, tokens):
        """A message that is only tags: typing, a reaction. Others' tags only, since our own echo carries nothing new
        for typing, and a reaction we sent is drawn when it comes back."""
        if not tokens.hostmask or not tokens.params or not tokens.tags:
            return
        sender, target = tokens.hostmask.nickname, tokens.params[0]
        if self.is_ignored(tokens):
            return
        tab = target if self.is_channel(target) else (target if self.is_own_nick(sender) else self.dm_name(sender))
        state = tokens.tags.get('+typing')
        if state is not None and not self.is_own_nick(sender) and getattr(self, 'show_typing', True):
            self.typing_board.update(self.casefold(tab), sender, state)
        for key, verb in (('+draft/react', 'reacted'), ('+draft/unreact', 'took back')):
            emoji = tokens.tags.get(key)
            if emoji:
                self.show_reaction(tab, sender, emoji, tokens.tags.get('+draft/reply'), verb, self.message_time(tokens))

    def show_reaction(self, tab, sender, emoji, msgid, verb, when):
        original = self.find_message(tab, msgid=msgid) if msgid else None
        about = f"{original['nick']}: {self.preview(original)}" if original and not self.is_hidden(original.get('line')) else 'a message'
        stamp = when.strftime('[%H:%M:%S] ') if self.use_time_stamp else ''
        word = 'to' if verb == 'reacted' else 'from'
        line = f"{stamp}* {self.ansi_color_nickname(sender)} {verb} {emoji} {word} {about}\n"
        self.show_tab_event(tab, line)

    def show_tab_event(self, tab, line):
        """A line that is about a tab and not from anyone in it: stored, and drawn if the tab is open."""
        if not self.is_channel(tab) and not self.is_info_tab(tab):
            tab = self.dm_name(tab)
        if tab not in self.channel_messages.get(self.server, {}) and tab not in self.joined_channels:
            return   # A tab we have not got: a reaction in a channel we left, say
        self.history_for(tab).append(line)
        window = self.pop_out_window(tab)
        if window is not None:
            window.insert_text(line.rstrip("\n"))
        elif self.is_displayed() and self.casefold(tab) == self.casefold(self.current_channel or ''):
            self.show_text(line, store=False)

    async def cmd_react(self, args, remove=False):
        """/react <emoji> [nick]: react to the last message in this tab, or the last one from ``nick``."""
        tab = self.sendable_channel()
        if tab is None:
            return
        name = 'unreact' if remove else 'react'
        if len(args) < 2 or len(args) > 3:
            self.show_text(f"Usage: /{name} <emoji> [nick]\n", store=False)
            return
        message = self.find_message(tab, nick=args[2] if len(args) == 3 else None)
        if message is None:
            self.show_text("No message to react to here that the server gave an id.\n", store=False)
            return
        await self.react_to(tab, message, args[1], remove=remove)

    async def cmd_reply(self, args):
        """/reply [text]: reply to the last message from someone else in this tab. With no text, drop a waiting reply."""
        tab = self.sendable_channel()
        if tab is None:
            return
        if len(args) < 2:
            self.cancel_reply()
            self.show_text("Reply cancelled.\n", store=False)
            return
        message = self.find_message(tab, own=False)
        if message is None or not self.client_tag_ok('draft/reply'):
            self.show_text("There is nothing here to reply to, or the server does not pass on replies.\n", store=False)
            return
        self.start_reply(tab, message)
        stamp = datetime.now().strftime('[%H:%M:%S] ') if self.use_time_stamp else ""
        await self.handle_user_input(rude_ircutil.text_after(args, 1), stamp)


class StsUpgrade(ConnectionError):
    """The server asked for the connection to be made again over TLS. ``connect`` catches it and does so."""
