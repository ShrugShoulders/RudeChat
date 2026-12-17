"""Colours and fonts for the main window and the windows it opens. Mixed into ``RudeGui``."""
import logging

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor

from rudechat4.GUI.window_theme import apply_window_theme
from rudechat4.Util.fonts import css_family, mono_font
from rudechat4.Util.rude_formatter import recolour_text

# The colours that are painted onto text and list entries, and so have to be repainted when they change.
PAINTED = ("chat_bg", "window_fg", "url_color", "main_nickname_color", "list_bg", "list_server_fg",
           "list_channel_current_bg", "list_channel_select_bg")


def users_label_style(gui, colour):
    """The users label in ``colour``, on the theme's background and in its font, like the labels beside it."""
    return (f"color: {colour}; background-color: {gui.window_bg}; "
            f"font-family: {css_family(gui.window_font_family)}; font-size: {gui.window_font_size}px;")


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

        # Apply Channel List Theme
        self.channel_selector_list.setStyleSheet(f"""
            color: {self.list_channel_fg};
            background-color: {self.list_bg};
            font-family: {css_family(self.list_font_family)};
            font-size: {self.list_font_size}px;
        """)

        # Apply Scrollbar Theme
        self.setStyleSheet(f"""
            QSplitter::handle {{
                background: transparent;
            }}

            QSplitter::handle:hover {{
                background: {self.scrollbar_bg};
            }}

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
        self.user_selector_label.setStyleSheet(users_label_style(self, self.window_fg))
        # self.server_selector_label.setStyleSheet(f"color: {self.window_fg}; background-color: {self.window_bg};")
        self.channel_selector_label.setStyleSheet(f"color: {self.window_fg}; background-color: {self.window_bg}; {label_font}")

        # Apply Message ID Label Theme
        self.id_label.setStyleSheet(f"color: {self.window_fg}; background-color: {self.window_bg}; {label_font}")

        # Apply Topic Label Theme. This replaces the style sheet set above, so the font is repeated here.
        self.topic_label.setStyleSheet(f"color: {self.window_fg}; background-color: {self.window_bg}; {label_font}")
        self.topic_label.set_link_color(self.url_color)

        # Apply Selection Colors
        selection = f"selection-background-color: {self.list_channel_current_bg};"
        if QColor(self.list_bg).lightnessF() > 0.5:  # The system draws selected text white, which a light bar hides
            selection += f" selection-color: {self.list_channel_fg};"
        self.channel_selector_list.setStyleSheet(self.channel_selector_list.styleSheet() + selection)
        self.highlight_who_channels()
        self.apply_window_themes()

    def repaint_for_theme(self):
        """Carry a change of colours over to what was already painted with the old ones. Call it after
        ``set_gui_theme``: once at start-up to note the colours, then whenever the settings are applied."""
        new = {name: getattr(self, name, None) for name in PAINTED}
        old, self.painted_colours = getattr(self, "painted_colours", None), new
        if old is None or old == new or None in old.values() or None in new.values():
            return
        try:
            recolour_text(self.chat_box, old, new)
            self.repaint_lists(old, new)
            for window, ui in list(getattr(self, "pop_out_windows", {}).values()):
                recolour_text(ui.display_text, old, new)
                ui.highlight_away_users()
        except Exception as e:  # A colour left behind must not stop the rest of the settings applying
            logging.error(f"Error repainting for the new colours: {e}")

    def repaint_lists(self, old, new):
        """Channel and server entries keep the background they were given, so swap old theme colours for new."""
        swaps = {QColor(old[name]).name(): QColor(new[name])
                 for name in ("list_bg", "list_channel_current_bg", "list_channel_select_bg")}
        channels = self.channel_selector_list
        for index in range(channels.count()):
            item = channels.item(index)
            brush = item.background()
            if brush.style() != Qt.BrushStyle.NoBrush and brush.color().name() in swaps:
                item.setBackground(swaps[brush.color().name()])

        for colours in getattr(self, "server_colors", {}).values():
            for key, names in (("bg", ("list_bg", "list_channel_current_bg")), ("fg", ("list_server_fg",))):
                for name in names:
                    if colours.get(key) == old[name]:
                        colours[key] = new[name]
                        break
        servers = self.server_selector_box
        for index, colours in getattr(self, "server_colors", {}).items():
            if 0 <= index < servers.count():
                servers.setItemData(index, QColor(colours.get("fg", new["list_server_fg"])),
                                    Qt.ItemDataRole.ForegroundRole)
                servers.setItemData(index, QColor(colours.get("bg", new["list_bg"])),
                                    Qt.ItemDataRole.BackgroundRole)

    # The separate windows that are kept: the DCC transfers window and the settings window.
    THEMED_WINDOWS = ("dcc_window", "settings_window")

    def apply_window_themes(self):
        """Give the windows that exist the current colours and font. Called whenever the theme is applied."""
        for name in self.THEMED_WINDOWS:
            window = getattr(self, name, None)
            if window is not None:
                apply_window_theme(window, self)
