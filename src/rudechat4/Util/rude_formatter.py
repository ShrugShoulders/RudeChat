#!/usr/bin/env python3
"""Turn IRC and ANSI text into styled Qt text.

The main window and every pop-out window format chat text the same way, so the colour table, the
decoder and the URL handling live here once. A ``RudeFormatter`` takes a ``style`` object (the main
window) and reads its font, colours and URL colour each time it formats, so a theme change shows up
on the next line without rebuilding the formatter.
"""
import functools
import logging
import re
from typing import List, Tuple

from PyQt6.QtGui import QColor, QFont, QTextCharFormat, QTextCursor, QTextFormat

from rudechat4.Util.fonts import apply_style, family_list, is_proportional
from rudechat4.Util.themes import readable_colour
from rudechat4.global_variables import ANSI_256_COLOR_MAP, ANSI_TO_IRC_MAP

IRC_COLORS = {
    '00': '#ffffff', '01': '#000000', '02': '#0000AA', '03': '#00AA00',
    '04': '#AA0000', '05': '#AA5500', '06': '#AA00AA', '07': '#FFAA00',
    '08': '#FFFF00', '09': '#00ff00', '10': '#00AAAA', '11': '#00FFAA',
    '12': '#2576ff', '13': '#ff00ff', '14': '#AAAAAA', '15': '#D3D3D3',
    '16': '#470000', '17': '#472100', '18': '#474700', '19': '#324700',
    '20': '#004700', '21': '#00472c', '22': '#004747', '23': '#002747',
    '24': '#000047', '25': '#2e0047', '26': '#470047', '27': '#47002a',
    '28': '#740000', '29': '#743a00', '30': '#747400', '31': '#517400',
    '32': '#007400', '33': '#007449', '34': '#007474', '35': '#004074',
    '36': '#000074', '37': '#4b0074', '38': '#740074', '39': '#740045',
    '40': '#b50000', '41': '#b56300', '42': '#b5b500', '43': '#7db500',
    '44': '#00b500', '45': '#00b571', '46': '#00b5b5', '47': '#0063b5',
    '48': '#0000b5', '49': '#7500b5', '50': '#b500b5', '51': '#b5006b',
    '52': '#ff0000', '53': '#ff8c00', '54': '#ffff00', '55': '#b2ff00',
    '56': '#00ff00', '57': '#00ffa0', '58': '#00ffff', '59': '#008cff',
    '60': '#0000ff', '61': '#a500ff', '62': '#ff00ff', '63': '#ff0098',
    '64': '#ff5959', '65': '#ffb459', '66': '#ffff71', '67': '#cfff60',
    '68': '#6fff6f', '69': '#65ffc9', '70': '#6dffff', '71': '#59b4ff',
    '72': '#5959ff', '73': '#c459ff', '74': '#ff66ff', '75': '#ff59bc', 
    '76': '#ff9c9c', '77': '#ffd39c', '78': '#ffff9c', '79': '#e2ff9c', 
    '80': '#9cff9c', '81': '#9cffdb', '82': '#9cffff', '83': '#9cd3ff', 
    '84': '#9c9cff', '85': '#dc9cff', '86': '#ff9cff', '87': '#ff94d3', 
    '88': '#000000', '89': '#131313', '90': '#282828', '91': '#363636', 
    '92': '#4d4d4d', '93': '#656565', '94': '#818181', '95': '#9f9f9f',
    '96': '#bcbcbc', '97': '#e2e2e2', '98': '#ffffff'
}

# A link starts at the start of a word. Without that, a long run of letters was tried from every position and the
# search took time in proportion to the square of the run.
URL_PATTERN = re.compile(r'(?<!\w)(\w+://[^\s()<>]*\([^\s()<>]*\)[^\s()<>]*(?<![.,;!?])|www\.[^\s()<>]*\([^\s()<>]*\)[^\s()<>]*(?<![.,;!?])|\w+://[^\s()<>]+(?<![.,;!?])|www\.[^\s()<>]+(?<![.,;!?]))')

# Characters in received text that Qt turns into a new line (a bare CR, U+2028, U+2029 and the two noncharacters
# U+FDD0 and U+FDD1 all start one), and the bidirectional overrides that reorder what is drawn. Any of them lets
# one message look like several, the later ones with a nick and a time the sender chose. Line ends are made
# spaces. Overrides are dropped. The "\n" the client adds to each line is not touched.
_LINE_BREAKERS = {ord(c): " " for c in "\r\u2028\u2029\ufdd0\ufdd1"}
_BIDI_CONTROLS = {c: None for c in list(range(0x202A, 0x202F)) + list(range(0x2066, 0x206A))}
_NEUTRALISE = {**_LINE_BREAKERS, **_BIDI_CONTROLS}


# A text format property: the colour a 24-bit coloured run (nicknames are these) was sent in, as #rrggbb.
ORIGINAL_COLOUR = QTextFormat.Property.UserProperty + 1


def recolour_text(edit, old, new):
    """Give the text already in a QTextEdit the colours of a new theme. ``old`` and ``new`` hold ``chat_bg``,
    ``window_fg``, ``url_color`` and ``main_nickname_color``.

    Text with no colour of its own follows the style sheet, and IRC colours are the sender's, so only links and
    24-bit coloured runs are changed. Nothing is redrawn from the history.
    """
    def same(first, second):
        return QColor(first) == QColor(second)

    changes = []
    block = edit.document().begin()
    while block.isValid():
        fragments = block.begin()
        while not fragments.atEnd():
            fragment = fragments.fragment()
            fragments += 1
            fmt = fragment.charFormat()
            change = QTextCharFormat()
            if fmt.isAnchor():
                change.setForeground(QColor(new["url_color"]))
            elif fmt.hasProperty(ORIGINAL_COLOUR):
                original = fmt.stringProperty(ORIGINAL_COLOUR)
                for name in ("main_nickname_color", "window_fg"):
                    if same(original, old[name]):
                        original = QColor(new[name]).name()
                        break
                change.setProperty(ORIGINAL_COLOUR, original)
                change.setForeground(readable_colour(original, new["chat_bg"]))
            else:
                continue
            changes.append((fragment.position(), fragment.length(), change))
        block = block.next()
    cursor = QTextCursor(edit.document())
    for position, length, change in changes:  # Applied afterwards: changing a format while walking moves fragments
        cursor.setPosition(position)
        cursor.setPosition(position + length, QTextCursor.MoveMode.KeepAnchor)
        cursor.mergeCharFormat(change)


def set_monospace_family(fmt, family):
    """Set ``family`` on a text format, followed by the monospace fallbacks. Unless ``family`` is a proportional
    font, mark the face fixed-width, so a missing font gives another monospace face."""
    fmt.setFontFamily(family)
    fmt.setFontFamilies(family_list(family))
    proportional = is_proportional(family)  # Always set both, so restyling undoes an earlier font's hints
    fmt.setFontFixedPitch(not proportional)
    fmt.setFontStyleHint(QFont.StyleHint.AnyStyle if proportional else QFont.StyleHint.Monospace)


def restyle_font(edit, family, size, style=""):
    """Give the text already in a QTextEdit a new font, keeping its colours, links, bold, italic and so on.

    Each run of chat text was drawn with the font that was set when it arrived, so changing the setting only
    reached new lines. Merging the family and size into the whole document restyles what is on screen without
    rebuilding it, so nothing that is shown but not stored is lost. The view stays at the bottom if it was there.

    ``style`` (words such as ``bold italic``) is turned on for the whole document. A style that was turned off is
    not turned off in the lines already shown, because they can't be told from bold or italic that came from the
    message itself; the new lines follow the setting.
    """
    bar = edit.verticalScrollBar()
    at_bottom = bar.value() >= bar.maximum() - 2
    kept = bar.value()
    cursor = QTextCursor(edit.document())
    cursor.select(QTextCursor.SelectionType.Document)
    fmt = QTextCharFormat()
    set_monospace_family(fmt, family)
    fmt.setFontPointSize(size)
    apply_style(fmt, style)
    cursor.mergeCharFormat(fmt)
    bar.setValue(bar.maximum() if at_bottom else min(kept, bar.maximum()))


def notification_text(text):
    """``text`` for a desktop notification: no colour or format codes, no ANSI sequences, no line breaks, and
    ``&``, ``<`` and ``>`` escaped, because some notification servers draw markup in the body."""
    text = re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]|\x03(?:\d{1,2}(?:,\d{1,2})?)?|[\x02\x0f\x16\x1d\x1e\x1f]', '', str(text))
    text = neutralise(text).replace('\n', ' ')
    return text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def neutralise(text):
    """``text`` with the characters that could fake a line break or reorder the display taken out."""
    return text.translate(_NEUTRALISE)


OPENABLE_SCHEMES = ('http://', 'https://', 'ftp://', 'ftps://')


def openable_url(url):
    """Return the address to open for a link, or None when it must not be opened.

    Only http, https, ftp and ftps addresses open, and a ``www.`` address gets ``http://``. Other people
    write the text, so a ``file://``, ``smb://`` or app-scheme link must never be one click from the OS.
    """
    url = str(url).strip()
    if url.lower().startswith('www.'):
        return 'http://' + url
    if url.lower().startswith(OPENABLE_SCHEMES):
        return url
    return None


JOIN_PREFIX = "rudechat-join:"  # Link target of a channel name. The text after it is the channel to join.
DEFAULT_CHANTYPES = ('#', '&')
_HTML_ENTITY = re.compile(r'&#?\w+;')
_CHANNEL_TRAILING = '.,;:!?)]}\'"'


@functools.lru_cache(maxsize=16)
def _channel_pattern(chantypes):
    prefixes = "".join(re.escape(c) for c in chantypes)
    # The name starts the text or follows a space or an opening bracket or quote, so "C#", "a&b"
    # and the "#anchor" part of a URL are not channels.
    return re.compile(rf'(?<![^\s,(\[<"\'])[{prefixes}][^\s,\x07<>"]{{1,49}}')


def find_channels(text, chantypes=DEFAULT_CHANTYPES):
    """Return ``(start, end, channel)`` for each channel name in ``text``.

    A name needs a letter or digit after its prefix and cannot be digits only, which would catch
    "#1" in ordinary sentences. Punctuation at the end ("join #chat.") is left out of the name.
    """
    found = []
    for match in _channel_pattern(tuple(chantypes)).finditer(text):
        if _HTML_ENTITY.match(match.group(0)):
            continue  # "&amp;" is not a channel called "&amp".
        name = match.group(0).rstrip(_CHANNEL_TRAILING)
        body = name[1:]
        if not any(c.isalnum() for c in body) or body.isdigit():
            continue
        found.append((match.start(), match.start() + len(name), name))
    return found


def escape_color_codes(line):
    """Turn literal ``\\xNN`` sequences in typed text into the characters they name.

    A sequence that doesn't decode as UTF-8 (a lone ``\\xff``) is left as typed.
    """
    def decode(match):
        try:
            return bytes.fromhex(match.group(1)).decode('utf-8')
        except UnicodeDecodeError:
            return match.group(0)
    return re.sub(r'\\x([0-9a-fA-F]{2})', decode, line)


class RudeFormatter:
    """Decode chat lines into ``(text, QTextCharFormat)`` runs, with URLs and channel names already marked as links.

        ``style`` needs ``chat_font_family``, ``chat_font_size``, ``window_bg``, ``window_fg`` and
        ``url_color``, and may have ``chat_font_style``. ``decode_message`` is safe to call from a worker thread.
    """
    def __init__(self, style, client=None):
        self.style = style
        self.client = client  # Supplies chantypes. Defaults to the client on screen in ``style``.
        self._formats = {}

    @property
    def chantypes(self):
        client = self.client or getattr(self.style, 'irc_client', None)
        return tuple(getattr(client, 'chantypes', None) or DEFAULT_CHANTYPES)

    def format_for(self, attr):
        """Return the format for an attribute dict, building each distinct one only once.

        The cached objects are shared between lines and must not be changed. The key holds the
        font and colours too, so a theme change builds fresh formats on the next line.
        """
        style = self.style
        key = (attr["bold"], attr["italic"], attr["underline"], attr["strikethrough"],
               attr["colour"], attr["background"],
               style.chat_font_family, style.chat_font_size, getattr(style, 'chat_font_style', ''),
               style.window_bg, style.window_fg,
               getattr(style, 'chat_bg', None))
        fmt = self._formats.get(key)
        if fmt is None:
            fmt = self.configure_tag_based_on_attributes(attr)
            if len(self._formats) > 2000:   # Truecolour nicknames can make many; don't grow forever.
                self._formats.clear()
            self._formats[key] = fmt
        return fmt

    def decode_message(self, text):
        """Decode one chat line into ``(text, format)`` runs, with each URL as its own link run."""
        return self.link_runs(self.decoder(text))

    def link_runs(self, runs):
        """Split runs so every URL in the visible text is a run carrying the link format.

        URLs are found in the text with the control codes already removed, so a colour code next
        to a URL never becomes part of it. A URL that crosses a colour change becomes several
        runs with the same link.
        """
        plain = "".join(text for text, _ in runs)
        spans = [(m.start(), m.end(), target) for m in URL_PATTERN.finditer(plain)
                 if (target := openable_url(m.group(0)))]
        for start, end, channel in find_channels(plain, self.chantypes):
            if not any(start < url_end and url_start < end for url_start, url_end, _ in spans):
                spans.append((start, end, JOIN_PREFIX + channel))
        if not spans:
            return runs
        spans.sort()
        out = []
        position = 0
        index = 0
        for text, fmt in runs:
            start, end = position, position + len(text)
            position = end
            cursor = start
            while cursor < end:
                while index < len(spans) and spans[index][1] <= cursor:
                    index += 1
                if index < len(spans) and spans[index][0] < end:
                    url_start, url_end, href = spans[index]
                    if url_start > cursor:
                        out.append((text[cursor - start:url_start - start], fmt))
                        cursor = url_start
                    stop = min(url_end, end)
                    out.append((text[cursor - start:stop - start], self.link_format(fmt, href)))
                    cursor = stop
                else:
                    out.append((text[cursor - start:], fmt))
                    cursor = end
        return out

    def link_format(self, fmt, url):
        link = QTextCharFormat(fmt)
        link.setAnchor(True)
        link.setAnchorHref(url)
        link.setForeground(QColor(self.style.url_color))
        link.setFontUnderline(True)
        return link

    def decoder(self, input_text: str) -> List[Tuple[str, QTextCharFormat]]:
        input_text = neutralise(input_text)
        output = []
        text_buffer = []
        VALID_DIGITS = set('0123456789')

        # Mutable state. Colour and background are now tuples: (Type, Value)
        # Type 0: Reset/Default
        # Type 1: IRC Color Index (0-15)
        # Type 2: ANSI 256-Color Index (0-255)
        # Type 3: ANSI True Color RGB Tuple (R, G, B)
        current_attr = {
            "bold": False,
            "italic": False,
            "underline": False,
            "strikethrough": False,
            "inverse": False,
            "colour": (0, 0),    # (Type, Value) - Default FG (Type 0, Value 0)
            "background": (0, 0) # (Type, Value) - Default BG (Type 0, Value 1)
        }

        def flush():
            if text_buffer:
                try:
                    fmt = self.format_for(current_attr)
                    text = "".join(text_buffer)
                    # Colour art is often made of spaces with a background. Qt wraps and then hides trailing
                    # spaces, so a row wider than the view would paint nothing. Non-breaking spaces always paint.
                    if current_attr["background"][0] != 0 and text.strip(" ") == "":
                        text = text.replace(" ", "\u00a0")
                    output.append((text, fmt))
                except Exception as e:
                    logging.error(f"Error creating format during flush: {e}")
                text_buffer.clear()

        def parse_ansi_sgr(start_index: int) -> int:
            # start_index is the index of the '[' character
            i = start_index + 1
            codes = []
            num_buf = []
            last_separator = None

            # A CSI sequence is parameter bytes (digits, ; : and the private marks < = > ?),
            # then intermediate bytes, then one final byte from @ to ~. Only 'm' sets colours.
            while i < len(input_text) and input_text[i] in '0123456789;:<=>?':
                char = input_text[i]
                if char in VALID_DIGITS:
                    num_buf.append(char)
                elif char == ';':
                    codes.append(int("".join(num_buf)) if num_buf else 0)  # an empty field means 0
                    num_buf.clear()
                    last_separator = ';'
                elif char == ':':
                    if num_buf:
                        codes.append(int("".join(num_buf)))
                        num_buf.clear()
                    last_separator = ':'
                i += 1
            params_end = i
            while i < len(input_text) and '\x20' <= input_text[i] <= '\x2f':
                i += 1

            # No final byte: the sequence is cut off, so the rest is shown as ordinary text.
            if i >= len(input_text) or not '\x40' <= input_text[i] <= '\x7e':
                return start_index + 1

            private = any(c in input_text[start_index + 1:params_end] for c in '<=>?')
            if input_text[i] != 'm' or private or i != params_end:
                # Cursor movement, erase and the like. Drop the whole sequence and keep the text after it.
                return i + 1

            # Add the last code if it wasn't followed by a separator, and read an empty list as a reset.
            if num_buf:
                codes.append(int("".join(num_buf)))
            elif last_separator == ';' or not codes:
                codes.append(0)

            # Process SGR codes
            j = 0
            while j < len(codes):
                code = codes[j]
                
                if code == 0: # Reset
                    current_attr.update({
                        "bold": False, "italic": False, "underline": False, "strikethrough": False,
                        "inverse": False, "colour": (0, 0), "background": (0, 0)
                    })
                elif code == 1: current_attr["bold"] = True
                elif code == 3: current_attr["italic"] = True
                elif code == 4: current_attr["underline"] = True
                elif code == 9: current_attr["strikethrough"] = True
                elif code == 7: # Inverse (Reverse)
                    fg, bg = current_attr["colour"], current_attr["background"]
                    current_attr["colour"], current_attr["background"] = bg, fg
                
                # Reset codes (2x means reset X or dim)
                elif code == 22: current_attr["bold"] = False # Reset bold/dim
                elif code == 23: current_attr["italic"] = False # Reset italic
                elif code == 24: current_attr["underline"] = False # Reset underline
                elif code == 29: current_attr["strikethrough"] = False # Reset strikethrough
                elif code == 27: # Reset inverse (un-reverse)
                     # Reversing inverse is complex, better to skip or rely on a new 0 code
                    pass

                # Handle Color Codes (3/4-bit and extended)
                
                # Default Colors
                elif code == 39: current_attr["colour"] = (0, 0)  # Default FG
                elif code == 49: current_attr["background"] = (0, 1) # Default BG
                
                # Basic 3/4-bit Colors
                elif 30 <= code <= 37 or 90 <= code <= 97:
                    current_attr["colour"] = (1, ANSI_TO_IRC_MAP.get(code, 0)) # Type 1 = IRC/Basic
                elif 40 <= code <= 47 or 100 <= code <= 107:
                    current_attr["background"] = (1, ANSI_TO_IRC_MAP.get(code, 1)) # Type 1 = IRC/Basic

                # Extended Colors (256-color or True Color)
                elif code == 38 or code == 48:
                    is_bg = (code == 48)
                    
                    if j + 1 < len(codes):
                        # 256-color (8-bit) format: ...;5;N...
                        if codes[j+1] == 5 and j + 2 < len(codes):
                            color_val = codes[j+2]
                            attr_key = "background" if is_bg else "colour"
                            current_attr[attr_key] = (2, color_val) # Type 2 = 256-color
                            j += 2 # Consume the 5 and the color index
                        
                        # True Color (24-bit RGB) format: ...;2;R;G;B...
                        elif codes[j+1] == 2 and j + 4 < len(codes): 
                            r, g, b = codes[j+2], codes[j+3], codes[j+4]
                            attr_key = "background" if is_bg else "colour"
                            current_attr[attr_key] = (3, (r, g, b)) # Type 3 = RGB tuple
                            j += 4 # Consume the 2, R, G, and B
                
                j += 1 # Move to the next code

            # Return the index immediately after 'm'
            return i + 1 if i < len(input_text) and input_text[i] == 'm' else i

        c_index = 0
        while c_index < len(input_text):
            c = input_text[c_index]
            
            if c == '\x1b' and c_index + 1 < len(input_text) and input_text[c_index+1] == '[':
                flush()
                # Pass the index of '\x1b' to the parser, it will handle the rest
                c_index = parse_ansi_sgr(c_index + 1)
                continue # Skip the normal c_index += 1 at the end
            
            match c:
                case '\x02':  # Bold
                    flush()
                    current_attr["bold"] = not current_attr["bold"]
                case '\x1D':  # Italic
                    flush()
                    current_attr["italic"] = not current_attr["italic"]
                case '\x1F':  # Underline
                    flush()
                    current_attr["underline"] = not current_attr["underline"]
                case '\x1E':  # Strikethrough
                    flush()
                    current_attr["strikethrough"] = not current_attr["strikethrough"]
                case '\x16':  # Inverse
                    flush()
                    fg, bg = current_attr["colour"], current_attr["background"]
                    current_attr["colour"], current_attr["background"] = bg, fg
                case '\x03':  # Color code (IRC format)
                    flush()
                    c_index += 1
                    num_buf = []
                    fg = bg = None

                    # Only allow standard ASCII digits
                    while c_index < len(input_text) and input_text[c_index] in VALID_DIGITS and len(num_buf) < 2:
                        num_buf.append(input_text[c_index])
                        c_index += 1

                    if num_buf:
                        fg = int("".join(num_buf))
                    # A comma belongs to the colour code only when digits follow it. Otherwise it is text.
                    if (fg is not None and c_index + 1 < len(input_text) and input_text[c_index] == ','
                            and input_text[c_index + 1] in VALID_DIGITS):
                        c_index += 1
                        num_buf = []

                        # Only allow standard ASCII digits
                        while c_index < len(input_text) and input_text[c_index] in VALID_DIGITS and len(num_buf) < 2:
                            num_buf.append(input_text[c_index])
                            c_index += 1

                        bg = int("".join(num_buf))

                    if fg is None:
                        # A bare colour code turns both colours back to the defaults.
                        current_attr["colour"] = (0, 0)
                        current_attr["background"] = (0, 0)
                    else:
                        # 99 means the default colour. A code with no background leaves the background as it was.
                        current_attr["colour"] = (0, 0) if fg == 99 else (1, fg)
                        if bg is not None:
                            current_attr["background"] = (0, 0) if bg == 99 else (1, bg)

                    c_index -= 1 
                case '\x0F':  # Reset
                    flush()
                    current_attr = {
                        "bold": False, "italic": False, "underline": False, "strikethrough": False,
                        "inverse": False, "colour": (0, 0), "background": (0, 0) # Reset to Type 0 (Default)
                    }
                case _:
                    text_buffer.append(c)

            c_index += 1

        flush()
        return output

    def configure_tag_based_on_attributes(self, attr: dict) -> QTextCharFormat:
        """
        Configures a QTextCharFormat based on the IRC/ANSI attributes, supporting
        24-bit True Color (Type 3) and ensuring no background is set for defaults.
        """
        try:
            fmt = QTextCharFormat()
            set_monospace_family(fmt, self.style.chat_font_family)
            fmt.setFontPointSize(self.style.chat_font_size)
            apply_style(fmt, getattr(self.style, 'chat_font_style', ''))  # What the message turns on is added to it

            if attr["bold"]:
                fmt.setFontWeight(QFont.Weight.Bold) 
            if attr["italic"]:
                fmt.setFontItalic(True)
            if attr["underline"]:
                fmt.setFontUnderline(True)
            if attr["strikethrough"]:
                fmt.setFontStrikeOut(True)

            def get_qcolor_from_attr(color_attr: tuple, is_background: bool) -> QColor:
                color_type, color_value = color_attr

                # Type 0: Default Color (from ANSI 39 or 49 reset)
                if color_type == 0:
                    if is_background:
                        # Code 49: Return the actual default background color
                        return QColor(self.style.window_bg)
                    else:
                        # Code 39: Return the actual default foreground color
                        return QColor(self.style.window_fg)

                # Type 1: IRC Color Index (or Mapped 3/4-bit ANSI)
                if color_type == 1:
                    # IRC index (0-15)
                    irc_code_str = f"{color_value:02d}"
                    default_color = self.style.window_bg if is_background else self.style.window_fg 
                    hex_color = IRC_COLORS.get(irc_code_str, default_color)
                    return QColor(hex_color)

                # Type 2: ANSI 256-Color Index (8-bit)
                if color_type == 2:
                    hex_color = ANSI_256_COLOR_MAP.get(color_value)
                    if hex_color:
                        return QColor(hex_color)
                    return QColor('gray') 

                # Type 3: ANSI True Color (24-bit RGB)
                if color_type == 3:
                    # The value is a tuple: (R, G, B)
                    r, g, b = color_value
                    # QColor can be instantiated directly with RGB values (0-255)
                    return QColor(r, g, b)
                
                # Fallback in case of an unknown Type (should not happen)
                return QColor(self.style.window_bg)

            fg_color_type = attr["colour"][0]
            if fg_color_type != 0:
                fg_color = get_qcolor_from_attr(attr["colour"], is_background=False)
                if fg_color_type == 3 and attr["background"][0] == 0:  # Colour art keeps its exact colours
                    fmt.setProperty(ORIGINAL_COLOUR, fg_color.name())
                    fg_color = readable_colour(fg_color, getattr(self.style, 'chat_bg', None) or self.style.window_bg)
                fmt.setForeground(fg_color)
            
            bg_color_type = attr["background"][0]
            
            if bg_color_type != 0:
                bg_color = get_qcolor_from_attr(attr["background"], is_background=True)
                fmt.setBackground(bg_color)

            return fmt

        except Exception as e:
            logging.error(f"Error in configure_tag_based_on_attributes: {e}")
            return QTextCharFormat()
