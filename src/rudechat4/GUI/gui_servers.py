"""Loading the server files, and starting and finding their clients. Mixed into ``RudeGui``."""
import asyncio
import logging

from rudechat4.Util import config_store
from rudechat4.Util.background import spawn
from rudechat4.rude_client import RudeChatClient


class ServersMixin:
    """Loading the server files, and starting and finding their clients."""

    def init_client(self):
        self.irc_client = RudeChatClient(self.chat_box, self.text_field, self.master, self)
        self.apply_settings()
        self.show_startup_art()

    # Client Management
    @staticmethod
    def same_server(first, second):
        """True when two names are the same saved server."""
        return bool(first) and bool(second) and first.lower() == second.lower()

    def server_checker(self, server):
        """True when the saved server called ``server`` is already loaded by a client.

        It is matched by its name under ``servers``, not by its ``server_name`` setting, so one whose name
        differs from that is still recognised. With no such saved server, the name is
        compared with the loaded server names instead.
        """
        name = server.lower().split(" ")[0]
        config_path = self.find_config_file(name)
        if config_path:
            return any(self.same_server(getattr(client, "config", None), config_path) for client in self.clients.values())
        return any(key.lower() == name for key in self.clients)

    def add_client(self, server_name, irc_client):
        """Register a client under its server name. Returns False, and changes nothing, if the name is taken.

        Names are compared without regard to case. A second client is never allowed to replace a
        loaded one, because the replaced client would keep its connection and tasks with nothing
        left that could reach it.
        """
        if any(key.lower() == server_name.lower() for key in self.clients):
            return False

        # Store the IRC client instance.
        self.clients[server_name] = irc_client

        # Get the current list of unique server names from the clients dictionary keys.
        unique_server_names = list(self.clients.keys())
        
        # Clear the existing items in the QComboBox.
        self.server_selector_box.clear()

        # Add the unique server names to the QComboBox.
        for server in unique_server_names:
            self.server_selector_box.addItem(server)

        # Find the index of the newly added server name
        index = self.server_selector_box.findText(server_name)
        if index != -1:
            self.server_selector_box.setCurrentIndex(index)
        
        self.select_first_server()
        return True

    @staticmethod
    def peek_server_name(config_file):
        """The ``server_name`` in a file, or None if it has none or can't be read. Changes nothing."""
        try:
            return RudeChatClient._load_config(config_file).get('IRC', 'server_name', fallback=None)
        except Exception:
            return None

    def note_unloaded(self, config_file):
        """Remember a file that was not loaded, so it isn't retried until it changes."""
        try:
            self.skipped_configs[config_file] = config_store.server_stamp(config_file)
        except config_store.SettingsError as e:
            logging.error(str(e))

    def unchanged_since_skip(self, config_file):
        """True when the file was not loaded earlier and hasn't been edited since."""
        try:
            stamp = config_store.server_stamp(config_file)
        except config_store.SettingsError:
            return False
        return stamp is not None and self.skipped_configs.get(config_file) == stamp

    def server_busy(self, config_name):
        """True while the saved server is connecting, when it can't safely be renamed or deleted."""
        return any(client.connecting for client in self.clients.values()
                   if self.same_server(getattr(client, "config", None), config_name))

    def replace_server(self, old, new=None, files=None, apply=True):
        """A saved server was deleted (``new`` is None) or renamed. Unload it, then load it under its new name.

        ``files`` is ``(old, new)`` when its history and lists move too. With ``apply`` False the app is
        closing, so the files are moved after the history is saved and nothing is loaded.
        """
        if files:
            self.pending_moves[old] = files
        if not apply:
            return
        if new:
            self.moving.add(new)  # Not to be loaded until the old client has written its last
        spawn(self.retire_server(old, new), name=f"retire_{old}", loop=self.irc_client.loop)

    async def retire_server(self, old, new):
        try:
            await self.unload_server(old)
        except Exception as e:
            logging.error(f"Error unloading {old}: {e}")
        finally:
            self.finish_moves(old)
            self.moving.discard(new)
        if new:
            self.apply_server_settings()

    def finish_moves(self, only=None):
        """Move the files of renamed servers. Nothing may still be writing to the old ones."""
        for old in [name for name in self.pending_moves if only in (None, name)]:
            old_files, new_files = self.pending_moves.pop(old)
            kept = RudeChatClient.move_server_files(old_files, new_files)
            if kept:
                self.insert_text_widget(f"Left as they were, because '{new_files}' already has its own or they "
                                        f"could not be renamed: {', '.join(kept)}\n")

    async def unload_server(self, config_name):
        """Quit the saved server's client, save its history and take it out of the window."""
        for key, client in list(self.clients.items()):
            if not self.same_server(getattr(client, "config", None), config_name):
                continue
            client.disconnect_requested = True  # The QUIT ends the socket. That must not start a reconnect.
            for window_key, (widget, _) in list(self.pop_out_windows.items()):
                if window_key[0] == key:
                    widget.close()
            if client.writer is not None:
                try:
                    await asyncio.wait_for(client.send_quit("RudeChat4"), timeout=2)
                except Exception as e:
                    logging.debug(f"QUIT for {key} not sent: {e}")
            await client.shutdown_connection()
            client.remove_bang_channels()
            await client.save_channel_messages()
            self.remove_client(key)
        self.skipped_configs.pop(config_name, None)

    def remove_client(self, key):
        """Forget a client that has been shut down, and show another server if it was on screen."""
        client = self.clients.pop(key, None)
        if client is None:
            return
        displayed = self.irc_client is client
        self.popped_out_channels.pop(key, None)
        self.channel_topics.pop(key, None)
        self.previous_server_index = None
        for index in range(self.server_selector_box.count()):
            if self.server_selector_box.itemText(index).split(" ")[0] == key:
                # The colours are kept by position, so the rows after this one move up.
                self.server_colors = {i - (i > index): colours for i, colours in self.server_colors.items() if i != index}
                # Silenced: the change signal would redraw the view, even for a server that isn't on screen.
                self.server_selector_box.blockSignals(True)
                self.server_selector_box.removeItem(index)
                self.server_selector_box.blockSignals(False)
                break
        if not displayed:
            current = self.server_selector_box.currentText().split(" ")[0]
            if current in self.clients:
                self.previous_server_index = self.server_selector_box.currentIndex()
            return
        if self.clients:
            self.select_first_server()
        else:
            self.irc_client = RudeChatClient(self.chat_box, self.text_field, self.master, self)
            self.channel_selector_list.clear()
            self.clear_user_list()
            self.clear_topic_label()
            self.clear_text_widget()
            self.show_startup_art()

    async def discard_client(self, irc_client):
        """Stop a client that was never added, or is being dropped: cancel every task and close its socket."""
        irc_client.loop_running = False
        for task in list(irc_client.tasks.values()):
            task.cancel()
        await irc_client.shutdown_connection()

    async def init_client_with_config(self, config_file, fallback_server_name, wait=True):
        """Create a client from a config file, add it to the GUI and connect it if auto-connect is on.

        With ``wait=False`` the connect runs in the background, so the caller can add the next
        server straight away instead of waiting for this one's connect to finish or time out.
        """
        # Refuse a file whose server name is already loaded, before building anything.
        # Two clients with one name would collide, and the second would replace the first.
        file_name = config_file
        wanted_name = self.peek_server_name(config_file) or config_file
        existing_key, existing = self.find_client(wanted_name.lower(), config_file)
        if existing is not None:
            existing_file = getattr(existing, "config", None)
            if self.same_server(existing_file, config_file):
                self.insert_text_widget(f"'{file_name}' is already loaded.\n")
            else:
                self.note_unloaded(config_file)
                self.insert_text_widget(
                    f"Skipped '{file_name}': a server named '{existing_key}' is already loaded"
                    f"{' from ' + repr(existing_file) if existing_file else ''}. "
                    f"Give each server its own server_name.\n")
            return

        irc_client = None
        try:
            irc_client = RudeChatClient(self.chat_box, self.text_field, self.master, self)
            if self.log_on:
                logging.info(f"initializing client {irc_client} in progress")
            irc_client.tasks = {}  # Create a dictionary to store references to tasks
        except Exception as e:
            logging.error(f"Error initializing IRC client: {e}")
            return  # Stop further execution if client initialization fails

        try:
            irc_client.tasks["load_ascii_art_macros"] = spawn(irc_client.load_ascii_art_macros(), name="load_ascii_art_macros_task")
            if self.log_on:
                logging.info(f"Created ASCII art task")
        except Exception as e:
            logging.error(f"Error loading ASCII art macros: {e}")

        try:
            await irc_client.read_config(config_file)
        except Exception as e:
            # Don't add a half-configured client: it would have no config and no watcher.
            logging.error(f"Error reading configuration from {config_file}: {e}")
            await self.discard_client(irc_client)
            self.note_unloaded(config_file)
            self.insert_text_widget(
                f"Could not load '{config_file}': {e}\n"
                f"The server was not added. Fix the file, then use /connect {fallback_server_name}.\n")
            return

        # Use the server_name from config, otherwise fallback
        server_name = irc_client.server_name or fallback_server_name
        try:
            added = self.add_client(server_name, irc_client)
        except Exception as e:
            logging.error(f"Error adding client {server_name}: {e}")
            await self.discard_client(irc_client)
            self.note_unloaded(config_file)
            self.insert_text_widget(f"Could not add the server '{server_name}': {e}\n")
            return
        if not added:
            # Another file claimed this name while this one was loading.
            await self.discard_client(irc_client)
            self.note_unloaded(config_file)
            self.insert_text_widget(f"Skipped '{file_name}': a server named '{server_name}' is already loaded.\n")
            return
        self.skipped_configs.pop(config_file, None)

        if not irc_client.auto_connect_to_networks:
            return

        if wait:
            await self.create_tasks(irc_client, config_file)
        else:
            task = asyncio.create_task(self.create_tasks(irc_client, config_file), name=f"startup_connect_{irc_client.server_name}")
            self.startup_connects.add(task)  # keep a reference so the task isn't garbage collected
            task.add_done_callback(self.startup_connects.discard)
            return

        if self.log_on:
            logging.info("Finished Creating Client Tasks.")
            logging.info("Client initializing completed.")

    async def create_tasks(self, irc_client, config_file):
        """Connect one client and start its loops. Only one attempt per client may run at a time."""
        if irc_client.connecting:
            irc_client.add_server_message("Already connecting to this server, please wait.\n")
            return False
        irc_client.connecting = True
        try:
            return await self._create_tasks(irc_client, config_file)
        finally:
            irc_client.connecting = False

    async def _create_tasks(self, irc_client, config_file):
        # Make sure no loops from an earlier connection are still alive for this client.
        await irc_client.cancel_client_tasks()
        irc_client.disconnect_requested = False
        irc_client.loop_running = True

        try:
            await irc_client.connect(config_file)
            irc_client.is_connected = True
        except Exception as e:
            logging.error(f"Error connecting with configuration {config_file}: {e}")
            irc_client.is_connected = False
            irc_client.loop_running = False
            await irc_client.close_connection()
            irc_client.add_server_message(f"Connection failed: {e}\n")
            return False

        try:
            # Create and store references to tasks
            irc_client.tasks["keep_alive"] = spawn(irc_client.keep_alive(config_file), name="keep_alive_task")
        except Exception as e:
            logging.error(f"Error starting keep_alive task: {e}")

        try:
            irc_client.tasks["auto_save"] = spawn(irc_client.auto_save(), name="auto_save_task")
        except Exception as e:
            logging.error(f"Error starting auto_save task: {e}")

        try:
            irc_client.tasks["auto_trim"] = spawn(irc_client.auto_trim(), name="auto_trim_task")
        except Exception as e:
            logging.error(f"Error starting auto_trim task: {e}")

        try:
            irc_client.tasks["handle_incoming_message"] = spawn(irc_client.handle_incoming_message(config_file), name="handle_incoming_message_task")
        except Exception as e:
            logging.error(f"Error starting handle_incoming_message task: {e}")

        try:
            irc_client.tasks["auto_who"] = spawn(irc_client.request_who_for_all_channels(), name="auto_who_task")
        except Exception as e:
            logging.error(f"Error starting auto_who task: {e}")

        try:
            irc_client.tasks["auto_away"] = spawn(irc_client.away_watcher(), name="auto_away_task")
        except Exception as e:
            logging.error(f"Error starting auto_away task: {e}")

        try:
            irc_client.tasks["auto_clean"] = spawn(irc_client.the_cleaner(), name="auto_clean")
        except Exception as e:
            logging.error(f"Error starting auto_clean task: {e}")

        try:
            irc_client.tasks["away_update"] = spawn(irc_client.away_updater(), name="away_update")
        except Exception as e:
            logging.error(f"Error starting away_updater task: {e}")

        try:
            irc_client.tasks["el_worker"] = spawn(irc_client.the_worker(), name="la_worker")
        except Exception as e:
            logging.error(f"Error starting the_worker task: {e}") #thread_killer

        try:
            irc_client.tasks["who_missing_users"] = spawn(irc_client.request_who_for_missing_users(), name="who_missing")
        except Exception as e:
            logging.error(f"Error starting request_who_for_missing_users task: {e}")

        try:
            irc_client.tasks["thread_killer"] = spawn(irc_client.thread_killer(), name="thread_killer")
        except Exception as e:
            logging.error(f"Error starting thread_killer task: {e}")

        if self.log_on:
            logging.info("Finished Creating Client Tasks.")
            logging.info("Client initializing completed.")
        return True

    def find_config_file(self, name):
        """The saved server called ``name``, whatever its capitals, or None."""
        return config_store.find_server(name)

    def find_client(self, name, config_path=None):
        """Find a client by the config file it was loaded from, otherwise by server name.

        ``name`` must be lower case. The file match comes first, so a file is never matched to a
        different file's client just because the names agree.
        """
        if config_path:
            for key, client in self.clients.items():
                if self.same_server(getattr(client, "config", None), config_path):
                    return key, client
        for key, client in self.clients.items():
            if key.lower() == name:
                return key, client
        return None, None

    async def client_connect(self, server_name):
        try:
            name = server_name.strip().lower().split(" ")[0]
            config_path = self.find_config_file(name)
            key, client = self.find_client(name, config_path)

            if client is None:
                if not config_path:
                    self.insert_text_widget(f"No server named '{name}' was found.\n")
                    return
                # The config file exists but was never loaded (for example it was added after startup).
                stem = config_path
                await self.init_client_with_config(config_path, stem)
                key, client = self.find_client(stem.lower(), config_path)
                if client is None:
                    self.insert_text_widget(f"Could not load the settings for '{name}'.\n")
                    return
                if client.is_connected:
                    self.find_and_select_server(key)
                    return

            elif client.is_connected:
                self.insert_text_widget(f"Client '{key}' is already connected.\n")
                return

            # Prefer the path the client was loaded from, otherwise the file found by name.
            client_config = getattr(client, "config", None)
            path = client_config if client_config and config_store.find_server(client_config) else config_path
            if not path:
                self.insert_text_widget(f"There are no saved settings named '{name}' for '{key}'.\n")
                logging.warning(f"Configuration file for '{key}' not found.")
                return

            if await self.create_tasks(client, path):
                self.find_and_select_server(key)

        except Exception as e:
            logging.error(f"Error in client_connect for server '{server_name}': {e}")
            self.insert_text_widget(f"Could not connect to '{server_name}': {e}\n")

    def find_and_select_server(self, server_name):
        """
        Finds an item in the server selection list with the given name and selects it.

        Args:
            server_name (str): The name of the server to find and select.
        """
        wanted = server_name.strip().lower().split(" ")[0]
        for index in range(self.server_selector_box.count()):
            # Entries can carry a ping suffix, such as "name - 23ms".
            entry = self.server_selector_box.itemText(index).split(" ")[0].lower()
            if entry == wanted:
                if self.server_selector_box.currentIndex() == index:
                    # No index change means no signal, so refresh the view directly.
                    self.on_server_change(None)
                else:
                    self.server_selector_box.setCurrentIndex(index)  # Fires on_server_change.
                return
        logging.error(f"Server '{server_name}' not found in the list.")

    def update_server_ping(self, server_name, ping_time=None):
        """Set or clear the ping suffix on one server's entry in the server list.

        ``ping_time`` is the text to show, such as ``23ms``, or None to clear it. The entry is
        matched on its whole name, ignoring case, so ``Lib`` never matches ``Libera``. The entry
        keeps its own spelling of the name, because ``on_server_change`` looks the client up by it.
        """
        wanted = server_name.strip().lower()
        for index in range(self.server_selector_box.count()):
            entry_name = self.server_selector_box.itemText(index).split(" ")[0]
            if entry_name.lower() == wanted:
                if ping_time is not None:
                    self.server_selector_box.setItemText(index, f"{entry_name} - {ping_time}")
                else:
                    self.server_selector_box.setItemText(index, entry_name)
                return

    def send_away_to_clients(self, away_message=None):
        if self.log_on:
            logging.info("Attempting AWAY with message")

        try:
            for server_name, irc_client in self.clients.items():
                # Assign the client reference
                client = irc_client

                if self.log_on:
                    logging.info(f"Client {client} AWAY attempt")

                loop = client.loop

                if self.log_on:
                    logging.info(f"Current Loop: {loop}")

                spawn(client.send_away_notification(away_message), name="away_client_task", loop=loop)

                if self.log_on:
                    logging.info(f"Sending AWAY to client: {client}")
                    logging.info(f"AWAY Message: {away_message}")

        except Exception as e:
            logging.error(f"Error in send_away_to_clients: {e}")
