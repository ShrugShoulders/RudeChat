"""Cowsay, fortune and paste uploads. Mixed into ``RudeChatClient``."""
import asyncio
from datetime import datetime
import http.client
import json
import os
import random
import ssl
import textwrap
import urllib.parse

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QMessageBox
import requests

from rudechat4.Client.client_common import UploadError
from rudechat4.Util.proxy import PROXY_NONE, connect_through_proxy
from rudechat4.global_variables import G_SOURCE_DIR


class ExtrasMixin:
    """Cowsay, fortune and paste uploads."""

    def cowsay(self, message):
        """Formats the given message in a 'cowsay' format."""
        def random_color():
            """Returns a random IRC color code."""
            return f'\x03{random.randint(2, 15):02d}'

        # Find the longest line in the input message to determine the maximum width.
        max_line_length = max(len(line) for line in message.split('\n'))
        # Adjust for the added spaces and border characters
        # 2 for initial and end space + 2 for border characters. A short message keeps a usable width,
        # because textwrap refuses a width of 0 or less.
        adjusted_width = max(max_line_length - 4, min(max_line_length, 10), 1)

        # Manually split lines to check for one-word lines.
        raw_lines = message.split('\n')
        wrapped_lines = []
        for line in raw_lines:
            if len(line.split()) == 1:  # Single word line
                wrapped_lines.append(line)
            else:
                wrapped_lines.extend(textwrap.wrap(line, adjusted_width) or [""])  # A blank line stays a blank line.

        # Format lines using cowsay style.
        if len(wrapped_lines) == 1:
            # Special case: single line message.
            combined_message = f"/ {wrapped_lines[0].ljust(adjusted_width)} \\"
        else:
            lines = [f"/ {wrapped_lines[0].ljust(adjusted_width)} \\"]
            for line in wrapped_lines[1:-1]:
                lines.append(f"| {line.ljust(adjusted_width)} |")
            lines.append(f"\\ {wrapped_lines[-1].ljust(adjusted_width)} /")
            combined_message = '\n'.join(lines)

        # Find the longest line again (after formatting) to adjust the borders accordingly.
        max_line_length = max(len(line) for line in combined_message.split('\n'))

        top_border = ' ' + '_' * (max_line_length - 2)

        # Set the bottom border to match the max line length
        bottom_border = ' ' + '-' * (max_line_length - 2)

        cow = """
       \\   ^__^
        \\  (oo)\\_______
           (__)\\       )\\/\\
               ||----w |
               ||     ||"""

        # Apply random colors
        top_border_colored = random_color() + top_border + '\x0F'
        bottom_border_colored = random_color() + bottom_border + '\x0F'
        combined_message_colored = '\n'.join([random_color() + line + '\x0F' for line in combined_message.split('\n')])

        return f"{top_border_colored}\n{combined_message_colored}\n{bottom_border_colored}{cow}"

    def wrap_text(self, text, width=100):
        """Dont spam that channel"""
        return textwrap.fill(text, width)

    FORTUNE_DIRECTORY = os.path.join(G_SOURCE_DIR, "Resources", "Fortunes")

    def fortune_lists(self):
        """The names of the fortune lists, which are the .txt files in the Fortunes folder, without the extension."""
        try:
            return sorted(f[:-4] for f in os.listdir(self.FORTUNE_DIRECTORY) if f.endswith('.txt'))
        except OSError:
            return []

    def fortune_match(self, name):
        """The fortune list a typed name means, or None.

        The name is compared with the files that exist, so it can never point anywhere else: ``../x``
        or an absolute path matches nothing. The case of the name doesn't matter.
        """
        wanted = (name or "").lower()
        return next((listed for listed in self.fortune_lists() if listed.lower() == wanted), None)

    def get_fortune_file(self, file_name=None):
        """The path of the named fortune list, or of a random one when no name is given. None if there is none."""
        if file_name:
            listed = self.fortune_match(file_name)
            return os.path.join(self.FORTUNE_DIRECTORY, listed + ".txt") if listed else None
        lists = self.fortune_lists()
        return os.path.join(self.FORTUNE_DIRECTORY, random.choice(lists) + ".txt") if lists else None

    def pick_fortune(self, file_name=None):
        """One random entry of a fortune list, as ``(text, None)``, or ``(None, reason)`` when there isn't one."""
        path = self.get_fortune_file(file_name)
        if path is None:
            lists = self.fortune_lists()
            if file_name:
                shown = file_name if len(file_name) <= 40 else file_name[:40] + "..."
                return None, f"There is no fortune list named '{shown}'. Lists: {', '.join(lists) or 'none'}"
            return None, "There are no fortune lists."
        try:
            with open(path, 'r', encoding='utf-8') as f:
                entries = [entry.strip() for entry in f.read().split('%') if entry.strip()]
        except (OSError, UnicodeDecodeError) as e:
            return None, f"Could not read the fortune list {os.path.basename(path)}: {e}"
        if not entries:
            return None, f"The fortune list {os.path.basename(path)} is empty."
        return random.choice(entries), None

    async def fortune_cowsay(self, mode_symbol, file_name=None):
        colored_sender = self.ansi_color_nickname(self.nickname)
        timestamp = datetime.now().strftime('[%H:%M:%S] ')
        selected_channel = self.sendable_channel()
        if selected_channel is None:
            return

        chosen_fortune, problem = self.pick_fortune(file_name)
        if problem:
            self.show_text(f"{problem}\n")
            return

        wrapped_fortune_text = self.wrap_text(chosen_fortune)
        cowsay_fortune = self.cowsay(wrapped_fortune_text)

        for line in cowsay_fortune.split('\n'):
            if self.use_time_stamp == True:
                formatted_message = f"{timestamp}<{mode_symbol}{colored_sender}> {line}\n"
            elif self.use_time_stamp == False:
                formatted_message = f"<{mode_symbol}{colored_sender}> {line}\n"
            if not await self.send_user_message(f'PRIVMSG {selected_channel} :{line}'):
                return
            await self.pace(0.4)
            if self.local_echo():
                await self.append_to_channel_history(selected_channel, line, mode_symbol)
                if self.echoes_here(selected_channel):
                    self.show_text(formatted_message, store=False)

    async def cowsay_custom_message(self, message, mode_symbol):
        """Wrap a custom message using the cowsay format."""
        colored_sender = self.ansi_color_nickname(self.nickname)
        timestamp = datetime.now().strftime('[%H:%M:%S] ')
        selected_channel = self.sendable_channel()
        if selected_channel is None:
            return
        wrapped_message = self.wrap_text(message)
        cowsay_output = self.cowsay(wrapped_message)

        for line in cowsay_output.split('\n'):
            if self.use_time_stamp == True:
                formatted_message = f"{timestamp}<{mode_symbol}{colored_sender}> {line}\n"
            elif self.use_time_stamp == False:
                formatted_message = f"<{mode_symbol}{colored_sender}> {line}\n"
            if not await self.send_user_message(f'PRIVMSG {selected_channel} :{line}'):
                return
            await self.pace(0.4)
            if self.local_echo():
                await self.append_to_channel_history(selected_channel, line, mode_symbol)
                if self.echoes_here(selected_channel):
                    self.show_text(formatted_message, store=False)

    def show_upload_error(self, message):
        """Show an upload error without a nested Qt loop, so the asyncio loop keeps running."""
        box = QMessageBox(QMessageBox.Icon.Warning, "Upload Error", message, parent=self.gui)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        box.open()

    def post_json_through_proxy(self, url, payload):
        """POST JSON over the proxy. Returns (status, decoded body). Blocking."""
        parts = urllib.parse.urlsplit(url)
        host = parts.hostname
        secure = parts.scheme == 'https'
        timeout = max(self.UPLOAD_TIMEOUT)
        port = parts.port or (443 if secure else 80)
        sock = connect_through_proxy(
            self.proxy_type, self.proxy_host, self.proxy_port, host, port,
            self.proxy_username, self.proxy_password, timeout)
        try:
            if secure:
                sock = ssl.create_default_context().wrap_socket(sock, server_hostname=host)
            connection = http.client.HTTPSConnection(host, port, timeout=timeout) if secure \
                else http.client.HTTPConnection(host, port, timeout=timeout)
            connection.sock = sock
            path = parts.path or '/'
            if parts.query:
                path += '?' + parts.query
            connection.request('POST', path, body=json.dumps(payload),
                               headers={'Content-Type': 'application/json'})
            response = connection.getresponse()
            return response.status, json.loads(response.read().decode('utf-8'))
        finally:
            sock.close()

    def upload_paste(self, filename):
        """Read the file and post it to the paste service. Blocking: run it in a worker thread.

        Returns the paste link. Raises UploadError with a message fit to show the user.
        """
        try:
            with open(filename, 'rb') as f:
                raw = f.read()
        except FileNotFoundError:
            raise UploadError("File not found.")
        except OSError as e:
            raise UploadError(f"Error checking file content or extension: {e}")

        try:
            content = raw.decode('utf-8')
        except UnicodeDecodeError:
            raise UploadError("Not a supported filetype.")

        payload = {"expiry": "1day", "files": [{"lexer": "autodetect", "content": content}]}
        try:
            if self.proxy_type == PROXY_NONE:
                outcome = requests.post(url=self.UPLOAD_URL, json=payload, timeout=self.UPLOAD_TIMEOUT)
                status, body = outcome.status_code, outcome.json()
            else:
                status, body = self.post_json_through_proxy(self.UPLOAD_URL, payload)
            if status == 200:
                return body["link"]
            raise UploadError(str(body.get("message", "Unknown Error")))
        except UploadError:
            raise
        except (requests.exceptions.RequestException, OSError) as e:
            raise UploadError(f"Network error during upload: {e}")
        except KeyError:
            raise UploadError("Error parsing server response.")
        except Exception as e:
            raise UploadError(f"An unexpected error occured: {e}")

    async def handle_upload(self, filename, channel):
        """Upload the chosen file and post the link in ``channel``, the chat it was started from."""
        try:
            link = await asyncio.to_thread(self.upload_paste, filename)
        except UploadError as e:
            self.show_upload_error(str(e))
            return
        if channel not in self.joined_channels:
            self.show_upload_error(f"You are no longer in {channel}, so the link was not posted:\n{link}")
            return
        text = "RudeChat Upload: " + link
        window = self.pop_out_window(channel)
        if window is not None:
            await self.command_parser(text, pop_out=(channel, window))
            return
        await self.register_user_activity()
        self.user_send_failed = False
        await self.send_message_chunks([text], channel, datetime.now().strftime('[%H:%M:%S] ') if self.use_time_stamp else "")
        if self.user_send_failed:
            self.user_send_failed = False
            self.show_upload_error(f"The link could not be posted in {channel}:\n{link}")
