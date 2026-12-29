"""The message box: sending, recalling earlier lines and uploads. Mixed into ``RudeGui``."""
import logging

from PyQt6.QtWidgets import QFileDialog, QMessageBox

from rudechat4.Client.client_sending import SendingMixin  # Only hide_secrets is used
from rudechat4.Util.background import spawn
from rudechat4.Util.format_codes import shorthand_to_codes
from rudechat4.Util.upload_check import upload_question
from rudechat4.global_variables import UPLOAD_URL


class EntryMixin:
    """The message box: sending, recalling earlier lines and uploads."""

    REACTIONS = ("👍", "❤️", "😂", "😮", "😢", "🎉")

    def on_entry_text_changed(self):
        """Tell the client the entry box changed, so it can say we are typing (IRCv3 typing)."""
        client = getattr(self, "irc_client", None)
        if client is not None and hasattr(client, "entry_changed"):
            client.entry_changed(self.text_field.text())

    def refresh_status_label(self):
        """Show who is typing in this tab and the message a reply is to. Also the clock for the typing pauses."""
        client = getattr(self, "irc_client", None)
        label = getattr(self, "status_label", None)
        if client is None or label is None or not hasattr(client, "typing_label_text"):
            return
        client.typing_tick()
        text = "   ·   ".join(part for part in (client.reply_status(), client.typing_label_text()) if part)
        if text != label.text():
            label.setText(text)
            label.setVisible(bool(text))

    def add_chat_menu_items(self, menu, line_text):
        """Reply and React for the chat line under the mouse, when the server passes message tags."""
        client = getattr(self, "irc_client", None)
        if client is None or not hasattr(client, "message_from_line") or not client.current_channel:
            return
        tab = client.current_channel
        if client.pending_reply:
            menu.addSeparator()
            menu.addAction("Cancel reply").triggered.connect(lambda: (client.cancel_reply(), self.refresh_status_label()))
        message = client.message_from_line(tab, line_text)
        if message is None:
            return
        can_reply, can_react = client.client_tag_ok("draft/reply"), client.client_tag_ok("draft/react")
        can_delete = "draft/message-redaction" in client.enabled_caps
        if not (can_reply or can_react or can_delete):
            return
        menu.addSeparator()
        if can_reply:
            menu.addAction("Reply to this message").triggered.connect(lambda: self.start_reply_to(message))
        if can_react:
            react = menu.addMenu("React")
            for emoji in self.REACTIONS:
                react.addAction(emoji).triggered.connect(lambda _checked=False, emoji=emoji: self.react_to_message(message, emoji))
        if can_delete:
            menu.addAction("Delete this message").triggered.connect(lambda: self.delete_chat_message(message))

    def start_reply_to(self, message):
        client = self.irc_client
        client.start_reply(client.current_channel, message)
        self.text_field.setFocus()
        self.refresh_status_label()

    def react_to_message(self, message, emoji):
        client = self.irc_client
        spawn(client.react_to(client.current_channel, message, emoji), name="react", loop=client.loop)

    def delete_chat_message(self, message):
        client = self.irc_client
        spawn(client.delete_message(client.current_channel, message), name="redact", loop=client.loop)

    def show_previous_entry(self):
        if self.history_index > 0:
            self.history_index -= 1
            self.text_field.setText(self.entry_history[self.history_index])

    def show_next_entry(self):
        if self.history_index < len(self.entry_history) - 1:
            self.history_index += 1
            self.text_field.setText(self.entry_history[self.history_index])
        elif self.history_index == len(self.entry_history) - 1:
            self.history_index += 1
            self.text_field.clear()

    def start_upload(self):
        """Pick a file here, in a Qt slot, so no dialog opens while the asyncio loop is running."""
        client = self.irc_client
        channel = client.sendable_channel(dcc_chat=True)  # The link goes here, whatever is on screen later
        if channel is None:
            return
        filename, _ = QFileDialog.getOpenFileName(self, 'Open File')
        if filename and self.confirm_upload(filename, channel):
            spawn(client.handle_upload(filename, channel), name="handle_upload", loop=client.loop)

    def confirm_upload(self, filename, channel):
        """Ask before the file leaves the machine. Anything but Yes cancels."""
        box = QMessageBox(QMessageBox.Icon.Question, "Upload File", upload_question(filename, UPLOAD_URL, channel=channel),
                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, self)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        return box.exec() == QMessageBox.StandardButton.Yes

    @staticmethod
    def holds_secret(user_input):
        """True for a line that carries a password, which the input history must not keep: /oper, /quote, and a
        message or notice to services or a ZNC module (what ``hide_secrets`` masks in the debug log)."""
        text = user_input.strip()
        if not text.startswith('/'):
            return False
        command, _, rest = text[1:].partition(' ')
        command = command.lower()
        if command in ('oper', 'pass'):
            return True
        if command == 'znc':  # Sent to *status or a module, apart from the three that are handled here
            words = rest.split()
            return bool(words) and words[0].lower() not in ('on', 'import', 'connectall')
        if command == 'quote':
            raw = rest.strip()
            return raw != SendingMixin.hide_secrets(raw)
        if command in ('msg', 'notice', 'query', 'cs', 'ns', 'chanserv', 'nickserv', 'identify', 'auth', 'login', 'register'):
            if command in ('msg', 'notice', 'query'):
                target, _, body = rest.strip().partition(' ')
                return bool(body) and (SendingMixin.hide_secrets(f"PRIVMSG {target} :{body}") != f"PRIVMSG {target} :{body}")
            return True
        return False

    async def on_enter_key(self):
        try:
            # Pasted text can hold several lines. Each one is sent on its own, like a typed line.
            lines = self.text_field.lines() or [self.text_field.text()]

            # Save each line to entry_history, except a login that holds a password
            for user_input in lines:
                if user_input and not self.holds_secret(user_input):
                    self.entry_history.append(user_input)

                    # Limit the entry_history to the last 10 messages
                    if len(self.entry_history) > 10:
                        self.entry_history.pop(0)

                    # Reset history_index to the end of entry_history
                    self.history_index = len(self.entry_history)

            self.text_field.clear()
            self.scroll_on_channel_click()
            client = self.irc_client
            limiter = client.send_limiter
            generation = limiter.generation
            if len(lines) > 1:
                limiter.queue_lines(len(lines))
                seconds = limiter.estimate(len(lines))
                if seconds >= 2:
                    client.show_text(f"Sending {len(lines)} lines, about {round(seconds)} seconds. /cancel stops the rest.\n", store=False)
            processed = 0
            try:
                for number, user_input in enumerate(lines):
                    if limiter.generation != generation:
                        break  # /cancel
                    client.user_send_failed = False
                    if self.format_shorthand_enabled:
                        user_input = shorthand_to_codes(user_input)
                    await client.command_parser(user_input)
                    if len(lines) > 1:
                        limiter.line_done()
                    processed += 1

                    # A line that never reached the server goes back in the box, with the lines after it,
                    # so it can be sent again.
                    if client.user_send_failed and user_input:
                        client.user_send_failed = False
                        if not self.text_field.text():
                            self.text_field.setText("\n".join(lines[number:]))
                        if self.entry_history and self.entry_history[-1] == lines[-1]:
                            for _ in lines[number:]:
                                if self.entry_history:
                                    self.entry_history.pop()
                            self.history_index = len(self.entry_history)
                        break
            finally:
                limiter.line_done(len(lines) - processed if len(lines) > 1 else 0)
        except Exception as e:
            logging.error(f"Error in on_enter_key: {e}")
