"""Tests for the IRC text helpers. No network and no GUI."""
import unittest
from datetime import timezone

from rudechat4.Client import rude_ircutil as u


class Casefold(unittest.TestCase):
    def test_rfc1459_folds_the_bracket_characters(self):
        self.assertEqual(u.casefold("Nick[a]\\^", "rfc1459"), "nick{a}|~")

    def test_strict_rfc1459_keeps_the_caret(self):
        self.assertEqual(u.casefold("A[]\\^", "strict-rfc1459"), "a{}|^")

    def test_ascii_only_folds_letters(self):
        self.assertEqual(u.casefold("A[]\\^", "ascii"), "a[]\\^")

    def test_unknown_mapping_counts_as_rfc1459(self):
        self.assertEqual(u.casefold("A[", "something"), "a{")


class NamesEntry(unittest.TestCase):
    def test_plain_entry(self):
        self.assertEqual(u.parse_names_entry("@nick", "@+"), ("@", "nick", ""))

    def test_no_prefix(self):
        self.assertEqual(u.parse_names_entry("nick", "@+"), ("", "nick", ""))

    def test_multi_prefix_keeps_every_symbol(self):
        self.assertEqual(u.parse_names_entry("@+nick", "@+"), ("@+", "nick", ""))

    def test_userhost_in_names(self):
        self.assertEqual(u.parse_names_entry("+nick!user@host", "@+"), ("+", "nick", "user@host"))

    def test_both_together(self):
        self.assertEqual(u.parse_names_entry("~&@nick!u@h", "~&@%+"), ("~&@", "nick", "u@h"))

    def test_empty_prefix_list_uses_the_usual_symbols(self):
        self.assertEqual(u.parse_names_entry("@nick", ""), ("@", "nick", ""))


class ServerTime(unittest.TestCase):
    def test_valid_time_is_read_as_utc(self):
        parsed = u.parse_server_time("2026-03-04T05:06:07.250Z")
        self.assertEqual(parsed.astimezone(timezone.utc).strftime("%H:%M:%S"), "05:06:07")

    def test_bad_or_missing_time_is_none(self):
        self.assertIsNone(u.parse_server_time("yesterday"))
        self.assertIsNone(u.parse_server_time(None))
        self.assertIsNone(u.parse_server_time(""))


class StatusMsg(unittest.TestCase):
    def test_status_prefix_on_a_channel_is_dropped(self):
        self.assertEqual(u.strip_statusmsg("@#chan", "@+", "#&"), "#chan")

    def test_plain_channel_and_nick_are_unchanged(self):
        self.assertEqual(u.strip_statusmsg("#chan", "@+", "#&"), "#chan")
        self.assertEqual(u.strip_statusmsg("@nick", "@+", "#&"), "@nick")

    def test_no_statusmsg_leaves_the_target_alone(self):
        self.assertEqual(u.strip_statusmsg("@#chan", "", "#&"), "@#chan")


class Formats(unittest.TestCase):
    def test_timestamp_is_shown_as_utc(self):
        self.assertEqual(u.format_timestamp("0"), "1970-01-01 00:00:00 UTC")

    def test_bad_timestamp_comes_back_unchanged(self):
        self.assertEqual(u.format_timestamp("soon"), "soon")
        self.assertIsNone(u.format_timestamp(None))

    def test_standard_reply_text(self):
        self.assertEqual(u.format_standard_reply(["JOIN", "NEED_REGISTRATION", "#x", "Log in first"]),
                         "JOIN NEED_REGISTRATION #x: Log in first")
        self.assertEqual(u.format_standard_reply(["only text"]), "only text")
        self.assertEqual(u.format_standard_reply([]), "")


class MaskMatches(unittest.TestCase):
    def test_brackets_are_plain_characters(self):
        self.assertTrue(u.mask_matches("[bot]!*@*", "[bot]!u@h"))
        self.assertFalse(u.mask_matches("[bot]!*@*", "b!u@h"))

    def test_case_does_not_matter(self):
        self.assertTrue(u.mask_matches("bob!*@*", "Bob!u@h"))

    def test_bracket_pairs_fold_together(self):
        self.assertTrue(u.mask_matches("{bot}!*@*", "[bot]!u@h"))

    def test_question_mark_matches_one_character(self):
        self.assertTrue(u.mask_matches("bo?!*@*", "bob!u@h"))
        self.assertFalse(u.mask_matches("bo?!*@*", "bobby!u@h"))

    def test_mask_must_cover_the_whole_hostmask(self):
        self.assertFalse(u.mask_matches("bob", "bob!u@h"))
        self.assertTrue(u.mask_matches("*!u@h.example", "bob!u@h.example"))

    def test_regex_characters_are_literal(self):
        self.assertTrue(u.mask_matches("*!*@a.b", "x!y@a.b"))
        self.assertFalse(u.mask_matches("*!*@a.b", "x!y@aXb"))


class ServerNameProblem(unittest.TestCase):
    def test_ordinary_names_are_fine(self):
        for name in ("Libera", "my-net_2", "Rizon", "Ünï"):
            self.assertIsNone(u.server_name_problem(name), name)

    def test_names_that_break_file_names_are_refused(self):
        for name in ("", ".hidden", "a b", "a/b", "..\\evil", "../x", "a:b", "a\tb", "a\x00b", "a|b", "a*"):
            self.assertIsNotNone(u.server_name_problem(name), repr(name))


if __name__ == "__main__":
    unittest.main()
