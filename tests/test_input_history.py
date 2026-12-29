"""Lines with a password are not kept in the input history."""
import unittest

try:
    from rudechat4.GUI.gui_entry import EntryMixin
except ImportError:  # PyQt6 is not installed
    EntryMixin = None


@unittest.skipIf(EntryMixin is None, "PyQt6 is not available")
class HoldsSecret(unittest.TestCase):
    def test_lines_with_a_password_are_not_kept(self):
        for line in ("/oper admin pw", "/msg NickServ IDENTIFY secret", "/msg nickserv@services.int identify x",
                     "/notice ChanServ op #a", "/ns identify secret", "/cs register #a pw", "/quote PASS secret",
                     "/quote OPER a b", "/msg *controlpanel Set Password me x", "/pass secret", "/identify secret",
                     "/znc controlpanel Set Password me x", "/znc *controlpanel Set Password me x"):
            self.assertTrue(EntryMixin.holds_secret(line), line)

    def test_ordinary_lines_are_kept(self):
        for line in ("hello", "/me waves", "/msg bob hi there", "/join #a", "/quote WHOIS bob", "/msg bob",
                     "/znc", "/znc on", "/znc import connect", "/znc connectall"):
            self.assertFalse(EntryMixin.holds_secret(line), line)
