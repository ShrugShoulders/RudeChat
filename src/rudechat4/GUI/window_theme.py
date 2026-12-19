#!/usr/bin/env python3
"""Colours and fonts from ``gui_config.ini`` for the windows that are not the main window.

The main window is styled piece by piece in ``RudeGui.set_gui_theme``. A separate window (the DCC transfers window, the
settings windows) has no parent to inherit from, so it would draw with the operating system's theme: light on a dark
configuration, or the other way round. ``apply_window_theme`` gives such a window the configured colours for every kind
of control, whatever those colours are. The colours are read from the ``RudeGui`` each time, so a changed setting
reaches the window the next time ``RudeGui.apply_window_themes`` runs.

The colours that ``RudeGui`` holds were checked when the file was read, so they are always valid. A ``gui`` that lacks one
(a test double) gets the default from ``gui_config.ini``.
"""
import os
import types

from PyQt6.QtGui import QColor, QPalette

from rudechat4.Util import config_store
from rudechat4.Util.config_values import checked_color, checked_font_size, checked_font_style
from rudechat4.Util.fonts import css_family, css_style
from rudechat4.global_variables import G_SOURCE_DIR

# attribute on RudeGui -> its default in DefaultConfig/gui_config.ini
DEFAULTS = {
    "window_bg": "#1b1e20", "window_fg": "#C0FFEE", "window_font_family": "Hack", "window_font_size": 12,
    "window_font_style": "",
    "entry_bg": "#2a2e32", "entry_fg": "#C0FFEE", "list_bg": "#1b1e20", "list_channel_fg": "#C0FFEE",
    "list_channel_current_bg": "#2986cc", "scrollbar_bg": "#2a2e32", "url_color": "#3d85c6",
}


# Where each one lives in gui_config.ini, for a window shown before the main window exists (first run).
SECTIONS = {
    "window_bg": "Chat", "window_fg": "Chat", "window_font_family": "Chat", "window_font_size": "Chat",
    "window_font_style": "Chat",
    "entry_bg": "Entry", "entry_fg": "Entry", "list_bg": "Lists", "list_channel_fg": "Lists",
    "list_channel_current_bg": "Lists", "scrollbar_bg": "Utility", "url_color": "Utility",
}


def theme_from_settings():
    """The same values as a ``RudeGui`` holds, read straight from the settings (defaults for what is missing or bad)."""
    config = config_store.read_app_settings()
    values = {}
    for name, default in DEFAULTS.items():
        raw = config.get(SECTIONS[name], name, fallback=str(default)).strip() or str(default)
        if name == "window_font_size":
            raw = checked_font_size(raw, default, name)
        elif name == "window_font_style":
            raw = checked_font_style(raw, name)
        elif name != "window_font_family":
            raw = checked_color(raw, default, name)
        values[name] = raw
    return types.SimpleNamespace(**values)


def theme_values(gui):
    """The colours and font the windows use, from ``gui`` or the defaults."""
    values = {}
    for name, default in DEFAULTS.items():
        value = getattr(gui, name, None)
        values[name] = default if value in (None, "") else value
    for name in ("window_bg", "window_fg", "entry_bg", "entry_fg", "list_bg", "list_channel_fg",
                 "list_channel_current_bg", "scrollbar_bg", "url_color"):
        if not QColor(str(values[name])).isValid():   # Only a double that skipped the checks can get here
            values[name] = DEFAULTS[name]
    return values


def mix(first, second, amount):
    """``first`` moved ``amount`` (0 to 1) of the way toward ``second``, as ``#rrggbb``."""
    a, b = QColor(str(first)), QColor(str(second))
    channels = [round(x + (y - x) * amount) for x, y in ((a.red(), b.red()), (a.green(), b.green()), (a.blue(), b.blue()))]
    return "#%02x%02x%02x" % tuple(channels)


def readable_on(background):
    """Black or white, whichever reads better on ``background`` (for text on a selection)."""
    c = QColor(str(background))
    return "#000000" if (0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()) > 140 else "#ffffff"


def check_mark(selection):
    """Path of the tick image that reads on ``selection``: black on a light fill, white on a dark one (as a style sheet url)."""
    name = "check_dark.png" if readable_on(selection) == "#000000" else "check_light.png"
    return os.path.join(G_SOURCE_DIR, "Resources", "Icons", name).replace("\\", "/")


def window_palette(gui):
    """A ``QPalette`` with the configured colours, for the controls a style sheet doesn't reach (check marks, arrows)."""
    v = theme_values(gui)
    selection = v["list_channel_current_bg"]
    dim = mix(v["window_fg"], v["window_bg"], 0.55)
    palette = QPalette()
    roles = {
        QPalette.ColorRole.Window: v["window_bg"], QPalette.ColorRole.WindowText: v["window_fg"],
        QPalette.ColorRole.Base: v["list_bg"], QPalette.ColorRole.AlternateBase: mix(v["list_bg"], v["entry_bg"], 0.5),
        QPalette.ColorRole.Text: v["list_channel_fg"], QPalette.ColorRole.Button: v["entry_bg"],
        QPalette.ColorRole.ButtonText: v["entry_fg"], QPalette.ColorRole.Highlight: selection,
        QPalette.ColorRole.HighlightedText: readable_on(selection), QPalette.ColorRole.ToolTipBase: v["entry_bg"],
        QPalette.ColorRole.ToolTipText: v["entry_fg"], QPalette.ColorRole.PlaceholderText: dim,
        QPalette.ColorRole.Link: v["url_color"], QPalette.ColorRole.BrightText: v["window_fg"],
    }
    for role, color in roles.items():
        palette.setColor(role, QColor(color))
    for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(dim))
    return palette


def window_stylesheet(gui):
    """The style sheet for a separate window: every common control in the configured colours and font."""
    v = theme_values(gui)
    border = mix(v["window_bg"], v["window_fg"], 0.3)
    selection = v["list_channel_current_bg"]
    selected_text = readable_on(selection)
    dim = mix(v["window_fg"], v["window_bg"], 0.55)
    field_dim = mix(v["entry_fg"], v["entry_bg"], 0.55)
    handle = mix(v["scrollbar_bg"], v["window_fg"], 0.4)
    box = mix(v["window_bg"], v["window_fg"], 0.55)   # The outline of a check box: the style's own is nearly invisible on a dark window
    tick = check_mark(selection)
    font = (f"font-family: {css_family(v['window_font_family'])}; font-size: {v['window_font_size']}px; "
            f"{css_style(v['window_font_style'])}")
    return f"""
        QWidget {{ color: {v['window_fg']}; background-color: {v['window_bg']}; {font} }}
        QLabel, QCheckBox, QRadioButton, QGroupBox {{ background-color: transparent; }}
        QLabel:disabled, QCheckBox:disabled, QRadioButton:disabled {{ color: {dim}; }}
        QCheckBox::indicator, QRadioButton::indicator {{
            width: 14px; height: 14px; border: 1px solid {box}; background-color: {v['entry_bg']};
        }}
        QCheckBox::indicator {{ border-radius: 3px; }}
        QRadioButton::indicator {{ border-radius: 8px; }}
        QCheckBox::indicator:hover, QRadioButton::indicator:hover {{ border-color: {selection}; }}
        QCheckBox::indicator:checked, QRadioButton::indicator:checked {{ background-color: {selection}; border-color: {selection}; }}
        QCheckBox::indicator:checked {{ image: url("{tick}"); }}
        QCheckBox::indicator:disabled, QRadioButton::indicator:disabled {{ border-color: {mix(box, v['window_bg'], 0.5)}; background-color: {v['window_bg']}; }}
        QCheckBox::indicator:checked:disabled, QRadioButton::indicator:checked:disabled {{ background-color: {mix(selection, v['window_bg'], 0.55)}; }}
        QScrollArea {{ border: none; }}
        QGroupBox {{ border: 1px solid {border}; border-radius: 3px; margin-top: 8px; padding-top: 6px; }}
        QLineEdit, QPlainTextEdit, QTextEdit, QAbstractSpinBox, QComboBox {{
            color: {v['entry_fg']}; background-color: {v['entry_bg']}; border: 1px solid {border};
            border-radius: 3px; padding: 2px 4px;
            selection-background-color: {selection}; selection-color: {selected_text};
        }}
        QLineEdit:disabled, QPlainTextEdit:disabled, QTextEdit:disabled, QAbstractSpinBox:disabled, QComboBox:disabled {{
            color: {field_dim}; border-color: {mix(border, v['window_bg'], 0.5)};
        }}
        QComboBox QAbstractItemView {{
            color: {v['entry_fg']}; background-color: {v['entry_bg']}; border: 1px solid {border};
            selection-background-color: {selection}; selection-color: {selected_text};
        }}
        QPushButton, QToolButton {{
            color: {v['entry_fg']}; background-color: {v['entry_bg']}; border: 1px solid {border};
            border-radius: 3px; padding: 4px 12px;
        }}
        QPushButton:hover, QToolButton:hover {{ border-color: {selection}; }}
        QPushButton:pressed, QToolButton:pressed {{ background-color: {mix(v['entry_bg'], v['window_fg'], 0.15)}; }}
        QPushButton:disabled, QToolButton:disabled {{ color: {field_dim}; border-color: {mix(border, v['window_bg'], 0.5)}; }}
        QTableView, QTreeView, QListView, QAbstractItemView {{
            color: {v['list_channel_fg']}; background-color: {v['list_bg']}; gridline-color: {border};
            alternate-background-color: {mix(v['list_bg'], v['entry_bg'], 0.5)}; border: 1px solid {border};
            selection-background-color: {selection}; selection-color: {selected_text};
        }}
        QHeaderView::section {{
            color: {v['window_fg']}; background-color: {v['entry_bg']}; border: none;
            border-right: 1px solid {border}; border-bottom: 1px solid {border}; padding: 3px 6px;
        }}
        QTableCornerButton::section {{ background-color: {v['entry_bg']}; border: none; }}
        QScrollBar:vertical {{ border: none; background: {v['scrollbar_bg']}; width: 12px; margin: 0; }}
        QScrollBar:horizontal {{ border: none; background: {v['scrollbar_bg']}; height: 12px; margin: 0; }}
        QScrollBar::handle:vertical {{ background: {handle}; min-height: 20px; border-radius: 5px; }}
        QScrollBar::handle:horizontal {{ background: {handle}; min-width: 20px; border-radius: 5px; }}
        QScrollBar::add-line, QScrollBar::sub-line {{ background: none; border: none; }}
        QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
        QToolTip {{ color: {v['entry_fg']}; background-color: {v['entry_bg']}; border: 1px solid {border}; padding: 2px; }}
    """


def apply_window_theme(widget, gui):
    """Style ``widget`` and everything in it (and the dialogs it opens) with the configured colours. Safe to repeat."""
    try:
        sheet = window_stylesheet(gui)
        if widget.property("rude_theme_sheet") == sheet:
            return False   # Nothing changed, so don't make Qt restyle every control
        widget.setPalette(window_palette(gui))
        widget.setStyleSheet(sheet)
        widget.setProperty("rude_theme_sheet", sheet)
        return True
    except RuntimeError:
        return False   # The window was deleted
