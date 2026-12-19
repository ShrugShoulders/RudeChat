"""Colours and fonts for the main window and the windows it opens. Mixed into ``RudeGui``."""
import logging

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor

from rudechat4.GUI.window_theme import apply_window_theme
from rudechat4.Util.fonts import css_family, css_style, mono_font
from rudechat4.Util.rude_formatter import recolour_text
from rudechat4.Util.themes import text_on

# The colours that are painted onto text and list entries, and so have to be repainted when they change.
PAINTED = ("chat_bg", "window_fg", "url_color", "main_nickname_color", "list_bg", "list_server_fg",
           "list_channel_current_bg", "list_channel_select_bg")


def users_label_style(gui, colour):
    """The users label in ``colour``, on the theme's background and in its font, like the labels beside it."""
    return (f"color: {colour}; background-color: {gui.window_bg}; "
            f"font-family: {css_family(gui.window_font_family)}; font-size: {gui.window_font_size}px; "
            f"{css_style(getattr(gui, 'window_font_style', ''))}".rstrip())


def text_style(fg, bg, family, size, style=""):
    return (f"color: {fg}; background-color: {bg}; font-family: {css_family(family)}; font-size: {size}px; "
            f"{css_style(style)}").rstrip()


def entry_style(fg, bg, selection, family, size, style=""):
    selected = f"selection-background-color: {selection}; "
    if QColor(str(selection)).isValid():  # The system's own colour for selected text can vanish on the theme's bar
        selected += f"selection-color: {text_on(selection, fg)}; "
    return (f"color: {fg}; background-color: {bg}; {selected}"
            f"font-family: {css_family(family)}; font-size: {size}px; {css_style(style)}").rstrip()


def selection_style(list_bg, current_bg, channel_fg):
    """What a selected channel looks like."""
    selection = f"selection-background-color: {current_bg};"
    if QColor(list_bg).lightnessF() > 0.5:  # The system draws selected text white, which a light bar hides
        selection += f" selection-color: {channel_fg};"
    return selection


def scrollbar_style(colour):
    return f"""
            QSplitter::handle {{
                background: transparent;
            }}

            QSplitter::handle:hover {{
                background: {colour};
            }}

            QScrollBar:vertical {{
                border: none;
                background: {colour};
                width: 12px;
                margin: 0px 0px 0px 0px;
            }}

            QScrollBar::handle:vertical {{
                background: {colour};
                min-height: 20px;
                border-radius: 5px;
            }}

            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                background: none;
                border: none;
            }}

            QScrollBar:horizontal {{
                border: none;
                background: {colour};
                height: 12px;
                margin: 0px 0px 0px 0px;
            }}

            QScrollBar::handle:horizontal {{
                background: {colour};
                min-width: 20px;
                border-radius: 5px;
            }}

            QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
                background: none;
                border: none;
            }}

        """


class ThemeMixin:
    """Colours and fonts for the main window and the windows it opens."""

    def set_gui_theme(self):  # Apply GUI theme settings
        # Set Chat Font
        chat_font = mono_font(self.chat_font_family, self.chat_font_size, self.chat_font_style)
        self.chat_box.setFont(chat_font)

        # Apply Topic Label Theme
        self.topic_label.setStyleSheet(f"""
            color: {self.window_fg};
            background-color: {self.window_bg};
            font-family: {css_family(self.window_font_family)};
            font-size: {self.window_font_size}px;
            {css_style(self.window_font_style)}
        """)

        self.master.setStyleSheet(f"""
            color: {self.window_fg};
            background-color: {self.window_bg};
        """)

        # Apply Chat Box Theme
        self.chat_box.setStyleSheet(text_style(self.chat_fg, self.chat_bg, self.chat_font_family,
                                               self.chat_font_size, self.chat_font_style))

        # Apply Input Field Theme
        self.text_field.setStyleSheet(entry_style(self.entry_fg, self.entry_bg, self.entry_selected_bg,
                                                  self.entry_font_family, self.entry_font_size,
                                                  self.entry_font_style))

        # Apply User List Theme
        self.user_selector_list.setStyleSheet(text_style(self.list_user_fg, self.list_bg, self.list_font_family,
                                                         self.list_font_size, self.list_font_style))

        # Apply Channel List Theme
        self.channel_selector_list.setStyleSheet(text_style(self.list_channel_fg, self.list_bg,
                                                            self.list_font_family, self.list_font_size,
                                                            self.list_font_style))

        # Apply Scrollbar Theme
        self.setStyleSheet(scrollbar_style(self.scrollbar_bg))

        # Apply Labels (User, Server, and Channel Sections)
        label_font = (f"font-family: {css_family(self.window_font_family)}; font-size: {self.window_font_size}px; "
                      f"{css_style(self.window_font_style)}")
        self.user_selector_label.setStyleSheet(users_label_style(self, self.window_fg))
        # self.server_selector_label.setStyleSheet(f"color: {self.window_fg}; background-color: {self.window_bg};")
        self.channel_selector_label.setStyleSheet(f"color: {self.window_fg}; background-color: {self.window_bg}; {label_font}")

        # Apply Message ID Label Theme
        self.id_label.setStyleSheet(f"color: {self.window_fg}; background-color: {self.window_bg}; {label_font}")
        status_label = getattr(self, "status_label", None)
        if status_label is not None:
            status_label.setStyleSheet(f"color: {self.window_fg}; background-color: {self.window_bg}; font-style: italic; {label_font}")

        # Apply Topic Label Theme. This replaces the style sheet set above, so the font is repeated here.
        self.topic_label.setStyleSheet(f"color: {self.window_fg}; background-color: {self.window_bg}; {label_font}")
        self.topic_label.set_link_color(self.url_color)

        # Apply Selection Colors
        self.channel_selector_list.setStyleSheet(
            self.channel_selector_list.styleSheet()
            + selection_style(self.list_bg, self.list_channel_current_bg, self.list_channel_fg))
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

    # The separate windows that are kept: the DCC transfers window, the settings window and the User Info window.
    # The nickname editor and the channel list editor are short-lived and read the saved settings when they open.
    THEMED_WINDOWS = ("dcc_window", "settings_window", "user_info_window")

    def apply_window_themes(self):
        """Give the windows that exist the current colours and font. Called whenever the theme is applied."""
        for name in self.THEMED_WINDOWS:
            window = getattr(self, name, None)
            if window is not None:
                apply_window_theme(window, self)
