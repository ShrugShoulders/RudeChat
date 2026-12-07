#!/usr/bin/env python3
"""Application-wide logging setup."""
from rudechat4.shared_imports import *
from rudechat4.global_variables import *
import logging.handlers

FILE_HANDLER_NAME = "rudechat_file"


LOG_MAX_BYTES = 1_000_000  # Size at which RudeChat4.log is rolled over.
LOG_BACKUPS = 2  # Older logs kept as RudeChat4.log.1 and .2, so at most about 3 MB on disk.


class PrivateRotatingFileHandler(logging.handlers.RotatingFileHandler):
    """Rotating log file that only the current user can read, where the system supports it."""

    def _open(self):
        stream = super()._open()
        try:
            os.chmod(self.baseFilename, 0o600)
        except OSError:
            pass  # Windows and some file systems ignore or refuse this.
        return stream


def configure_logging():
    """Attach console and file log handlers to the root logger.

        The console handler logs at DEBUG. The file handler writes ``RudeChat4.log`` in
        ``G_CONFIG_DIR`` at INFO, rolls over at ``LOG_MAX_BYTES`` and keeps ``LOG_BACKUPS``
        old files. ``enable_debug_logging`` lowers the file to DEBUG when a ``log_on`` option
        is set. Does nothing if the root logger already has handlers, so it is safe to
        call from every module.
    """
    log_file = os.path.join(G_CONFIG_DIR, 'RudeChat4.log')

    # Configure logging only if not already configured
    if not logging.getLogger().hasHandlers():
        # Create handlers
        console_handler = logging.StreamHandler()
        file_handler = PrivateRotatingFileHandler(log_file, maxBytes=LOG_MAX_BYTES, backupCount=LOG_BACKUPS, encoding='utf-8')
        file_handler.set_name(FILE_HANDLER_NAME)

        # Set levels and formatters
        console_handler.setLevel(logging.DEBUG)
        file_handler.setLevel(logging.INFO)
        formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
        console_handler.setFormatter(formatter)
        file_handler.setFormatter(formatter)

        # Add handlers to the logger
        logger = logging.getLogger()
        logger.setLevel(logging.DEBUG)
        logger.addHandler(console_handler)
        logger.addHandler(file_handler)


def enable_debug_logging():
    """Write DEBUG lines to the log file too. Called when a ``log_on`` option is set."""
    for handler in logging.getLogger().handlers:
        if handler.get_name() == FILE_HANDLER_NAME:
            handler.setLevel(logging.DEBUG)
