"""Fixes for: unlimited auto-rejoin, leave_channel while offline, loops that stop each other, the missing
"config not found" message, nicknames compared with exact case in MODE and KICK, and unusable server names."""
import asyncio
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import irctokens
from rudechat4.Client import rude_ircutil as u
from test_capabilities import make_client, RudeChatClient

from rudechat4.Util import config_store
from settings_helper import save


def client(**settings):
    c = make_client(**settings)
    c.shown = []
    c.show_text = lambda text, store=True: c.shown.append(text)
    c.writer = object()
    c.server = "example.net"
    c.channel_messages = {"example.net": {"#Chan": ["old line\n"]}}
    c.joined_channels = ["#Chan"]
    c.cap_who_for_chan = ["#Chan"]
    c.mentions = {"#Chan": ["mention"]}
    c.highlighted_channels = {}
    c.gui.channel_topics = {"Example": {"#Chan": "a topic"}}
    c.gui.popped_out_channels = {}
    c.gui.force_click = lambda: None
    c.update_gui_channel_list = lambda: None
    c.mode_values = ["@", "+"]
    c.mode_to_symbol = {"o": "@", "v": "+"}
    c.chanmodes = {'list': ['b'], 'parameter': ['k'], 'setting': ['l'], 'no_parameter': ['i']}
    c.auto_rejoin = False
    c.joins = []

    async def join_channel(channel, key=None):
        c.joins.append(channel)
        return True

    c.join_channel = join_channel
    return c


class Sleeps:
    """Replaces asyncio.sleep so a test sees the delays without waiting."""

    def __enter__(self):
        self.delays = []
        self.original = asyncio.sleep

        async def fake(seconds, *args):
            self.delays.append(seconds)

        asyncio.sleep = fake
        return self

    def __exit__(self, *exc):
        asyncio.sleep = self.original


async def kick_and_wait(c, name="#Chan"):
    """Be kicked, then let the scheduled rejoin run to its end."""
    await c.auto_rejoin_channel(name)
    await asyncio.gather(*list(c.tasks.values()))


class AutoRejoin(unittest.TestCase):
    def kicked(self, c, times=1):
        with Sleeps() as sleeps:
            for _ in range(times):
                c.joined_channels = ["#Chan"]
                asyncio.run(kick_and_wait(c))
        return sleeps.delays

    def test_the_first_kicks_are_rejoined_after_a_growing_delay(self):
        c = client()
        self.assertEqual(self.kicked(c, 3), [1, 5, 15])
        self.assertEqual(c.joins, ["#Chan"] * 3)

    def test_a_channel_that_keeps_kicking_us_is_given_up_on(self):
        c = client()
        self.assertEqual(self.kicked(c, 6), [1, 5, 15])
        self.assertEqual(len(c.joins), 3)
        self.assertEqual(sum("Not rejoining" in text for text in c.shown), 3)
        self.assertIn("/join #Chan", c.shown[-1])

    def test_kicks_are_counted_without_regard_to_case(self):
        c = client()
        with Sleeps():
            for name in ("#Chan", "#CHAN", "#chan", "#ChAn"):
                c.joined_channels = [name]
                asyncio.run(kick_and_wait(c, name))
        self.assertEqual(len(c.joins), 3)

    def test_old_kicks_stop_counting(self):
        c = client()
        self.kicked(c, 3)
        later = time.monotonic() + RudeChatClient.REJOIN_WINDOW_SECONDS + 1
        with mock.patch("time.monotonic", return_value=later):
            self.assertEqual(self.kicked(c), [1])

    def test_no_rejoin_after_the_connection_is_gone(self):
        c = client()
        c.writer = None
        self.kicked(c)
        self.assertEqual(c.joins, [])

    def test_no_rejoin_when_the_user_already_joined_again(self):
        c = client()

        async def go():
            c.joined_channels = ["#Chan"]
            with Sleeps():
                await c.auto_rejoin_channel("#Chan")
                c.joined_channels = ["#chan"]
                await asyncio.gather(*list(c.tasks.values()))

        asyncio.run(go())
        self.assertEqual(c.joins, [])

    def test_a_new_connection_starts_the_count_again(self):
        c = client()
        self.kicked(c, 3)
        c.cap_reset()
        self.assertEqual(c.rejoin_times, {})


class RejoinDoesNotBlock(unittest.TestCase):
    """The receive loop awaits the KICK handler, so the wait before a rejoin must not happen inside it."""

    def test_the_handler_returns_before_the_delay_is_over(self):
        c = client()

        async def go():
            await c.auto_rejoin_channel("#Chan")   # Would take 1 s if it waited itself
            self.assertEqual(c.joins, [])           # Nothing yet: the rejoin is waiting in its own task
            self.assertIn("rejoin:#chan", c.tasks)
            c.tasks["rejoin:#chan"].cancel()

        started = time.monotonic()
        c.joined_channels = []
        asyncio.run(go())
        self.assertLess(time.monotonic() - started, 0.5)

    def test_other_lines_are_handled_while_the_rejoin_waits(self):
        c = client()
        handled = []

        async def go():
            c.joined_channels = []
            await c.auto_rejoin_channel("#Chan")
            handled.append("PING")                  # What the receive loop does next, right away
            await asyncio.gather(*list(c.tasks.values()))

        with Sleeps():
            asyncio.run(go())
        self.assertEqual(handled, ["PING"])
        self.assertEqual(c.joins, ["#Chan"])        # And the rejoin still happens afterwards

    def test_the_finished_task_is_forgotten(self):
        c = client()

        async def go():
            c.joined_channels = []
            await c.auto_rejoin_channel("#Chan")
            await asyncio.gather(*list(c.tasks.values()))
            await asyncio.sleep(0)

        with Sleeps():
            asyncio.run(go())
        self.assertEqual(c.tasks, {})

    def test_resetting_for_a_reconnect_cancels_a_waiting_rejoin(self):
        c = client()

        async def go():
            c.joined_channels = []
            await c.auto_rejoin_channel("#Chan")
            task = c.tasks["rejoin:#chan"]
            c.cancel_rejoins()
            await asyncio.gather(task, return_exceptions=True)
            return task

        task = asyncio.run(go())
        self.assertTrue(task.cancelled())
        self.assertEqual((c.tasks, c.joins), ({}, []))

    def test_a_task_that_is_not_a_rejoin_is_left_alone(self):
        c = client()

        async def go():
            other = asyncio.ensure_future(asyncio.sleep(10))
            c.tasks["auto_who"] = other
            c.cancel_rejoins()
            self.assertFalse(other.cancelled())
            other.cancel()

        asyncio.run(go())
        self.assertIn("auto_who", c.tasks)


class Leaving(unittest.TestCase):
    def test_nothing_is_sent_when_there_is_no_connection(self):
        c = client()
        c.writer = None
        asyncio.run(c.leave_channel("#Chan", "bye"))
        self.assertEqual(c.sent, [])
        self.assertEqual(c.joined_channels, [])

    def test_a_connected_part_is_sent(self):
        c = client()
        asyncio.run(c.leave_channel("#Chan", "bye"))
        self.assertEqual(c.sent, ["PART #Chan :bye"])

    def test_another_spelling_of_the_name_leaves_the_same_channel(self):
        c = client()
        asyncio.run(c.leave_channel("#CHAN", None))
        self.assertEqual(c.sent, ["PART #Chan"])
        self.assertEqual(c.joined_channels, [])

    def test_what_was_kept_about_the_channel_goes_but_the_history_stays(self):
        c = client()
        asyncio.run(c.leave_channel("#chan", None))
        self.assertEqual(c.cap_who_for_chan, [])
        self.assertEqual(c.gui.channel_topics["Example"], {})
        self.assertEqual(c.mentions, {})
        self.assertEqual(c.channel_messages["example.net"]["#Chan"], ["old line\n"])


class Helpers(unittest.TestCase):
    """One cancelled loop must not switch the others off."""

    LOOPS = ("keep_alive", "thread_killer", "auto_save", "auto_trim", "the_cleaner", "away_updater",
             "the_worker", "request_who_for_missing_users")

    def test_cancelling_a_loop_leaves_loop_running_alone(self):
        for name in self.LOOPS:
            with self.subTest(loop=name):
                c = client()
                c.loop_running = True
                c.who_for_chan_complete = False
                c.whois_gathering_complete = False
                method = getattr(c, name)
                coroutine = method("config") if name == "keep_alive" else method()

                async def go():
                    task = asyncio.ensure_future(coroutine)
                    await asyncio.sleep(0)
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                    return task

                task = asyncio.run(go())
                self.assertTrue(task.cancelled())
                self.assertTrue(c.loop_running)


class ConnectToServer(unittest.TestCase):
    def run_connect(self, name, exists):
        c = client()
        c.gui.server_checker = lambda server: False
        started = []

        async def init(path, server):
            started.append((path, server))

        c.gui.init_client_with_config = init
        with tempfile.TemporaryDirectory() as folder:
            with mock.patch("rudechat4.Util.config_store.G_CONFIG_DIR", folder):
                if exists:
                    save(name, "[IRC]\n")
                asyncio.run(c.connect_to_specific_server(name))
        return c, started

    def test_a_missing_file_is_reported(self):
        c, started = self.run_connect("nowhere", exists=False)
        self.assertEqual(started, [])
        self.assertEqual(c.shown, ["No settings for a server named 'nowhere' were found.\n"])

    def test_an_existing_file_is_loaded(self):
        c, started = self.run_connect("there", exists=True)
        self.assertEqual([server for _, server in started], ["there"])
        self.assertEqual(c.shown, [])

    def test_a_name_with_a_path_in_it_is_refused(self):
        c, started = self.run_connect("../elsewhere", exists=False)
        self.assertEqual(started, [])
        self.assertIn("Can't connect to '../elsewhere'", c.shown[0])


class NicknameCase(unittest.TestCase):
    def mode(self, c, line):
        c.sort_users = lambda users, channel: users
        c.update_user_selector_list = lambda channel: None
        c._log_channel_message = lambda channel, message: None
        c.current_channel = "#other"
        c.prtcl_MODE(irctokens.tokenise(line))

    def test_a_mode_for_another_spelling_lands_on_the_user_in_the_list(self):
        c = client()
        c.channel_users = {"#c": ["Bob", "carol"]}
        self.mode(c, ":op!u@h MODE #c +o bob")
        self.assertEqual(c.user_modes["#c"], {"Bob": {"o"}})

    def test_removing_a_mode_only_changes_that_user_not_one_whose_name_ends_the_same(self):
        c = client()
        c.channel_users = {"#c": ["@Bob", "@ob"]}
        c.user_modes = {"#c": {"Bob": {"o"}, "ob": {"o"}}}
        self.mode(c, ":op!u@h MODE #c -o ob")
        self.assertEqual(c.channel_users["#c"], ["@Bob", "ob"])
        self.assertEqual(c.user_modes["#c"], {"Bob": {"o"}})

    def test_removing_a_mode_with_another_spelling_changes_the_user_in_the_list(self):
        c = client()
        c.channel_users = {"#c": ["@Bob"]}
        c.user_modes = {"#c": {"Bob": {"o"}}}
        self.mode(c, ":op!u@h MODE #c -o BOB")
        self.assertEqual(c.channel_users["#c"], ["Bob"])
        self.assertEqual(c.user_modes["#c"], {})

    def kick(self, c, line):
        c.update_user_selector_list = lambda channel: None
        c.current_channel = "#other"
        c.show_full_hostmask = False
        c.ansi_color_nickname = lambda nick: nick
        asyncio.run(c.prtcl_KICK(irctokens.tokenise(line)))

    def test_a_kick_with_another_spelling_removes_the_user(self):
        c = client()
        c.channel_users = {"#c": ["@Bob", "carol"]}
        c.user_modes = {"#c": {"Bob": {"o"}}}
        c.channel_messages["example.net"]["#c"] = []
        self.kick(c, ":op!u@h KICK #c bob :out")
        self.assertEqual(c.channel_users["#c"], ["carol"])
        self.assertEqual(c.user_modes["#c"], {})

    def test_a_kick_of_our_own_nick_in_another_spelling_is_noticed(self):
        c = client()
        c.joined_channels = ["#c"]
        c.channel_users = {"#c": ["rude"]}
        c.channel_messages["example.net"]["#c"] = []
        self.kick(c, ":op!u@h KICK #c RUDE :out")
        self.assertEqual(c.joined_channels, [])


class ServerNames(unittest.TestCase):
    def test_a_name_at_the_limit_is_fine_and_one_over_is_not(self):
        self.assertIsNone(u.server_name_problem("a" * 64))
        self.assertIn("longer than 64", u.server_name_problem("a" * 65))

    def test_windows_device_names_are_refused_with_or_without_an_extension(self):
        for name in ("CON", "con", "NUL", "aux", "PRN", "COM1", "lpt9", "con.txt", "Nul.rudeserver"):
            with self.subTest(name=name):
                self.assertIn("devices", u.server_name_problem(name))

    def test_names_that_only_look_like_devices_are_fine(self):
        for name in ("console", "com10", "conx", "Libera", "my.net", "aux2", "libera.chat"):
            with self.subTest(name=name):
                self.assertIsNone(u.server_name_problem(name))

    def test_a_trailing_dot_is_refused(self):
        self.assertIn("end with a dot", u.server_name_problem("libera."))


if __name__ == "__main__":
    unittest.main()
