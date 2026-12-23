"""No ping sound for a private chat that is selected; everything else still beeps."""
import asyncio
import unittest
from types import SimpleNamespace

import test_notice
from test_capabilities import RudeChatClient


@unittest.skipIf(RudeChatClient is None, "GUI dependencies are missing")
class DmSound(unittest.TestCase):
    def client(self, current="bob", displayed=True):
        client = test_notice.Notices.client(test_notice.Notices())
        client.current_channel = current
        client.chantypes = ["#"]
        client.ping_threads = []
        client.sounds, client.popups = [], []
        client.gui = SimpleNamespace(irc_client=None, trigger_desktop_notification=lambda *a, **k: client.popups.append(a))
        client.gui.irc_client = client if displayed else object()
        sound = lambda *args: client.sounds.append(True)
        client.linux_trigger_sound = client.mac_trigger_sound = client.win_trigger_sound = sound
        return client

    def beep(self, client, channel):
        asyncio.run(client.trigger_beep_notification(sender="bob", channel_name=channel, message_content="hi"))
        for thread in client.ping_threads:
            thread.join()
        return len(client.sounds)

    def test_a_selected_private_chat_is_silent(self):
        self.assertEqual(self.beep(self.client("bob"), "bob"), 0)

    def test_the_nick_may_be_spelled_differently(self):
        self.assertEqual(self.beep(self.client("Bob"), "bob"), 0)

    def test_a_private_chat_that_is_not_selected_beeps(self):
        self.assertEqual(self.beep(self.client("alice"), "bob"), 1)

    def test_a_private_chat_on_a_server_not_on_screen_beeps(self):
        self.assertEqual(self.beep(self.client("bob", displayed=False), "bob"), 1)

    def test_a_channel_mention_still_beeps_when_the_channel_is_selected(self):
        self.assertEqual(self.beep(self.client("#a"), "#a"), 1)

    def test_nothing_selected_beeps(self):
        self.assertEqual(self.beep(self.client(""), "bob"), 1)

    def test_the_desktop_notification_is_still_requested(self):
        client = self.client("bob")
        self.beep(client, "bob")
        self.assertEqual(len(client.popups), 1)   # It stays quiet by itself while the window is in focus


if __name__ == "__main__":
    unittest.main()
