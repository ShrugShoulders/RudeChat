"""The loops that run for the life of a connection. Mixed into ``RudeChatClient``."""
import asyncio
from datetime import datetime
import logging
import time


class TasksMixin:
    """The loops that run for the life of a connection."""

    async def away_watcher(self):
        while self.loop_running:
            try:
                if not self.use_auto_away:
                    await asyncio.sleep(250)
                    self.save_away_users_to_file()
                    continue

                await asyncio.sleep(120)
                date_time_now = datetime.now().strftime('[%Y-%m-%d %H:%M:%S]')
                user_away = self.watcher.check_auto_away()

                if user_away and self.nickname not in self.away_users_dict:
                    self.away_users_dict[self.nickname] = f"Auto Away @ {date_time_now}"

                    self.gui.highlight_away_users()
                    await self.send_message(f"AWAY :Auto Away @ {date_time_now}")
                    self.gui.update_users_label()
                    self.save_away_users_to_file()
                else:
                    self.save_away_users_to_file()

            except Exception as e:
                logging.exception(f"Exception occurred during auto away: {e}")

    async def keep_alive(self, config_file):
        while self.loop_running:
            try:
                # Break loop if self.loop_running is False.
                if not self.loop_running:
                    break

                await asyncio.sleep(60)
                await self.ping_server()

            except asyncio.CancelledError:
                # Only this task ends. The others go on, so loop_running is left alone.
                logging.info("Exiting keep_alive loop.")
                raise

            except (ConnectionResetError, OSError) as e:
                logging.error(f"Connection Exception caught in keep_alive: {e}")
                if not self.loop_running:
                    logging.error("loop not running. breaking keep_alive")
                    break
                else:
                    continue

            except AttributeError as e:
                logging.error(f"AttributeError caught in keep_alive: {e}")
                continue

            except Exception as e:
                logging.error(f"Unhandled exception in keep_alive: {e}")
                continue

    async def auto_save(self):
        while self.loop_running:
            try:
                await asyncio.sleep(30)
                await self.save_channel_messages()
                if not self.loop_running:
                    break

            except asyncio.CancelledError:
                # Only this task ends. The others go on, so loop_running is left alone.
                logging.info("Exiting auto_save loop.")
                raise

            except AttributeError as e:  # Catch AttributeError
                logging.error(f"AttributeError caught in auto_save: {e}")
                continue

            except Exception as e:  # Catch other exceptions
                logging.error(f"Unhandled exception in auto_save: {e}")
                continue

    async def auto_trim(self):
        while self.loop_running:
            try:
                await asyncio.sleep(125)
                self.trim_messages()
                if not self.loop_running:
                    break

            except asyncio.CancelledError:
                # Only this task ends. The others go on, so loop_running is left alone.
                logging.info("Exiting auto_trim loop.")
                raise

            except AttributeError as e:  # Catch AttributeError
                logging.error(f"AttributeError caught in auto_trim: {e}")
                continue

            except Exception as e:  # Catch other exceptions
                logging.error(f"Unhandled exception in auto_trim: {e}")
                continue

    async def the_cleaner(self):
        while self.loop_running:
            try:
                await asyncio.sleep(1200)
                self.away_notified.clear()
            except asyncio.CancelledError:
                # Only this task ends. The others go on, so loop_running is left alone.
                logging.info("Exiting the_cleaner loop.")
                raise
            except Exception as e:
                logging.error(f"Cleaner Error: {e}")

    async def away_updater(self):
        while self.loop_running:
            try:
                if self.whois_gathering_complete:
                    self.update_away_status()
                    await asyncio.sleep(300)
                else:
                    await asyncio.sleep(60)

            except asyncio.CancelledError:
                # Only this task ends. The others go on, so loop_running is left alone.
                logging.info("Exiting away_updater loop.")
                raise
            except Exception as e:
                logging.error(f"away_updater Error: {e}")

    async def the_worker(self):
        while self.loop_running:
            try:
                if self.who_for_chan_complete:
                    await self.whois_worker()
                    self.whois_data.clear()
                    self.whois_gathering_complete = True
                    break
                else:
                    await asyncio.sleep(60)

            except asyncio.CancelledError:
                # Only this task ends. The others go on, so loop_running is left alone.
                logging.info("Exiting the_worker loop.")
                raise
            except Exception as e:
                logging.error(f"the_worker Error: {e}")

    def channels_awaiting_who(self):
        """Joined channels that are on screen, in the chat view or a pane or window, and have had no WHO."""
        shown = [self.current_channel] if self.is_displayed() else []
        shown += [name for server, name in list(getattr(self.gui, "pop_out_windows", {})) if server == self.server_name]
        joined = {self.casefold(name): name for name in self.joined_channels}
        waiting = []
        for name in shown:
            name = joined.get(self.casefold(name or ""))
            if name and name.startswith(tuple(self.chantypes)) and name not in self.cap_who_for_chan and name not in waiting:
                waiting.append(name)
        return waiting

    async def request_who_for_viewed_channels(self):
        """Send WHO for a channel the first time it is looked at, and keep watching for the next.

        A channel nobody opens is never asked about. The chat view comes before panes and windows.
        The 14 second pause after each WHO stays, because some servers rate limit WHO, and a
        channel only passed over during it is asked about the next time it is shown.
        ``who_for_chan_complete`` is set after the first WHO, which lets ``the_worker`` go on.
        The task ends when ``loop_running`` is false or it is cancelled, and a failure in one
        round is logged and does not end it.
        """
        WHO_PAUSE = 14   # seconds between WHO requests
        IDLE_POLL = 0.5  # seconds between looks at what is on screen

        while self.loop_running:
            try:
                waiting = self.channels_awaiting_who() if self.is_connected else []
                if not waiting:
                    await asyncio.sleep(IDLE_POLL)
                    continue

                await self.send_who(waiting[0])
                self.cap_who_for_chan.append(waiting[0])
                await asyncio.sleep(WHO_PAUSE)
                self.who_for_chan_complete = True
                self.gui.highlight_away_users()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logging.error(f"Error in request_who_for_viewed_channels: {e}")
                await asyncio.sleep(WHO_PAUSE)
