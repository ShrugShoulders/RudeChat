#!/usr/bin/env python3
"""The main chat view: a text browser that opens clicked links in the system browser."""
import webbrowser
from contextlib import contextmanager

from PyQt6.QtCore import QPoint, Qt, pyqtSignal
from PyQt6.QtGui import QKeyEvent, QMouseEvent, QTextCursor
from PyQt6.QtWidgets import QTextBrowser

from rudechat4.Util.rude_formatter import JOIN_PREFIX, openable_url

class RudeTextBrowser(QTextBrowser):
    """Read-only chat display.

        Link navigation is turned off inside the widget. A left click on a link
        is handed to ``webbrowser.open`` instead, and only the left mouse button
        is passed on for double clicks and releases. A left click that is not on a
        link and selects nothing emits ``plainClicked``, so the window can put the
        cursor back in the message box.
    """
    channelClicked = pyqtSignal(str)  # A channel name in the text was clicked. The text is the channel.
    plainClicked = pyqtSignal()  # A left click that was not on a link and left no text selected.

    MAX_LINES = 1000  # The oldest lines leave the view past this, so a chat left open can't use ever more memory

    def __init__(self, parent=None):
        """Disable Qt's own link opening."""
        super().__init__(parent)
        self.setOpenLinks(False)
        # Every line ends in a newline, so the last block is always an empty one and doesn't count.
        self.document().setMaximumBlockCount(self.MAX_LINES + 1)
        self._plain_press = False  # The left button went down somewhere other than a link

    @contextmanager
    def keeping_place(self):
        """Add text inside this. The text on screen stays put when the line cap drops lines above it.

            The scroll position is only moved by what was dropped, so a caller's own test of whether the
            view is at the bottom gives the same answer as it would with no cap.
        """
        anchor = self.cursorForPosition(QPoint(0, 0))  # Qt moves a cursor along with its text
        anchor.setKeepPositionOnInsert(True)  # In an empty view it sits where the new text goes
        top = self.cursorRect(anchor).top()
        yield
        bar = self.verticalScrollBar()
        bar.setValue(bar.value() + self.cursorRect(anchor).top() - top)

    def resizeEvent(self, event):
        """A view that was at the bottom stays there when the text wraps again at a new size."""
        bar = self.verticalScrollBar()
        follow = bar.value() >= bar.maximum() - 20  # The same margin that decides whether a new line scrolls
        super().resizeEvent(event)
        if follow:
            # A long document is laid out in pieces. Asking where the last line is lays out the rest, so the
            # scroll bar's maximum is the real bottom.
            self.document().documentLayout().blockBoundingRect(self.document().lastBlock())
            bar.setValue(bar.maximum())

    def get_anchor_at(self, pos):
        """Return the link URL under a point.

            Only text drawn as a link counts. The space to the right of a line, or between lines, does
            not, even though Qt's cursor lookup would map it to the nearest character.

            Args:
                pos: Position in widget coordinates.

            Returns:
                The href string, or None if the point isn't on a link.
        """
        return self.anchorAt(pos) or None

    def is_anchor_at(self, pos):
        """Return True if the point is directly over a link."""
        return self.get_anchor_at(pos) is not None

    def reset_cursor_position(self):
        """Reset the cursor to the bottom-right position."""
        cursor = self.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.movePosition(QTextCursor.MoveOperation.StartOfBlock)
        self.setTextCursor(cursor)

    def copy(self):
        """Copy the selection, then move the cursor back to the end of the last block."""
        super().copy()
        self.reset_cursor_position()

    def contextMenuEvent(self, event):
        """Show the standard context menu and reset the cursor after Copy."""
        menu = self.createStandardContextMenu()
        copy_action = menu.actions()[0] if menu.actions() else None
        if copy_action:
            copy_action.triggered.connect(self.reset_cursor_position)
        hook = getattr(self, "menu_hook", None)
        if hook is not None:
            hook(menu, self.cursorForPosition(event.pos()).block().text())   # Reply and react, for the line clicked
        menu.exec(event.globalPos())

    def keyPressEvent(self, event: QKeyEvent):
        """Pass key presses to the base class unchanged."""
        super().keyPressEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent):
        """Handle double clicks from the left button only."""
        if event.button() == Qt.MouseButton.LeftButton:
            super().mouseDoubleClickEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent):
        """Handle mouse releases from the left button only."""
        if event.button() == Qt.MouseButton.LeftButton:
            super().mouseReleaseEvent(event)
            # Selected text keeps the focus here, so it can still be copied with the keyboard
            if self._plain_press and not self.textCursor().hasSelection():
                self.plainClicked.emit()

    def mousePressEvent(self, event: QMouseEvent):
        """Open a link in the system browser on left click, then pass the event on."""
        on_link = self.is_anchor_at(event.pos())  # Looked up now: a channel link changes the text
        if event.button() == Qt.MouseButton.LeftButton:
            self._plain_press = not on_link
        if event.button() == Qt.MouseButton.LeftButton and on_link:
            url = self.get_anchor_at(event.pos())
            if url and url.startswith(JOIN_PREFIX):
                self.channelClicked.emit(url[len(JOIN_PREFIX):])
            elif url and (target := openable_url(url)):
                webbrowser.open(target)
        super().mousePressEvent(event)