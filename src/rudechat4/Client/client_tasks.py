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

    async def thread_killer(self):
        while self.loop_running:
            try:
                await asyncio.sleep(90)
                self.wait_for_threads()
            except asyncio.CancelledError:
                # Only this task ends. The others go on, so loop_running is left alone.
                logging.info("Exiting thread_killer loop.")
                raise
            except Exception as e:
                logging.error(f"Error in thread_killer: {e}")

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

    async def request_who_for_all_channels(self):
        """Send WHO for every joined channel that has not had one, and keep watching for more.

        Only channels get a WHO. Direct messages and the info tabs are other users or local tabs,
        so they are only marked as done, with no request and no pause.

        Each round looks at ``joined_channels`` again, so a channel that joins later, or a list
        that was replaced or changed during the pause, is still covered. The 14 second pause after
        each WHO stays, because some servers rate limit WHO. ``who_for_chan_complete`` is set
        whenever every joined channel has had its WHO. The task ends when ``loop_running`` is
        false or it is cancelled, and a failure in one round is logged and does not end it.
        """
        WHO_PAUSE = 14  # seconds between WHO requests
        IDLE_POLL = 5   # seconds between looks for new channels

        await asyncio.sleep(4)
        while self.loop_running:
            try:
                channel = None
                has_channels = False
                if self.is_connected:
                    chantypes = tuple(self.chantypes)
                    marked = False
                    for name in list(self.joined_channels):
                        if name.startswith(chantypes):
                            has_channels = True
                            if channel is None and name not in self.cap_who_for_chan:
                                channel = name
                        elif name not in self.cap_who_for_chan:
                            self.cap_who_for_chan.append(name)  # A DM or info tab: nothing to WHO
                            marked = True
                    if marked:
                        self.gui.highlight_who_channels()

                if channel is None:
                    if has_channels:
                        self.who_for_chan_complete = True
                    await asyncio.sleep(IDLE_POLL)
                    continue

                await self.send_who(channel)
                self.gui.highlight_away_users()
                self.cap_who_for_chan.append(channel)
                await asyncio.sleep(WHO_PAUSE)
                self.gui.highlight_who_channels()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logging.error(f"Error in request_who_for_all_channels: {e}")
                await asyncio.sleep(IDLE_POLL)

    async def request_who_for_missing_users(self):
        modes_to_strip = ''.join(self.mode_values)
        while self.loop_running:
            try:
                await asyncio.sleep(600)
                # Copies: joins, parts and NAMES replies change the live lists during each 10 s pause, and
                # walking a list that changes skips entries.
                for channel in list(self.joined_channels):
                    for user in list(self.channel_users.get(channel, [])):
                        cleaned_user = user.lstrip(modes_to_strip)
                        if cleaned_user in self.who_user_data:
                            continue
                        await asyncio.sleep(10)
                        # They may have left, or been answered by another WHO, while this one waited.
                        if (not self.loop_running or channel not in self.joined_channels
                                or user not in self.channel_users.get(channel, [])
                                or cleaned_user in self.who_user_data):
                            continue
                        await self.send_who(cleaned_user)
            except asyncio.CancelledError:
                # Only this task ends. The others go on, so loop_running is left alone.
                logging.info("Exiting request_who_for_missing_users loop.")
                raise
            except Exception as e:
                logging.error(f"Error in request_who_for_missing_users: {e}")
