#!/usr/bin/env python3
"""The DCC transfers window: every offer, download, upload and chat of every server in one table."""
import logging
import os

from PyQt6.QtCore import QTimer, QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QAbstractItemView, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from rudechat4.GUI.window_theme import apply_window_theme
from rudechat4.Util import dcc
from rudechat4.Util.dcc import DccError

# State words a person understands
STATE_TEXT = {"offered": "Waiting for you", "queued": "Queued", "resuming": "Resuming", "waiting": "Waiting for them", "connecting": "Connecting",
              "active": "Active", "done": "Done", "failed": "Failed", "rejected": "Declined", "cancelled": "Cancelled",
              "expired": "Expired"}
KIND_TEXT = {"receive": "Download", "send": "Upload", "chat": "Chat"}


class DccWindow(QWidget):
    """A window that lists transfers and has buttons to answer them. It refreshes itself while it is shown."""
    COLUMNS = ("#", "Server", "Nick", "Type", "File", "Size", "Progress", "Speed", "Status")

    def __init__(self, gui):
        super().__init__()
        self.gui = gui
        self.setWindowTitle("DCC Transfers")
        self.resize(940, 360)
        apply_window_theme(self, gui)   # The configured colours, not the system's. RudeGui.apply_window_themes keeps it current.
        layout = QVBoxLayout(self)

        self.table = QTableWidget(0, len(self.COLUMNS), self)
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table)

        buttons = QHBoxLayout()
        self.accept_button = QPushButton("Accept")
        self.accept_all_button = QPushButton("Accept All")
        self.auto_button = QPushButton("Auto-Accept From Nick")
        self.decline_button = QPushButton("Decline")
        self.cancel_button = QPushButton("Cancel")
        self.clear_button = QPushButton("Clear Finished")
        self.folder_button = QPushButton("Open Downloads Folder")
        self.accept_all_button.setToolTip("Accept every file offer waiting for you, from every server. Chat invitations are not included.")
        self.auto_button.setToolTip("Accept every file the selected user offers, now and until you quit.")
        for button in (self.accept_button, self.accept_all_button, self.auto_button, self.decline_button,
                       self.cancel_button, self.clear_button, self.folder_button):
            buttons.addWidget(button)
        layout.addLayout(buttons)
        self.note = QLabel("")
        layout.addWidget(self.note)

        self.accept_button.clicked.connect(self.accept_selected)
        self.accept_all_button.clicked.connect(self.accept_all)
        self.auto_button.clicked.connect(self.toggle_auto)
        self.decline_button.clicked.connect(self.decline_selected)
        self.cancel_button.clicked.connect(self.cancel_selected)
        self.clear_button.clicked.connect(self.clear_finished)
        self.folder_button.clicked.connect(self.open_folder)
        self.table.itemSelectionChanged.connect(self.update_buttons)

        self.timer = QTimer(self)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self.refresh)
        self.rows = []

    # ---- showing ----

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()
        self.timer.start()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def all_transfers(self):
        """(client, transfer) for every server, oldest server first."""
        pairs = []
        for client in list(self.gui.clients.values()):
            manager = getattr(client, "dcc", None)
            if manager is not None:
                pairs.extend((client, transfer) for transfer in manager.list())
        return pairs

    def refresh(self):
        selected = self.selected()
        key = (id(selected[0]), selected[1].id) if selected else None
        self.rows = self.all_transfers()
        self.table.setRowCount(len(self.rows))
        for row, (client, t) in enumerate(self.rows):
            size = dcc.format_size(t.size) if t.size else ("" if t.kind == "chat" else "?")
            progress = f"{t.percent}%" if t.size and t.kind != "chat" else (dcc.format_size(t.position) if t.kind != "chat" else "")
            speed = f"{dcc.format_size(t.speed)}/s" if t.state == "active" and t.kind != "chat" and t.speed else ""
            state = STATE_TEXT.get(t.state, t.state) + (f": {t.note}" if t.note and not t.live else "")
            values = (str(t.id), client.server_name or "", t.nick, KIND_TEXT.get(t.kind, t.kind),
                      t.filename or ("DCC chat" if t.kind == "chat" else ""), size, progress, speed, state)
            for column, text in enumerate(values):
                item = self.table.item(row, column)
                if item is None:
                    item = QTableWidgetItem(text)
                    self.table.setItem(row, column, item)
                elif item.text() != text:
                    item.setText(text)
            if key == (id(client), t.id):
                self.table.selectRow(row)
        self.update_buttons()

    def selected(self):
        row = self.table.currentRow()
        if 0 <= row < len(self.rows):
            return self.rows[row]
        return None

    def update_buttons(self):
        picked = self.selected()
        transfer = picked[1] if picked else None
        self.accept_button.setEnabled(bool(transfer and transfer.state == "offered"))
        self.decline_button.setEnabled(bool(transfer and transfer.state == "offered"))
        self.cancel_button.setEnabled(bool(transfer and transfer.live and transfer.state != "offered"))
        self.clear_button.setEnabled(any(not t.live for _, t in self.rows))
        self.accept_all_button.setEnabled(bool(self.file_offers()))
        trusted = bool(picked and picked[0].dcc.is_trusted(picked[1].nick))
        self.auto_button.setEnabled(bool(transfer and transfer.nick and transfer.kind != "chat"))
        self.auto_button.setText(f"Stop Auto-Accepting {transfer.nick}" if trusted else
                                 (f"Auto-Accept From {transfer.nick}" if transfer and transfer.kind != "chat" else "Auto-Accept From Nick"))
        waiting = sum(1 for _, t in self.rows if t.state == "offered")
        queued = sum(1 for _, t in self.rows if t.state == "queued")
        parts = ([f"{waiting} offer(s) waiting for you."] if waiting else []) + \
                ([f"{queued} queued for a free slot."] if queued else [])
        self.note.setText(" ".join(parts))

    # ---- buttons ----

    def tell(self, client, text):
        client.show_text(text + "\n")
        self.note.setText(text)

    def accept_selected(self):
        picked = self.selected()
        if picked:
            client, transfer = picked
            self.run(client, client.dcc.accept(transfer.id))

    def file_offers(self):
        """(client, transfer) for every file offer waiting for an answer."""
        return [(c, t) for c, t in self.rows if t.state == "offered" and t.kind == "receive"]

    def accept_all(self):
        """After one question that names who is offering what, accept every waiting file offer."""
        offers = self.file_offers()
        if not offers:
            return
        by_sender = {}
        for client, transfer in offers:
            entry = by_sender.setdefault((client.server_name or "", transfer.nick), [0, 0])
            entry[0] += 1
            entry[1] += transfer.size
        total = sum(t.size for _, t in offers)
        lines = [f"  {nick} on {server}: {count} file{'s' if count != 1 else ''}"
                 + (f" ({dcc.format_size(size)})" if size else "") for (server, nick), (count, size) in sorted(by_sender.items())]
        limits = [c.dcc.settings.max_transfers for c, _ in offers]
        limit = 0 if 0 in limits else min(limits)   # 0 is no limit
        answer = QMessageBox.question(
            self, "Accept All",
            f"Accept {len(offers)} file{'s' if len(offers) != 1 else ''}"
            + (f" ({dcc.format_size(total)})" if total else "") + " from:\n\n" + "\n".join(lines[:12])
            + (f"\n  and {len(lines) - 12} more" if len(lines) > 12 else "")
            + (f"\n\nUp to {limit} download at once; the rest wait their turn." if limit else "\n\nThey all start at once."),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        clients = {id(c): c for c, _ in offers}
        for key, client in clients.items():
            # Only what the question listed. An offer that arrived while it was open waits for its own answer.
            listed = {transfer.id for c, transfer in offers if id(c) == key}
            self.run(client, self.accept_everything(client, listed))
        self.note.setText(f"Accepted {len(offers)} file{'s' if len(offers) != 1 else ''}.")

    @staticmethod
    async def accept_everything(client, listed):
        taken = client.dcc.accept_all(only=listed)
        client.show_text(client.dcc_accepted_text(taken))

    def toggle_auto(self):
        picked = self.selected()
        if not picked or picked[1].kind == "chat" or not picked[1].nick:
            return
        client, transfer = picked
        nick = transfer.nick
        if client.dcc.is_trusted(nick):
            client.dcc.untrust(nick)
            self.tell(client, f"No longer accepting files from {nick} automatically.")
            self.refresh()
            return
        answer = QMessageBox.question(
            self, "Auto-Accept",
            f"Accept every file {nick} offers on {client.server_name or 'this server'}, without asking, until you quit RudeChat?\n\n"
            "The usual limits still apply: file size, addresses, the ignore list and the number of downloads at once.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.run(client, self.trust_nick(client, nick))

    @staticmethod
    async def trust_nick(client, nick):
        taken = client.dcc.trust(nick)
        extra = " " + client.dcc_accepted_text(taken).strip() if taken else ""
        client.show_text(f"Every file {nick} offers will be accepted automatically until you quit.{extra}\n")

    def decline_selected(self):
        picked = self.selected()
        if picked:
            client, transfer = picked
            try:
                client.dcc.reject(transfer.id)
            except DccError as e:
                self.tell(client, f"DCC: {e}")
            self.refresh()

    def cancel_selected(self):
        picked = self.selected()
        if picked:
            client, transfer = picked
            try:
                client.dcc.cancel(transfer.id)
            except DccError as e:
                self.tell(client, f"DCC: {e}")
            self.refresh()

    def clear_finished(self):
        for client in list(self.gui.clients.values()):
            if getattr(client, "dcc", None) is not None:
                client.dcc.clear_finished()
        self.refresh()

    def open_folder(self):
        client = self.gui.irc_client
        folder = client.dcc.settings.folder() if client is not None and client.dcc is not None else dcc.DccSettings().folder()
        os.makedirs(folder, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    def run(self, client, coroutine):
        """Run a coroutine on the client's loop and show a DccError it raises."""
        async def guarded():
            try:
                await coroutine
            except DccError as e:
                logging.getLogger("rudechat4.dcc").info("DCC [%s] window action refused: %s", client.server_name, e)
                self.tell(client, f"DCC: {e}")
            except Exception:
                logging.getLogger("rudechat4.dcc").exception("DCC action failed")

        client.loop.create_task(guarded())
