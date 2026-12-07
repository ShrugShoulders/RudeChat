#!/usr/bin/env python3
"""The input box, with keyboard shortcuts, spell check and menus for IRC colour and formatting codes."""
from rudechat4.shared_imports import *
from rudechat4.global_variables import *
from rudechat4.Util.rude_spellcheck import SpellBackend


class RudeMessageEntry(QPlainTextEdit):
    """Single-line input box for chat messages and slash commands.

        It is a ``QPlainTextEdit`` locked to one line, so misspelled words can carry a native
        spell-check underline. It offers the ``QLineEdit`` methods the rest of the app uses
        (``text``, ``setText``, ``cursorPosition``, ``returnPressed`` and so on).

        Formatting only applies to selected text. The selection is wrapped in the
        matching IRC control codes and the cursor moves to the end of it.
    """
    returnPressed = pyqtSignal()

    SPELL_DELAY_MS = 250
    SPELL_UNDERLINE_COLOR = "#ff4d4d"  # Pure red is dim on a dark background, so this is a lighter, brighter red.

    def __init__(self, parent=None, spell_enabled=True, spell_language="en", nick_provider=None):
        """Create the entry and register the formatting shortcuts.

            Args:
                spell_enabled: Underline misspelled words.
                spell_language: pyspellchecker language code, such as ``en`` or ``es``.
                nick_provider: Callable returning nicknames that are never flagged.
        """
        super().__init__(parent)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setTabChangesFocus(False)
        self.setUndoRedoEnabled(True)
        self._fit_height()

        self.spell_enabled = spell_enabled
        self.spell = SpellBackend(spell_language, nick_provider)
        self._misspelled = []
        self._spell_timer = QTimer(self)
        self._spell_timer.setSingleShot(True)
        self._spell_timer.setInterval(self.SPELL_DELAY_MS)
        self._spell_timer.timeout.connect(self.run_spell_check)
        self.textChanged.connect(self._spell_timer.start)

        self.add_shortcuts()

    # QLineEdit-compatible helpers

    def text(self):
        """Return the line as plain text."""
        return self.toPlainText()

    @staticmethod
    def _one_line(text):
        """Turn line breaks into spaces.

            ``str.splitlines`` is not used here: it also splits on 0x1D and 0x1E, which are the
            IRC italic and strike-through codes, and would turn them into spaces.
        """
        return re.sub(r"\r\n|[\r\n\u2028\u2029]", " ", text)

    def setText(self, text):
        """Replace the line, put the cursor at the end and drop the undo history."""
        self.setPlainText(self._one_line(text))
        self.moveCursor(QTextCursor.MoveOperation.End)

    def cursorPosition(self):
        return self.textCursor().position()

    def setCursorPosition(self, position):
        cursor = self.textCursor()
        cursor.setPosition(max(0, min(position, len(self.text()))))
        self.setTextCursor(cursor)

    def selectedText(self):
        return self.textCursor().selectedText()

    def selectionStart(self):
        return self.textCursor().selectionStart()

    def setFrame(self, framed):
        """Show or hide the border, like ``QLineEdit.setFrame``."""
        self.setFrameShape(QFrame.Shape.StyledPanel if framed else QFrame.Shape.NoFrame)
        self._fit_height()

    # One-line behaviour

    def _fit_height(self):
        """Lock the height to a single line of the current font."""
        height = (self.fontMetrics().lineSpacing() + 2 * self.document().documentMargin()
                  + 2 * self.frameWidth() + 4)
        self.setFixedHeight(int(height + 0.5))

    def event(self, event):
        # A stylesheet can change the font after construction.
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._fit_height()
        return super().event(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.returnPressed.emit()
            return
        super().keyPressEvent(event)

    def insertFromMimeData(self, source):
        """Paste text with line breaks turned into spaces."""
        if source.hasText():
            self.insertPlainText(self._one_line(source.text()))

    def wheelEvent(self, event):
        event.ignore()

    # Spell check

    def set_spell_enabled(self, enabled):
        """Turn the underlines on or off."""
        self.spell_enabled = enabled
        self.run_spell_check()

    def set_spell_language(self, language):
        """Use another pyspellchecker dictionary and recheck the line."""
        self.spell.set_language(language)
        self.run_spell_check()

    def run_spell_check(self):
        """Underline every misspelled word in the line."""
        if not self.spell_enabled:
            self._misspelled = []
            self.setExtraSelections([])
            return
        try:
            self._misspelled = self.spell.find_misspelled(self.text())
        except Exception as e:
            logging.error(f"Spell check failed: {e}")
            self._misspelled = []
        fmt = QTextCharFormat()
        fmt.setUnderlineStyle(QTextCharFormat.UnderlineStyle.SpellCheckUnderline)
        fmt.setUnderlineColor(QColor(self.SPELL_UNDERLINE_COLOR))
        selections = []
        for start, end, _ in self._misspelled:
            cursor = QTextCursor(self.document())
            cursor.setPosition(start)
            cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
            selection = QTextEdit.ExtraSelection()
            selection.cursor = cursor
            selection.format = fmt
            selections.append(selection)
        self.setExtraSelections(selections)

    def _misspelled_at(self, position):
        """Return ``(start, end, word)`` if ``position`` is inside a flagged word."""
        for start, end, word in self._misspelled:
            if start <= position <= end:
                return start, end, word
        return None

    def _replace_range(self, start, end, replacement):
        cursor = self.textCursor()
        cursor.setPosition(start)
        cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        cursor.insertText(replacement)
        self.setTextCursor(cursor)

    def _add_spell_actions(self, menu, position):
        """Put suggestions, "Add to dictionary" and "Ignore" at the top of ``menu``."""
        first = menu.actions()[0] if menu.actions() else None
        hit = self._misspelled_at(position) if self.spell_enabled else None
        if hit:
            start, end, word = hit
            suggestions = self.spell.suggest(word)
            if suggestions:
                for suggestion in suggestions:
                    action = QAction(suggestion, menu)
                    font = action.font()
                    font.setBold(True)
                    action.setFont(font)
                    action.triggered.connect(lambda checked, s=suggestion: self._replace_range(start, end, s))
                    menu.insertAction(first, action)
            else:
                none_found = QAction("No suggestions", menu)
                none_found.setEnabled(False)
                menu.insertAction(first, none_found)
            add = QAction(f'Add "{word}" to dictionary', menu)
            add.triggered.connect(lambda: (self.spell.add_word(word), self.run_spell_check()))
            menu.insertAction(first, add)
            ignore = QAction("Ignore", menu)
            ignore.triggered.connect(lambda: (self.spell.ignore_word(word), self.run_spell_check()))
            menu.insertAction(first, ignore)
            menu.insertSeparator(first)

        toggle = QAction("Check spelling", menu)
        toggle.setCheckable(True)
        toggle.setChecked(self.spell_enabled)
        toggle.triggered.connect(self.set_spell_enabled)
        menu.addSeparator()
        menu.addAction(toggle)

    def add_shortcuts(self):
        """Register Ctrl shortcuts for IRC formatting.

            Bold is Ctrl+B, italic Ctrl+I, strike-through Ctrl+S and inverse
            Ctrl+/. Underline is Ctrl+U on macOS and Windows and Ctrl+N elsewhere.
        """
        platform = sys.platform
        is_mac = platform == "darwin"
        is_windows = platform.startswith("win")

        # Add shortcuts
        QShortcut(QKeySequence("Ctrl+B"), self, activated=lambda: self.apply_irc_format("\x02"))  # Bold
        QShortcut(QKeySequence("Ctrl+I"), self, activated=lambda: self.apply_irc_format("\x1D"))  # Italic

        # Underline → Ctrl+U for Windows + Mac, Ctrl+- otherwise
        underline_key = "Ctrl+U" if is_mac or is_windows else "Ctrl+N"
        QShortcut(QKeySequence(underline_key), self, activated=lambda: self.apply_irc_format("\x1F"))

        QShortcut(QKeySequence("Ctrl+S"), self, activated=lambda: self.apply_irc_format("\x1E"))  # Strike Through
        QShortcut(QKeySequence("Ctrl+/"), self, activated=lambda: self.apply_irc_format("\x16"))  # Inverse

    def contextMenuEvent(self, event):
        """Extend the standard menu with spelling fixes plus Colors (grouped by ten) and Formatting submenus."""
        menu = self.createStandardContextMenu()
        self._add_spell_actions(menu, self.cursorForPosition(event.pos()).position())

        color_menu = menu.addMenu("Colors")
        format_menu = menu.addMenu("Formatting")

        # Group them by 10s
        grouped_colors = {}
        for name, code in IRC_COLORS.items():
            group_label = f"{(int(code) // 10) * 10:02d}–{(int(code) // 10) * 10 + 9:02d}"
            grouped_colors.setdefault(group_label, []).append((name, code))

        for group, items in grouped_colors.items():
            group_menu = color_menu.addMenu(group)
            for name, code in items:
                action = QAction(name, self)
                action.triggered.connect(lambda checked, c=code: self.apply_irc_color(c))
                group_menu.addAction(action)

        for label, code in IRC_FORMAT:
            action = QAction(label, self)
            action.triggered.connect(lambda checked, c=code: self.apply_irc_format(c))
            format_menu.addAction(action)

        menu.exec(event.globalPos())

    def apply_irc_color(self, color_code):
        """Wrap the selected text in an IRC colour code.

            Args:
                color_code: Two-digit IRC colour code, as in ``IRC_COLORS``.
        """
        cursor = self.cursorPosition()
        selected_text = self.selectedText()

        if selected_text:
            color_tagged = f"\x03{color_code}{selected_text}\x03"
            current_text = self.text()
            start = self.selectionStart()
            end = start + len(selected_text)
            new_text = current_text[:start] + color_tagged + current_text[end:]
            self.setText(new_text)
            self.setCursorPosition(start + len(color_tagged))

    def apply_irc_format(self, format_code):
        """Wrap the selected text in an IRC formatting code, ending with a reset.

            Args:
                format_code: One control character from ``IRC_FORMAT``, such as
                    the bold code (0x02).
        """
        selected_text = self.selectedText()

        if selected_text:
            formatted = f"{format_code}{selected_text}\x0F"
            current_text = self.text()
            start = self.selectionStart()
            end = start + len(selected_text)
            new_text = current_text[:start] + formatted + current_text[end:]
            self.setText(new_text)
            self.setCursorPosition(start + len(formatted))