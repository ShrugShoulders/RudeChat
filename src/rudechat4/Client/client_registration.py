"""What happens between the socket opening and the channels being joined. Mixed into ``RudeChatClient``."""
import asyncio
import logging
import random
import time

import irctokens

from rudechat4.Client import rude_ircutil
from rudechat4.Client.client_ircv3 import StsUpgrade
from rudechat4.Client.client_znc import ZncLoginRefused


class RegistrationRefused(ConnectionError):
    """The server turned the registration down for a reason trying again won't change: a wrong server password
    (464), a ban (465) or a nickname it calls erroneous (432). Not retried by ``reconnect``."""


class Registration:
    """One run through registration: reads server lines until ``client`` is ready.

    Non-ZNC connections finish, join the auto-join channels and return once the server has sent 001, 005
    and the end of the MOTD (376 or 422), and authentication (SASL or NickServ) has finished or failed.
    ZNC connections keep their own buffering and sync timer. Make a new one for each connection.
    """

    SYNC_TIMEOUT = 0.30  # seconds of quiet that end a ZNC sync
    MAX_WAIT_TIME = 60
    READ_TIMEOUT = 5  # seconds without data before the periodic checks run
    CAP_WAIT = 10  # seconds to wait for the capability list before sending a held password anyway
    NICKSERV_WAIT = 5  # seconds to wait for NickServ to answer before joining anyway
    NICKSERV_DONE_WORDS = (
        "identified", "recognized", "recognised", "password accepted",
        "invalid password", "incorrect password", "isn't registered",
        "is not registered", "not a registered",
    )

    def __init__(self, client):
        self.client = client
        self.buffer = ""  # Text read but not processed yet
        self.sync = True
        self.got_001 = False
        self.got_005 = False
        self.motd_received = False
        self.sasl_authenticated = False
        self.sasl_failed = False
        self.logged_in = False
        self.nickserv_done = False
        self.nickserv_sent_at = None
        self.znc_nick_adopted = False
        self.last_366_time = None
        self.privmsg_tokens = []
        self.names_tokens = []
        self.topic_tokens = []

    async def run(self):
        """Read until registration is done. Unprocessed text is left in ``client._rx_leftover`` for the
        main receive loop."""
        client = self.client
        client.registering = True  # The chat view stays as it is until "Connected". The server's text is kept in its tab.
        start_time = asyncio.get_running_loop().time()
        try:
            while True:
                # While a ZNC sync is winding down, poll at the sync timeout instead of the long default.
                winding_down = client.znc_connection and self.last_366_time is not None
                read_timeout = self.SYNC_TIMEOUT if winding_down else self.READ_TIMEOUT
                try:
                    data = await asyncio.wait_for(client.reader.read(4096), read_timeout)
                except asyncio.TimeoutError:
                    data = None  # Nothing arrived. Fall through to the periodic checks below.

                if data is not None and await self.process(data):
                    return

                # A server that ignores CAP never answers it, and is waiting for NICK and USER.
                if client.registration_held and asyncio.get_running_loop().time() - start_time >= self.CAP_WAIT:
                    await client.release_registration()

                # Runs after each read, and after a quiet READ_TIMEOUT. NickServ may have gone silent.
                if await self.try_finish():
                    return

                if client.znc_connection and self.check_timeout():
                    await self.replay_znc_sync()
                    return

                # Check for overall timeout
                if asyncio.get_running_loop().time() - start_time > self.MAX_WAIT_TIME:
                    await self.give_up()
                    return
        finally:
            client.registering = False
            client._rx_leftover = self.buffer

    async def process(self, data):
        """Handle every whole line in ``data``. True means registration is over."""
        client = self.client
        if not data:
            raise ConnectionError("Connection lost while waiting for the welcome message.")

        self.buffer += client.decode_received(data)
        if rude_ircutil.drop_runaway(self.buffer) != self.buffer:
            logging.error("Dropped a run of data with no line break while waiting for the welcome message.")
            self.buffer = ""
        while "\n" in self.buffer:
            line, self.buffer = rude_ircutil.split_line(self.buffer)
            try:
                tokens = irctokens.tokenise(line)
            except (ValueError, IndexError) as e:
                # A blank or malformed line must not abort registration.
                logging.error(f"Skipping unparsable line during registration: {e} line: {line!r}")
                continue
            if self.check_timeout() and client.znc_connection:
                await self.replay_znc_sync()
                return True

            try:
                if await self.handle(tokens, line):
                    return True
            except OSError:
                raise  # Lost connection. Let wait_for_welcome and the caller deal with it.
            except Exception as e:
                # One bad line must not stop registration and the auto-join.
                logging.error(f"Error handling {tokens.command} in registration: {e}. Token: {tokens}")

            if await self.try_finish():
                return True

            if self.check_timeout() and client.znc_connection:
                await self.replay_znc_sync()
                return True
        return False

    async def handle(self, tokens, line):
        """Act on one server line. True means registration is over."""
        client = self.client
        if tokens.command in ("421", "451"):   # The server has no CAP command
            await client.release_registration()
        match tokens.command:
            case "WALLOPS": await client.bprtcl_to_server(tokens)
            case "ACCOUNT": client.prtcl_ACCOUNT(tokens)
            case "AWAY": client.prtcl_AWAY(tokens)
            case "NOTICE":
                client.gui.scroll_on_channel_click()
                invalid_password = client.prtcl_NOTICE(tokens)
                sender = tokens.hostmask.nickname.lower() if tokens.hostmask else ""
                if sender == "nickserv" and self.nickserv_sent_at is not None:
                    text = tokens.params[1].lower() if len(tokens.params) > 1 else ""
                    if invalid_password or any(word in text for word in self.NICKSERV_DONE_WORDS):
                        self.nickserv_done = True
            case "CAP": await client.prtcl_CAP(tokens)
            case "AUTHENTICATE":
                await client.prtcl_AUTHENTICATE(tokens)
            case "903":
                await client.prtcl_903()
                self.sasl_authenticated = True
            case "907":
                client.add_server_message("The server says you are already authenticated.\n")
                self.sasl_authenticated = True
                if client.sasl_enabled:
                    await client.cap_end()
            case "908":
                client.sasl_update_server_mechs(tokens)
            case "902" | "904" | "905" | "906":
                if not await client.sasl_try_next(tokens):
                    # SASL failed. Without CAP END the server never finishes registration.
                    self.sasl_failed = True
                    reason = tokens.params[-1] if len(tokens.params) > 1 else ""
                    client.add_server_message(f"SASL authentication failed ({tokens.command}). {reason}\n")
                    if client.sasl_enabled:
                        await client.cap_end()
            case "001":
                client.is_connected = True
                # The server may have cut the nick to NICKLEN or changed it, so take the one it welcomed.
                welcomed = tokens.params[0] if tokens.params else ""
                if welcomed and welcomed != "*" and welcomed != client.nickname:
                    await client.change_nickname(welcomed, is_from_token=True)
                if client.znc_connection:
                    self.reset_timer("")
                client.add_server_message(f'Connected to the server: {client.server}:{client.port}\n')
                self.got_001 = True
                client.gui.scroll_on_channel_click()
                client.gui.master.chat_upload_file_action.setEnabled(True)
                client.gui.text_field.setPlaceholderText("Type here...")
                if len(tokens.params) > 1:
                    client.add_server_message(tokens.params[-1])   # The server's welcome
            case "002" | "003" | "004":
                if client.znc_connection:
                    self.reset_timer("")
                client.server_message_handler(tokens)
            case "005":
                if client.znc_connection:
                    self.reset_timer("")
                client.prtcl_005(tokens)
                client.server_message_handler(tokens)
                client.isupport_flag = True
                self.got_005 = True
                client.gui.scroll_on_channel_click()
            case "251" | "252" | "253" | "254" | "255" | "265":
                client.server_message_handler(tokens)
                self.reset_timer("")
            case "311" | "312" | "313" | "317" | "319" | "301" | "671" | "338" | "318" | "330" | "310" | "320" | "335" | "275" | "276" | "307" | "378" | "379":
                await client.bprtcl_whois_replies(tokens)
                self.reset_timer("")
            case "PART": client.prtcl_PART(tokens)
            case "QUIT": client.prtcl_QUIT(tokens)
            case "NICK":
                # ZNC tells the client its network nickname with a NICK from the one the client logged in with.
                # Only that one line, once, is about you. Anyone else's change is an ordinary NICK.
                source_nick = tokens.hostmask.nickname if tokens.hostmask else ""
                login_nick = getattr(client, "znc_user", None) or ""
                if (client.znc_connection and not self.znc_nick_adopted and source_nick and login_nick
                        and client.casefold(source_nick) == client.casefold(login_nick)
                        and client.casefold(source_nick) != client.casefold(client.nickname)):
                    await client.change_nickname(tokens.params[0], is_from_token=True)
                    client.away_clean()
                    self.znc_nick_adopted = True
                else:
                    await client.prtcl_NICK(tokens)
            case "JOIN":
                if client.znc_connection:
                    client.join_znc_channel(tokens)
                    self.reset_timer("#")
            case "PRIVMSG":
                if client.znc_connection:
                    self.privmsg_tokens.append(tokens)
                    self.reset_timer("")
                else:
                    await client.prtcl_PRIVMSG(tokens)
            case "MODE": client.prtcl_MODE(tokens)
            case "305" | "306": pass
            case "328": await client.bprtcl_to_server(tokens)
            case "332" | "333" | "TOPIC":
                if client.znc_connection:
                    self.topic_tokens.append(tokens)
                    self.reset_timer("")
                else:
                    client.bprtcl_topic(tokens)
            case "353":  # NAMES list
                if client.znc_connection:
                    self.names_tokens.append(tokens)
                    self.reset_timer("")
                else:
                    client.prtcl_353(tokens)
            case "366":  # End of NAMES list
                if client.znc_connection:
                    self.names_tokens.append(tokens)
                    self.reset_timer("")
                else:
                    client.prtcl_366(tokens)
            case "250": client.bprtcl_to_client(tokens)
            case "266": client.bprtcl_to_client(tokens)
            case "433": await client.handle_nickname_conflict(tokens)
            case "436" | "437" if len(tokens.params) > 1 and not tokens.params[1].startswith(tuple(client.chantypes)):
                # Nick collision, or the nickname is temporarily unavailable. Pick another one.
                await client.handle_nickname_conflict(tokens)
            case "372":
                if client.znc_connection:
                    self.reset_timer("")
                client.prtcl_372(tokens)
            case "375":
                if client.znc_connection:
                    self.reset_timer("")
                client.prtcl_375(tokens)
            case "376" | "422":  # End of MOTD, or no MOTD
                if tokens.command == "376":
                    client.prtcl_376(tokens)
                self.motd_received = True
                if client.znc_connection:
                    self.reset_timer("")
                elif client.use_nickserv_auth and not client.sasl_enabled and self.nickserv_sent_at is None:
                    await client.send_message(f'PRIVMSG NickServ :IDENTIFY {client.nickserv_password}')
                    client.add_server_message(f"Sent NickServ authentication.\n")
                    self.nickserv_sent_at = time.time()
            case "432" if client.trying_fallback():
                await client.handle_nickname_conflict(tokens)  # One bad fallback must not end the connect.
            case "464" if client.znc_connection:
                detail = " ".join(tokens.params[1:]).strip()
                raise ZncLoginRefused(
                    f"ZNC rejected the login{f' ({detail})' if detail else ''}. Check ZNC Username, ZNC Password and "
                    f"ZNC Network in this server's settings, then type /connect {client.server_name}. "
                    "It is not retried, since repeated failures can get you blocked.")
            case "ERROR" | "432" | "464" | "465":
                # The server refused registration. Say why now instead of waiting out the timer.
                reasons = {"432": "Erroneous nickname", "464": "Password incorrect", "465": "You are banned from this server"}
                detail = " ".join(tokens.params if tokens.command == "ERROR" else tokens.params[1:]).strip()
                reason = reasons.get(tokens.command, "Server closed the connection")
                reason = f"{reason}: {detail}" if detail else reason
                message = f"Registration failed ({tokens.command}): {reason}"
                if tokens.command == "ERROR":
                    raise ConnectionError(message)  # A closed link may be a throttle, so a retry can work
                raise RegistrationRefused(f"{message}. It is not retried. Fix it in this server's settings, then type "
                                          f"/connect {client.server_name}.")
            case "PING": await client.prtcl_PING(tokens)
            case "PONG": client.prtcl_PONG(tokens)
            case "900":
                self.logged_in = True
                client.server_message_handler(tokens)
            case "396": pass
            case "MARKREAD": client.prtcl_MARKREAD(tokens)   # Sent with each JOIN
            case "BATCH": client.prtcl_BATCH(tokens)  # ZNC wraps its playback in batches
            case _:
                if client.log_on:
                    logging.error(f"Unhandled Token command during registration: {tokens.command}. Token: {tokens}")
                if client._is_numeric(tokens.command):
                    client.prtcl_unhandled(tokens, line)
                client.gui.scroll_on_channel_click()
        return False

    async def give_up(self):
        """Registration has taken too long."""
        client = self.client
        if not self.got_001:
            # The socket opened but the server never registered us. Fail the connect
            # so the caller doesn't mark this client connected or start its loops.
            raise ConnectionError(f"No welcome message (001) from {client.server} within {self.MAX_WAIT_TIME} seconds")
        client.add_server_message("Maximum sync time exceeded\n")
        if client.znc_connection:
            await self.replay_znc_sync()
        else:
            # The server accepted us but a step never finished. Join anyway.
            await self.finish()

    async def try_finish(self):
        """Finish a non-ZNC registration as soon as every step is done."""
        if self.client.znc_connection:
            return False
        if self.got_001 and self.got_005 and self.motd_received and self.auth_done():
            await self.finish()
            return True
        return False

    def auth_done(self):
        """True once SASL or NickServ has finished, failed, or isn't in use."""
        client = self.client
        if client.sasl_enabled:
            return self.sasl_authenticated or self.sasl_failed or client.sasl_gave_up
        if client.use_nickserv_auth:
            if self.logged_in or self.nickserv_done:
                return True
            return self.nickserv_sent_at is not None and time.time() - self.nickserv_sent_at > self.NICKSERV_WAIT
        return True

    async def finish(self):
        """Auto-join (if enabled), clear away status and reset the chat window."""
        client = self.client
        if client.use_auto_join:
            await client.automatic_join()
        await client.monitor_start()
        await client.send_message("AWAY")
        client.announce_connected()
        client.gui.scroll_on_channel_click()

    def reset_timer(self, symbol):
        """A line of a ZNC sync arrived, so the quiet period starts again."""
        client = self.client
        if client.znc_connection:
            self.last_366_time = time.time()
            if self.motd_received:
                if self.sync:
                    client.add_server_message(f'\x0307\x02Syncing with ZNC\x0F\n')
                    self.sync = False

    def check_timeout(self):
        """True when a ZNC sync has gone quiet."""
        if self.client.znc_connection:
            if self.last_366_time is None:
                return False
            return time.time() - self.last_366_time > self.SYNC_TIMEOUT
        return False

    async def replay_znc_sync(self):
        """Apply the topics, names and messages held back while ZNC was syncing."""
        client = self.client
        for token in self.topic_tokens:
            client.bprtcl_topic(token)
        for tokens in self.names_tokens:
            client.prtcl_353(tokens) if tokens.command == '353' else client.prtcl_366(tokens)
        client.add_server_message(f'\x0307\x02Processing Tokens\x0F\n')
        for tokens in self.privmsg_tokens:
            await client.prtcl_PRIVMSG(tokens, znc_privmsg=True)
        client.add_server_message(f'\x0303\x02DONE!\x0F\n')
        for cap in ('away-notify', 'account-notify', 'extended-join'):
            if client.cap_allowed(cap):
                await client.send_message(f'CAP REQ :{cap}')
        await client.send_message("AWAY")
        await asyncio.sleep(0.8)
        client.announce_connected()
        client.gui.scroll_on_channel_click()


class RegistrationMixin:
    """What happens between the socket opening and the channels being joined."""

    async def wait_for_welcome(self, config_file):
        try:
            await self._await_welcome_message()
            return  # Successfully connected and received 001
        except StsUpgrade:
            raise   # Not a lost connection: connect() makes it again over TLS.
        except (ZncLoginRefused, RegistrationRefused) as e:
            logging.error(str(e))
            self.show_server_alert(f"{e}\n")
            raise
        except (OSError, ConnectionError) as e:
            logging.error(f"Error occurred in wait_for_welcome: {e}.\n")
            self.add_server_message(f"Connection lost during registration: {e}\n")
            raise

    # A nickname taken during registration is replaced by the real one plus a number.
    NICK_TRIES = 10

    _nick_base = None   # The nickname before any number was added

    _nick_last = None   # The last nickname this client invented

    _nick_tries = 0

    def fallback_nickname_list(self):
        """The usable names in ``fallback_nicknames``, in order. Commas or spaces separate them."""
        names = (getattr(self, 'fallback_nicknames', '') or '').replace(',', ' ').split()
        return list(dict.fromkeys(name for name in names
                                  if name[0] not in ':#&$-0123456789' and not set('!@*?.') & set(name)))

    def trying_fallback(self):
        """True while the nickname last sent is one of the fallbacks, so refusing it isn't the end."""
        return self._nick_base is not None and self._nick_last in self.fallback_nickname_list()

    def restore_base_nickname(self):
        """Start a new registration from the real nickname if the last one was a stand-in."""
        if self._nick_base is not None and self.nickname == self._nick_last:
            self.nickname = self._nick_base
        self._nick_base = self._nick_last = None
        self._nick_tries = 0

    async def handle_nickname_conflict(self, tokens):
        """The server refused the nickname (433, 436, 437) during registration. Try another.

        The fallback nicknames go first, in order. After them, the number always goes onto the original nickname, so repeated conflicts don't pile digits up.
        The result fits NICKLEN. When the server shows a shorter nick than the one sent, it cut it,
        so its length is the limit. The same nickname is never sent twice in a row, and after
        ``NICK_TRIES`` numbered tries the connect fails instead of sending NICK until the timeout.
        """
        try:
            rejected = tokens.params[1] if len(tokens.params) > 1 else self.nickname
            if self._nick_base is None:
                self._nick_base = self._nick_last = self.nickname
            fallbacks = self.fallback_nickname_list()
            while self._nick_tries < len(fallbacks):
                new_nickname = fallbacks[self._nick_tries]
                self._nick_tries += 1
                if self.casefold(new_nickname) not in (self.casefold(self._nick_base), self.casefold(rejected)):
                    await self.use_stand_in_nickname(new_nickname)
                    return

            self._nick_tries += 1
            if self._nick_tries > len(fallbacks) + self.NICK_TRIES:
                raise ConnectionError(f"Could not find a free nickname after {self.NICK_TRIES} tries. Pick another nickname.")

            limit = max(1, self.nicknamelen)
            if len(rejected) < len(self._nick_last) and self._nick_last not in fallbacks:
                limit = max(1, min(limit, len(rejected)))
            new_nickname = self._nick_last
            for _ in range(50):
                suffix = str(random.randint(1, 99))
                new_nickname = self._nick_base[:max(1, limit - len(suffix))] + suffix
                if new_nickname not in (self._nick_last, rejected):
                    break
            await self.use_stand_in_nickname(new_nickname)
        except OSError:
            raise  # A ConnectionError ends the connect attempt.
        except Exception as e:
            logging.error(f"Error in handle_nickname_conflict: {e}")

    async def use_stand_in_nickname(self, nickname):
        await self.send_message(f'NICK {nickname}')
        self.nickname = self._nick_last = nickname
        self.add_server_message(f"Nickname already in use. Changed nickname to: {self.nickname}\n")

    async def automatic_join(self):
        if self.use_auto_join and not self.znc_connection:  # ZNC keeps its own channels joined
            for entry in self.auto_join_channels:
                channel, key = rude_ircutil.split_channel_key(entry)
                await self.join_channel(channel, key)
                await asyncio.sleep(0.1)

    def server_message_handler(self, tokens):
        try:
            if len(tokens.params) > 3:
                params_combined = ' '.join(tokens.params[1:])
                self.add_server_message(params_combined + "\n")
            elif len(tokens.params) == 3:
                params_combined = ' '.join(tokens.params[1:])
                self.add_server_message(params_combined + "\n")
            else:
                data = tokens.params[1]
                self.add_server_message(data + "\n")
        except Exception as e:
            logging.error(f"Error in server_message_handler: {e}")

    def join_znc_channel(self, tokens):
        channel = tokens.params[0]
        user_info = tokens.hostmask.nickname
        if user_info != self.nickname:
            self.prtcl_JOIN(tokens)
            return

        # Check if the server entry exists
        if self.server not in self.channel_messages:
            self.channel_messages[self.server] = {}

        # Add the channel entry if it doesn't exist
        if channel not in self.channel_messages[self.server]:
            self.channel_messages[self.server][channel] = []

        # Check if the channel is already in the list of joined channels
        if channel not in self.joined_channels:
            self.joined_channels.append(channel)
            self.update_gui_channel_list()

    async def _await_welcome_message(self):
        """Read server lines during registration until the client is ready. See ``Registration``."""
        await Registration(self).run()
