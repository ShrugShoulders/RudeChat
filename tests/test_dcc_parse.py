"""Check the DCC offer parser, the file name and address rules, and the settings. No network and no GUI window.

Run from the repo root: PYTHONPATH=src python -m unittest discover tests
"""
import asyncio
import configparser
import errno
import unittest

from rudechat4.Util import dcc
from rudechat4.Util.dcc import DccError, DccSettings, parse_offer


class Arguments(unittest.TestCase):
    def test_plain_words(self):
        self.assertEqual(dcc.split_arguments("SEND a.txt 1 2"), ["SEND", "a.txt", "1", "2"])

    def test_a_quoted_name_with_spaces_is_one_word(self):
        self.assertEqual(dcc.split_arguments('SEND "my file.txt" 1 2'), ["SEND", "my file.txt", "1", "2"])

    def test_extra_spaces_make_no_empty_words(self):
        self.assertEqual(dcc.split_arguments("  SEND   a  "), ["SEND", "a"])

    def test_an_unclosed_quote_takes_the_rest(self):
        self.assertEqual(dcc.split_arguments('SEND "a b'), ["SEND", "a b"])

    def test_an_empty_quoted_word_is_kept(self):
        self.assertEqual(dcc.split_arguments('SEND "" 1'), ["SEND", "", "1"])

    def test_quoting_a_name_for_an_offer(self):
        self.assertEqual(dcc.quote_filename("a.txt"), "a.txt")
        self.assertEqual(dcc.quote_filename("my file.txt"), '"my file.txt"')
        self.assertEqual(dcc.quote_filename('a"b c'), '"a_b c"')

    def test_control_characters_cannot_end_the_offer_line(self):
        self.assertEqual(dcc.quote_filename("a\r\nQUIT b"), '"a__QUIT b"')


class Addresses(unittest.TestCase):
    def test_a_number_is_ipv4(self):
        self.assertEqual(dcc.int_to_ip("3232235777"), "192.168.1.1")
        self.assertEqual(dcc.int_to_ip("0"), "0.0.0.0")

    def test_dotted_text_is_accepted_too(self):
        self.assertEqual(dcc.int_to_ip("1.2.3.4"), "1.2.3.4")

    def test_ipv6_text_is_accepted(self):
        self.assertEqual(dcc.int_to_ip("2001:db8::1"), "2001:db8::1")

    def test_other_text_is_refused(self):
        for text in ("example.com", "99999999999", "", "-1"):
            with self.assertRaises(DccError, msg=text):
                dcc.int_to_ip(text)

    def test_ip_round_trip(self):
        self.assertEqual(dcc.int_to_ip(dcc.ip_to_int("203.0.113.9")), "203.0.113.9")
        self.assertEqual(dcc.ip_to_int("2001:db8::1"), "2001:db8::1")


class Offers(unittest.TestCase):
    def test_a_send(self):
        offer = parse_offer("SEND photo.jpg 3405803777 50000 12345")
        self.assertEqual((offer.kind, offer.filename, offer.host, offer.port, offer.size, offer.token),
                         ("SEND", "photo.jpg", "203.0.113.1", 50000, 12345, ""))
        self.assertFalse(offer.passive)

    def test_a_send_with_a_quoted_name(self):
        self.assertEqual(parse_offer('SEND "my photo.jpg" 3405803777 50000 9').filename, "my photo.jpg")

    def test_digits_that_are_not_ascii_are_a_dcc_error_not_a_crash(self):
        for text in ("SEND f 2130706433 \u00b2", "SEND f \u00b2 1234", "CHAT chat \u00b2 5", "SEND f 2130706433 \u0663\u0664 9",
                     "SEND f 2130706433 5000 \u00b2"):
            with self.assertRaises(DccError, msg=text):
                parse_offer(text)

    def test_a_send_without_a_size(self):
        self.assertEqual(parse_offer("SEND a.txt 3405803777 50000").size, 0)

    def test_a_passive_send(self):
        offer = parse_offer("SEND a.txt 0 0 500 abc123")
        self.assertTrue(offer.passive)
        self.assertEqual((offer.port, offer.size, offer.token, offer.host), (0, 500, "abc123", ""))

    def test_the_answer_to_a_passive_send(self):
        offer = parse_offer("SEND a.txt 3405803777 50001 500 abc123")
        self.assertFalse(offer.passive)
        self.assertEqual((offer.port, offer.token), (50001, "abc123"))

    def test_a_chat(self):
        offer = parse_offer("CHAT chat 3405803777 50000")
        self.assertEqual((offer.kind, offer.host, offer.port), ("CHAT", "203.0.113.1", 50000))

    def test_a_passive_chat(self):
        self.assertTrue(parse_offer("CHAT chat 0 0 tok").passive)

    def test_resume_and_accept(self):
        for kind in ("RESUME", "ACCEPT"):
            offer = parse_offer(f'{kind.lower()} "a b.txt" 50000 1024 tok')
            self.assertEqual((offer.kind, offer.filename, offer.port, offer.position, offer.token),
                             (kind, "a b.txt", 50000, 1024, "tok"))

    def test_the_type_is_case_insensitive(self):
        self.assertEqual(parse_offer("send a 3405803777 50000").kind, "SEND")

    def test_secure_dcc_is_refused_with_a_reason(self):
        for text in ("SSEND a 3405803777 50000 1", "SCHAT chat 3405803777 50000"):
            with self.assertRaisesRegex(DccError, "not supported"):
                parse_offer(text)

    def test_bad_offers_are_refused(self):
        for text in ("", "   ", "FOO a", "SEND a", "SEND a 3405803777", "SEND a 3405803777 port",
                     "SEND a 3405803777 70000", "SEND a 3405803777 5000 -4", "CHAT chat 1",
                     "RESUME a 5", "RESUME a x y", "SEND a notanip 5000 1", "x" * 500):
            with self.assertRaises(DccError, msg=text):
                parse_offer(text)

    def test_a_long_token_is_cut(self):
        self.assertEqual(len(parse_offer("SEND a 0 0 5 " + "t" * 200).token), 64)


class FileNames(unittest.TestCase):
    def test_a_plain_name_is_kept(self):
        self.assertEqual(dcc.safe_filename("photo.jpg"), "photo.jpg")
        self.assertEqual(dcc.safe_filename("my photo (1).jpg"), "my photo (1).jpg")

    def test_a_path_is_cut_to_its_last_part(self):
        for name in ("../../etc/passwd", "/etc/passwd", "..\\..\\win.ini", "a/b/c.txt", "C:\\x\\c.txt"):
            self.assertNotRegex(dcc.safe_filename(name), r"[\\/]", name)
        self.assertEqual(dcc.safe_filename("../../etc/passwd"), "passwd")
        self.assertEqual(dcc.safe_filename("C:\\x\\c.txt"), "c.txt")

    def test_names_that_are_only_dots_are_replaced(self):
        for name in ("", ".", "..", "...", "   ", "/", ".hidden"):
            self.assertFalse(dcc.safe_filename(name).startswith("."), name)
            self.assertTrue(dcc.safe_filename(name))
        self.assertEqual(dcc.safe_filename(".hidden"), "hidden")

    def test_control_and_forbidden_characters_become_underscores(self):
        self.assertEqual(dcc.safe_filename('a\x00b\x1fc:d*e?f"g<h>i|j'), "a_b_c_d_e_f_g_h_i_j")

    def test_trailing_dots_and_spaces_are_removed(self):
        self.assertEqual(dcc.safe_filename("a.txt. . "), "a.txt")

    def test_windows_reserved_names_are_changed(self):
        for name in ("CON", "nul.txt", "COM1", "Lpt9.log"):
            self.assertTrue(dcc.safe_filename(name).startswith("_"), name)
        self.assertEqual(dcc.safe_filename("console.txt"), "console.txt")

    def test_a_long_name_is_cut_by_bytes_and_keeps_its_extension(self):
        name = dcc.safe_filename("é" * 300 + ".jpg")
        self.assertLessEqual(len(name.encode()), dcc.MAX_FILENAME_BYTES)
        self.assertTrue(name.endswith(".jpg"))
        name.encode().decode("utf-8")

    def test_a_long_name_with_no_extension(self):
        self.assertLessEqual(len(dcc.safe_filename("a" * 1000).encode()), dcc.MAX_FILENAME_BYTES)

    def test_a_long_extension_is_not_kept_whole(self):
        self.assertLessEqual(len(dcc.safe_filename("a." + "b" * 1000).encode()), dcc.MAX_FILENAME_BYTES)


class AddressRules(unittest.TestCase):
    def test_a_public_address_is_fine(self):
        self.assertIsNone(dcc.address_problem("8.8.8.8", 50000))
        self.assertIsNone(dcc.address_problem("2606:4700:4700::1111", 50000))

    def test_this_machine_is_always_refused(self):
        for host in ("127.0.0.1", "127.9.9.9", "::1", "::ffff:127.0.0.1", "0.0.0.0", "::"):
            self.assertIsNotNone(dcc.address_problem(host, 50000, allow_private=True), host)

    def test_link_local_multicast_and_reserved_are_always_refused(self):
        for host in ("169.254.1.1", "fe80::1", "224.0.0.1", "ff02::1", "240.0.0.1"):
            self.assertIsNotNone(dcc.address_problem(host, 50000, allow_private=True), host)

    def test_a_private_network_needs_the_setting(self):
        for host in ("10.0.0.5", "192.168.1.9", "172.16.0.1", "fd00::5"):
            self.assertIsNotNone(dcc.address_problem(host, 50000), host)
            self.assertIsNone(dcc.address_problem(host, 50000, allow_private=True), host)

    def test_low_ports_are_refused(self):
        for port in (0, 22, 80, 1023):
            self.assertIsNotNone(dcc.address_problem("8.8.8.8", port), port)
        self.assertIsNone(dcc.address_problem("8.8.8.8", 1024))

    def test_text_that_is_not_an_address_is_refused(self):
        self.assertIsNotNone(dcc.address_problem("example.com", 50000))


class ConnectFailures(unittest.TestCase):
    V6 = "2603:7083:fef0:f110:2d2f:f84b:b4c6:2b76"

    def text(self, error, host="8.8.8.8"):
        return dcc.connect_failure(error, "cashlin", host, 1026)

    def test_a_refused_connection_says_nothing_is_listening(self):
        text = self.text(ConnectionRefusedError(errno.ECONNREFUSED, "Connect call failed"))
        self.assertIn("refused", text)
        self.assertIn("passive", text)

    def test_a_timeout_blames_a_firewall(self):
        for error in (asyncio.TimeoutError(), OSError(errno.ETIMEDOUT, "timed out")):
            text = self.text(error)
            self.assertIn("did not answer", text)
            self.assertIn("firewall", text)

    def test_no_route_says_so_and_names_the_family(self):
        text = self.text(OSError(errno.ENETUNREACH, "Network is unreachable"), self.V6)
        self.assertIn("no route", text)
        self.assertIn("IPv6", text)
        self.assertIn("IPv4", self.text(OSError(errno.EHOSTUNREACH, "No route to host")))

    def test_an_unknown_error_keeps_its_own_words(self):
        text = self.text(OSError(errno.EPERM, "Operation not permitted"))
        self.assertIn("Operation not permitted", text)

    def test_the_address_is_in_every_message(self):
        for error in (asyncio.TimeoutError(), ConnectionRefusedError(errno.ECONNREFUSED, "x"), OSError(errno.ENETUNREACH, "x"), OSError(1, "x")):
            self.assertIn(f"{self.V6} port 1026 (IPv6)", self.text(error, self.V6))

    def test_an_error_with_no_text_is_still_readable(self):
        self.assertIn("OSError", self.text(OSError()))


class Misc(unittest.TestCase):
    def test_tokens_differ(self):
        self.assertNotEqual(dcc.new_token(), dcc.new_token())

    def test_sizes_are_readable(self):
        self.assertEqual(dcc.format_size(0), "0 B")
        self.assertEqual(dcc.format_size(1023), "1023 B")
        self.assertEqual(dcc.format_size(1536), "1.5 KB")
        self.assertEqual(dcc.format_size(5 * 1024 ** 2), "5.0 MB")


class Settings(unittest.TestCase):
    def read(self, text):
        config = configparser.ConfigParser(interpolation=None)
        config.read_string(text)
        return DccSettings.from_config(config)

    def test_no_section_gives_the_defaults(self):
        settings = self.read("[Chat]\nx = 1\n")
        self.assertTrue(settings.enabled)
        self.assertEqual((settings.max_file_mb, settings.max_transfers, settings.max_bytes), (0, 0, 0))   # No limits
        self.assertFalse(settings.offer_limits)
        self.assertFalse(settings.allow_private)

    def test_values_are_read(self):
        settings = self.read("[DCC]\ndcc_enabled = no\ndcc_max_file_mb = 10\ndcc_allow_private = yes\n"
                             "dcc_port_range = 50000-50100\ndcc_external_ip = 203.0.113.9\ndcc_max_transfers = 2\n")
        self.assertFalse(settings.enabled)
        self.assertEqual(settings.max_bytes, 10 * 1024 * 1024)
        self.assertTrue(settings.allow_private)
        self.assertEqual((settings.port_min, settings.port_max), (50000, 50100))
        self.assertEqual(settings.external_ip, "203.0.113.9")
        self.assertEqual(settings.max_transfers, 2)

    def test_bad_values_keep_the_defaults(self):
        settings = self.read("[DCC]\ndcc_enabled = maybe\ndcc_max_file_mb = lots\ndcc_max_transfers = -3\n"
                             "dcc_port_range = 80-90\ndcc_external_ip = nope\ndcc_offer_timeout = 1\n")
        self.assertTrue(settings.enabled)
        self.assertEqual(settings.max_file_mb, 0)
        self.assertEqual(settings.max_transfers, 0)
        self.assertEqual((settings.port_min, settings.port_max), (0, 0))
        self.assertEqual(settings.external_ip, "")
        self.assertEqual(settings.offer_timeout, 300)

    def test_a_reversed_port_range_is_refused(self):
        self.assertEqual(self.read("[DCC]\ndcc_port_range = 50100-50000\n").port_min, 0)

    def test_the_default_folder_is_inside_downloads(self):
        self.assertTrue(DccSettings().folder().endswith("RudeChat"))
        self.assertEqual(self.read("[DCC]\ndcc_download_folder = /tmp/x\n").folder(), "/tmp/x")


if __name__ == "__main__":
    unittest.main()
