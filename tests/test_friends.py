import os
import tempfile
import unittest
from unittest import mock

from rudechat4.Client import rude_friends
from rudechat4.Client.rude_friends import RudeFriends


class WatchList(unittest.TestCase):
    def friends(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = mock.patch.object(rude_friends, "G_CONFIG_DIR", folder.name)
        patcher.start()
        self.addCleanup(patcher.stop)
        friends = RudeFriends()
        friends.use_server("Example")
        return friends

    def test_a_friend_is_found_whatever_the_case(self):
        friends = self.friends()
        friends.add_friend("Bob")
        self.assertTrue(friends.is_friend("bob"))
        self.assertEqual(friends.friend_online("#x", "bob"), "#x: bob is Online!")

    def test_adding_the_same_nick_in_another_case_is_a_duplicate(self):
        friends = self.friends()
        friends.add_friend("Bob")
        self.assertEqual(friends.add_friend("bob"), "Already in watch list.")
        self.assertEqual(friends.friend_list, ["Bob"])

    def test_brackets_fold_together(self):
        friends = self.friends()
        friends.add_friend("[bot]")
        self.assertTrue(friends.is_friend("{BOT}"))

    def test_removing_ignores_case_and_reports_the_stored_name(self):
        friends = self.friends()
        friends.add_friend("Bob")
        self.assertEqual(friends.remove_friend("BOB"), "Removed Bob from watch list.")
        self.assertEqual(friends.friend_list, [])
        self.assertEqual(friends.remove_friend("bob"), "Not found in watch list.")

    def test_online_tracking_ignores_case(self):
        friends = self.friends()
        friends.mark_online("Bob")
        friends.mark_online("bob")
        self.assertEqual(friends.online_friends, ["Bob"])
        self.assertTrue(friends.is_online("BOB"))
        friends.mark_offline("bOb")
        self.assertEqual(friends.online_friends, [])

    def test_an_empty_nick_is_not_added(self):
        friends = self.friends()
        friends.add_friend("")
        self.assertEqual(friends.friend_list, [])

    def test_the_saved_file_keeps_the_original_spelling(self):
        friends = self.friends()
        friends.add_friend("Bob")
        friends.add_friend("bob")
        with open(os.path.join(rude_friends.G_CONFIG_DIR, "Example_friend_list.txt"), encoding="utf-8") as saved:
            self.assertEqual(saved.read(), "Bob\n")


if __name__ == "__main__":
    unittest.main()
