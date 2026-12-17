#!/usr/bin/env python3
"""The built-in window layouts, and the user's own.

A layout is the set of choices in the Layout group of the settings window. Divider positions are not part of it.
The user's own are files in the ``layouts`` folder of the config folder.
"""
from rudechat4.Util.preset_files import PresetStore

CHOICES = {"side_pane": ("right", "left", "split", "hidden"), "top_list": ("users", "channels"),
           "channel_list": ("side", "above", "below", "tree")}
SWITCHES = ("show_topic", "show_nick_label", "show_menu_bar")


def _layout(side_pane="right", top_list="users", channel_list="side", show_topic=True, show_nick_label=True,
            show_menu_bar=True):
    values = {"side_pane": side_pane, "top_list": top_list, "channel_list": channel_list, "show_topic": show_topic,
              "show_nick_label": show_nick_label, "show_menu_bar": show_menu_bar}
    return {("Layout", option): str(value) for option, value in values.items()}


# The first one is what gui_config.ini ships with.
LAYOUTS = {
    "Classic": _layout(),
    "Split": _layout(side_pane="split"),
    "Tabs": _layout(channel_list="above"),
    "Tree": _layout(side_pane="split", channel_list="tree"),
    "Minimal": _layout(side_pane="hidden", channel_list="above", show_topic=False, show_nick_label=False),
}


def _read(data):
    layout = dict(LAYOUTS["Classic"])  # What a file leaves out keeps its default
    found = 0
    for option, value in data.items():
        if option in CHOICES:
            if value not in CHOICES[option]:
                raise ValueError(f"{option} can't be {value!r}")
        elif option in SWITCHES:
            if not isinstance(value, bool):
                raise ValueError(f"{option} must be true or false")
        else:
            continue
        layout["Layout", option] = str(value)
        found += 1
    if not found:
        raise ValueError("it has no settings RudeChat uses")
    return layout


def _write(layout):
    return {option: value.lower() == "true" if option in SWITCHES else value
            for (_section, option), value in layout.items()}


LAYOUT_STORE = PresetStore("layout", "layouts", "layout", LAYOUTS, _read, _write)


def same(first, second):
    return str(first).strip().lower() == str(second).strip().lower()
