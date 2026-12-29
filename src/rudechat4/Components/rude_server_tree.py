#!/usr/bin/env python3
"""One tree of every server and its channels, in place of the server drop-down and the channel list.

The drop-down and the list stay, hidden, and go on doing the switching and highlighting. The tree shows what they
hold for the server on screen, and what each other client has noted for its own server. It looks again a few times
a second, so nothing that changes a channel or a highlight has to know about it.
"""
import logging

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QBrush, QColor
from PyQt6.QtWidgets import QAbstractItemView, QApplication, QMenu, QTreeWidget, QTreeWidgetItem

from rudechat4.Util.background import spawn

REFRESH_MS = 250
SERVER, CHANNEL = Qt.ItemDataRole.UserRole, Qt.ItemDataRole.UserRole + 1


def _name(brush_or_colour):
    """``#rrggbb`` of an item's colour, or None when it has none."""
    if isinstance(brush_or_colour, QBrush):
        if brush_or_colour.style() == Qt.BrushStyle.NoBrush:
            return None
        brush_or_colour = brush_or_colour.color()
    return brush_or_colour.name() if isinstance(brush_or_colour, QColor) else None


class RudeServerTree(QTreeWidget):
    def __init__(self, gui):
        super().__init__(gui)
        self.gui = gui
        self.collapsed = set()  # Names of the servers the user folded away
        self._shown = None      # What the tree was last built from
        self.setHeaderHidden(True)
        self.setIndentation(12)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)  # Colours mark the current channel
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self.show_context_menu)
        self.itemClicked.connect(lambda item, _column: self.open_item(item))
        self.itemCollapsed.connect(lambda item: self.fold(item, True))
        self.itemExpanded.connect(lambda item: self.fold(item, False))
        self.timer = QTimer(self)
        self.timer.setInterval(REFRESH_MS)
        self.timer.timeout.connect(self.refresh)

    def set_active(self, active):
        """Show the tree and keep it up to date, or hide it and stop looking."""
        self.setVisible(active)
        if active:
            self.refresh()
            self.timer.start()
        else:
            self.timer.stop()

    def snapshot(self):
        """``[(server, label, fg, bg, [(channel, fg, bg), ...]), ...]`` in the drop-down's order."""
        gui = self.gui
        box = gui.server_selector_box
        clients = getattr(gui, "clients", {})
        current = getattr(gui, "irc_client", None)
        servers = []
        for index in range(box.count()):
            label = box.itemText(index)
            server = label.split(" ")[0]
            client = clients.get(server)
            if client is None:
                continue
            if client is current:  # The list is already filled and coloured for this one
                entries = gui.channel_selector_list
                channels = [(item.text(), _name(item.foreground()), _name(item.background()))
                            for item in (entries.item(row) for row in range(entries.count()))]
            else:
                channels = self.other_channels(server, client)
            channels = channels + self.detached_channels(client, channels)
            if getattr(client, "znc_on_irc", None) is False:  # ZNC is up, but not connected to this network's IRC server
                label += " (ZNC: not on IRC)"
            servers.append((server, label, _name(box.itemData(index, Qt.ItemDataRole.ForegroundRole)),
                            _name(box.itemData(index, Qt.ItemDataRole.BackgroundRole)), channels))
        return servers

    def detached_channels(self, client, listed):
        """The channels a ZNC keeps for you but has detached, dimmed, so a click can attach them. A channel the
        list already shows, in any spelling, isn't added again."""
        detached = getattr(client, "detached_channels", None)
        if not detached:
            return []
        fold = getattr(client, "casefold", str.lower)
        shown = {fold(name) for name, _fg, _bg in listed}
        dim = _name(QColor(self.gui.list_channel_needwho_fg))
        return [(name, dim, None) for name in detached if fold(name) not in shown]

    def other_channels(self, server, client):
        """The channels of a server that is not on screen, ordered as the channel list orders them."""
        popped_out = self.gui.popped_out_channels.get(server, [])
        prefixes = "".join(client.chantypes)
        marks = client.highlighted_channels.get(server, {})
        names = sorted((name for name in client.joined_channels if name not in popped_out),
                       key=lambda name: len(name) - len(name.lstrip(prefixes)))
        return [(name, _name(QColor(self.gui.list_channel_fg)),
                 _name(QColor(marks[name]["bg"])) if marks.get(name) else None) for name in names]

    def refresh(self):
        try:
            self._refresh()
        except Exception as e:  # Raised from a timer it would close the program
            logging.error(f"Error showing the server tree: {e}")

    def _refresh(self):
        # Rebuilding deletes every row. Qt drops a click whose row went away between press and release,
        # so nothing changes while a button is down. The next look catches up.
        if QApplication.mouseButtons() != Qt.MouseButton.NoButton:
            return
        style = self.gui.channel_selector_list.styleSheet()
        if style != self.styleSheet():
            self.setStyleSheet(style)
        current = getattr(self.gui, "irc_client", None)
        here = (getattr(current, "server_name", None), getattr(current, "current_channel", None))
        state = (self.snapshot(), here, frozenset(self.collapsed))
        if state == self._shown:
            return
        moved = self._shown is None or self._shown[1] != here
        self._shown = state

        position = self.verticalScrollBar().value()
        self.blockSignals(True)  # Folding the items again below is not the user doing it
        self.clear()
        current_item = None
        for server, label, fg, bg, channels in state[0]:
            top = QTreeWidgetItem(self, [label])
            top.setData(0, SERVER, server)
            if server in self.collapsed:  # A mention inside a folded server still shows
                mention = getattr(self.gui.clients.get(server), "mention_note_color", None)
                if mention and _name(QColor(mention)) in (background for _n, _f, background in channels):
                    bg = _name(QColor(mention))
            self._colour(top, fg, bg)
            for channel, channel_fg, channel_bg in channels:
                client = self.gui.clients.get(server)
                detached = client is not None and self.is_detached(client, channel)
                item = QTreeWidgetItem(top, [f"{channel} (detached)" if detached else channel])
                item.setData(0, SERVER, server)
                item.setData(0, CHANNEL, channel)
                self._colour(item, channel_fg, channel_bg)
                if (server, channel) == here:
                    current_item = item
            top.setExpanded(server not in self.collapsed)
        self.blockSignals(False)
        if hasattr(self.gui, "update_channel_label"):
            self.gui.update_channel_label()  # A background server may have joined or left one
        self.verticalScrollBar().setValue(position)
        if moved and current_item is not None and current_item.parent().isExpanded():
            self.scrollToItem(current_item)

    @staticmethod
    def is_detached(client, channel):
        """True for a channel ZNC has detached and that isn't open here."""
        detached = getattr(client, "detached_channels", None)
        if not detached:
            return False
        fold = getattr(client, "casefold", str.lower)
        folded = fold(channel)
        return (any(fold(name) == folded for name in detached)
                and not any(fold(name) == folded for name in client.joined_channels))

    @staticmethod
    def _colour(item, foreground, background):
        if foreground:
            item.setForeground(0, QColor(foreground))
        if background:
            item.setBackground(0, QColor(background))

    def fold(self, item, folded):
        server = item.data(0, SERVER)
        if item.data(0, CHANNEL) is None and server:
            (self.collapsed.add if folded else self.collapsed.discard)(server)

    def open_item(self, item):
        """Show the server, and the channel if one was clicked."""
        server, channel = item.data(0, SERVER), item.data(0, CHANNEL)
        if channel is None or server != self.gui.irc_client.server_name:
            self.gui.find_and_select_server(server)
        client = self.gui.clients.get(server)
        if channel is not None and client is not None and self.is_detached(client, channel):
            spawn(client.cmd_attach(["attach", channel]), loop=client.loop)  # Joining a detached channel attaches it
        elif channel is not None and channel in self.gui.get_channel_selector_items():
            self.gui.force_click(channel)
        self.gui.text_field.setFocus()
        # After this click has been handled: rebuilding now would delete the item Qt is still using
        QTimer.singleShot(0, self.refresh)

    def show_context_menu(self, position):
        item = self.itemAt(position)
        if item is None or item.data(0, CHANNEL) is None:
            return
        server, channel = item.data(0, SERVER), item.data(0, CHANNEL)
        client = self.gui.clients.get(server)
        if client is None:
            return
        menu = QMenu(self)
        if self.is_detached(client, channel):
            attach = menu.addAction("Attach")
            if menu.exec(self.viewport().mapToGlobal(position)) is attach:
                spawn(client.cmd_attach(["attach", channel]), loop=client.loop)
                QTimer.singleShot(0, self.refresh)
            return
        if any(channel.startswith(prefix) for prefix in client.chantypes):
            remove = menu.addAction("Leave Channel")
        else:
            remove = menu.addAction("Close Info" if channel.startswith("!") else "Close DM")
        pop_out = menu.addAction("Pop Out")
        split = menu.addAction("Open Beside")
        chosen = menu.exec(self.viewport().mapToGlobal(position))
        if chosen not in (remove, pop_out, split):
            return
        # Both act on the server on screen, so show this one first. The item may be gone once that is done.
        if server != self.gui.irc_client.server_name:
            self.gui.find_and_select_server(server)
        if chosen == pop_out:
            self.gui.open_pop_out_window(channel)
        elif chosen == split:
            self.gui.open_split_pane(channel)
        elif remove.text() == "Leave Channel":
            spawn(client.leave_channel(channel, "Bye!"), loop=client.loop)
        else:
            client.close_dm(channel)
        QTimer.singleShot(0, self.refresh)
