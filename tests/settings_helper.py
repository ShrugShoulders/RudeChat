"""For tests that need saved settings: a temporary config folder, and settings written from INI text."""
import configparser
import tempfile
from unittest import mock

from rudechat4.Util import config_store


def temporary_settings(testcase, folder=None):
    """Point the settings at an empty folder (or ``folder``) for the length of the test. Returns the folder."""
    if folder is None:
        temporary = tempfile.TemporaryDirectory()
        testcase.addCleanup(temporary.cleanup)
        folder = temporary.name
    patch = mock.patch.object(config_store, "G_CONFIG_DIR", folder)
    patch.start()
    testcase.addCleanup(patch.stop)
    return folder


def save(name, ini_text):
    """Save ``ini_text`` as the settings of ``name``: a server, or ``config_store.APP``."""
    parser = configparser.ConfigParser(interpolation=None)
    parser.read_string(ini_text)
    config_store.write_file(name, parser)
    return name
