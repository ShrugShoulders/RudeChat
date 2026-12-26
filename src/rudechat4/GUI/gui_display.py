"""The chat view. Lines are decoded off the GUI thread and then appended here. Mixed into ``RudeGui``."""
import logging
import os
import random

from PyQt6.QtCore import QObject, QRunnable, QTimer, pyqtSignal
from PyQt6.QtGui import QTextCursor

from rudechat4.Util.rude_formatter import escape_color_codes
from rudechat4.global_variables import G_SOURCE_DIR


class BatchDecoderWorkerSignals(QObject):
    # Decoded runs for a group of messages, and the display generation they were started under
    decoded = pyqtSignal(list, int)

    # Signal batch completion
    finished = pyqtSignal()

    # The same, carrying the display generation, so the GUI thread knows which batch ended
    done = pyqtSignal(int)


class BatchDecoderWorker(QRunnable):
    """Decode messages off the GUI thread and hand the runs back in groups.

        Every worker runs on one shared single-thread pool, so groups reach the GUI in the order the
        messages were submitted. A group is inserted in one edit block, so ``CHUNK`` trades how often
        the window can repaint during a long batch against how much layout work is repeated.
    """
    CHUNK = 100

    def __init__(self, messages_input, decode_func, generation):
        super().__init__()

        # Unify the input: wrap a single string in a list
        if isinstance(messages_input, str):
            self.messages_list = [messages_input]
        elif isinstance(messages_input, list):
            self.messages_list = messages_input
        else:
            self.messages_list = []

        self.decode_func = decode_func
        self.generation = generation
        self.signals = BatchDecoderWorkerSignals()

    def run(self):
        """Decode all messages in order and emit ``decoded`` once per CHUNK messages."""
        pending = []
        for count, message in enumerate(self.messages_list, 1):
            try:
                pending.extend(self.decode_func(message))
            except Exception as e:
                logging.error(f"BatchDecoderWorker error: {e} for message: {message}...")
            if count % self.CHUNK == 0 and pending:
                self.signals.decoded.emit(pending, self.generation)
                pending = []
        if pending:
            self.signals.decoded.emit(pending, self.generation)

        self.signals.finished.emit()
        self.signals.done.emit(self.generation)


class DisplayMixin:
    """The chat view. Lines are decoded off the GUI thread and then appended here."""

    def display_last_messages(self, channel=None, num=800, server_name=None):
            if server_name is not None and channel is not None:
                try:
                    # Ensure the client is accessible.
                    messages = self.irc_client.channel_messages[server_name][channel]
                    # Slice the list to get the oldest to newest messages
                    messages_to_process = self.irc_client.visible_lines(messages)[-num:] 
                except Exception as e:
                    logging.error(f"Exception on dictionary lookup display_last_messages: {e}")
                    messages_to_process = []
                
                if messages_to_process:
                    self.start_decoder(messages_to_process)
                else:
                    self.pinned_generation = None  # Nothing is coming to wait for

            else:
                logging.info(f"display_last_messages: given server_name \'{server_name}\' or given channel \'{channel}\' is None")

    def clear_topic_label(self):
        self.topic_label.setText("Topic: ")

    def clear_user_list(self):
        self.user_selector_list.clear()

    def clear_text_widget(self):
        # Text still being decoded for the old view must not land in the new one.
        self.display_generation += 1
        self.showing_startup = False
        self.chat_box.clear()

    def clear_chat_window(self):
        current_channel = self.irc_client.current_channel

        if current_channel:
            self.clear_text_widget()
            self.irc_client.channel_messages.setdefault(self.irc_client.server, {})[current_channel] = []

    def show_startup_screen(self):
        """Draw the splash art once, as the start-up screen. Connected lines are added under it, whichever
        server they come from, until something else takes over the view (``clear_text_widget``)."""
        self.show_startup_art()
        self.showing_startup = True

    def show_startup_art(self):
        splash_directory = os.path.join(G_SOURCE_DIR, "Resources/Splashes")

        try:
            # List all .txt files in the Splash directory
            txt_files = [f for f in os.listdir(splash_directory) if f.endswith(".txt")]

            if not txt_files:
                raise FileNotFoundError("No .txt files found in the Splash directory")

            # Choose a random .txt file
            random_art_file = random.choice(txt_files)
            art_path = os.path.join(splash_directory, random_art_file)

            with open(art_path, "r", encoding='utf-8') as art_file:
                art_content = art_file.read()

                # Escape color codes in the art content
                escaped_art_content = escape_color_codes(art_content)

                self.insert_text_widget(escaped_art_content)
        except FileNotFoundError as e:
            logging.error(f"Error displaying startup art: {e}")

    # Text & Formatting
    def insert_text_widget(self, message):
        """Decode ``message`` (a string or a list of strings) in the background and append it."""
        self.start_decoder(message)

    def start_decoder(self, messages):
        worker = BatchDecoderWorker(messages, self.formatter.decode_message, self.display_generation)
        worker.signals.decoded.connect(self.handle_decoded_text)
        worker.signals.done.connect(self.release_pinned_view)
        self.decode_pool.start(worker)

    def handle_decoded_text(self, formatted_text, generation):
        """Append decoded runs, unless the view was cleared after they were requested."""
        if generation != self.display_generation:
            return
        self.tag_text(formatted_text)
        if generation == self.pinned_generation:
            self.scroll_to_end()

    def release_pinned_view(self, generation):
        """The batch for a channel switch is in. Scroll to the end once more, then let the user scroll freely."""
        if generation != self.pinned_generation:
            return
        self.scroll_to_end()
        # Layout can settle after the last insert, so repeat once on the next turn of the event loop.
        QTimer.singleShot(0, lambda: self.scroll_to_end() if self.display_generation == generation else None)
        self.pinned_generation = None

    def scroll_to_end(self):
        bar = self.chat_box.verticalScrollBar()
        bar.setValue(bar.maximum())

    def tag_text(self, formatted_text):
        cursor = self.chat_box.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)

        # One edit block means one layout pass for the whole group instead of one per run.
        with self.chat_box.keeping_place():
            cursor.beginEditBlock()
            try:
                for text, char_format in formatted_text:
                    try:
                        # Insertion happens at the end of the document,
                        # leaving the user's view/selection undisturbed
                        cursor.insertText(text, char_format)
                    except Exception as e:
                        logging.error(f"Error in tag_text: {e}")
            finally:
                cursor.endEditBlock()
        self.insert_and_scroll()

    def scroll_on_channel_click(self):
        self.chat_box.moveCursor(QTextCursor.MoveOperation.End)
        self.chat_box.ensureCursorVisible()

    def insert_and_scroll(self):
        cursor = self.chat_box.textCursor()
        v_scrollbar = self.chat_box.verticalScrollBar()
        
        if cursor.hasSelection():
            return

        is_at_bottom = v_scrollbar.value() >= v_scrollbar.maximum() - 60
        
        if is_at_bottom:
            v_scrollbar.setValue(v_scrollbar.maximum())
