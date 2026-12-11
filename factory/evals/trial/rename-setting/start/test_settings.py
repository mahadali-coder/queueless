import configparser
import unittest

from client import timeout
from worker import describe


class SettingsTest(unittest.TestCase):
    def test_the_setting_has_its_new_name(self):
        config = configparser.ConfigParser()
        config.read("settings.ini")
        self.assertEqual(config["client"].get("timeout_seconds"), "30")
        self.assertNotIn("timeout", config["client"])

    def test_the_readers_still_work(self):
        self.assertEqual(timeout(), 30)
        self.assertEqual(describe(), "waits 30 s, tries 3 times")


if __name__ == "__main__":
    unittest.main()
