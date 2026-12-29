#!/usr/bin/env python3
import asyncio
import logging

from tzlocal import get_localzone

from rudechat4.Client.client_alerts import AlertsMixin
from rudechat4.Client.client_capabilities import CapabilitiesMixin
from rudechat4.Client.client_channels import ChannelMixin
from rudechat4.Client.client_commands import CommandsMixin
from rudechat4.Client.client_connection import ConnectionMixin
from rudechat4.Client.client_ctcp import CtcpMixin
from rudechat4.Client.client_dispatch import DispatchMixin
from rudechat4.Client.client_events import EventsMixin
from rudechat4.Client.client_extras import ExtrasMixin
from rudechat4.Client.client_history import HistoryMixin
from rudechat4.Client.client_input import InputMixin
from rudechat4.Client.client_ircv3 import IrcV3Mixin
from rudechat4.Client.client_lists import ListsMixin
from rudechat4.Client.client_ignored import IgnoredMixin
from rudechat4.Client.client_marks import MarksMixin
from rudechat4.Client.client_messages import MessagesMixin
from rudechat4.Client.client_registration import RegistrationMixin
from rudechat4.Client.client_replies import RepliesMixin
from rudechat4.Client.client_sending import SendingMixin
from rudechat4.Client.client_settings import SettingsMixin
from rudechat4.Client.client_znc import ZncMixin
from rudechat4.Client.client_tasks import TasksMixin
from rudechat4.Client.rude_dcc_client import DccClientMixin
from rudechat4.Client.rude_friends import RudeFriends
from rudechat4.Util.event_loop import current_loop
from rudechat4.Util.rude_logger import configure_logging


class RudeChatClient(
    DccClientMixin,
    SettingsMixin,
    HistoryMixin,
    ConnectionMixin,
    RegistrationMixin,
    TasksMixin,
    SendingMixin,
    ChannelMixin,
    CtcpMixin,
    AlertsMixin,
    MessagesMixin,
    DispatchMixin,
    InputMixin,
    ListsMixin,
    ExtrasMixin,
    RepliesMixin,
    CapabilitiesMixin,
    IrcV3Mixin,
    IgnoredMixin, MarksMixin,
    EventsMixin,
    CommandsMixin,
    ZncMixin,
):
    """One server connection. Its behaviour is split by subject into the mixins above."""

    def __init__(self, server_text_widget, entry_widget, master, gui):
        self.master = master
        self.entry_widget = entry_widget
        self.server_text_widget = server_text_widget
        self.gui = gui
        self._rx_leftover = ""  # Unprocessed text handed from the welcome loop to the main receive loop
        self.nicknamelen = 16
        self.chan_limit = 250
        self.channellen = 50
        self.topiclen = 390
        self.current_channel = ''
        self.playback_since = 0  # Newest server-time seen, for ZNC playback
        self.playback_from = 0   # playback_since as it was when this connection started
        self.pending_parts = []  # Channels this client has sent PART for, awaiting the server's reply
        self.nickname = ''
        self.display_user_modes = True 
        self.chantypes = ['#', '&']
        self.joined_channels = []
        self.motd_lines = []
        self.registering = False  # True while the connect waits for the server's welcome. See Registration.run
        self.ignore_list = []
        self._nick_color_index = None  # (colors dict, its length, {lowercase nick: key}), see ansi_color_nickname
        self._mention_nick_cache = {}  # channel -> (users and mode symbols it was built from, lowercase nicks)
        self.detached_channels = []
        self.mode_values = []
        self.dm_list = []
        self.cap_who_for_chan = []
        self.ping_threads = []
        self.chanmodes = {'list': ['e', 'I', 'b', 'q'], 'parameter': ['k'], 'setting': ['f', 'l', 'j'], 'no_parameter': ['C', 'F', 'L', 'M', 'P', 'Q', 'R', 'S', 'T', 'c', 'g', 'i', 'm', 'n', 'p', 'r', 's', 't', 'u', 'z']}
        self.away_users_dict = {}
        self.motd_dict = {}
        self.ctcp_replies = {}  # folded sender -> times (monotonic) of recent replies to them
        self.ctcp_reply_times = []  # times of recent replies to anyone
        self.channel_messages = {}
        self.channel_users = {}
        self.user_modes = {}
        self.names_pending = set()  # Channels whose NAMES reply has started (353) and not ended (366).
        self.mode_to_symbol = {'o': '@', 'v': '+'}
        self.whois_data = {}
        self.who_user_data = {}
        self.solicited = {}  # reply group -> time until which its replies are shown in the chat
        self.channel_keys = {}  # folded channel name -> key, so a rejoin after a kick or reconnect can use it
        self.switch_on_join = set()  # folded names of channels to show once the server lets us in. See join_then_show
        self.reselect_after_reconnect = None  # folded name of the tab that was selected when the connection was reset. See reselect_previous
        self.pending_join_keys = {}  # folded channel name -> key sent with a JOIN the server has not answered yet
        self.user_hostmasks = {}  # nickname -> (username, host), from names, JOIN, messages and NICK
        self.user_realnames = {}  # nickname -> real name, from extended-join and SETNAME
        self.highlighted_channels = {}
        self.mentions = {}
        self.recent_speakers = {}  # folded channel -> nicknames, the latest speaker first
        self.ASCII_ART_MACROS = {}
        self.tasks = {}
        self.account_cache = {}
        self.ctcp_pings = {}  # Lower-case nick -> (token we sent, time we sent it), for /ping <nick>.
        self.whois_executed = set()
        self.away_notified = set()
        self.config = ''
        self.reader = None
        self.writer = None
        self.ping_start_time = None
        self.ping_token = None
        self.ping_reply_shown = False  # True while the PING in flight was typed by the user
        self.who_user_request = False
        self.whois_requested = set()  # Folded nicks whose WHOIS the user asked for, so only their reply is shown
        self.isupport_flag = False
        self.loop_running = True
        self.away_notify = False
        self.extended_join = False
        self.account_notify = False
        self.who_for_chan_complete = False
        self.whois_gathering_complete = False
        self.is_connected = False
        self.disconnect_requested = False
        self.reconnecting = False  # True while reconnect() is working, so /disconnect can still stop it
        self.connecting = False  # True while create_tasks is connecting, so a second /connect is refused
        self.user_send_failed = False  # Set when a line the user typed could not be sent; the GUI then keeps the text
        self.loop = current_loop()
        self.time_zone = get_localzone()
        configure_logging()
        self.friends = RudeFriends()
        self.friends.fold = self.casefold  # Follows the server's CASEMAPPING once ISUPPORT arrives
        self.sasl_cert_loaded = False
        self.cap_reset()
        self.sasl_reset()

    def update_away_status(self):
        for nickname, away_message in self.away_users_dict.items():
            # Create the away status message
            away_status = f"Away: {away_message}"

            # Check if the user is already in who_user_data
            if nickname in self.who_user_data:
                user_details = self.who_user_data[nickname]
                user_details['status'] = away_status  # Update the status with away message

    async def whois_worker(self):
        if self.auto_whois:
            while True:
                try:
                    for nickname in list(self.away_users_dict.keys()):
                        away_message = self.away_users_dict.get(nickname, "")

                        if not away_message:
                            if self.log_on:
                                logging.info(f"Sending WHOIS for {nickname}")
                            await self.cmd_whois(nickname)
                            await asyncio.sleep(5)
                    break
                except RuntimeError:
                    logging.error("whois_worker Error: dictionary changed size during iteration. Retrying...")
                    await asyncio.sleep(1)
        else:
            return

    async def send_who(self, target):
        if self.account_notify:
            await self.send_message(f"WHO {target} %nuhsrcdfa")
        else:
            await self.send_message(f"WHO {target}")
        return

    def inform_gui(self):
        if self.server_name not in self.gui.popped_out_channels:
            self.gui.popped_out_channels[self.server_name] = []

    def set_gui(self, gui):
        self.gui = gui

    def set_server_name(self, server_name):
        self.server_name = server_name
        self.gui.update_nick_channel_label()

    def display_server_motd(self, server_name=None):
        if server_name:
            messages = self.motd_dict.get(server_name, f"You're not connected to: {self.server_name}")
            self.gui.insert_text_widget(f"{messages}\n")
