"""Reading each server line and passing it to its handler. Mixed into ``RudeChatClient``."""
import asyncio
from datetime import datetime
import logging
import re
import time

import irctokens

from rudechat4.Client import rude_ircutil


class DispatchMixin:
    """Reading each server line and passing it to its handler."""

    def parse_prefix(self, prefix):
        """
        Parse :nick!user@host into (nick, user_host)
        """
        try:
            nick, user_host = prefix.split('!', 1)
            return nick, user_host
        except Exception as e:
            logging.error(f"Error in parse_prefix: {e}")

    @staticmethod
    def disconnect_reason(error, timeout_seconds=None):
        """Say why a read failed, in words fit for a QUIT reason. str(error) and strerror are often empty or None."""
        if isinstance(error, asyncio.TimeoutError) and timeout_seconds:
            return f"Read timeout ({timeout_seconds} seconds)"
        reason = getattr(error, "strerror", None) or str(error)
        if not reason or "None" in reason.split():  # str(OSError(None, None)) is "[Errno None] None".
            reason = type(error).__name__
        return " ".join(reason.split())[:200]  # One line, so it can't carry a second command.

    async def handle_incoming_message(self, config_file):
        buffer = ""
        current_users_list = []
        current_channel = ""
        timeout_seconds = 256

        while self.loop_running:
            try:
                if self.log_on:
                    logging.debug("Waiting for data...")
                # Bytes the welcome loop read but didn't process (it returns early) are handled first.
                pending, self._rx_leftover = self._rx_leftover, ""
                from_welcome = bool(pending)
                if pending:
                    data = pending.encode('UTF-8')  # Already decoded text. It skips the decoder, which may hold half a character of what comes next.
                else:
                    if self.reader is None:
                        if self.disconnect_requested or not self.loop_running:
                            break
                        raise ConnectionError("No active connection")
                    data = await asyncio.wait_for(self.reader.read(4096), timeout_seconds)
                if self.log_on:
                    logging.debug(f"Data received: {self.hide_received(data)}...")

            except asyncio.TimeoutError as e:
                reason = self.disconnect_reason(e, timeout_seconds)
                self.show_server_alert(f"Disconnected: {reason}\n")
                logging.warning(f"TimeoutError Caught In handle_incoming_message: {reason}")
                await self.send_message(f'QUIT :{reason}')
                await self.reconnect(config_file)
                buffer = ""  # Half a line from the old socket has no end on the new one.
                continue

            except OSError as e:
                logging.error(f"OS ERROR Caught In handle_incoming_message: {type(e).__name__}: {e}")
                reason = self.disconnect_reason(e)
                self.show_server_alert(f"Disconnected: {reason}\n")
                await self.send_message(f'QUIT :{reason}')
                await self.reconnect(config_file)
                buffer = ""  # Half a line from the old socket has no end on the new one.
                continue

            except asyncio.CancelledError:
                self.loop_running = False
                logging.info("Exiting handle_incoming_message loop.")
                break

            if not data:
                logging.info("No data received")
                await self.send_message(f'QUIT :No Data')
                await self.reconnect(config_file)
                buffer = ""  # Half a line from the old socket has no end on the new one.
                continue

            try:
                decoded_data = data.decode('UTF-8', errors='ignore') if from_welcome else self.decode_received(data)
                if self.log_on:
                    logging.debug(f"Decoded data: {self.hide_received(decoded_data)}...")
                cleaned_data = decoded_data.replace("\x1b[?25h", "").replace("\x1b[?7h", "").replace("\x06", "").replace("\a", "") #Strip unrequired ANSI controls.
                if self.log_on:
                    logging.debug(f"Cleaned data (post ASCII-6 removal): {self.hide_received(cleaned_data)}...")

                buffer += cleaned_data  # Append new data to the buffer
                if self.log_on:
                    logging.debug(f"Buffer updated: {self.hide_received(buffer)}...")

            except Exception as e:
                logging.exception(f"Exception occurred during data processing: {e}")
                continue

            if rude_ircutil.drop_runaway(buffer) != buffer:
                logging.error("Dropped a run of data with no line break. The server is not sending IRC lines.")
                self.add_server_message("Dropped a very long run of data with no line break from the server.\n")
                buffer = ""

            while "\n" in buffer:
                line, buffer = rude_ircutil.split_line(buffer)
                if not self.use_colors:
                    # Per line, not per read: a code cut by a read boundary is whole again by now.
                    line = re.sub(r'\x03(?:\d{1,2}(?:,\d{1,2})?)?', '', line)

                try:
                    if len(line.strip()) == 0:
                        if self.log_on:
                            logging.info(f"Debug: Received an empty or whitespace-only line: '{line}'\n")
                        continue

                    if self.log_on:
                        logging.info(f"Debug: About to tokenize the line - '{self.hide_received(line)}'")

                    tokens = irctokens.tokenise(line)
                except ValueError as e:
                    self.add_server_message(f"ValueError in handle_incoming_message: {e}\n")
                    logging.error(f"ValueError in handle_incoming_message: {e} line: {line}")
                    continue
                except IndexError as ie:
                    self.add_server_message(f"IndexError in handle_incoming_message: {ie}. Line: '{line}'\n")
                    logging.error(f"IndexError in handle_incoming_message: {ie}. Line: '{line}'")
                    continue
                started = time.monotonic()
                try:
                    self.read_account_tag(tokens)
                    self.note_label(tokens)
                    match tokens.command:
                        case _ if self.collect_history_line(tokens): pass   # Held for the batch's end, not handled as live
                        case command if command in self._INFO_REPLIES: self.prtcl_info_reply(tokens)
                        case "ERROR" | "250" | "266" | "305" | "306" | "346" | "347" | "348" | "349" | "367" | "368" | "381" | "391" | "431" | "461" | "477" | "728" | "729": self.bprtcl_to_client(tokens)
                        case "KILL" | "WALLOPS" | "263" | "324" | "328" | "329" | "341" | "396" | "403" | "404" | "432" | "442" | "443" | "464" | "472" | "482" | "487" | "716" | "900": await self.bprtcl_to_server(tokens)
                        case "301" | "310" | "311" | "312" | "313" | "317" | "318" | "319" | "320" | "330" | "335" | "338" | "275" | "276" | "671" | "307" | "378" | "379": await self.bprtcl_whois_replies(tokens)
                        case "314" | "369": self.prtcl_whowas(tokens)
                        case "FAIL" | "WARN" | "NOTE": self.prtcl_standard_reply(tokens)
                        case "BATCH": self.prtcl_BATCH(tokens)
                        case "TAGMSG": self.prtcl_TAGMSG(tokens)  # Typing notices and reactions
                        case "MARKREAD": self.prtcl_MARKREAD(tokens)
                        case "REDACT": self.prtcl_REDACT(tokens)
                        case "ACK": self.prtcl_ACK(tokens)
                        case "315" | "352" | "354": await self.bprtcl_who_replies(tokens)
                        case "ACCOUNT": self.prtcl_ACCOUNT(tokens)
                        case "AWAY": self.prtcl_AWAY(tokens)
                        case "CAP": await self.prtcl_CAP(tokens)
                        case "CHGHOST": self.prtcl_CHGHOST(tokens)
                        case "SETNAME": self.prtcl_SETNAME(tokens)
                        case "INVITE": await self.prtcl_INVITE(tokens)
                        case "730": self.prtcl_monitor_online(tokens)
                        case "731": self.prtcl_monitor_offline(tokens)
                        case "732" | "733": pass  # The answer to MONITOR L, which is never asked.
                        case "734": self.prtcl_monitor_full(tokens)
                        case "JOIN": self.prtcl_JOIN(tokens)
                        case "KICK": await self.prtcl_KICK(tokens)
                        case "MODE": self.prtcl_MODE(tokens)
                        case "NICK": await self.prtcl_NICK(tokens)
                        case "NOTICE": self.prtcl_NOTICE(tokens)
                        case "PART": self.prtcl_PART(tokens)
                        case "PING": await self.prtcl_PING(tokens)
                        case "PONG": self.prtcl_PONG(tokens)
                        case "PRIVMSG": await self.prtcl_PRIVMSG(tokens)
                        case "QUIT": self.prtcl_QUIT(tokens)
                        case "001" | "005": self.server_message_handler(tokens)
                        case "002" | "003" | "004" | "251" | "252" | "253" | "254" | "255" | "265":
                            self.server_message_handler(tokens)
                            if self.expecting("lusers"):
                                self.show_text(f"{self.server_name}: {self.reply_text(tokens)}\n", store=False)
                        case "321": pass
                        case "322":
                            await self.prtcl_322(tokens)
                        case "323":  await self.prtcl_323()
                        case "331" | "332" | "333" | "TOPIC": self.bprtcl_topic(tokens)
                        case "353": self.prtcl_353(tokens)
                        case "366": self.prtcl_366(tokens)
                        case "372": self.prtcl_372(tokens)
                        case "375": self.prtcl_375(tokens)
                        case "376": self.prtcl_376(tokens)
                        case "401": self.prtcl_401(tokens)
                        case "412": pass
                        case "433": await self.prtcl_433(tokens)
                        case "473" | "475" | "474" | "471": self.m_prtcl_ChannelJoinUnable(tokens)
                        case "476" | "479": await self.m_prtcl_BadChannelName(tokens)
                        case _:
                            if self.log_on:
                                logging.error(f"Unhandled Token command in handle_incoming_message: {tokens.command}.")
                                logging.error(f"Unhandled Token in handle_incoming_message: {tokens}")
                                logging.error(f"Unhandled Line in handle_incoming_message: {line}")
                            self.prtcl_unhandled(tokens, line)
                    self.finish_label(tokens)
                except Exception as e:
                    self.report_handler_failure(tokens, line, e)
                self.watch_latency(tokens, started)

    SLOW_HANDLER_SECONDS = 0.25   # A handler slower than this is logged: it holds up every line behind it.

    BEHIND_SECONDS = 5            # Chat this far behind its server-time stamp is logged, at most once a minute.

    def watch_latency(self, tokens, started):
        """Log what would explain a delay in incoming chat: a slow handler, or lines that arrive late.

        A handler that takes a long time holds up every line behind it. A line that arrives long after
        the server stamped it was held up before it reached us: by the network, by the server (a large
        WHO reply is sent ahead of chat), or by us. The two messages together tell which. Checking the
        clock against the server's stamp assumes the two clocks agree to within a second or so.
        """
        try:
            now = time.monotonic()
            spent = now - started
            if spent > self.SLOW_HANDLER_SECONDS:
                logging.warning(f"Slow handler: {tokens.command} took {spent * 1000:.0f} ms. Lines behind it waited.")
            if tokens.command in ("PRIVMSG", "NOTICE") and now - getattr(self, "_behind_logged", -60) >= 60:
                stamped = self.message_time(tokens)  # Aware when the server gave a stamp, naive when it is just now.
                behind = (datetime.now(stamped.tzinfo) - stamped).total_seconds()
                if behind > self.BEHIND_SECONDS:
                    self._behind_logged = now
                    logging.warning(f"Chat is arriving {behind:.0f} s after the server stamped it ({tokens.command}). "
                                    f"The last handler took {spent * 1000:.0f} ms.")
        except Exception as e:
            logging.error(f"Error in watch_latency: {e}")

    def report_handler_failure(self, tokens, line, error):
        """A handler raised. The loop goes on, but the failure is logged with its traceback and the line that caused it.

        The user is told once per command and connection, so one broken handler cannot fill the chat.
        """
        command = getattr(tokens, "command", "?")
        logging.error(f"Handler for {command} failed: {error!r}. Line: {self.hide_secrets(line)}", exc_info=error)
        if command not in self.handler_failures:
            self.handler_failures.add(command)
            self.add_server_message(f"Could not handle a {command} line from the server ({type(error).__name__}). Details are in the log.\n")

    # SASL numerics outside 400-599 that report a failure.
    _ERROR_NUMERICS = frozenset({"902", "904", "905", "906"})

    @staticmethod
    def _is_numeric(command):
        return len(command) == 3 and command.isdigit()

    @classmethod
    def _is_error_numeric(cls, command):
        return cls._is_numeric(command) and (400 <= int(command) <= 599 or command in cls._ERROR_NUMERICS)

    @staticmethod
    def reply_text(tokens):
        """The readable part of a numeric reply: everything after our own nickname."""
        params = tokens.params[1:]
        if tokens.command == "221":
            return f"Your user modes: {' '.join(params)}"
        if tokens.command == "303":
            return f"Online: {' '.join(params).strip() or 'none of them'}"
        if len(params) > 1:
            return f"{' '.join(params[:-1])}: {params[-1]}"
        return ' '.join(params) or tokens.command

    # Replies to the server information commands. A group's lines are shown in the chat only while
    # the user is waiting for them, so the same lines at connect time stay in the server window.
    # A group of None is always shown.
    _INFO_REPLIES = {
        **{code: "admin" for code in ("256", "257", "258", "259")},
        **{code: "info" for code in ("371", "374")},
        "351": "version",
        **{code: "stats" for code in ("211", "212", "213", "214", "215", "216", "217", "218", "219",
                                      "241", "242", "243", "244", "245", "246", "247", "248", "249")},
        **{code: None for code in ("710", "711", "712", "713", "714")},  # KNOCK
        # Your user modes, USERHOST, ISON, LINKS and HELP: only ever sent because you asked
        **{code: None for code in ("221", "302", "303", "364", "365", "704", "705", "706")},
    }

    def expect_reply(self, group, seconds=20):
        """Show the next replies of this group in the chat, for a short while."""
        self.solicited[group] = time.monotonic() + seconds

    def expecting(self, group):
        return self.solicited.get(group, 0) > time.monotonic()

    def prtcl_info_reply(self, tokens):
        """Show one reply to a command that asks the server for information."""
        message = f"{self.server_name}: {self.reply_text(tokens)}\n"
        group = self._INFO_REPLIES[tokens.command]
        if group is None or self.expecting(group):
            self.show_text(message, store=False)
        self.add_server_message(message, in_view=group is None or self.expecting(group))

    def prtcl_unhandled(self, tokens, line):
        """Show a server line that has no handler, so it is never dropped silently.

        Numerics go to the chat (errors) or the server window (the rest). Other commands from a
        server (a source without a '!') go to the server window as raw text. The source is read
        from the line itself, because servers often send from a different name than the one
        in the config, such as a node of the network.
        """
        command = tokens.command
        if self.log_on:
            logging.warning(f"Unhandled line from {self.server_name}: {line}")

        if self._is_numeric(command):
            message = f"{self.server_name}: {self.reply_text(tokens)}{self.reply_context()}"
            if self._is_error_numeric(command):
                self.show_text(f"{message}\n", store=False)
            self.add_server_message(f"{message}\n", in_view=self._is_error_numeric(command))
        elif tokens.source and '!' not in tokens.source:
            self.handle_server_message(line)
