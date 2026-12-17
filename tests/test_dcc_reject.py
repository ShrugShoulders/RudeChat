"""A DCC REJECT cancels the offer it names."""
import types
import unittest

try:
    from rudechat4.Client import rude_dcc
except ImportError:  # Dependencies are missing
    rude_dcc = None


@unittest.skipIf(rude_dcc is None, "RudeChat cannot be imported")
class Rejecting(unittest.TestCase):
    def declined(self, text, offers):
        transfers = [types.SimpleNamespace(state="waiting", incoming=False, nick="bob", kind=kind, filename=name)
                     for kind, name in offers]
        cancelled = []
        manager = types.SimpleNamespace(transfers=dict(enumerate(transfers)), fold=str.lower, _say=lambda text: None,
                                        _finish_cancelled=lambda t, state, why: cancelled.append(t.filename))
        rude_dcc.DccManager.peer_declined(manager, "Bob", text)
        return cancelled

    def test_the_named_file_is_cancelled(self):
        offers = [("send", "a.txt"), ("send", "my file.txt"), ("chat", "")]
        self.assertEqual(self.declined('REJECT SEND "my file.txt"', offers), ["my file.txt"])
        self.assertEqual(self.declined("REJECT SEND a.txt", offers), ["a.txt"])
        self.assertEqual(self.declined("REJECT CHAT", offers), [""])

    def test_a_rewritten_name_counts_only_when_there_is_no_doubt(self):
        self.assertEqual(self.declined("REJECT SEND other", [("send", "a.txt")]), ["a.txt"])
        self.assertEqual(self.declined("REJECT SEND other", [("send", "a.txt"), ("send", "b.txt")]), [])
        self.assertEqual(self.declined("REJECT", [("send", "a.txt")]), ["a.txt"])
        self.assertEqual(self.declined("REJECT CHAT", [("send", "a.txt")]), [])


if __name__ == "__main__":
    unittest.main()
