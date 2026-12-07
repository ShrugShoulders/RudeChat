#!/usr/bin/env python3
"""Topic label whose text can be selected and whose links open in the system browser."""
import html
import re

from rudechat4.shared_imports import *
from rudechat4.global_variables import *
from rudechat4.Util.rude_formatter import URL_PATTERN, JOIN_PREFIX, DEFAULT_CHANTYPES, find_channels

_CONTROL_CODES = re.compile(r'\x03(?:\d{1,2}(?:,\d{1,2})?)?|\x04[0-9a-fA-F]{0,6}|[\x00-\x08\x0a-\x1f\x7f]')
_OPENABLE_SCHEMES = ('http://', 'https://', 'ftp://', 'ftps://')


def topic_to_html(text, chantypes=None):
    """Turn topic text into safe HTML with each URL as a link.

        IRC colour and style codes are dropped and everything else is escaped, so a topic
        cannot inject markup. Channel names become links too when ``chantypes`` is given. A ``www.`` address gets ``http://``. Only http, https, ftp and
        ftps addresses become links, because a topic is written by other people and a link
        to ``file://`` or an app scheme should not be one click away.
    """
    text = _CONTROL_CODES.sub('', str(text))
    spans = []
    for match in URL_PATTERN.finditer(text):
        url = match.group(0)
        target = 'http://' + url if url.lower().startswith('www.') else url
        if target.lower().startswith(_OPENABLE_SCHEMES):
            spans.append((match.start(), match.end(), target))
    if chantypes is not None:
        for start, end, channel in find_channels(text, chantypes):
            if not any(start < url_end and url_start < end for url_start, url_end, _ in spans):
                spans.append((start, end, JOIN_PREFIX + channel))
    spans.sort()
    parts = []
    last = 0
    for start, end, target in spans:
        parts.append(html.escape(text[last:start]))
        parts.append(f'<a href="{html.escape(target, quote=True)}">{html.escape(text[start:end])}</a>')
        last = end
    parts.append(html.escape(text[last:]))
    return ''.join(parts)


class RudeTopicLabel(QLabel):
    """Word wrapped label for a channel topic.

        ``setText`` takes plain text. The text can be selected and copied with the mouse, and a
        click on a link opens it with ``webbrowser.open``. A click on a channel name emits
        ``channelClicked`` instead. ``chantypes`` is a function that returns the channel prefixes
        of the client on screen, and ``None`` turns channel links off.
    """
    channelClicked = pyqtSignal(str)

    def __init__(self, text="", parent=None, chantypes=lambda: DEFAULT_CHANTYPES):
        super().__init__(parent)
        self.chantypes = chantypes
        self.setTextFormat(Qt.TextFormat.RichText)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.LinksAccessibleByMouse)
        self.setOpenExternalLinks(False)
        self.setWordWrap(True)
        self.linkActivated.connect(self.open_link)
        self.setText(text)

    def setText(self, text, link_channels=True):
        """Show plain text, with any URLs (and channel names, unless ``link_channels`` is False) as links."""
        chantypes = self.chantypes() if (link_channels and self.chantypes) else None
        super().setText(topic_to_html(text, chantypes))

    def set_link_color(self, color):
        """Use ``color`` (a name such as ``#3d85c6``) for links."""
        palette = self.palette()
        palette.setColor(QPalette.ColorRole.Link, QColor(color))
        self.setPalette(palette)

    def open_link(self, url):
        if url.startswith(JOIN_PREFIX):
            self.channelClicked.emit(url[len(JOIN_PREFIX):])
        else:
            webbrowser.open(url)
