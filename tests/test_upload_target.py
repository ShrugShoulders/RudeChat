"""An upload's link goes to the chat it was started from."""
import asyncio
import unittest

try:
    from test_capabilities import make_client
except ImportError:  # GUI dependencies are missing
    make_client = None


@unittest.skipIf(make_client is None, "PyQt6 is not available")
class UploadTarget(unittest.TestCase):
    def upload(self, joined):
        client = make_client(joined_channels=joined, current_channel="#other", use_time_stamp=False)
        self.posted, self.errors = [], []

        async def send_chunks(chunks, channel, timestamp):
            self.posted.append((channel, chunks))

        async def activity():
            pass

        client.upload_paste = lambda filename: "https://bpa.st/x"
        client.send_message_chunks = send_chunks
        client.register_user_activity = activity
        client.pop_out_window = lambda channel: None
        client.show_upload_error = self.errors.append
        asyncio.run(client.handle_upload("file", "#first"))

    def test_the_link_goes_where_it_was_started(self):
        self.upload(["#first", "#other"])
        self.assertEqual(self.posted, [("#first", ["RudeChat Upload: https://bpa.st/x"])])

    def test_a_chat_that_was_left_gets_nothing_but_the_link_is_shown(self):
        self.upload(["#other"])
        self.assertEqual(self.posted, [])
        self.assertIn("https://bpa.st/x", self.errors[0])


if __name__ == "__main__":
    unittest.main()
