"""Colours and fonts for the main window and the windows it opens. Mixed into ``RudeGui``."""
from rudechat4.GUI.window_theme import apply_window_theme
from rudechat4.Util.fonts import css_family, mono_font


class ThemeMixin:
    """Colours and fonts for the main window and the windows it opens."""

    def set_gui_theme(self):  # Apply GUI theme settings
        # Set Chat Font
        chat_font = mono_font(self.chat_font_family, self.chat_font_size)
        self.chat_box.setFont(chat_font)

        # Apply Topic Label Theme
        self.topic_label.setStyleSheet(f"""
            color: {self.window_fg};
            background-color: {self.window_bg};
            font-family: {css_family(self.window_font_family)};
            font-size: {self.window_font_size}px;
        """)

        self.master.setStyleSheet(f"""
            color: {self.window_fg};
            background-color: {self.window_bg};
        """)

        # Apply Chat Box Theme
        self.chat_box.setStyleSheet(f"""
            color: {self.chat_fg};
            background-color: {self.chat_bg};
            font-family: {css_family(self.chat_font_family)};
            font-size: {self.chat_font_size}px;
        """)

        # Apply Input Field Theme
        self.text_field.setStyleSheet(f"""
            color: {self.entry_fg};
            background-color: {self.entry_bg};
            selection-background-color: {self.entry_selected_bg};
            font-family: {css_family(self.entry_font_family)};
            font-size: {self.entry_font_size}px;
        """)

        # Apply User List Theme
        self.user_selector_list.setStyleSheet(f"""
            color: {self.list_user_fg};
            background-color: {self.list_bg};
            font-family: {css_family(self.list_font_family)};
            font-size: {self.list_font_size}px;
        """)

        # Apply Server List Theme
        # self.server_selector_list.setStyleSheet(f"""
        #     color: {self.list_server_fg};
        #     background-color: {self.list_bg};
        #     font-family: {css_family(self.list_font_family)};
        #     font-size: {self.list_font_size}px;
        # """)

        # Apply Channel List Theme
        self.channel_selector_list.setStyleSheet(f"""
            color: {self.list_channel_fg};
            background-color: {self.list_bg};
            font-family: {css_family(self.list_font_family)};
            font-size: {self.list_font_size}px;
        """)

        # Apply Scrollbar Theme
        self.setStyleSheet(f"""
            QScrollBar:vertical {{
                border: none;
                background: {self.scrollbar_bg };
                width: 12px;
                margin: 0px 0px 0px 0px;
            }}

            QScrollBar::handle:vertical {{
                background: {self.scrollbar_bg };
                min-height: 20px;
                border-radius: 5px;
            }}

            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                background: none;
                border: none;
            }}

            QScrollBar:horizontal {{
                border: none;
                background: {self.scrollbar_bg };
                height: 12px;
                margin: 0px 0px 0px 0px;
            }}

            QScrollBar::handle:horizontal {{
                background: {self.scrollbar_bg };
                min-width: 20px;
                border-radius: 5px;
            }}

            QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
                background: none;
                border: none;
            }}

        """)

        # Apply Labels (User, Server, and Channel Sections)
        label_font = f"font-family: {css_family(self.window_font_family)}; font-size: {self.window_font_size}px;"
        self.user_selector_label.setStyleSheet(f"color: {self.window_fg}; background-color: {self.window_bg}; {label_font}")
        # self.server_selector_label.setStyleSheet(f"color: {self.window_fg}; background-color: {self.window_bg};")
        self.channel_selector_label.setStyleSheet(f"color: {self.window_fg}; background-color: {self.window_bg}; {label_font}")

        # Apply Message ID Label Theme
        self.id_label.setStyleSheet(f"color: {self.window_fg}; background-color: {self.window_bg}; {label_font}")

        # Apply Topic Label Theme. This replaces the style sheet set above, so the font is repeated here.
        self.topic_label.setStyleSheet(f"color: {self.window_fg}; background-color: {self.window_bg}; {label_font}")
        self.topic_label.set_link_color(self.url_color)

        # Apply Selection Colors
        # self.server_selector_list.setStyleSheet(self.server_selector_list.styleSheet() + f"selection-background-color: {self.list_channel_current_bg};")
        self.channel_selector_list.setStyleSheet(self.channel_selector_list.styleSheet() + f"selection-background-color: {self.list_channel_current_bg};")
        self.highlight_who_channels()
        self.apply_window_themes()

    # The separate windows that are kept: the DCC transfers window and the two settings windows.
    THEMED_WINDOWS = ("dcc_window", "server_settings_window", "gui_settings_window")

    def apply_window_themes(self):
        """Give the windows that exist the current colours and font. Called whenever the theme is applied."""
        for name in self.THEMED_WINDOWS:
            window = getattr(self, name, None)
            if window is not None:
                apply_window_theme(window, self)
