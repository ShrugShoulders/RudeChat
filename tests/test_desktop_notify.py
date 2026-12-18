"""Notifications show, replace each other, close themselves, open the conversation when clicked, and fall back."""
import asyncio
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PyQt6.QtWidgets import QApplication
    from rudechat4.GUI import desktop_notify, gui_tray
    from rudechat4.GUI.gui_tray import TrayMixin
    import test_dm_names
    IMPORT_ERROR = None
except ImportError as e:
    IMPORT_ERROR = e


class FakeService:
    """Stands in for the notification service: numbers each new notification and remembers what it was asked."""

    def __init__(self, fail=False):
        self.calls = []
        self.closed = []
        self.fail = fail
        self.next_id = 100

    def notify(self, replaces_id, summary, body, timeout_ms):
        if self.fail:
            raise OSError("Notify failed: org.freedesktop.DBus.Error.InvalidArgs")
        self.calls.append((replaces_id, summary, body, timeout_ms))
        if replaces_id:
            return replaces_id
        self.next_id += 1
        return self.next_id

    def close(self, notification_id):
        self.closed.append(notification_id)

    def listen(self, receiver):
        return True


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class Notifier(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.service = FakeService()
        self.fallback = []
        self.clicked = []
        self.notifier = desktop_notify.DesktopNotifier(on_click=self.clicked.append,
                                                       fallback=lambda *args: self.fallback.append(args),
                                                       transport=self.service)

    def test_a_notification_goes_to_the_service_and_not_the_fallback(self):
        self.assertTrue(self.notifier.notify(("Libera", "#chan"), "#chan", "bob: hi"))
        self.assertEqual(self.service.calls, [(0, "#chan", "bob: hi", desktop_notify.TIMEOUT_MS)])
        self.assertEqual(self.fallback, [])

    def test_a_second_message_in_the_same_conversation_replaces_the_first(self):
        key = ("Libera", "#chan")
        self.notifier.notify(key, "#chan", "one")
        self.notifier.notify(key, "#chan", "two")
        self.notifier.notify(("Libera", "bob"), "bob", "hello")
        self.assertEqual([call[0] for call in self.service.calls], [0, 101, 0])   # The same conversation names its first notification

    def test_each_one_is_closed_after_its_time_when_the_desktop_leaves_it(self):
        key = ("Libera", "#chan")
        self.notifier.notify(key, "#chan", "one", timeout_ms=4000)
        self.assertEqual(self.notifier.timers[key].interval(), 4000 + desktop_notify.CLOSE_AFTER_MS)
        self.notifier.expire(key)
        self.assertEqual(self.service.closed, [101])
        self.notifier.expire(key)   # Already closed. Nothing more to do.
        self.assertEqual(self.service.closed, [101])

    def test_a_replacement_starts_the_wait_again(self):
        key = ("Libera", "#chan")
        self.notifier.notify(key, "#chan", "one", timeout_ms=1000)
        self.notifier.timers[key].setInterval(1)   # Nearly out of time
        self.notifier.notify(key, "#chan", "two", timeout_ms=1000)
        self.assertEqual(self.notifier.timers[key].interval(), 1000 + desktop_notify.CLOSE_AFTER_MS)

    def test_a_click_opens_that_conversation(self):
        key = ("Libera", "#chan")
        self.notifier.notify(key, "#chan", "one")
        self.notifier.on_action(101, "default")
        self.assertEqual(self.clicked, [key])

    def test_other_actions_and_unknown_notifications_do_nothing(self):
        self.notifier.notify(("Libera", "#chan"), "#chan", "one")
        self.notifier.on_action(101, "Open")
        self.notifier.on_action(999, "default")
        self.assertEqual(self.clicked, [])

    def test_a_notification_the_user_dismissed_is_forgotten(self):
        key = ("Libera", "#chan")
        self.notifier.notify(key, "#chan", "one")
        self.notifier.on_closed(101, 2)
        self.assertNotIn(key, self.notifier.shown)
        self.notifier.on_action(101, "default")
        self.assertEqual(self.clicked, [])
        self.notifier.notify(key, "#chan", "two")
        self.assertEqual(self.service.calls[-1][0], 0)   # A new one, not a replacement of one that is gone

    def test_a_refused_call_falls_back_to_the_balloon_and_stays_there(self):
        self.service.fail = True
        with self.assertLogs(level="ERROR") as logs:
            self.assertFalse(self.notifier.notify(("Libera", "#chan"), "#chan", "one"))
        self.assertIn("InvalidArgs", logs.output[0])
        self.assertEqual(self.fallback, [(("Libera", "#chan"), "#chan", "one")])
        self.service.fail = False
        self.notifier.notify(("Libera", "#chan"), "#chan", "two")
        self.assertEqual(self.service.calls, [])   # The service is not asked again
        self.assertEqual(len(self.fallback), 2)

    def test_with_no_service_the_balloon_is_used(self):
        with mock.patch.object(desktop_notify.DesktopNotifier, "default_transport", staticmethod(lambda: None)):
            notifier = desktop_notify.DesktopNotifier(fallback=lambda *args: self.fallback.append(args))
        self.assertFalse(notifier.notify(("", ""), "RudeChat", "hello"))
        self.assertEqual(self.fallback, [(("", ""), "RudeChat", "hello")])

    def test_the_dbus_names_the_service_code_uses_exist_in_this_pyqt(self):
        # A wrong name here would fail on every Linux desktop and quietly leave everyone on the balloon.
        self.assertIsNotNone(desktop_notify.QDBus.CallMode.Block)
        self.assertIsNotNone(desktop_notify.QDBusMessage.MessageType.ErrorMessage)
        self.assertIsNotNone(desktop_notify.QDBusConnection.sessionBus)

    def test_a_long_body_is_cut(self):
        self.notifier.notify(("a", "b"), "t", "x" * 1000)
        body = self.service.calls[0][2]
        self.assertEqual(len(body), desktop_notify.BODY_LIMIT)
        self.assertTrue(body.endswith("\u2026"))

    def test_only_linux_and_the_bsds_look_for_the_service(self):
        with mock.patch.object(sys, "platform", "darwin"):
            self.assertIsNone(desktop_notify.DesktopNotifier.default_transport())
        with mock.patch.object(sys, "platform", "win32"):
            self.assertIsNone(desktop_notify.DesktopNotifier.default_transport())

    def test_a_linux_desktop_without_the_service_gets_none(self):
        class Absent:
            def available(self):
                return False
        with mock.patch.object(sys, "platform", "linux"), \
                mock.patch.object(desktop_notify, "FreedesktopNotifications", Absent):
            self.assertIsNone(desktop_notify.DesktopNotifier.default_transport())


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class Wording(unittest.TestCase):
    """What a notification says, and what a click does."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def gui(self):
        sent = []
        return SimpleNamespace(notifier=SimpleNamespace(notify=lambda key, title, body, **kw: sent.append((key, title, body)))), sent

    def test_a_channel_mention_is_titled_with_the_channel(self):
        gui, sent = self.gui()
        TrayMixin.trigger_desktop_notification(gui, "bob", "#chan", "hello rude", server="Libera")
        self.assertEqual(sent, [(("Libera", "#chan"), "#chan", "bob: hello rude")])

    def test_a_private_message_is_titled_with_the_sender_and_says_only_the_text(self):
        gui, sent = self.gui()
        TrayMixin.trigger_desktop_notification(gui, "Bob", "bob", "hello", server="Libera")
        self.assertEqual(sent, [(("Libera", "bob"), "Bob", "hello")])

    def test_a_contact_coming_online_has_no_sender(self):
        gui, sent = self.gui()
        TrayMixin.trigger_desktop_notification(gui, None, "bob", "is Online!")
        self.assertEqual(sent, [(("", "bob"), "RudeChat", "bob: is Online!")])

    def test_markup_in_a_message_is_escaped_in_the_body_but_not_in_the_title(self):
        gui, sent = self.gui()
        TrayMixin.trigger_desktop_notification(gui, "a&b", "#c<d>", "<b>hi</b>", server="S")
        (key, title, body), = sent
        self.assertEqual(title, "#c<d>")
        self.assertEqual(body, "a&amp;b: &lt;b&gt;hi&lt;/b&gt;")

    def test_nothing_is_shown_for_no_message(self):
        gui, sent = self.gui()
        TrayMixin.trigger_desktop_notification(gui, "bob", "#chan", None)
        self.assertEqual(sent, [])

    def test_a_click_shows_the_window_the_server_and_the_channel(self):
        events = []
        box = SimpleNamespace(count=lambda: 3, itemText=lambda i: ["Libera", "OFTC - 23ms", "Rizon"][i],
                              currentIndex=lambda: 0, setCurrentIndex=lambda i: events.append(("server", i)))
        gui = SimpleNamespace(restore_from_tray=lambda: events.append("restore"), server_selector_box=box,
                              force_click=lambda channel: events.append(("channel", channel)))
        TrayMixin.open_conversation(gui, ("OFTC", "#oftc"))
        self.assertEqual(events, ["restore", ("server", 1), ("channel", "#oftc")])

    def test_a_click_on_the_server_already_shown_does_not_switch_it(self):
        events = []
        box = SimpleNamespace(count=lambda: 1, itemText=lambda i: "Libera", currentIndex=lambda: 0,
                              setCurrentIndex=lambda i: events.append(("server", i)))
        gui = SimpleNamespace(restore_from_tray=lambda: events.append("restore"), server_selector_box=box,
                              force_click=lambda channel: events.append(("channel", channel)))
        TrayMixin.open_conversation(gui, ("Libera", "bob"))
        self.assertEqual(events, ["restore", ("channel", "bob")])

    def test_a_click_with_no_conversation_only_shows_the_window(self):
        events = []
        gui = SimpleNamespace(restore_from_tray=lambda: events.append("restore"), server_selector_box=None,
                              force_click=lambda channel: events.append("channel"))
        TrayMixin.open_conversation(gui, ("", ""))
        TrayMixin.open_conversation(gui, None)
        self.assertEqual(events, ["restore", "restore"])


@unittest.skipIf(IMPORT_ERROR is not None, f"PyQt6 is not available: {IMPORT_ERROR}")
class PrivateMessageAlerts(unittest.TestCase):
    def client(self, private=True, beep=True):
        client = test_dm_names.DmNames("test_a_new_nick_is_used_as_given").client()
        client.notify_private_messages = private
        client.use_beep_noise = beep
        client.alerts = []
        client.mentions = {}

        async def trigger_beep_notification(sender=None, channel_name=None, message_content=None):
            client.alerts.append((sender, channel_name, message_content))

        async def notify_user_of_mention(server, channel, sender, message):
            client.alerts.append(("mention", channel, sender, message))

        client.trigger_beep_notification = trigger_beep_notification
        client.notify_user_of_mention = notify_user_of_mention
        return client

    def notified(self, client, message, target="bob", sender="bob", private=True, is_action=False):
        asyncio.run(client.notify_user_if_mentioned(message, target, sender, "[12:00:00] ", is_action=is_action, private=private))
        return client.alerts

    def test_a_private_message_that_does_not_say_your_nick_is_announced(self):
        self.assertEqual(self.notified(self.client(), "hey"), [("bob", "bob", "hey")])

    def test_it_is_not_added_to_the_mentions_list(self):
        client = self.client()
        self.notified(client, "hey")
        self.assertEqual(client.mentions, {})

    def test_a_private_message_that_says_your_nick_is_announced_once_as_a_mention(self):
        self.assertEqual(self.notified(self.client(), "hey rude"), [("mention", "bob", "bob", "hey rude")])

    def test_a_private_action_says_who_did_it(self):
        self.assertEqual(self.notified(self.client(), "waves", is_action=True), [("bob", "bob", "* bob waves")])

    def test_the_setting_turns_it_off(self):
        self.assertEqual(self.notified(self.client(private=False), "hey"), [])

    def test_no_beep_noise_means_no_alert_at_all(self):
        client = self.client(beep=False)
        asyncio.run(client.notify_user_of_private_message("bob", "hey"))
        self.assertEqual(client.alerts, [])

    def test_a_channel_line_that_does_not_mention_you_is_not_announced(self):
        self.assertEqual(self.notified(self.client(), "hello all", target="#x", private=False), [])

    def test_a_real_private_message_reaches_the_alert(self):
        import irctokens
        client = self.client()

        async def prepare_direct_message(*args, **kwargs):
            pass

        client.prepare_direct_message = client.handle_channel_message = prepare_direct_message
        client.should_ignore_sender = lambda mask: False
        client.get_user_mode = lambda sender, target: None
        client.replace_emojis = client.replace_incoming_emojis = lambda text: text
        client.green_texter = lambda text: text
        client.is_ctcp_command = lambda text: False
        client.auto_whois = False
        asyncio.run(client.prtcl_PRIVMSG(irctokens.tokenise(":Bob!u@h PRIVMSG rude :hello there")))
        self.assertEqual(client.alerts, [("Bob", "Bob", "hello there")])
        client.alerts.clear()
        asyncio.run(client.prtcl_PRIVMSG(irctokens.tokenise(":Bob!u@h PRIVMSG #x :hello channel")))
        self.assertEqual(client.alerts, [])   # Said to a channel, and not to you

    def test_a_real_private_action_reaches_the_alert(self):
        client = self.client()
        client.open_dm("bob")
        client.gui = type("Gui", (), {"irc_client": client, "popped_out_channels": {}, "pop_out_windows": {},
                                      "channel_selector_list": type("L", (), {"count": lambda self: 0})()})()
        client.log_message = lambda *args, **kwargs: None
        asyncio.run(client.handle_action_ctcp("[12:00:00] ", "bob", "rude", "waves"))
        self.assertEqual(client.alerts, [("bob", "bob", "* bob waves")])

    def test_your_own_line_is_never_announced(self):
        self.assertEqual(self.notified(self.client(), "hello", sender="rude"), [])


if __name__ == "__main__":
    unittest.main()
