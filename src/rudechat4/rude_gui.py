#!/usr/bin/env python3
from PyQt6.QtCore import QThreadPool, QTimer
from PyQt6.QtWidgets import QGridLayout, QWidget

from rudechat4.GUI.gui_display import DisplayMixin
from rudechat4.GUI.gui_entry import EntryMixin
from rudechat4.GUI.gui_layout import LayoutMixin
from rudechat4.GUI.gui_navigation import NavigationMixin
from rudechat4.GUI.gui_nick_colors import NickColorMixin
from rudechat4.GUI.gui_servers import ServersMixin
from rudechat4.GUI.gui_settings import GuiSettingsMixin
from rudechat4.GUI.gui_shutdown import ShutdownMixin
from rudechat4.GUI.gui_theme import ThemeMixin
from rudechat4.GUI.gui_tray import TrayMixin
from rudechat4.GUI.gui_users import UserListMixin
from rudechat4.GUI.gui_windows import WindowsMixin
from rudechat4.Util.rude_formatter import RudeFormatter
from rudechat4.Util.rude_logger import configure_logging


class RudeGui(
    LayoutMixin,
    ThemeMixin,
    GuiSettingsMixin,
    NavigationMixin,
    EntryMixin,
    DisplayMixin,
    UserListMixin,
    NickColorMixin,
    TrayMixin,
    ServersMixin,
    ShutdownMixin,
    WindowsMixin,
    QWidget,
):
    """The main window. Its methods are grouped by subject in the ``GUI/gui_*.py`` files."""

    # Initialisation and Setup
    def __init__(self, master):
        super().__init__()
        self.master = master
        self.app_size = [800, 600]
        self.set_screen_size()
        self.master.resize(self.app_size[0], self.app_size[1])
        self.gridLayout = QGridLayout(self)
        self.gridLayout.setSpacing(5)

        self.read_config()
        self.formatter = RudeFormatter(self)  # Reads this window's fonts and colours each time it formats
        self.decode_pool = QThreadPool(self)  # One thread, so decoded text arrives in the order it was sent
        self.decode_pool.setMaxThreadCount(1)
        self.display_generation = 0
        self.showing_startup = False  # True while the chat view is still the start-up screen. See show_startup_screen
        self.pinned_generation = None  # While a channel's history is being added, keep the view at the bottom
        # Nickname colour saves are batched: callers mark the files dirty and one timer writes them.
        self.colors_dirty = False
        self.colors_bak_rewrite = False
        self.colors_bak_check = False
        self.colors_save_timer = QTimer(self)
        self.colors_save_timer.setSingleShot(True)
        self.colors_save_timer.setInterval(2000)
        self.colors_save_timer.timeout.connect(self.flush_nickname_colors)

        # Initialise layout
        self.init_layout()

        # Initialise other instance variables
        self.set_misc_variables()

        # Set GUI Theme
        self.set_gui_theme()
        self.repaint_for_theme()  # Notes the colours, so a later change knows what to replace
        self.apply_format_settings()

        # Initialise client
        self.init_client()

        self.master.chat_upload_file_action.triggered.connect(self.start_upload)
        self.master.dcc_transfers_action.triggered.connect(self.show_dcc_window)
        self.master.dcc_send_file_action.triggered.connect(lambda _checked=False: self.start_dcc_send())
        self.master.chat_clear_chat_action.triggered.connect(self.clear_chat_window)
        self.master.chat_reload_macros_action.triggered.connect(self.reload_macros)
        self.master.colors_color_selector_action.triggered.connect(self.open_color_selector)
        self.master.colors_format_bar_action.toggled.connect(self.set_format_bar)
        self.master.colors_save_colors_action.triggered.connect(self.save_nickname_colors)
        self.master.colors_reset_colors_action.triggered.connect(self.reset_nick_colors)
        self.master.config_edit_servers_action.triggered.connect(self.open_client_config_window)
        self.master.config_edit_gui_action.triggered.connect(self.open_gui_config_window)
        configure_logging()
