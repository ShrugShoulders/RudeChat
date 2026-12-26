#!/usr/bin/env python3
from PyQt6.QtWidgets import QLabel, QMessageBox

from rudechat4.Client.rude_sasl import SETTING_CHOICES
from rudechat4.GUI.rude_config_gui import RudeConfigGui
from rudechat4.Util import config_store
from rudechat4.Util.proxy import PROXY_TYPES
from rudechat4.Util.rude_logger import configure_logging

class RudeConfigServer(RudeConfigGui):
    # Fields that start empty when a file has no value, instead of the template's placeholder.
    BLANK_BY_DEFAULT = ('nickserv_password', 'sasl_username', 'sasl_password', 'sasl_cert', 'sasl_key', 'sasl_ecdsa_key', 'znc_password', 'znc_user', 'znc_network', 'znc_client_id', 'server_password', 'proxy_host', 'proxy_username', 'proxy_password', 'cert_fingerprint', 'custom_sound_file', 'private_sound_file', 'highlight_words', 'auto_join_channels', 'pronoun_channels', 'request_capabilities', 'disabled_capabilities', 'fallback_nicknames')

    # A server can't be saved without these. The text is what an empty field shows.
    REQUIRED = {
        'server_name': 'A short name, e.g. OFTC',
        'server': 'e.g. irc.oftc.net',
        'port': '6697 with SSL, 6667 without',
        'nickname': 'The name others will see',
    }
    # On a new server these start empty, not with the template's network and nickname.
    BLANK_ON_A_NEW_SERVER = ('server_name', 'server', 'nickname')
    MISSING_STYLE = "QLineEdit { border: 2px solid #e5534b; }"

    # Display order. An option in the file that isn't listed here goes in an "Other" group at the end.
    GROUPS = [
        ('Connection', ['server_name', 'server', 'port', 'ssl_enabled', 'ignore_cert', 'cert_fingerprint', 'server_password', 'nickname', 'fallback_nicknames', 'auto_connect_to_networks']),
        ('Authentication', ['use_nickserv_auth', 'nickserv_password', 'sasl_enabled', 'sasl_username', 'sasl_password',
                            'sasl_mechanism', 'sasl_cert', 'sasl_key', 'sasl_ecdsa_key']),
        ('Proxy', ['proxy_type', 'proxy_host', 'proxy_port', 'proxy_username', 'proxy_password']),
        ('ZNC', ['znc_connection', 'znc_user', 'znc_password', 'znc_network', 'znc_client_id']),
        ('Capabilities', ['request_capabilities', 'disabled_capabilities']),
        ('Channels', ['use_auto_join', 'auto_join_channels', 'auto_rejoin', 'auto_join_invite']),
        ('Display', ['use_time_stamp', 'show_hostmask', 'show_join_part_quit_nick', 'display_user_modes',
                     'use_irc_colors', 'green_text', 'replace_pronouns', 'pronoun_channels', 'use_emojis',
                     'emoji_smileys', 'emoji_outgoing', 'emoji_incoming']),
        ('Notifications', ['use_beep_noise', 'highlight_words', 'notify_private_messages', 'custom_sounds', 'custom_sound_file', 'private_sound_file', 'mention_note_color', 'activity_note_color']),
        ('Behaviour', ['auto_whois', 'send_ctcp_response', 'use_auto_away', 'auto_away_minutes', 'send_burst', 'send_interval_ms']),
        ('IRCv3', ['chathistory_limit', 'send_typing', 'show_typing']),
        ('Logging', ['use_logging', 'log_on']),
    ]

    # option -> the checkbox that switches it on. The field is greyed out while that box is off.
    DEPENDENCIES = {
        'nickserv_password': 'use_nickserv_auth',
        'emoji_smileys': 'use_emojis',
        'emoji_outgoing': 'use_emojis',
        'emoji_incoming': 'use_emojis',
        'sasl_username': 'sasl_enabled',
        'sasl_password': 'sasl_enabled',
        'sasl_mechanism': 'sasl_enabled',
        'sasl_cert': 'sasl_enabled',
        'sasl_key': 'sasl_enabled',
        'sasl_ecdsa_key': 'sasl_enabled',
        'znc_user': 'znc_connection',
        'znc_password': 'znc_connection',
        'znc_network': 'znc_connection',
        'znc_client_id': 'znc_connection',
        'auto_join_channels': 'use_auto_join',
        'custom_sound_file': 'custom_sounds',
        'private_sound_file': 'custom_sounds',
        'pronoun_channels': 'replace_pronouns',
        'ignore_cert': 'ssl_enabled',
        'cert_fingerprint': 'ssl_enabled',
        'auto_away_minutes': 'use_auto_away',
    }

    # Hints in empty ZNC fields. They don't make a field required.
    ZNC_HINTS = {
        'znc_user': 'Capitals matter',
        'znc_password': 'Your ZNC password',
        'znc_network': 'e.g. libera (if more than one)',
        'znc_client_id': 'e.g. laptop (optional)',
    }
    ZNC_NOTE = ("Server Address and Port are your ZNC's. ZNC keeps your channels joined, so Auto Join is not used. "
                "Once connected, /znc import adds your other networks.")

    CHOICES = {'sasl_mechanism': SETTING_CHOICES, 'proxy_type': PROXY_TYPES}

    # checkbox -> checkboxes that are unticked when it is ticked. A ZNC login handles authentication itself.
    EXCLUSIONS = {
        'znc_connection': ['sasl_enabled', 'use_nickserv_auth'],
        'sasl_enabled': ['znc_connection'],
    }

    def __init__(self, parent, config_file, close_callback):
        super().__init__(parent, config_file, close_callback)

    def start(self):
        self.defaults = {k: ('' if k in self.BLANK_BY_DEFAULT else v) for k, v in config_store.default_server_options().items()}
        self.dependencies = dict(self.DEPENDENCIES)
        self.exclusions = dict(self.EXCLUSIONS)

        self.prepare_config()

        self.label_map = {
            'server_name': ['Server Name', 'string'],
            'nickname': ['Nickname', 'string'],
            'server': ['Server Address', 'string'],
            'auto_join_channels': ['Auto-Join Channels', 'channels'],
            'use_nickserv_auth': ['Use NickServ Authentication', 'bool'],
            'nickserv_password': ['NickServ Password', 'password'],
            'port': ['Port', 'port'],
            'ssl_enabled': ['SSL Enabled', 'bool'],
            'sasl_enabled': ['SASL Enabled', 'bool'],
            'sasl_username': ['SASL Username', 'string'],
            'sasl_password': ['SASL Password', 'password'],
            'sasl_mechanism': ['SASL Mechanism', 'choice'],
            'sasl_cert': ['SASL Certificate File', 'string'],
            'sasl_key': ['SASL Key File', 'string'],
            'sasl_ecdsa_key': ['SASL ECDSA Key File', 'string'],
            'use_time_stamp': ['Use Time Stamps?', 'bool'],
            'show_hostmask': ['Show Hostmasks?', 'bool'],
            'show_join_part_quit_nick': ['Show Join/Part/Quit Messages?', 'bool'],
            'use_beep_noise': ['Use Beep Noises?', 'bool'],
            'notify_private_messages': ['Notify on Private Messages?', 'bool'],
            'highlight_words': ['Highlight Words (comma separated)', 'string'],
            'auto_whois': ['Auto WHOIS Users?', 'bool'],
            'custom_sounds': ['Custom Sounds', 'bool'],
            'custom_sound_file': ['Mention Sound File', 'sound'],
            'private_sound_file': ['Private Message Sound File', 'sound'],
            'mention_note_color': ['Mention Channel Highlight', 'color'],
            'activity_note_color': ['Activity Channel Highlight', 'color'],
            'use_logging': ['Save Chat Logs to Files', 'bool'],
            'server_password': ['Server Password', 'password'],
            'proxy_type': ['Proxy Type', 'choice'],
            'proxy_host': ['Proxy Host', 'string'],
            'proxy_port': ['Proxy Port', 'port'],
            'proxy_username': ['Proxy Username', 'string'],
            'proxy_password': ['Proxy Password', 'password'],
            'znc_connection': ['Use ZNC Connection', 'bool'],
            'fallback_nicknames': ['Fallback Nicknames (comma separated)', 'string'],
            'request_capabilities': ['Also Request (comma separated)', 'string'],
            'disabled_capabilities': ['Never Request (comma separated)', 'string'],
            'znc_password': ['ZNC Password', 'password'],
            'ignore_cert': ['Ignore SSL Certs?', 'bool'],
            'cert_fingerprint': ['Trusted Certificate (SHA-256)', 'string'],
            'znc_user': ['ZNC Username', 'string'],
            'znc_network': ['ZNC Network', 'string'],
            'znc_client_id': ['ZNC Client ID', 'string'],
            'replace_pronouns': ['Replace Pronouns?', 'bool'],
            'pronoun_channels': ['Pronoun Channels', 'channels'],
            'display_user_modes': ['Display User Modes?', 'bool'],
            'use_auto_join': ['Use Auto Join?', 'bool'],
            'auto_rejoin': ['Auto Rejoin on Kick?', 'bool'],
            'use_irc_colors': ['Enable/Disable IRC Colors', 'bool'],
            'send_ctcp_response': ['Respond to CTCP Requests?', 'bool'],
            'green_text': ['Color Lines Starting With > Green', 'bool'],
            'auto_away_minutes': ['Minutes Until Auto Away', 'minutes'],
            'use_auto_away': ['Use Auto Away?', 'bool'],
            'chathistory_limit': ['Lines of Server History to Fetch (0 = none)', 'history'],
            'send_typing': ['Tell Others When You Are Typing?', 'bool'],
            'show_typing': ['Show When Others Are Typing?', 'bool'],
            'send_burst': ['Lines Sent At Once Before Pacing', 'lines'],
            'send_interval_ms': ['Milliseconds Between Lines After That (0 = no pacing)', 'milliseconds'],
            'auto_join_invite': ['Auto Join On Invite?', 'bool'],
            'log_on': ['Debug Logging (RudeChat4.log)', 'bool'],
            'use_emojis': ['Turn Emoji Replacement On/Off', 'bool'],
            'emoji_smileys': ['Turn Smileys such as :) into Emoji', 'bool'],
            'emoji_outgoing': ['Replace Emoji in Text You Send', 'bool'],
            'emoji_incoming': ['Replace Emoji in Text Others Send', 'bool'],
            'auto_connect_to_networks': ['Turn Server auto-connect on/off', 'bool'],
        }

        configure_logging()
        self.reload_channels()

    def option_value(self, section, option):
        if (self.config_file == config_store.NEW_SERVER and option in self.BLANK_ON_A_NEW_SERVER
                and not self.config.has_option(section, option)):
            return ''
        return super().option_value(section, option)

    def create_widgets(self):
        super().create_widgets()
        for option, hint in self.REQUIRED.items():
            entry, label = self.entries[('IRC', option)], self.labels[('IRC', option)]
            label.setText(f"{label.text()} *")
            font = label.font()
            font.setBold(True)
            label.setFont(font)
            entry.setPlaceholderText(hint)
            entry.textChanged.connect(lambda _text, entry=entry: self.mark_missing(entry))
            self.mark_missing(entry)
        self.set_up_znc_fields()

    def set_up_znc_fields(self):
        """Hints and a note for ZNC, and Auto Join greyed out while ZNC is in use."""
        znc = self.entries.get(('IRC', 'znc_connection'))
        if znc is None:
            return
        for option, hint in self.ZNC_HINTS.items():
            self.entries[('IRC', option)].setPlaceholderText(hint)
        group = znc.parentWidget()
        self.znc_note = QLabel(self.ZNC_NOTE, group)
        self.znc_note.setWordWrap(True)
        group.layout.addWidget(self.znc_note, group.layout.rowCount(), 0, 1, 3)

        auto_join = self.entries[('IRC', 'use_auto_join')]

        def refresh(_=None):
            using = znc.isChecked()
            self.znc_note.setVisible(using)
            for option in ('use_auto_join', 'auto_join_channels'):
                enabled = not using and (option == 'use_auto_join' or auto_join.isChecked())
                self.entries[('IRC', option)].setEnabled(enabled)
                self.labels[('IRC', option)].setEnabled(enabled)

        znc.toggled.connect(refresh)
        auto_join.toggled.connect(refresh)
        refresh()

    def mark_missing(self, entry):
        """Outline a required field while it is empty."""
        entry.setStyleSheet("" if entry.text().strip() else self.MISSING_STYLE)

    def check_required(self):
        missing = [option for option in self.REQUIRED if not self.entries[('IRC', option)].text().strip()]
        if not missing:
            return True
        names = [self.option_info(option)[0] for option in missing]
        QMessageBox.warning(self, "Missing Information",
                            "Fill in these fields first:\n\n" + "\n".join(names) + "\n\nNothing was saved.")
        entry = self.entries[('IRC', missing[0])]
        self.ensureWidgetVisible(entry)
        entry.setFocus()
        return False

    def rename_choice(self, old, new):
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("Server Name Changed")
        box.setText(f"Rename '{old}' to '{new}', or add '{new}' as another server?\n\n"
                    "Renaming reconnects the server and moves its history and lists to the new name.")
        rename = box.addButton("Rename", QMessageBox.ButtonRole.AcceptRole)
        copy = box.addButton("Add a Copy", QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(rename)
        box.exec()
        if box.clickedButton() is rename:
            return "rename"
        return "copy" if box.clickedButton() is copy else "cancel"

    def prepare_config(self):
        if not self.config.has_section('IRC'):
            self.config.add_section('IRC')

    def rebuild(self):
        self.reload_channels()

    def field_groups(self):
        """Every known option is shown, using the template value when the file has none."""
        groups = []
        listed = set()
        for title, options in self.GROUPS:
            groups.append((title, 'IRC', options))
            listed.update(options)

        # Keep options this editor doesn't know about, so saving never drops them.
        extra = [option for option in self.config.options('IRC') if option not in listed]
        if extra:
            groups.append(('Other', 'IRC', extra))

        for section in self.config.sections():
            if section != 'IRC':
                groups.append((section.title(), section, self.config.options(section)))
        return groups

    def reload_channels(self):
        self.channel_values = {option: self.option_value('IRC', option)
                               for option in ('auto_join_channels', 'pronoun_channels')}

        self.create_widgets()
