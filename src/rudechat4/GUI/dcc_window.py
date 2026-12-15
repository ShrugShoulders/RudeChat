#!/usr/bin/env python3
"""The DCC transfers window: every offer, download, upload and chat of every server in one table."""
import asyncio
import logging
import os

from PyQt6.QtCore import QUrl
from PyQt6.QtGui import QDesktopServices

from rudechat4.shared_imports import *
from rudechat4.Util import dcc
from rudechat4.Util.dcc import DccError

# State words a person understands
STATE_TEXT = {"offered": "Waiting for you", "resuming": "Resuming", "waiting": "Waiting for them", "connecting": "Connecting",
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
        self.decline_button = QPushButton("Decline")
        self.cancel_button = QPushButton("Cancel")
        self.clear_button = QPushButton("Clear Finished")
        self.folder_button = QPushButton("Open Downloads Folder")
        for button in (self.accept_button, self.decline_button, self.cancel_button, self.clear_button, self.folder_button):
            buttons.addWidget(button)
        layout.addLayout(buttons)
        self.note = QLabel("")
        layout.addWidget(self.note)

        self.accept_button.clicked.connect(self.accept_selected)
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
        waiting = sum(1 for _, t in self.rows if t.state == "offered")
        self.note.setText(f"{waiting} offer(s) waiting for you." if waiting else "")

    # ---- buttons ----

    def tell(self, client, text):
        client.show_text(text + "\n")
        self.note.setText(text)

    def accept_selected(self):
        picked = self.selected()
        if picked:
            client, transfer = picked
            self.run(client, client.dcc.accept(transfer.id))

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
                self.tell(client, f"DCC: {e}")
            except Exception:
                logging.exception("DCC action failed")

        client.loop.create_task(guarded())
