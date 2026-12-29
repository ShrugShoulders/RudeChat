"""Server replies about topics, WHO, WHOIS and channel lists. Mixed into ``RudeChatClient``."""
from datetime import datetime, timedelta, timezone
import logging

from rudechat4.Client import rude_ircutil


class RepliesMixin:
    """Server replies about topics, WHO, WHOIS and channel lists."""

    # Combined Handlers
    def bprtcl_to_client(self, tokens):
        data = ""

        try:
            match tokens.command:
                case "ERROR": data = f"ERROR: {' '.join(tokens.params) if tokens.params else 'Unknown error'}\n"
                case "250": data = f"Server Info: {tokens.params[-1]}\n"
                case "266": data = f"Server Users Info: {tokens.params[-1]}\n"
                case "305":
                    self.away_users_dict.pop(self.nickname, None)
                    self.gui.highlight_away_users()
                    self.gui.update_users_label()
                    data = f"{self.server_name}: You are no longer marked as being away\n"
                case "306":
                    self.away_users_dict.setdefault(self.nickname, "Away")
                    self.gui.highlight_away_users()
                    self.gui.update_users_label()
                    data = f"{self.server_name}: You have been marked as being away\n"
                case "346": data = self.format_list_entry("Invite mask", tokens.params[1:])
                case "347": data = f"End of invite list for channel: {tokens.params[1]}\n"
                case "348": data = self.format_list_entry("Exception mask", tokens.params[1:])
                case "349": data = f"End of exception list for channel: {tokens.params[1]}\n"
                case "367": data = self.format_list_entry("Banmask", tokens.params[1:])
                case "368": data = f"End of ban list for channel: {tokens.params[1]}\n"
                case "728": data = self.format_list_entry("Quiet mask", tokens.params[1:])
                case "729": data = f"End of quiet list for channel: {tokens.params[1]}\n"
                case "381": data = f"{self.server_name}: {tokens.params[-1]}\n"
                case "391":
                    # <client> <server> :<time string>. Some servers leave out the server name.
                    server_name = tokens.params[1] if len(tokens.params) > 2 else tokens.source
                    data = f"Server Time from {server_name}: {tokens.params[-1]}\n"
                case "431": data = f"{tokens.source} {" ".join(tokens.params)}\n"
                case "461": data = f"{tokens.source} {" ".join(tokens.params)}\n"
                case "477": data = f"Cannot join channel {tokens.params[1]}: {tokens.params[2]}\n"

            # Ban list lines name their channel. A popped-out channel shows them in its own window.
            window = self.pop_out_window(tokens.params[1]) if tokens.command in ("346", "347", "348", "349", "367", "368", "728", "729") else None
            if window is not None:
                window.insert_text(data.rstrip("\n"))
            elif tokens.command == "ERROR" or (tokens.command in ("250", "266") and not self.expecting("lusers")):
                self.add_server_message(data)
            else:
                self.show_text(data)
        except Exception as e:
            logging.error(f"Error in bprtcl_to_client ({tokens.command}): {e}")

    def show_send_error(self, target, data):
        """Say that a message was refused in the chat it was typed in, not only in the server tab."""
        folded = self.casefold(target)
        chat = next((name for name in self.joined_channels if self.casefold(name) == folded), None)
        if chat is None:  # Sent with /msg, so there is no tab of its own
            self.show_text(data, store=False)
            return
        window = self.pop_out_window(chat)
        if window is not None:
            window.insert_text(data.rstrip("\n"))
            return
        self.history_for(chat).append(data)
        if self.casefold(self.current_channel or "") == folded:
            self.show_text(data, store=False)

    async def bprtcl_to_server(self, tokens):
        data = ""

        try:
            match tokens.command:
                case "KILL": data = f"{tokens.source} {tokens.params[0]}: {tokens.params[1]}\n"
                case "WALLOPS": data = f"{tokens.source}: {tokens.params[0]}\n"
                case "263":
                    if self.send_limiter.slow_down():
                        self.show_text(f"The server asked us to slow down, so lines go out more slowly for a while.\n")
                    source = tokens.source
                    param_len = len(tokens.params)

                    if param_len == 3:
                        issued_command = tokens.params[1]
                        message = tokens.params[2]
                        data = f"{source}: {issued_command} - {message}\n"
                    elif param_len == 2:
                        issued_command = tokens.params[0]
                        message = tokens.params[1]
                        data = f"{source}: {issued_command} - {message}\n"
                    else:
                        data = f"{source}: Unexpected parameter count ({param_len})\n"
                case "307": data = f"{tokens.source} {tokens.params[0]} {tokens.params[1]}: {tokens.params[2]}\n"
                case "324": data = f"Modes for {tokens.params[1]}: {tokens.params[2]}\n"
                case "328": data = f"URL for {tokens.params[1]} {tokens.params[2]}\n"
                case "329": data = f"Creation time for {tokens.params[1]}: {datetime.fromtimestamp(int(tokens.params[2]), tz=timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}\n"
                case "341": data = f"{tokens.source} {' '.join(tokens.params)}\n"
                case "378": data = f"{tokens.source} {tokens.params[0]} {tokens.params[1]}: {tokens.params[2]}\n"
                case "379": data = f"{tokens.source} {tokens.params[0]}: {tokens.params[1]} {tokens.params[2]}\n"
                case "396": data = f"Your host is now hidden as: {tokens.params[1]}. Reason: {tokens.params[2]}\n"
                case "403": data = f"{tokens.params[2]}: {tokens.params[1]}\n"
                case "404": data = f"{tokens.params[1]}: {tokens.params[2]}\n"
                case "432": data = f"{tokens.source} {tokens.params[0]}: {f"""{tokens.params[2]}"""}\n"
                case "442": data = f"{tokens.params[1]}: {tokens.params[2]}\n"
                case "443": data = f"{tokens.params[2]}: {tokens.params[3]}\n"
                case "464": data = f"{tokens.source} {tokens.params[0]} {tokens.params[1]}\n"
                case "472": data = f"Unknown mode for {tokens.params[1]}: {tokens.params[2]}\n"
                case "482": data = f"{tokens.params[1]}: {tokens.params[2]}\n"
                case "487": data = f"{tokens.source} {tokens.params[0]}: {f"""{tokens.params[1]}"""}\n"
                case "716": data = f"{tokens.source}: {tokens.params[1]} {tokens.params[2]}\n"
                case "900": data = f"Successfully authenticated as: {tokens.params[3]}\n"

            self.add_server_message(data, in_view=tokens.command in ("404", "464", "482"))
            if tokens.command == "404":
                self.show_send_error(tokens.params[1], data)
            if tokens.command in ("464", "482"):  # A refused OPER, or a command that needs channel operator status.
                self.show_text(data, store=False)
        except Exception as e:
            logging.error(f"Error in bprtcl_to_server ({tokens.command}): {e}")

    def bprtcl_topic(self, tokens):
        """Handle viewing/changing channel topics"""
        # 331, 332 and 333 start with our nickname, so the channel is second. A TOPIC change starts with the
        # channel, and a server may leave the topic off when it was cleared.
        needed = {"331": 2, "332": 3, "333": 3, "TOPIC": 1}.get(tokens.command, 2)
        if not rude_ircutil.has_params(tokens, needed):
            return
        channel_name = tokens.params[1] if tokens.command != "TOPIC" else tokens.params[0]
        try:
            match tokens.command:
                case "331":
                    # RPL_NOTOPIC (numeric 331) - The channel has no topic. Drop any older one.
                    self.gui.channel_topics.setdefault(self.server_name, {})[channel_name] = ""
                    window = self.pop_out_window(channel_name)
                    if window is not None:
                        window.insert_text("No topic is set")
                    elif channel_name == self.current_channel and self.is_displayed():
                        self.gui.topic_label.setText("Topic: ")
                        self.show_text("No topic is set\n", store=False)
                case "332":
                    # RPL_TOPIC (numeric 332) - Topic for the channel is being sent
                    topic = tokens.params[2]
                    # Check if the server entry exists in the dictionary
                    if self.server_name not in self.gui.channel_topics:
                        self.gui.channel_topics[self.server_name] = {}
                    # Set the topic for the channel under the server entry
                    self.gui.channel_topics[self.server_name][channel_name] = topic
                    window = self.pop_out_window(channel_name)
                    if window is not None:
                        window.insert_text(f"Topic: {topic}")
                    elif channel_name == self.current_channel and self.is_displayed():
                        self.gui.topic_label.setText(f"Topic: {topic}")
                        self.show_text(f"Topic: {topic}\n", store=False)
                case "333":
                    # RPL_TOPICWHOTIME (numeric 333) - Who set the topic and when
                    who_set = tokens.params[2]
                    window = self.pop_out_window(channel_name)
                    if window is not None:
                        window.insert_text(f"Topic Set By: {who_set}")
                    elif channel_name == self.current_channel:
                        self.show_text(f"Topic Set By: {who_set}\n", store=False)
                case "TOPIC":
                    # TOPIC command is received indicating a change in topic
                    topic = tokens.params[1] if len(tokens.params) > 1 else ""
                    message = f"Topic has been changed to: {topic}\n"

                    # Check if the server entry exists in the dictionary
                    if self.server_name not in self.gui.channel_topics:
                        self.gui.channel_topics[self.server_name] = {}
                    self.gui.channel_topics[self.server_name][channel_name] = topic

                    # Add TOPIC CHANGED message to channel history & Display message 
                    if self.server not in self.channel_messages:
                        self.channel_messages[self.server] = {}
                    if channel_name not in self.channel_messages[self.server]:
                        self.channel_messages[self.server][channel_name] = []

                    self.channel_messages[self.server][channel_name].append(message)

                    # Set the topic for the channel under the server entry
                    window = self.pop_out_window(channel_name)
                    if window is not None:
                        window.set_topic()
                        window.insert_text(message.rstrip("\n"))
                    elif channel_name == self.current_channel and self.is_displayed():
                        self.gui.topic_label.setText(f"Topic: {topic}")
                        self.show_text(message, store=False)
        except Exception as e:
            logging.error(f"Error in bprtcl_topic ({tokens.command}): {e}")

    NO_MODES_TEXT = "No Modes"

    @classmethod
    def merge_who_modes(cls, current, channel, modes):
        """Update the User Data "mode" text, "#a(@), #b(+)", with what WHO just said about ``channel``.

        A channel appears once, with its latest status. A user with no status there has no entry, and
        a user with no status anywhere reads "No Modes".
        """
        entries = {}
        for item in current.split(", "):
            name, bracket, rest = item.rpartition("(")
            if bracket and rest.endswith(")") and name:
                entries[name] = rest[:-1]
        if modes:
            entries[channel] = modes
        else:
            entries.pop(channel, None)
        return ", ".join(f"{name}({status})" for name, status in entries.items()) or cls.NO_MODES_TEXT

    async def bprtcl_who_replies(self, tokens):
        if self.log_on:
            logging.debug(f"WHO Tokens: {tokens}")
        if not hasattr(self, 'who_details'):
            self.who_details = []

        # Helper method to compile WHO data.
        def update_user_data(nickname, new_data):
            # Check if the user already exists in who_user_data
            if nickname in self.who_user_data:
                user_data = self.who_user_data[nickname]

                # Update the "shared-channels"
                if "channel" in new_data:
                    # Ensure "shared-channels" is a string
                    if "shared-channels" not in user_data:
                        user_data["shared-channels"] = user_data.get("channel", new_data["channel"])
                    elif new_data["channel"] not in user_data["shared-channels"].split(", "):
                        # Append the new channel to the string if it's not already included
                        user_data["shared-channels"] += f", {new_data['channel']}"

                # Update other fields in user_data
                for key, value in new_data.items():
                    if key not in {"shared-channels", "mode"} and (key not in user_data or user_data[key] != value):
                        user_data[key] = value

                # Update the "mode" field: one entry per channel, replaced when the user's status there changes.
                if "mode" in new_data and "channel" in new_data:
                    user_data["mode"] = self.merge_who_modes(user_data.get("mode", ""), new_data["channel"], new_data["mode"])

            else:
                # Initialize new user data with "shared-channels" and "mode" as strings
                new_data["shared-channels"] = new_data.get("channel", "")
                new_data["mode"] = self.merge_who_modes("", new_data["channel"], new_data["mode"]) if "mode" in new_data else ""
                self.who_user_data[nickname] = new_data

        try:
            if (tokens.command == "315"):
                messages = []
                for details in self.who_details:
                    message = f"User {details['nickname']} ({details['username']}@{details['host']}) on {details['server']} in {details['channel']} - Status: {details['status']} ({details['mode']}) {details['who_message']}"
                    messages.append(message)
                final_message = "\n".join(messages)
                if self.who_user_request:
                    self.show_text(f"{final_message}\n")
                    self.who_user_request = False

                # Reset the who_details for future use
                self.who_details = []
            else:
                channel = tokens.params[1]
                username = tokens.params[2]
                host = tokens.params[3]
                server = tokens.params[4]
                nickname = tokens.params[5]
                status = tokens.params[6]
                mode_state = status[1:] if len(status) > 1 else ""
                account = ""
                who_message = ""

                # Determine if the user is away
                away_status = "Away" if status.startswith('G') else "Active"
                self._who_reply_data_handler(away_status, nickname)

                user_details = {}

                match tokens.command:
                    case "352":
                        who_message = tokens.params[7]

                        user_details = {
                            "nickname": nickname,
                            "username": username,
                            "host": host,
                            "server": server,
                            "channel": channel,
                            "status": away_status,
                            "mode": mode_state,
                            "who_message": who_message
                        }
                    case "354":
                        account = tokens.params[8]
                        if account in self.NO_ACCOUNT:
                            account = ""  # Not logged in. Don't show 0 as an account name.
                        who_message = tokens.params[9]

                        user_details = {
                            "nickname": nickname,
                            "username": username,
                            "host": host,
                            "server": server,
                            "channel": channel,
                            "status": away_status,
                            "mode": mode_state,
                            "account": account,
                            "who_message": who_message
                        }

                update_user_data(nickname, user_details)
                self.who_details.append(user_details)

                if (tokens.command == "354"): self.cache_accountname(nickname, account)
        except Exception as e:
            logging.error(f"Error in bprtcl_who_replies ({tokens.command}): {e}")

    WHOIS_FIELDS = {
        "301": "Away", "312": "Server", "313": "Operator", "317": "Idle Time", "319": "Channels",
        "330": "Logged In As", "338": "Actual IP", "671": "Secure Connection", "275": "Secure Connection",
        "276": "Certificate Fingerprint", "310": "Helper", "320": "Note", "335": "Bot",
        "307": "Registered", "378": "Connecting From", "379": "Modes",
    }

    whowas_nicks = None   # Folded nicknames whose WHOWAS answer is still arriving

    def show_whowas(self, text):
        self.show_text(f"{text}\n", store=False)
        self.add_server_message(f"{text}\n", in_view=True)

    def prtcl_whowas(self, tokens):
        """``314`` starts one past user of a nickname, and ``369`` ends the answer."""
        if len(tokens.params) < 2:
            return
        if self.whowas_nicks is None:
            self.whowas_nicks = set()
        nickname = tokens.params[1]
        if tokens.command == "369":
            self.whowas_nicks.discard(self.casefold(nickname))
            self.show_whowas(f"End of WHOWAS for {nickname}")
            return
        self.whowas_nicks.add(self.casefold(nickname))
        user, host = tokens.params[2], tokens.params[3]
        self.show_whowas(f"WHOWAS {nickname}: {user}@{host} ({tokens.params[-1]})")

    async def bprtcl_whois_replies(self, tokens):
        try:
            nickname = tokens.params[1]
            info = tokens.params[2]
            # WHOWAS answers with some of the same numerics. They are about someone who has gone, not the WHOIS record.
            if tokens.command in ("312", "330", "338") and self.casefold(nickname) in (self.whowas_nicks or ()):
                detail = info if tokens.command == "330" else " ".join(tokens.params[2:])
                self.show_whowas(f"  {self.WHOIS_FIELDS[tokens.command]}: {detail}")
                return
            # Outside a WHOIS these three are shown as ordinary server lines
            if tokens.command in ("307", "378", "379") and nickname not in self.whois_data:
                await self.bprtcl_to_server(tokens)
                return
            match tokens.command:
                case "311":
                    self.whois_data[nickname] = {"Username": info, "Hostname": tokens.params[3], "Realname": tokens.params[5]}
                case "318":
                    record = self.whois_data.get(nickname)
                    # Only a WHOIS that was asked for is shown. A background one (away check) is not, and it can't
                    # use up the request of another nickname.
                    folded = self.casefold(nickname)
                    wanted = folded in self.whois_requested
                    self.whois_requested.discard(folded)
                    # A 401 comes first for a missing nick, and a 301 alone can leave a partial record.
                    if wanted and record and "Username" in record:
                        whois_response = f"WHOIS for {nickname}:\n"
                        for key, value in record.items():
                            whois_response += f"{key}: {value}\n"

                        # Generate and append the /ignore suggestion
                        ignore_suggestion = f"*!{record['Username']}@{record['Hostname']}"
                        whois_response += f"\nSuggested /ignore mask: {ignore_suggestion}\n"

                        self.whois_display(whois_response)
                        self.show_whois_to_asker(nickname, whois_response)
                        await self.save_whois_to_file(nickname)
                case _:
                    field = self.WHOIS_FIELDS.get(tokens.command)
                    if field is None:
                        return
                    # Some servers send 301 or 330 before 311, so those two start a record.
                    if tokens.command in ("301", "330"):
                        record = self.whois_data.setdefault(nickname, {})
                    else:
                        record = self.whois_data.get(nickname)
                    if record is None:
                        return
                    if tokens.command == "317":
                        info = str(timedelta(seconds=int(info)))
                    if tokens.command == "319" and field in record:
                        info = f"{record[field].rstrip()} {info}"  # A long channel list comes as several lines
                    record[field] = info
                    if tokens.command == "301" and nickname in self.away_users_dict:
                        self.away_users_dict[nickname] = info

        except Exception as e:
            logging.error(f"Error in bprtcl_whois_replies ({tokens.command}): {e}")

    @staticmethod
    def format_list_entry(label, params):
        """Text for one entry of a ban, invite, exception or quiet list.

        ``params`` start at the channel. The quiet list (728) adds the mode letter before the mask.
        """
        channel, rest = params[0], params[1:]
        if rest and len(rest[0]) == 1 and rest[0].isalpha():
            rest = rest[1:]
        mask = rest[0] if rest else ""
        setter = rest[1] if len(rest) > 1 else "unknown"
        when = rude_ircutil.format_timestamp(rest[2]) if len(rest) > 2 else "unknown"
        return f"Channel: {channel}, {label}: {mask}, Set by: {setter}, Timestamp: {when}\n"

    def prtcl_standard_reply(self, tokens):
        """FAIL and WARN go to the chat and the server tab. NOTE goes to the server tab only."""
        try:
            if tokens.command == "FAIL":
                self.history_failed(tokens)
            message = f"{self.server_name}: {tokens.command} {rude_ircutil.format_standard_reply(tokens.params)}{self.reply_context()}"
            if tokens.command != "NOTE":
                self.show_text(f"{message}\n", store=False)
            self.add_server_message(f"{message}\n", in_view=tokens.command != "NOTE")
        except Exception as e:
            logging.error(f"Error in prtcl_standard_reply ({tokens.command}): {e}")
