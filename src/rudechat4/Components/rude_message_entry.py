#!/usr/bin/env python3
"""The input box, with keyboard shortcuts, spell check and menus for IRC colour and formatting codes."""
import logging
import re

from PyQt6.QtCore import QEvent, QRect, QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QKeySequence, QShortcut, QTextCharFormat, QTextCursor
from PyQt6.QtWidgets import QFrame, QPlainTextEdit, QTextEdit

from rudechat4.Client.rude_ircutil import split_input_lines
from rudechat4.Components.rude_color_picker import RudeColorPicker
from rudechat4.Components.rude_emoji_suggest import RudeEmojiSuggest
from rudechat4.Components.rude_format_preview import RudeFormatPreview
from rudechat4.Util import emoji_filter, format_codes
from rudechat4.Util.rude_spellcheck import SpellBackend
from rudechat4.Util.shortcuts import default_shortcuts
from rudechat4.global_variables import IRC_COLORS, IRC_FORMAT


class RudeMessageEntry(QPlainTextEdit):
    """Input box for chat messages and slash commands.

        It is a ``QPlainTextEdit`` that shows one line, and grows up to ``MAX_LINES`` when pasted text has
        line breaks, so misspelled words can carry a native spell-check underline. It offers the ``QLineEdit`` methods the rest of the app uses
        (``text``, ``setText``, ``cursorPosition``, ``returnPressed`` and so on).

        Formatting wraps the selected text in the matching IRC control codes and moves the cursor after it. With
        nothing selected the code is put at the cursor and applies to what is typed next. A preview shows the
        codes' effect in the box. ``format_bar`` is the row of buttons, when one is attached.
    """
    returnPressed = pyqtSignal()

    MAX_LINES = 5
    SPELL_DELAY_MS = 250
    SPELL_UNDERLINE_COLOR = "#ff4d4d"  # Pure red is dim on a dark background, so this is a lighter, brighter red.

    def __init__(self, parent=None, spell_enabled=True, spell_language="en", nick_provider=None, format_shortcuts=None):
        """Create the entry and register the formatting shortcuts.

            Args:
                spell_enabled: Underline misspelled words.
                spell_language: pyspellchecker language code, such as ``en`` or ``es``.
                nick_provider: Callable returning nicknames that are never flagged.
                format_shortcuts: ``{option: key text}`` from ``Util.shortcuts``. Defaults when None.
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
        self.textChanged.connect(self._fit_height)

        self.emoji_suggestions = True
        self._suggest = None
        self.textChanged.connect(self._update_emoji_suggestions)
        self.cursorPositionChanged.connect(self._update_emoji_suggestions)
        self.format_bar = None
        self.last_color = None   # (number, is_background) of the latest colour used, for the repeat shortcut
        self._picker = None
        self.preview = RudeFormatPreview(self.document())

        self._format_shortcuts = []
        self.set_format_shortcuts(format_shortcuts)

    def set_preview_enabled(self, enabled):
        """Show the effect of colour and format codes while typing, or draw the text plainly."""
        self.preview.setDocument(self.document() if enabled else None)

    def set_preview_colors(self, foreground, background):
        """Tell the preview the box's own text and background colours."""
        self.preview.set_base_colors(foreground, background)

    # QLineEdit-compatible helpers

    def text(self):
        """Return the line as plain text."""
        return self.toPlainText()

    @staticmethod
    def _normal_breaks(text):
        """Make every line break a plain ``\\n``.

            ``str.splitlines`` is not used here: it also splits on 0x1D and 0x1E, which are the
            IRC italic and strike-through codes.
        """
        return re.sub(r"\r\n|[\r\u2028\u2029]", "\n", text)

    def lines(self):
        """The text as separate lines to send, one per line break. Blank lines are dropped."""
        return split_input_lines(self.text())

    def setText(self, text):
        """Replace the text, put the cursor at the end and drop the undo history."""
        self.setPlainText(self._normal_breaks(text))
        self.moveCursor(QTextCursor.MoveOperation.End)

    # Qt counts UTF-16 code units, so a character outside the BMP (most emoji) is two positions to Qt and one
    # character to Python. The helpers below speak Python indices, which is what ``text()`` slicing uses, and
    # convert at each Qt cursor call.

    @staticmethod
    def to_qt_index(text, index):
        """The Qt position of the Python index ``index`` in ``text``."""
        index = max(0, min(index, len(text)))
        return index + sum(1 for char in text[:index] if ord(char) > 0xFFFF)

    @staticmethod
    def to_python_index(text, position):
        """The Python index of the Qt position ``position`` in ``text``. A position inside a pair rounds up."""
        units = 0
        for index, char in enumerate(text):
            if units >= position:
                return index
            units += 2 if ord(char) > 0xFFFF else 1
        return len(text)

    def cursorPosition(self):
        return self.to_python_index(self.text(), self.textCursor().position())

    def setCursorPosition(self, position):
        cursor = self.textCursor()
        cursor.setPosition(self.to_qt_index(self.text(), position))
        self.setTextCursor(cursor)

    def selectedText(self):
        return self._normal_breaks(self.textCursor().selectedText())

    def selectionStart(self):
        return self.to_python_index(self.text(), self.textCursor().selectionStart())

    def setFrame(self, framed):
        """Show or hide the border, like ``QLineEdit.setFrame``."""
        self.setFrameShape(QFrame.Shape.StyledPanel if framed else QFrame.Shape.NoFrame)
        self._fit_height()

    # One-line behaviour

    def _fit_height(self):
        """Fit the height to the lines in the box, up to ``MAX_LINES``."""
        shown = max(1, min(self.document().blockCount(), self.MAX_LINES))
        height = (shown * self.fontMetrics().lineSpacing() + 2 * self.document().documentMargin()
                  + 2 * self.frameWidth() + 4)
        self.setFixedHeight(int(height + 0.5))

    def event(self, event):
        # A stylesheet can change the font after construction.
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._fit_height()
        return super().event(event)

    # Emoji suggestions. Typing ``:smi`` at the start of a word lists emoji names. Tab takes the highlighted one,
    # Enter takes it only after the arrow keys picked one (so a plain Enter still sends), Esc closes the list.

    EMOJI_PREFIX = re.compile(r"(?<!\S):([A-Za-z0-9_+\-]{2,})$")

    def set_emoji_suggestions(self, enabled):
        """Turn the suggestion list on or off."""
        self.emoji_suggestions = enabled
        if not enabled:
            self._hide_suggestions()

    def emoji_popup_active(self):
        """True while the suggestion list is showing. The key filters for history and Tab use this to leave the
        arrow keys and Tab to the list."""
        return self._suggest is not None and self._suggest.isVisible()

    def _hide_suggestions(self):
        if self._suggest is not None:
            self._suggest.hide()

    def _emoji_word(self):
        """``(start, prefix)`` of the ``:name`` being typed before the cursor as Python indices, or None."""
        text = self.text()
        cursor = self.cursorPosition()
        found = self.EMOJI_PREFIX.search(text[:cursor])
        return (found.start(), found.group(1)) if found else None

    def _update_emoji_suggestions(self):
        if not self.emoji_suggestions or not self.hasFocus():
            return self._hide_suggestions()
        word = self._emoji_word()
        matches = emoji_filter.suggest(word[1]) if word else []
        if not matches:
            return self._hide_suggestions()
        if self._suggest is None:
            self._suggest = RudeEmojiSuggest(self)
            self._suggest.itemClicked.connect(lambda item: self.accept_emoji(self._suggest.chosen))
        rect = self.cursorRect()
        self._suggest.show_matches(matches, QRect(self.mapToGlobal(rect.topLeft()), rect.size()))

    def accept_emoji(self, char=None):
        """Replace the ``:name`` before the cursor with ``char``, or with the highlighted suggestion."""
        word = self._emoji_word()
        char = char or (self._suggest.current_emoji() if self._suggest is not None else None)
        self._hide_suggestions()
        if word is None or not char:
            return False
        start, cursor = word[0], self.cursorPosition()
        text = self.text()
        self._replace_text(text[:start] + char + text[cursor:], start + len(char))
        self.setFocus()
        return True

    def focusOutEvent(self, event):
        self._hide_suggestions()
        super().focusOutEvent(event)

    def _suggestion_key(self, event):
        """Handle a key for the open suggestion list. True when it was used."""
        key = event.key()
        if key == Qt.Key.Key_Down:
            self._suggest.step(1)
        elif key == Qt.Key.Key_Up:
            self._suggest.step(-1)
        elif key == Qt.Key.Key_Tab:
            self.accept_emoji()
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self._suggest.navigated:
            self.accept_emoji()
        elif key == Qt.Key.Key_Escape:
            self._hide_suggestions()
        else:
            return False
        return True

    def keyPressEvent(self, event):
        if self.emoji_popup_active() and self._suggestion_key(event):
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.returnPressed.emit()
            return
        super().keyPressEvent(event)

    def insertFromMimeData(self, source):
        """Paste text and keep its line breaks, so each line is sent on its own."""
        if source.hasText():
            self.insertPlainText(self._normal_breaks(source.text()))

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
        text = self.text()
        for start, end, _ in self._misspelled:
            cursor = QTextCursor(self.document())
            cursor.setPosition(self.to_qt_index(text, start))
            cursor.setPosition(self.to_qt_index(text, end), QTextCursor.MoveMode.KeepAnchor)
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
        """Replace the Python-indexed range ``start:end`` of the line."""
        text = self.text()
        cursor = self.textCursor()
        cursor.setPosition(self.to_qt_index(text, start))
        cursor.setPosition(self.to_qt_index(text, end), QTextCursor.MoveMode.KeepAnchor)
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

    def set_format_shortcuts(self, keys=None):
        """Register the formatting shortcuts, replacing any set earlier.

            ``keys`` maps the ``format_*`` options in ``Util.shortcuts`` to key text. A missing
            option uses its default and a blank one turns that shortcut off.
        """
        for shortcut in self._format_shortcuts:
            shortcut.setEnabled(False)
            shortcut.setParent(None)
            shortcut.deleteLater()
        self._format_shortcuts = []

        keys = {**default_shortcuts(), **(keys or {})}
        actions = {
            'format_bold': lambda: self.apply_irc_format(format_codes.BOLD),
            'format_italic': lambda: self.apply_irc_format(format_codes.ITALIC),
            'format_underline': lambda: self.apply_irc_format(format_codes.UNDERLINE),
            'format_strike': lambda: self.apply_irc_format(format_codes.STRIKE),
            'format_inverse': lambda: self.apply_irc_format(format_codes.INVERSE),
            'format_color': self.show_color_picker,
            'format_last_color': self.apply_last_color,
        }
        for option, action in actions.items():
            key = keys.get(option, '')
            if key:
                # Only the box being typed in answers. Split view has several in one window, and
                # Qt runs none of them when more than one claims the same key.
                self._format_shortcuts.append(
                    QShortcut(QKeySequence(key), self, activated=lambda action=action: action(),
                              context=Qt.ShortcutContext.WidgetShortcut))

    def contextMenuEvent(self, event):
        """Extend the standard menu with spelling fixes plus Colors (grouped by ten) and Formatting submenus."""
        menu = self.createStandardContextMenu()
        self._add_spell_actions(menu, self.to_python_index(self.text(), self.cursorForPosition(event.pos()).position()))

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
        format_menu.addSeparator()
        clear = QAction("Clear formatting", self)
        clear.triggered.connect(self.clear_formatting)
        format_menu.addAction(clear)

        menu.exec(event.globalPos())

    def apply_irc_color(self, color_code, background=False):
        """Colour the selected text, or put the colour at the cursor when nothing is selected.

            Args:
                color_code: IRC colour number, such as ``"04"`` or ``4``. 99 is the default colour.
                background: Set the background instead of the text colour.
        """
        number = format_codes.color_number(color_code)
        if number is None:
            return
        self.last_color = (int(number), background)
        text = self.text()
        selected = self.selectedText()
        foreground, back = (None, number) if background else (number, None)
        if selected:
            start = self.selectionStart()
            new_text, cursor = format_codes.wrap_with_color(text, start, start + len(selected), foreground, back)
        else:
            new_text, cursor = format_codes.insert_code(text, self.cursorPosition(), format_codes.color_prefix(foreground, back))
        self._replace_text(new_text, cursor)

    def apply_irc_format(self, format_code):
        """Wrap the selected text in an IRC formatting code, ending with a reset. With nothing selected the
        code goes at the cursor, so the next text typed has the format.

            Args:
                format_code: One control character from ``IRC_FORMAT``, such as
                    the bold code (0x02).
        """
        text = self.text()
        selected = self.selectedText()
        if selected:
            start = self.selectionStart()
            new_text, cursor = format_codes.wrap_with_format(text, start, start + len(selected), format_code)
        else:
            new_text, cursor = format_codes.insert_code(text, self.cursorPosition(), format_code)
        self._replace_text(new_text, cursor)

    def apply_last_color(self):
        """Use the colour picked last again, on the selection or at the cursor."""
        if self.last_color:
            number, background = self.last_color
            self.apply_irc_color(number, background)

    def clear_formatting(self):
        """Remove colour and format codes from the selection, or from the whole line when nothing is selected."""
        text = self.text()
        selected = self.selectedText()
        if selected:
            start = self.selectionStart()
            end = start + len(selected)
            cleaned = format_codes.strip_codes(selected)
            self._replace_text(text[:start] + cleaned + text[end:], start + len(cleaned))
        else:
            cleaned = format_codes.strip_codes(text)
            if cleaned != text:
                self._replace_text(cleaned, len(cleaned))

    def show_color_picker(self, anchor=None):
        """Open the colour grid beside the cursor, or beside ``anchor`` (a ``QRect`` in screen coordinates). It
        opens below, or above when there is no room below."""
        if self._picker is None:
            self._picker = RudeColorPicker(self)
            self._picker.picked.connect(lambda number, background: (self.apply_irc_color(number, background), self.setFocus()))
        if anchor is None:
            rect = self.cursorRect()
            anchor = QRect(self.mapToGlobal(rect.topLeft()), rect.size())
        self._picker.open_at(anchor)

    def _replace_text(self, new_text, cursor):
        """Put ``new_text`` in the box as one undo step and the cursor at the Python index ``cursor``."""
        whole = self.textCursor()
        whole.beginEditBlock()
        whole.select(QTextCursor.SelectionType.Document)
        whole.insertText(new_text)
        whole.endEditBlock()
        self.setTextCursor(whole)
        self.setCursorPosition(cursor)
