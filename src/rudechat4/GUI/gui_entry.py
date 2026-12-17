"""The message box: sending, recalling earlier lines and uploads. Mixed into ``RudeGui``."""
import logging

from PyQt6.QtWidgets import QFileDialog, QMessageBox

from rudechat4.Util.background import spawn
from rudechat4.Util.format_codes import shorthand_to_codes
from rudechat4.Util.upload_check import upload_question
from rudechat4.global_variables import UPLOAD_URL


class EntryMixin:
    """The message box: sending, recalling earlier lines and uploads."""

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

    async def on_enter_key(self):
        try:
            # Pasted text can hold several lines. Each one is sent on its own, like a typed line.
            lines = self.text_field.lines() or [self.text_field.text()]

            # Save each line to entry_history, except a login that holds a password
            for user_input in lines:
                if user_input and not user_input.lower().startswith('/oper '):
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
