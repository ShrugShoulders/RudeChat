"""Tests for rudechat4.Client.rude_sasl. Run from the repo root: PYTHONPATH=src python -m unittest discover tests"""
import base64
import unittest

from rudechat4.Client import rude_sasl as sasl


class WireFormat(unittest.TestCase):
    def test_empty_payload_is_plus(self):
        self.assertEqual(sasl.encode_authenticate(b''), ['+'])

    def test_short_payload_is_one_line(self):
        self.assertEqual(sasl.encode_authenticate(b'abc'), [base64.b64encode(b'abc').decode()])

    def test_exact_multiple_gets_closing_plus(self):
        payload = b'x' * 300  # 400 base64 characters
        lines = sasl.encode_authenticate(payload)
        self.assertEqual([len(l) for l in lines], [400, 1])
        self.assertEqual(lines[-1], '+')

    def test_long_payload_is_chunked(self):
        payload = bytes(range(256)) * 3
        lines = sasl.encode_authenticate(payload)
        self.assertTrue(all(len(l) <= 400 for l in lines))
        reader = sasl.ChallengeReader()
        result = None
        for line in lines:
            result = reader.feed(line)
        self.assertEqual(result, payload)

    def test_reader_waits_for_full_chunk(self):
        reader = sasl.ChallengeReader()
        self.assertIsNone(reader.feed('A' * 400))
        self.assertEqual(reader.feed('+'), base64.b64decode('A' * 400))

    def test_reader_rejects_bad_base64(self):
        with self.assertRaises(sasl.SaslError):
            sasl.ChallengeReader().feed('!!!')


class Plain(unittest.TestCase):
    def test_payload(self):
        self.assertEqual(sasl.Plain('bob', 'pw').respond(b''), b'bob\0bob\0pw')

    def test_second_challenge_is_an_error(self):
        mech = sasl.Plain('bob', 'pw')
        mech.respond(b'')
        with self.assertRaises(sasl.SaslError):
            mech.respond(b'')


class External(unittest.TestCase):
    def test_empty_response(self):
        self.assertEqual(sasl.External().respond(b''), b'')


class Scram(unittest.TestCase):
    def run_exchange(self, name, nonce, server_first, proof, server_final):
        mech = sasl.Scram(name, 'user', 'pencil', nonce=nonce)
        self.assertEqual(mech.respond(b''), f'n,,n=user,r={nonce}'.encode())
        final = mech.respond(server_first.encode()).decode()
        self.assertTrue(final.endswith(f',p={proof}'), final)
        self.assertEqual(mech.respond(server_final.encode()), b'')

    def test_rfc5802_sha1(self):
        self.run_exchange('SCRAM-SHA-1', 'fyko+d2lbbFgONRv9qkxdawL',
                          'r=fyko+d2lbbFgONRv9qkxdawL3rfcNHYJY1ZVvWVs7j,s=QSXCR+Q6sek8bf92,i=4096',
                          'v0X8v3Bz2T0CJGbJQyF0X+HI4Ts=', 'v=rmF9pqV8S7suAoZWja4dJRkFsKQ=')

    def test_rfc7677_sha256(self):
        self.run_exchange('SCRAM-SHA-256', 'rOprNGfwEbeRWgbNEkqO',
                          'r=rOprNGfwEbeRWgbNEkqO%hvYDpWUa2RaTCAfuxFIlj)hNlF$k0,s=W22ZaJ0SNY7soEsUEjb6gQ==,i=4096',
                          'dHzbZapWIk4jUhN+Ute9ytag9zjfMHgsqmmiz7AndVQ=', 'v=6rriTRBi23WpRR/wtup+mMhUZUn/dB5nLTJRsjl95G4=')

    def test_wrong_server_signature(self):
        mech = sasl.Scram('SCRAM-SHA-256', 'user', 'pencil', nonce='rOprNGfwEbeRWgbNEkqO')
        mech.respond(b'')
        mech.respond(b'r=rOprNGfwEbeRWgbNEkqO%hvYDpWUa2RaTCAfuxFIlj)hNlF$k0,s=W22ZaJ0SNY7soEsUEjb6gQ==,i=4096')
        with self.assertRaises(sasl.SaslError):
            mech.respond(b'v=' + base64.b64encode(b'x' * 32))

    def test_foreign_nonce_is_refused(self):
        mech = sasl.Scram('SCRAM-SHA-256', 'user', 'pencil', nonce='abc')
        mech.respond(b'')
        with self.assertRaises(sasl.SaslError):
            mech.respond(b'r=zzz,s=c2FsdA==,i=4096')

    def test_server_error_attribute(self):
        mech = sasl.Scram('SCRAM-SHA-256', 'user', 'pencil', nonce='abc')
        mech.respond(b'')
        with self.assertRaises(sasl.SaslError):
            mech.respond(b'e=unknown-user')

    def test_iteration_cap(self):
        mech = sasl.Scram('SCRAM-SHA-256', 'user', 'pencil', nonce='abc')
        mech.respond(b'')
        with self.assertRaises(sasl.SaslError):
            mech.respond(b'r=abcdef,s=c2FsdA==,i=999999999')

    def test_user_name_escaping(self):
        mech = sasl.Scram('SCRAM-SHA-256', 'a,b=c', 'pw', nonce='n')
        self.assertEqual(mech.respond(b''), b'n,,n=a=2Cb=3Dc,r=n')


class SaslPrep(unittest.TestCase):
    def test_ascii_unchanged(self):
        self.assertEqual(sasl.saslprep('user'), 'user')

    def test_rfc4013_examples(self):
        self.assertEqual(sasl.saslprep('I­X'), 'IX')        # soft hyphen is dropped
        self.assertEqual(sasl.saslprep('user'), 'user')
        self.assertEqual(sasl.saslprep('ª'), 'a')           # NFKC
        self.assertEqual(sasl.saslprep('Ⅸ'), 'IX')          # NFKC
        self.assertEqual(sasl.saslprep('a b'), 'a b')       # non-ASCII space maps to a space
        for bad in ('\u0007', 'ا1'):                   # control char; RandAL not at both ends
            with self.assertRaises(sasl.SaslError):
                sasl.saslprep(bad)


class Choosing(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(sasl.parse_mechanisms('plain,EXTERNAL'), ['PLAIN', 'EXTERNAL'])
        self.assertIsNone(sasl.parse_mechanisms(''))

    def test_auto_prefers_scram_over_plain(self):
        names, _ = sasl.build_candidates('auto', ['PLAIN', 'SCRAM-SHA-256'], False, True)
        self.assertEqual(names, ['SCRAM-SHA-256', 'PLAIN'])

    def test_auto_puts_external_first_with_a_cert(self):
        names, _ = sasl.build_candidates('auto', ['PLAIN', 'EXTERNAL'], True, True)
        self.assertEqual(names, ['EXTERNAL', 'PLAIN'])

    def test_auto_without_server_list_tries_everything_usable(self):
        names, _ = sasl.build_candidates('auto', None, False, True)
        self.assertEqual(names, ['SCRAM-SHA-512', 'SCRAM-SHA-256', 'SCRAM-SHA-1', 'PLAIN'])

    def test_fixed_choice_the_server_lacks(self):
        names, reason = sasl.build_candidates('SCRAM-SHA-256', ['PLAIN'], False, True)
        self.assertEqual(names, [])
        self.assertIn('does not offer', reason)

    def test_external_needs_a_cert(self):
        names, reason = sasl.build_candidates('EXTERNAL', ['EXTERNAL'], False, True)
        self.assertEqual(names, [])
        self.assertIn('certificate', reason)

    def test_no_credentials(self):
        names, reason = sasl.build_candidates('auto', ['PLAIN'], False, False)
        self.assertEqual(names, [])
        self.assertIn('username and password', reason)

    def test_unknown_setting(self):
        self.assertEqual(sasl.build_candidates('bogus', None, True, True)[0], [])


if __name__ == '__main__':
    unittest.main()
