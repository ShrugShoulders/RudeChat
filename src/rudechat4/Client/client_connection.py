"""Opening, closing and reopening the connection. Mixed into ``RudeChatClient``."""
import asyncio
import logging
import re
import ssl

from rudechat4.Client.client_registration import RegistrationRefused
from rudechat4.Client.client_znc import ZncLoginRefused
from rudechat4.Client import rude_ircutil
from rudechat4.Client.client_ircv3 import StsUpgrade
from rudechat4.Util import cert_pin, config_store
from rudechat4.Util.background import spawn
from rudechat4.Util.proxy import PROXY_NONE, connect_through_proxy


class CertificateRejected(ConnectionError):
    """The server's certificate is not the one trusted for it, or you declined to trust it. Not retried: a
    reconnect would meet the same certificate, and it needs a decision from the user."""


class ConnectionMixin:
    """Opening, closing and reopening the connection."""

    async def connect(self, config_file):
        self.playback_from = self.playback_since
        for attempt in range(2):   # A second attempt only when the server asked for TLS (sts)
            await self.connect_to_server(config_file)
            await self.send_initial_commands()
            try:
                await self.wait_for_welcome(config_file)
            except StsUpgrade as e:
                if attempt == 1:
                    raise   # Already tried TLS. Do not go round again.
                logging.info(f"{self.server_name}: {e}")
                await self.close_connection()
                continue
            break
        await self.request_playback()
        await self.request_history_targets()

    async def open_stream(self, context, timeout):
        """Open the connection to the server, through the proxy when one is set.

        The proxy is never skipped: a failure raises, so a reconnect cannot quietly go direct.
        """
        if self.proxy_type == PROXY_NONE:
            return await asyncio.wait_for(
                asyncio.open_connection(self.server, self.port, ssl=context), timeout=timeout)
        sock = await asyncio.to_thread(
            connect_through_proxy, self.proxy_type, self.proxy_host, self.proxy_port,
            self.server, self.port, self.proxy_username, self.proxy_password, timeout)
        try:
            return await asyncio.wait_for(
                asyncio.open_connection(
                    sock=sock, ssl=context, server_hostname=self.server if context else None),
                timeout=timeout)
        except BaseException:
            sock.close()
            raise

    async def connect_to_server(self, config_file):
        TIMEOUT = 256  # seconds
        self.add_server_message(f'Connecting to server: {self.server}:{self.port}\n')
        if self.proxy_type != PROXY_NONE:
            self.add_server_message(f'Using the {self.proxy_type} proxy at {self.proxy_host}:{self.proxy_port}\n')
        self.sasl_cert_loaded = False
        self.sts_undo()
        self.refresh_connection_settings(config_file)
        self.sts_apply()
        self.held_pass, self.registration_held = None, False

        # Close this client's previous socket (if any) before opening a new one.
        await self.close_connection()

        try:
            if self.ssl_enabled:
                trusted = (getattr(self, 'cert_fingerprint', '') or '').strip()
                if trusted:
                    await self.open_trusted(trusted, TIMEOUT)
                elif not self.ignore_cert:
                    # python.org / PyInstaller builds on macOS often ship no CA
                    # bundle, so load certifi's explicitly when available.
                    try:
                        import certifi
                        context = ssl.create_default_context(
                            ssl.Purpose.SERVER_AUTH, cafile=certifi.where())
                    except ImportError:
                        context = ssl.create_default_context(ssl.Purpose.SERVER_AUTH)
                    context.check_hostname = True
                    context.verify_mode = ssl.CERT_REQUIRED
                    self.load_sasl_client_cert(context)
                    try:
                        self.reader, self.writer = await self.open_stream(context, TIMEOUT)
                    except ssl.SSLCertVerificationError as e:
                        await self.trust_or_refuse(e, TIMEOUT)  # Opens the connection, or raises
                elif self.ignore_cert:
                    context = ssl.create_default_context()
                    context.check_hostname = False
                    context.verify_mode = ssl.CERT_NONE
                    self.load_sasl_client_cert(context)
                    self.reader, self.writer = await self.open_stream(context, TIMEOUT)
            else:
                self.reader, self.writer = await self.open_stream(None, TIMEOUT)

            # A ZNC login sends the ZNC password. Any other server gets the connection password, if there is one.
            password = self.znc_login() if self.znc_connection else self.server_password
            if password:
                # A password with a space, or one that starts with ':', must go as the trailing parameter.
                trailing = ':' if (not password or ' ' in password or password.startswith(':')) else ''
                line = f'PASS {trailing}{password}'
                # Without TLS, the server may still ask for it (sts). The password waits for the capability list.
                if not self.ssl_enabled and self.sts_enabled():
                    self.held_pass = line
                else:
                    await self.send_message(line)
            self.describe_security()

        except (CertificateRejected, ZncLoginRefused) as e:
            self.show_server_alert(f"{e}\n")
            await self.close_connection()
            raise
        except (asyncio.TimeoutError, OSError) as e:
            if isinstance(e, asyncio.TimeoutError):
                reason = "Connection timeout. Please try again later."
            else:
                reason = f"{type(e).__name__}: {e}"
            self.add_server_message(f"Could not connect to {self.server}:{self.port} ({reason})\n")
            logging.error(f"Could not connect to {self.server}:{self.port}: {reason}")
            await self.close_connection()
            raise ConnectionError(f"Could not connect to {self.server}:{self.port}: {reason}") from e

    def describe_security(self):
        """Say in the server tab how this connection is protected."""
        if not self.ssl_enabled:
            self.add_server_message("TLS is off. This connection is not encrypted.\n")
            return
        try:
            tls = self.writer.get_extra_info("ssl_object")
            if tls is None:
                return
            self.add_server_message(f"TLS connected: {tls.version()}, cipher {tls.cipher()[0]}\n")
            certificate = tls.getpeercert() or {}   # Empty when the certificate was not checked
            for label, field in (("subject", "subject"), ("issuer", "issuer")):
                names = dict(pair for group in certificate.get(field, ()) for pair in group)
                name = names.get("commonName") or names.get("organizationName")
                if name:
                    self.add_server_message(f"Certificate {label}: {name}\n")
            if certificate.get("notAfter"):
                self.add_server_message(f"Certificate expires: {certificate['notAfter']}\n")
            shown = cert_pin.of_connection(self.writer)
            if shown:
                self.add_server_message(f"Certificate SHA-256 fingerprint: {cert_pin.pretty(shown)}\n")
            if (getattr(self, 'cert_fingerprint', '') or '').strip():
                self.add_server_message("Certificate accepted because it matches the Trusted Certificate.\n")
            elif self.ignore_cert:
                self.add_server_message("Warning: the certificate was not checked (ignore certificate is on).\n")
            else:
                self.add_server_message("Certificate verified.\n")
        except Exception as e:
            logging.warning(f"{self.server_name}: Could not describe the TLS connection: {e}")

    async def open_trusted(self, trusted, timeout):
        """Connect to a server whose certificate is pinned: the chain isn't checked (a self-signed one has none to
        check), the certificate it shows must have exactly the trusted fingerprint."""
        wanted = cert_pin.normalise(trusted)
        if wanted is None:
            raise CertificateRejected(
                f"The Trusted Certificate in this server's settings isn't a SHA-256 fingerprint (64 hex digits): {trusted!r}. "
                "Fix it or clear it, then type /connect.")
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        self.load_sasl_client_cert(context)
        self.reader, self.writer = await self.open_stream(context, timeout)
        shown = cert_pin.of_connection(self.writer)
        if shown != wanted:
            await self.close_connection()
            raise CertificateRejected(
                f"The certificate from {self.server}:{self.port} is not the one you trusted, so RudeChat did not connect.\n"
                f"Trusted: {cert_pin.pretty(wanted)}\n"
                f"Shown:   {cert_pin.pretty(shown) if shown else 'none'}\n"
                "If the server's certificate was renewed, clear Trusted Certificate in this server's settings and connect "
                "again to review the new one. If you did not expect a change, do not connect: someone may be in between.")

    async def trust_or_refuse(self, error, timeout):
        """The server's certificate failed the usual checks (a self-signed one, a name that doesn't match, an expired
        one). Show its fingerprint and ask whether to trust that certificate. Trusting saves the fingerprint in the
        server's settings and connects with it. Not trusting raises ``CertificateRejected``."""
        reason = getattr(error, 'verify_message', None) or str(error)
        probe = ssl.create_default_context()
        probe.check_hostname = False
        probe.verify_mode = ssl.CERT_NONE
        try:
            reader, writer = await self.open_stream(probe, timeout)
        except (asyncio.TimeoutError, OSError) as e:
            raise CertificateRejected(f"The certificate of {self.server} could not be checked ({reason}), and "
                                      f"it could not be fetched to show you ({e}).") from error
        shown = cert_pin.of_connection(writer)
        writer.close()
        try:
            await asyncio.wait_for(writer.wait_closed(), timeout=5)
        except Exception as e:
            logging.debug(f"Closing the certificate probe: {e}")
        if shown is None:
            raise CertificateRejected(f"The certificate of {self.server} could not be checked ({reason}).") from error
        trust = await self.gui.ask_trust_certificate(self.server_name, self.server, self.port, reason, cert_pin.pretty(shown))
        if not trust:
            raise CertificateRejected(
                f"You did not trust the certificate of {self.server}:{self.port} ({reason}), so RudeChat did not connect. "
                "Nothing was saved.\n"
                f"Its fingerprint was {cert_pin.pretty(shown)}. Type /connect {self.server_name} to be asked again.")
        self.save_trusted_certificate(shown)
        self.add_server_message(f"Trusting the certificate of {self.server} with fingerprint {cert_pin.pretty(shown)}. It is saved in "
                       "this server's settings. Clear Trusted Certificate there to stop trusting it.\n")
        await self.open_trusted(shown, timeout)

    def save_trusted_certificate(self, fingerprint):
        """Write the fingerprint to this server's settings, and use it from now on. A failed save is reported and
        the connection still goes ahead with the fingerprint for this session."""
        self.cert_fingerprint = cert_pin.pretty(fingerprint)
        try:
            settings = config_store.read_file(self.config)
            if not settings.has_section('IRC'):
                raise ValueError("this server has no saved settings")
            settings.set('IRC', 'cert_fingerprint', self.cert_fingerprint)
            config_store.write_file(self.config, settings)
        except Exception as e:
            logging.error(f"Could not save the trusted certificate for {self.server_name}: {e}")
            self.add_server_message(f"Could not save the trusted certificate ({e}). It is trusted for this session only.\n")

    def znc_login(self):
        """The ``PASS`` value for ZNC: ``user[@client id][/network]:password``.

        With ``znc_network`` set several entries can use one ZNC account, one per network. With ``znc_client_id``
        set ZNC can tell this client from your others, and keep a separate backlog for it. With neither, the
        password is sent as written. A password that already starts with the user, as ``user:`` or
        ``user/network:``, is not prefixed twice. A Client ID ZNC would not accept (it takes letters, digits,
        ``-`` and ``_``) raises ``ZncLoginRefused`` rather than being sent as part of the user name.
        """
        password = getattr(self, 'znc_password', None)
        network = (getattr(self, 'znc_network', None) or '').strip()
        client_id = (getattr(self, 'znc_client_id', None) or '').strip()
        user = (getattr(self, 'znc_user', None) or '').split('/', 1)[0].strip()
        if client_id and not re.fullmatch(r"[-\w]+", client_id):
            raise ZncLoginRefused(f"ZNC Client ID {client_id!r} can only hold letters, digits, - and _. "
                                  "Change it in this server's settings, then type /connect.")
        if not (password and user and (network or client_id)):
            return password
        head, colon, rest = password.partition(':')
        if colon and head.split('/', 1)[0].split('@', 1)[0] == user:
            password = rest
        name = f"{user}@{client_id}" if client_id else user
        return f"{name}/{network}:{password}" if network else f"{name}:{password}"

    held_pass = None            # A PASS line kept back until the server has said whether it wants TLS (sts)
    registration_held = False   # True while PASS, NICK and USER wait for that answer

    async def send_initial_commands(self):
        self.add_server_message('Sent client registration commands.\n')
        self.cap_reset()
        self.sasl_reset()

        # Start capability negotiation
        await self.send_message('CAP LS 302')

        if self.held_pass:
            self.registration_held = True
        else:
            await self.send_registration()

    async def release_registration(self):
        """Send what was held back. Called once the server has not asked for TLS: after its capability list, when it
        turns out to have none, or when it has said nothing for a while."""
        if self.registration_held:
            self.registration_held = False
            await self.send_registration()

    async def send_registration(self):
        """``PASS`` if it was held back, then ``NICK`` and ``USER``."""
        line, self.held_pass = self.held_pass, None
        if line:
            await self.send_message(line)
        if self.znc_connection:
            await self.send_message(f'NICK {self.znc_user}')
            await self.send_message(f'USER {self.znc_user} 0 * :{self.znc_user}')
        else:
            self.restore_base_nickname()
            await self.send_message(f'NICK {self.nickname}')
            await self.send_message(f'USER {self.nickname} 0 * :{self.nickname}')

    async def stop_async_loop(self):
        loop = self.loop  # Access the loop from the client object

        if loop is None:
            logging.error(f"No existing loop found")
            return

        # Cancel everything except the quit tasks and the task running this call.
        # A /quit typed in a pop-out runs in an unnamed task, and awaiting your own cancelled task never finishes.
        current = asyncio.current_task()
        tasks = [task for task in asyncio.all_tasks(loop)
                 if not task.done() and task is not current and task.get_name() not in ["on_enter_key", "quit_client_task"]]

        # Cancel all tasks selected tasks.
        for task in tasks:
            task.cancel()

        # Gather tasks to ensure they are properly cancelled
        await asyncio.gather(*tasks, return_exceptions=True)

    async def cancel_client_tasks(self, keep=("load_ascii_art_macros",)):
        """Cancel and await only the background tasks that belong to this client.

        Never touches other clients' tasks and never cancels the task that is calling this.
        """
        current = asyncio.current_task()
        doomed = []
        for name, task in list(self.tasks.items()):
            if name in keep:
                continue
            if task is current:
                continue
            if not task.done():
                task.cancel()
                doomed.append(task)
            self.tasks.pop(name, None)

        if doomed:
            await asyncio.gather(*doomed, return_exceptions=True)

    async def close_connection(self):
        """Close this client's own socket (and only this client's) and drop the references."""
        writer, self.writer = self.writer, None
        self.reader = None
        if writer is None:
            return
        try:
            writer.close()
            await asyncio.wait_for(writer.wait_closed(), timeout=5)
        except ssl.SSLError as e:
            logging.info(f"closed (server sent data after close_notify): {e}")
            pass
        except Exception as e:
            logging.debug(f"Error closing connection for {self.server_name}: {e}")

    async def shutdown_connection(self):
        """Stop this client's loops and close its socket. Safe to call more than once."""
        self.loop_running = False
        if self.dcc is not None:
            self.dcc.shutdown()
        await self.cancel_client_tasks()
        await self.close_connection()

    def reset_state(self):
        self.motd_dict.clear()
        self.joined_channels.clear()
        self.motd_lines.clear()
        self.channel_users.clear()
        self.user_modes.clear()
        self.names_pending.clear()
        self.pending_join_keys.clear()
        (getattr(self, 'save_on_join', None) or {}).clear()
        self.switch_on_join.clear()
        self.mode_to_symbol.clear()
        self.whois_data.clear()
        if getattr(self.gui, "channel_list_client", None) is self:
            self.gui.download_channel_list.clear()  # The /list results are this server's
        self.whois_executed.clear()
        self.whois_requested.clear()
        self.whois_askers = None

        # Start the WHO and WHOIS passes over for the next connection. Keep the entries that are not
        # channels (direct messages and the !HELP! style tabs), which are listed to be skipped.
        chantypes = tuple(self.chantypes)
        self.cap_who_for_chan[:] = [name for name in self.cap_who_for_chan if not name.startswith(chantypes)]
        self.who_for_chan_complete = False
        self.whois_gathering_complete = False
        self.who_user_data.clear()
        self.user_hostmasks.clear()
        self.user_realnames.clear()
        self.account_cache.clear()
        self.away_users_dict.clear()
        if self.current_channel:   # Not overwritten by a second reset while nothing is selected
            self.reselect_after_reconnect = self.casefold(self.current_channel)
        if self.current_channel is not None:   # None is the server tab, which stays on screen
            self.current_channel = ''   # Not a channel we are in now, so typing has no target until it is rejoined
        self.pending_parts.clear()
        self.kicked_from = frozenset()
        self.cancel_rejoins()

    def reselect_previous(self, name=None):
        """Select the tab that was selected before the connection was reset, once it exists again.

        A private chat is back as soon as ``replace_dms_in_gui`` has run, so ``reconnect`` calls this with no name.
        A channel is back when the server confirms our JOIN, and ``switch_to_joined`` calls this with its name.
        Nothing happens when the user has picked another tab in the meantime, or another server is on screen.
        """
        wanted = self.reselect_after_reconnect
        if not wanted:
            return
        if name is None:   # Looking for a private chat that is already listed
            name = next((tab for tab in self.joined_channels
                         if self.casefold(tab) == wanted and not tab.startswith(tuple(self.chantypes))), None)
            if name is None:
                return
        elif self.casefold(name) != wanted:
            return
        self.reselect_after_reconnect = None
        if self.current_channel or not self.is_displayed() or name not in self.joined_channels:
            return
        self.gui.force_click(name)

    def start_who_task(self, replace=False):
        """Make sure one WHO task is running for this client.

        A running task is left alone unless ``replace`` is true. Replacing is safe: that task
        has no cleanup that touches shared state when it is cancelled.
        """
        task = self.tasks.get("auto_who")
        if task is not None and not task.done():
            if not replace:
                return
            task.cancel()
        self.tasks["auto_who"] = spawn(self.request_who_for_viewed_channels(), name="auto_who_task", loop=self.loop)

    def restart_who_tasks(self):
        """Start the WHO and WHOIS tasks again after a reconnect.

        The WHO task is always replaced, so it starts from the cleared state. The WHOIS worker
        ends once it has run, so it is only started again when it has finished. A running one
        is left alone, because cancelling it would switch off ``loop_running``.
        """
        self.start_who_task(replace=True)
        task = self.tasks.get("el_worker")
        if task is None or task.done():
            self.tasks["el_worker"] = spawn(self.the_worker(), name="la_worker", loop=self.loop)

    def replace_dms_in_gui(self):
        """Put this client's saved private chats back in its channel list, ahead of its channels.

        A chat is added only when this client's own ``joined_channels`` lacks it. The list on
        screen belongs to whichever server is displayed, so it says nothing about this client:
        another server's open ``NickServ`` chat must not hide this one's, and after a reconnect
        the screen still shows chats that ``reset_state`` has just emptied from the client.
        """
        have = {self.casefold(name) for name in self.joined_channels}
        missing = []
        for dm in self.dm_list:
            folded = self.casefold(dm)
            if folded not in have:
                have.add(folded)
                missing.append(dm)

        self.joined_channels = missing + self.joined_channels
        self.update_gui_channel_list()

    async def reconnect(self, config_file):
        """Reconnect after a lost connection, retrying until it works.

        Waits a growing delay between attempts (15 s, 30 s, 60 s... or 5 s, 10 s... for ZNC,
        capped at 5 minutes, then every 5 minutes for as long as it takes). Only a refusal that
        trying again won't change (a bad login, a ban, a certificate) stops it. /disconnect and
        /connect can interrupt it at any time, because ``reconnecting`` is true while it runs.
        """
        disconnected_server = config_file  # The server's name, which may hold dots
        MAX_DELAY = 300
        delay = 15 if not self.znc_connection else 5
        if self.disconnect_requested:
            return

        self.reconnecting = True
        try:
            self.add_server_message(f"****Resetting State\n")
            self.is_connected = False
            self.reset_state()
            notice = f"You have been \x0304DISCONNECTED\x0F Auto Reconnecting In Progress\x0303... in {delay} seconds\x0F \n"
            self.show_server_alert(notice)

            attempt = 0
            while not self.disconnect_requested:
                attempt += 1
                try:
                    self.add_server_message(f"****Server {disconnected_server} Disconnected\n")
                    self.add_server_message(f"****Attempt {attempt} in {delay} seconds\n")
                    await asyncio.sleep(delay)

                    await self.connect(config_file)
                    self.replace_dms_in_gui()
                    self.reselect_previous()
                    self.is_connected = True
                    self.loop_running = True
                    self.restart_who_tasks()
                    self.add_server_message(f"****Connected: {self.loop_running}\n")
                    return True

                except (ZncLoginRefused, RegistrationRefused, CertificateRejected) as e:
                    self.add_server_message(f"{e}\n")
                    self.is_connected = False
                    await self.shutdown_connection()
                    return False

                except Exception as e:
                    logging.error(f"Failed to reconnect (attempt {attempt}): {e}")
                    delay = min(delay * 2, MAX_DELAY)

            return False
        finally:
            self.reconnecting = False

    async def connect_to_specific_server(self, server_name):
        if self.gui.server_checker(server_name):
            return
        problem = rude_ircutil.server_name_problem(server_name)
        if problem:
            self.show_text(f"Can't connect to '{server_name}'. {problem}\n")
            return
        name = config_store.find_server(server_name)
        if name:
            await self.gui.init_client_with_config(name, server_name)
        else:
            self.show_text(f"No settings for a server named '{server_name}' were found.\n")

    async def disconnect(self, server_name=None):
        if server_name:
            normalized_server_name = server_name.split(" ")[0]
            # Perform a case-insensitive search for the server_name
            matching_key = next((key for key in self.gui.clients if key.lower() == normalized_server_name.lower()), None)

            if matching_key:
                client = self.gui.clients.get(matching_key)
                if client:
                    if not client.is_connected and not client.reconnecting:
                        self.show_text(f"You're not connected to: {client.server_name}\n")
                        return
                    else:
                        client.disconnect_requested = True
                        try:
                            await client.send_message("QUIT")
                        except Exception as e:
                            logging.error(f"Error sending QUIT for {client.server_name}: {e}")
                        client.announce_own_quit(None)
                        client.is_connected = False
                        await client.shutdown_connection()
                        self.gui.update_server_ping(normalized_server_name, ping_time=None)
                        client.reset_state()
                        self.show_text("Disconnected\n")
            else:
                self.show_text(f"No client found for server {normalized_server_name}\n")
