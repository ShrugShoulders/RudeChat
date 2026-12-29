"""CAP negotiation, SASL, batches and the other IRCv3 pieces. Mixed into ``RudeChatClient``."""
import asyncio
import codecs
from datetime import datetime
import logging
import os
import ssl
import time

from rudechat4.Client import rude_ircutil, rude_ircv3, rude_sasl
from rudechat4.Util.send_limiter import SendLimiter


class CapabilitiesMixin:
    """CAP negotiation, SASL, batches and the other IRCv3 pieces."""

    # Capabilities worth asking for when the server lists them. away-notify, account-notify,
    # extended-join and sasl are requested separately.
    # The capabilities whose ACK or NAK ends the negotiation
    CAP_MAIN = ('away-notify', 'account-notify', 'extended-join', 'sasl')

    CAP_EXTRAS = ('server-time', 'multi-prefix', 'userhost-in-names', 'chghost', 'setname', 'account-tag', 'invite-notify', 'message-tags', 'echo-message', 'batch', 'labeled-response', 'chathistory', 'draft/chathistory', 'znc.in/self-message', 'znc.in/playback', 'draft/read-marker', 'draft/message-redaction')

    # Values from ISUPPORT that change how names are compared and how targets are read.
    casemapping = 'rfc1459'

    statusmsg = ''

    def cap_reset(self):
        """Forget what the last connection negotiated. Called for every new connection."""
        self.handler_failures = set()  # Commands whose handler failed on this connection, so the user hears of each once.
        self.server_caps = {}      # Capability name -> value, as the server listed it.
        self.enabled_caps = set()  # Capabilities the server acknowledged.
        self.isupport = {}         # Every ISUPPORT token: name -> value.
        self.casemapping = 'rfc1459'
        self.statusmsg = ''
        self.cap_end_sent = False  # CAP END is sent once per connection, whatever the replies.
        self.znc_noticed = False   # A ZNC was recognised on this connection and the user told.
        self.monitored = {}        # Nicknames we asked the server to MONITOR on this connection, by folded name.
        self.cap_requested = set() # Capabilities already asked for, so a repeated LS or NEW doesn't ask again.
        self.send_limiter = SendLimiter(*self.limiter_settings())  # Paces what the user types. A new bucket per connection.
        self.rejoin_times = {}     # Folded channel -> when we were kicked and rejoined, for the rejoin limit.
        self.batches = {}          # Open IRCv3 batches: reference -> {type, params, parent, opened, channels}.
        self.last_msgid = {}       # Folded target -> the msgid tag of the last message seen there (message-tags).
        self.rx_decoder = codecs.getincrementaldecoder('utf-8')(errors=rude_ircutil.LEGACY_FALLBACK)  # Bytes of a character cut by a read boundary wait here.
        self.ircv3_reset()         # Labels, typing, history requests and the rest of the IRCv3 state.

    async def cap_end(self):
        """End capability negotiation. The server needs it once, however many ACKs and NAKs arrive."""
        if self.cap_end_sent:
            return
        self.cap_end_sent = True
        await self.send_message("CAP END")

    def cap_read_list(self, text):
        """Remember the capabilities of a LS or NEW list."""
        for item in text.split():
            name, _, value = item.partition('=')
            self.server_caps[name.lower()] = value
            if name.lower().startswith('znc.in/') and hasattr(self, 'znc_detected'):
                self.znc_detected()  # Only a ZNC lists these

    def decode_received(self, data):
        """Text of the bytes just read from the server.

        A read can end in the middle of a character. Decoding each read alone dropped that character,
        so the decoder keeps the first part of it until the rest arrives. Bytes that are not UTF-8 are
        read as Windows-1252. One decoder serves a whole connection and starts over with the next one.
        """
        decoder = getattr(self, 'rx_decoder', None)
        if decoder is None:
            decoder = self.rx_decoder = codecs.getincrementaldecoder('utf-8')(errors=rude_ircutil.LEGACY_FALLBACK)
        return decoder.decode(data)

    def cap_extras_wanted(self):
        """The extra capabilities the server lists and we have not asked for yet, the user's own included."""
        own = [cap for cap in self.cap_list('request_capabilities')
               if cap not in self.CAP_EXTRAS and cap not in self.CAP_MAIN]
        return [cap for cap in (*self.CAP_EXTRAS, *own)
                if not (cap == 'draft/chathistory' and 'chathistory' in self.server_caps)   # The ratified name wins
                and self.cap_allowed(cap) and cap in self.server_caps
                and cap not in self.enabled_caps and cap not in self.cap_requested]

    def cap_list(self, setting):
        """The capability names in ``request_capabilities`` or ``disabled_capabilities``."""
        return list(dict.fromkeys((getattr(self, setting, '') or '').replace(',', ' ').lower().split()))

    def cap_allowed(self, cap):
        """False for a capability the user turned off. ``sasl`` is left to its own setting."""
        return cap not in self.cap_list('disabled_capabilities')

    async def cap_request(self, cap):
        """Ask for one capability, once per connection. The answer takes a moment, and in that time a
        second LS or NEW line would otherwise ask again and get a second ACK."""
        if cap in self.cap_requested or not self.cap_allowed(cap):
            return
        self.cap_requested.add(cap)
        await self.send_message(f'CAP REQ :{cap}')

    def casefold(self, text):
        return rude_ircutil.casefold(text, self.casemapping)

    def limiter_settings(self):
        """``(burst, interval in seconds)`` from the config. A client without the settings is not limited."""
        return getattr(self, 'send_burst', 4), getattr(self, 'send_interval_ms', 0) / 1000

    async def pace(self, seconds):
        """The pause between lines of a multi-line send. The send limiter does this when it is on."""
        if not self.send_limiter.active:
            await asyncio.sleep(seconds)

    def echo_message_active(self):
        """True when the server echoes our own messages back (``echo-message``)."""
        return 'echo-message' in getattr(self, 'enabled_caps', ())

    def local_echo(self):
        """True when a line we send must be shown, stored and logged by the sender itself.

        With ``echo-message`` the server sends the line back and ``show_own_message`` does that, so doing it
        at the sending site as well would show every line twice.
        """
        return not self.echo_message_active()

    def is_own_nick(self, nickname):
        return bool(nickname) and self.casefold(nickname) == self.casefold(self.nickname)

    def is_own_line(self, tokens):
        """True for a PRIVMSG or NOTICE that we sent: the server's echo, or through ZNC, another client's.

        With ``znc.in/self-message`` alone, a line from our nick *to* our nick stays an ordinary one.
        """
        if not tokens.hostmask or not self.is_own_nick(tokens.hostmask.nickname):
            return False
        if self.echo_message_active():
            return True
        return 'znc.in/self-message' in getattr(self, 'enabled_caps', ()) and not self.is_own_nick(tokens.params[0])

    def note_playback_time(self, tokens):  # ZNC's way. The chathistory times are kept per tab by note_history_time.
        """Remember the newest server-time seen, which is where the next ZNC playback starts."""
        if 'znc.in/playback' in getattr(self, 'enabled_caps', ()) and tokens.tags and tokens.tags.get('time'):
            when = rude_ircutil.parse_server_time(tokens.tags['time'])
            if when is not None:
                self.playback_since = max(self.playback_since, when.timestamp())

    async def request_playback(self):
        """Ask ZNC's playback module for what arrived since the last line we have.

        With the capability on, ZNC no longer replays its buffers by itself, so this has to follow every
        connect. ``playback_from`` was taken before connecting, so lines that arrive while registering don't
        move it past the gap. It starts a millisecond late: ZNC's times are finer than the ones it sends.
        """
        if 'znc.in/playback' in self.enabled_caps:
            since = self.playback_from + 0.001 if self.playback_from else 0
            await self.send_message(f'PRIVMSG *playback :Play * {since:.3f}' if since else 'PRIVMSG *playback :Play * 0')

    # A server that never closes a batch must not make the table grow, so there is a limit on how many are
    # kept and on how long one is kept.
    MAX_OPEN_BATCHES = 64

    BATCH_LIFETIME_SECONDS = 300

    # Batch types whose joins and quits are shown as one line per channel.
    GROUPED_BATCHES = ('netsplit', 'netjoin')

    def prtcl_BATCH(self, tokens):
        """``BATCH +ref type [params]`` opens a batch and ``BATCH -ref`` closes it."""
        if not tokens.params or len(tokens.params[0]) < 2:
            return
        sign, reference = tokens.params[0][0], tokens.params[0][1:]
        if sign == '+' and len(tokens.params) >= 2:
            now = time.monotonic()
            for old in [ref for ref, batch in self.batches.items() if now - batch['opened'] > self.BATCH_LIFETIME_SECONDS]:
                del self.batches[old]
            if len(self.batches) >= self.MAX_OPEN_BATCHES:
                del self.batches[next(iter(self.batches))]  # The oldest one.
            self.batches[reference] = {
                'type': tokens.params[1].lower(), 'params': tokens.params[2:], 'opened': now,
                'target': tokens.params[2] if len(tokens.params) > 2 else None, 'lines': [],
                'parent': tokens.tags.get('batch') if tokens.tags else None, 'channels': {},
                'label': tokens.tags.get('label') if tokens.tags else None}
        elif sign == '-':
            batch = self.batches.pop(reference, None)
            if batch and batch.get('label'):
                self.label_table.done(batch['label'])   # The whole answer to a labeled command has arrived.
            if batch and batch['type'] in self.GROUPED_BATCHES:
                self.show_batch_summary(batch)
            elif batch and batch['type'] in (*rude_ircv3.CHATHISTORY_BATCHES, *rude_ircv3.CHATHISTORY_TARGETS_BATCHES):
                self.history_batch_done(batch)

    def batch_for(self, tokens):
        """The open netsplit or netjoin batch a line belongs to, or None. A nested batch counts through its parent."""
        batches = getattr(self, 'batches', None)
        reference = tokens.tags.get('batch') if (batches and tokens.tags) else None
        for _ in range(8):  # Nesting is shallow. The limit only guards against a loop in the table.
            batch = batches.get(reference) if reference else None
            if batch is None or batch['type'] in self.GROUPED_BATCHES:
                return batch
            reference = batch['parent']
        return None

    def group_in_batch(self, tokens, channel, nickname):
        """Count a join or quit that is part of a netsplit or netjoin batch. True when it is, so the caller
        does not show it on its own. Nothing but the display changes: the user lists are updated as usual."""
        batch = self.batch_for(tokens)
        if batch is None:
            return False
        batch.setdefault('when', self.message_time(tokens))   # The summary is stamped with the first of its lines
        nicks = batch['channels'].setdefault(channel, [])
        if nickname not in nicks:
            nicks.append(nickname)
        return True

    SUMMARY_NAMES = 5

    def show_batch_summary(self, batch):
        """One line in each channel for the users of a netsplit or netjoin that has ended."""
        if not self.show_join_part_quit_nick:
            return
        split = batch['type'] == 'netsplit'
        servers = " ⇄ ".join(batch['params'][:2]) if batch['params'] else "the network"
        for channel, nicks in batch['channels'].items():
            names = ", ".join(self.ansi_color_nickname(nick) for nick in nicks[:self.SUMMARY_NAMES])
            more = len(nicks) - self.SUMMARY_NAMES
            names += f" and {more} more" if more > 0 else ""
            stamp = self.event_stamp(when=batch.get('when'))
            count = f"{len(nicks)} user{'s' if len(nicks) != 1 else ''}"
            if split:
                text = f"{stamp}\x0304(←)\x0F Netsplit {servers}: {count} left {channel}: {names}\n"
            else:
                text = f"{stamp}\x0312(→)\x0F Netjoin {servers}: {count} came back to {channel}: {names}\n"
            self.history_for(channel).append(text)
            if channel in self.gui.popped_out_channels.get(self.server_name, []):
                self.pipe_mode_to_pop_out(text, channel)
            elif channel == self.current_channel and self.is_displayed():
                self.show_text(text, store=False)

    def note_msgid(self, target, tokens):
        """Remember the ``msgid`` tag of a message, for ``chathistory`` and replies later."""
        msgid = tokens.tags.get('msgid') if tokens.tags else None
        if msgid:
            self.last_msgid[self.casefold(target)] = msgid
            self.note_seen_msgid(target, msgid)   # A line the server sends again as history is not shown twice
        self.remember_message(target, tokens)   # For replies and reactions
        if tokens.tags and tokens.tags.get('time'):
            when = rude_ircutil.parse_server_time(tokens.tags['time'])
            if when is not None:
                self.note_history_time(target, when)

    def message_time(self, tokens):
        """When a message was sent: the server-time tag if the server gave one, else now."""
        value = tokens.tags.get('time') if tokens.tags else None
        return rude_ircutil.parse_server_time(value) or datetime.now()

    def sasl_reset(self):
        """Forget the SASL state of the last connection. Called for every new connection."""
        self.sasl_server_mechs = None   # What the server offers, or None while unknown.
        self.sasl_candidates = []       # Mechanisms still to try, best first.
        self.sasl_mech = None           # The exchange in progress.
        self.sasl_reader = rude_sasl.ChallengeReader()
        self.sasl_challenged = False    # The server answered the current mechanism with a challenge.
        self.sasl_started = False
        self.sasl_stop = False          # A local error ended the exchange. Do not try another mechanism.
        self.sasl_gave_up = False       # No mechanism could be started.
        self.sasl_ecdsa_private = None  # The loaded ECDSA key, when sasl_ecdsa_key names one that loads.

    def load_sasl_client_cert(self, context):
        """Present the SASL client certificate during the TLS handshake, when one is configured."""
        self.sasl_cert_loaded = False
        cert = (self.sasl_cert or '').strip()
        if not self.sasl_enabled or not cert:
            return
        cert = os.path.expanduser(cert)
        key = os.path.expanduser((self.sasl_key or '').strip()) or None
        try:
            # An encrypted key would make OpenSSL ask for a passphrase on the terminal. Refuse instead.
            context.load_cert_chain(cert, key, password=lambda: b'')
            self.sasl_cert_loaded = True
        except (OSError, ssl.SSLError, ValueError) as e:
            self.add_server_message(f"Could not load the SASL client certificate ({type(e).__name__}). It must be a PEM file without a passphrase.\n")
            logging.error(f"Could not load the SASL client certificate: {type(e).__name__}")

    def load_sasl_ecdsa_key(self):
        """Read the ECDSA key named by ``sasl_ecdsa_key``. Says why in the chat when it can't be used."""
        self.sasl_ecdsa_private = None
        path = (self.sasl_ecdsa_key or '').strip()
        if not path:
            return
        try:
            self.sasl_ecdsa_private = rude_sasl.load_ecdsa_key(os.path.expanduser(path))
        except rude_sasl.SaslError as e:
            self.add_server_message(f"Could not use the SASL ECDSA key: {e}\n")
            logging.error(f"{self.server_name}: Could not use the SASL ECDSA key: {e}")

    def sasl_read_cap_list(self, text):
        """Remember the mechanisms a ``sasl=`` capability value lists."""
        for cap in text.split():
            if cap.lower().startswith('sasl='):
                self.sasl_server_mechs = rude_sasl.parse_mechanisms(cap[5:])

    def sasl_update_server_mechs(self, tokens):
        """Numeric 908 lists what the server accepts. Drop candidates it does not offer."""
        if len(tokens.params) < 2:
            return
        mechs = rude_sasl.parse_mechanisms(tokens.params[1])
        if mechs:
            self.sasl_server_mechs = mechs
            self.sasl_candidates = [name for name in self.sasl_candidates if name in mechs]
            logging.info(f"{self.server_name}: The server accepts these SASL mechanisms: {', '.join(mechs)}")
            self.add_server_message(f"The server accepts these SASL mechanisms: {', '.join(mechs)}")

    async def sasl_start(self):
        """Pick the mechanisms to try once the server has accepted the sasl capability."""
        if self.sasl_started:
            return
        self.sasl_started = True
        self.load_sasl_ecdsa_key()
        names, reason = rude_sasl.build_candidates(
            self.sasl_mechanism, self.sasl_server_mechs,
            have_cert=self.sasl_cert_loaded,
            have_password=bool(self.sasl_username and self.sasl_password),
            have_ecdsa_key=self.sasl_ecdsa_private is not None and bool(self.sasl_username))
        if not names:
            logging.warning(f"{self.server_name}: SASL was not started: {reason}")
            self.add_server_message(f"SASL was not started: {reason}")
            await self.sasl_give_up()
            return
        self.sasl_candidates = names
        if not await self.sasl_start_next():
            await self.sasl_give_up()

    async def sasl_start_next(self):
        """Send AUTHENTICATE for the next mechanism that can be built. Returns False when none is left."""
        while self.sasl_candidates:
            name = self.sasl_candidates.pop(0)
            try:
                mech = rude_sasl.create_mechanism(name, self.sasl_username or '', self.sasl_password or '',
                                                  ecdsa_key=self.sasl_ecdsa_private)
            except rude_sasl.SaslError as e:
                logging.warning(f"{self.server_name}: SASL {name} skipped: {e}")
                self.add_server_message(f"SASL {name} skipped: {e}")
                continue
            if name == 'PLAIN' and not self.ssl_enabled:
                self.add_server_message("Warning: SASL PLAIN over a connection without TLS sends your password in the clear.\n")
            self.sasl_mech = mech
            self.sasl_challenged = False
            self.sasl_reader.reset()
            logging.info(f"{self.server_name}: Trying SASL mechanism {name}.")
            self.add_server_message(f"SASL: trying {name}")
            await self.send_message(f"AUTHENTICATE {name}")
            return True
        return False

    async def sasl_give_up(self):
        """End negotiation without authenticating, so the server can finish registration."""
        self.sasl_gave_up = True
        self.sasl_mech = None
        await self.cap_end()

    async def sasl_try_next(self, tokens):
        """Handle 902, 904, 905 or 906. Returns True when another mechanism was started.

        902 (the nick is locked) and 905 (the message was too long) are final, so they never start another.

        A mechanism that checks a password is not followed by another one once the server has
        started its exchange, because the failure may be a wrong password and a second try
        counts as a second failed login.
        """
        failed = self.sasl_mech
        self.sasl_mech = None
        self.sasl_reader.reset()
        if failed is None or not self.sasl_enabled or self.sasl_stop or tokens.command in ("902", "905"):
            return False
        if self.sasl_challenged and failed.password_based:
            return False
        return await self.sasl_start_next()

    async def prtcl_AUTHENTICATE(self, tokens): 
        """Handle SASL authentication"""
        if not self.sasl_enabled:
            self.add_server_message("SASL is not enabled.\n")
            return  # Skip SASL if it's not enabled
        if self.sasl_mech is None or not tokens.params:
            return
        try:
            challenge = self.sasl_reader.feed(tokens.params[0])
            if challenge is None:
                return  # More pieces of this challenge are coming.
            self.sasl_challenged = True
            # SCRAM's key derivation can take over a second for a large iteration count, so it runs
            # in a thread. The window and the other connections keep going meanwhile.
            payload = await asyncio.to_thread(self.sasl_mech.respond, challenge)
            for line in rude_sasl.encode_authenticate(payload):
                await self.send_message(f"AUTHENTICATE {line}")
        except rude_sasl.SaslError as e:
            # Stop here: a bad server signature or nonce must not be retried with another mechanism.
            self.add_server_message(f"SASL {self.sasl_mech.name} stopped: {e}\n")
            logging.error(f"SASL {self.sasl_mech.name} stopped: {e}")
            self.sasl_stop = True
            self.sasl_reader.reset()
            await self.send_message("AUTHENTICATE *")

    async def prtcl_CAP(self, tokens):
        """Handle CAPability negotiations"""
        if "LS" in tokens.params:
            self.sasl_read_cap_list(tokens.params[-1])
            self.cap_read_list(tokens.params[-1])
            self.add_server_message(f"Capabilities offered: {tokens.params[-1]}")
            if len(tokens.params) >= 4 and tokens.params[2] == '*':
                return  # A multi-line list. Ask for capabilities after its last line.
            await self.sts_check()   # May end this connection: a plaintext one is redone over TLS
            await self.release_registration()
            await self.cap_request('away-notify')
            await self.cap_request('account-notify')
            await self.cap_request('extended-join')
            for cap in self.cap_extras_wanted():
                await self.cap_request(cap)
            if self.sasl_enabled:
                await self.send_message("CAP REQ :sasl")
            elif not self.cap_requested.intersection(self.CAP_MAIN):
                await self.cap_end()  # No ACK is coming that would end the negotiation.

        # Check if the server has acknowledged a capability request
        elif "ACK" in tokens.params:
            try:
                acknowledged_capabilities = tokens.params[2].split()
                for cap in acknowledged_capabilities:
                    if cap.startswith('-'):
                        self.enabled_caps.discard(cap[1:].lower())
                        self.cap_requested.discard(cap[1:].lower())
                    else:
                        self.enabled_caps.add(cap.lower())
                logging.info(f"{self.server_name}: Server acknowledged {' '.join(acknowledged_capabilities)}.")
                self.add_server_message(f"Capabilities enabled: {' '.join(acknowledged_capabilities)}")
                if not any(cap.lstrip('-').lower() in self.CAP_MAIN for cap in acknowledged_capabilities):
                    # Extra capabilities only. The ACKs of the main ones end the negotiation.
                    return

                # Handle away-notify ACK
                if "away-notify" in acknowledged_capabilities and not self.away_notify:
                    self.away_notify = True

                # Handle account-notify ACK
                if "account-notify" in acknowledged_capabilities and not self.account_notify:
                    self.account_notify = True

                if "extended-join" in acknowledged_capabilities and not self.extended_join:
                    self.extended_join = True

                # Handle SASL ACK
                if "sasl" in acknowledged_capabilities and self.sasl_enabled:
                    await self.sasl_start()

                if not self.sasl_enabled:
                    await self.cap_end()
                self.gui.scroll_on_channel_click()

            except Exception as e:
                logging.error(f"Error1 in handle_cap ACK block: {e}")

        # Handle capability rejection (NAK) if needed...
        elif "NAK" in tokens.params:
            try:
                rejected_capabilities = tokens.params[2].split()
                logging.warning(f"{self.server_name}: Server refused {' '.join(rejected_capabilities)}.")
                self.add_server_message(f"Capabilities refused: {' '.join(rejected_capabilities)}")
                if not any(cap.lower() in self.CAP_MAIN for cap in rejected_capabilities):
                    return  # An extra we could do without. It must not end the negotiation for the main ones.

                if "away-notify" in rejected_capabilities:
                    self.add_server_message(f"{self.server_name}: Server denied away-notify capability.\n")
                    self.away_notify = False

                if "account-notify" in rejected_capabilities:
                    self.add_server_message(f"{self.server_name}: Server denied account-notify capability.\n")
                    self.account_notify = False

                if "extended-join" in rejected_capabilities:
                    self.add_server_message(f"{self.server_name}: Server denied extended-join capability.\n")
                    self.extended_join = False

                if "sasl" in rejected_capabilities:
                    self.add_server_message(f"{self.server_name}: Server denied SASL capability.\n")
                    self.sasl_enabled = False

                if not self.sasl_enabled:
                    await self.cap_end()
                self.gui.scroll_on_channel_click()

            except Exception as e:
                logging.error(f"Error2 in handle_cap NAK block: {e}")

        elif "DEL" in tokens.params:
            try:
                for cap in tokens.params[-1].split():
                    cap = cap.lower()
                    self.server_caps.pop(cap, None)
                    self.enabled_caps.discard(cap)
                    self.cap_requested.discard(cap)
                    match cap:
                        case "away-notify": self.away_notify = False
                        case "account-notify": self.account_notify = False
                        case "extended-join": self.extended_join = False
            except Exception as e:
                logging.error(f"Error4 in handle_cap DEL block: {e}")

        elif "NEW" in tokens.params:
            try:
                self.sasl_read_cap_list(tokens.params[-1])
                self.cap_read_list(tokens.params[-1])
                await self.sts_check()   # A new or changed policy refreshes the saved one
                # The names come in the last parameter, one string such as "away-notify account-notify".
                # A server that adds a capability later is asked for it like the one that listed it at the start.
                # Registration is over by now, so there is no CAP END to send.
                announced = {item.partition('=')[0].lower() for item in tokens.params[-1].split()}
                already_on = {"away-notify": self.away_notify, "account-notify": self.account_notify,
                              "extended-join": self.extended_join}
                for cap, enabled in already_on.items():
                    if cap in announced and not enabled:
                        await self.cap_request(cap)
                for cap in self.cap_extras_wanted():
                    await self.cap_request(cap)

            except Exception as e:
                logging.error(f"Error3 in handle_cap NEW block: {e}")
