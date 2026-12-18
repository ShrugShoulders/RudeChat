"""Leaving the servers and closing down. Mixed into ``RudeGui``."""
import asyncio
import logging
import time

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication

from rudechat4.GUI.rude_shutdown import RudeShutdown
from rudechat4.Util.rude_log_writer import flush_and_stop as flush_log_writer


class ShutdownMixin:
    """Leaving the servers and closing down."""

    def client_shutdown(self, quit_message=None):
        """Quit every server, save the chat history and close the app.

        This can be called from inside a coroutine, where the event loop is already running, so
        the work starts from the Qt event loop on the next turn instead of right here.
        """
        if self.shutting_down:
            return
        self.shutting_down = True
        self.minimize_before_quit = getattr(self, 'minimize_to_tray', False)
        self.minimize_to_tray = False
        QTimer.singleShot(0, lambda: self.run_shutdown(quit_message))

    def run_shutdown(self, quit_message):
        settings = getattr(self, 'settings_window', None)
        if settings is not None and not settings.settle():
            # Unsaved settings, and the user chose to stay.
            self.shutting_down = False
            self.minimize_to_tray = self.minimize_before_quit
            return

        if self.log_on:
            logging.info("Attempting Client Shutdown.")

        # Show shutdown window
        self.rude_shutdown = RudeShutdown(self)
        self.rude_shutdown.show()
        self.rude_shutdown.setFocus()
        self.rude_shutdown.raise_()
        self.rude_shutdown.activateWindow()
        QApplication.processEvents()

        clients = [client for client in self.clients.values() if client]
        if clients:
            # The loop is only stepped by the Qt timer, so every await would cost a tick.
            # Stepping it here without the wait finishes the whole shutdown in milliseconds.
            # (run_until_complete can't be used: the timer leaves a stop request pending on the loop.)
            loop = clients[0].loop
            task = loop.create_task(asyncio.wait_for(self.shutdown_clients(clients, quit_message), timeout=10))
            give_up = time.time() + 12
            try:
                while not task.done() and time.time() < give_up:
                    if not loop.is_running():  # Already running means a nested Qt loop is open: just pump events.
                        loop.stop()
                        loop.run_forever()  # one pass over the ready callbacks
                    QApplication.processEvents()
                    time.sleep(0.001)
                if task.done() and not task.cancelled() and task.exception():
                    logging.error(f"Error during client shutdown: {task.exception()}")
            except Exception as e:
                logging.error(f"Error during client shutdown: {e}")

        self.destroy_client()

    async def shutdown_clients(self, clients, quit_message):
        """Send one QUIT per server, stop each client's loops and sockets, and save history."""
        message = quit_message or "RudeChat4"

        # Do this first so the temporary tabs are not saved with the history.
        for client in clients:
            client.remove_bang_channels()
            client.loop_running = False
            client.disconnect_requested = True  # A QUIT ends the socket. That must not start a reconnect.
            if client.writer is not None:
                client.announce_own_quit(message)  # Before the history is saved just below

        async def quit_one(client):
            if client.writer is not None:
                try:
                    await asyncio.wait_for(client.send_quit(message), timeout=1)
                except Exception as e:
                    logging.debug(f"QUIT for {client.server_name} not sent: {e}")
            try:
                await asyncio.wait_for(client.shutdown_connection(), timeout=2)
            except Exception as e:
                logging.debug(f"Shutdown of {client.server_name} did not finish cleanly: {e}")

        await asyncio.gather(
            clients[0].save_all_client_channel_messages(),
            *(quit_one(client) for client in clients),
            return_exceptions=True,
        )

    def destroy_client(self):
        self.flush_nickname_colors()  # Write any colour changes still waiting for the timer.
        self.finish_moves()  # A server renamed while quitting. Its history has been saved by now.
        flush_log_writer()  # Write any chat log lines still queued before the app exits.
        try:
            if hasattr(self, 'rude_shutdown'):
                self.rude_shutdown.close()

            self.master.close()
            QApplication.quit()  # Better than sys.exit() for Qt cleanup
        except Exception as e:
            logging.error(f"Error When Destroying Client: {e}")
