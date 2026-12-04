# RudeChat

A Python IRC client with a PyQt6 GUI, built to be fast, portable, and fun. It needs Python 3.13 or newer.

![RudeChat screenshot](https://i.imgur.com/N9AqHKx.png)

## Features

- Connect to several IRC servers at once, with per-channel history.
- SASL, NickServ and ZNC support.
- Pop-out windows, friends list, auto-away and CTCP replies.
- IRC colors, emoji, ASCII art macros and fortunes.
- Optional pronoun filter that rewrites gendered pronouns in your messages, per channel.

## Install

Download the installer or build for your platform from the [Releases page](https://github.com/ShrugShoulders/RudeChat/releases).

- **Windows:** run the installer. It installs to Program Files.
- **macOS:** unzip the download and move the `.app` to Applications. The app isn't signed yet, so you may need to authorize it in System Settings.
- **Linux:** download the stand-alone tar file, or the `.deb` package on Debian-based systems. For the tar file, edit the `.desktop` file so its `Exec` line points to the extracted executable. Other Installers also available in [Releases page](https://github.com/ShrugShoulders/RudeChat/releases)

### Build from source

Clone the repo and `cd` into it.

**Linux and other platforms:**

```sh
pip install -r requirements.txt .
rudechat
```

**macOS app:**

```sh
pip3 install -r requirements.txt
python3 setup.py py2app
```

If the command finishes with `Done!`, the app is in the `dist` folder. If not, [open an issue](https://github.com/ShrugShoulders/RudeChat/issues).

## Configuration

Each server has a `<server_name>.rudeserver` file. Right-click anywhere in the app to open the config windows, where you can edit server and GUI settings. This includes the Pronoun Channels list for the pronoun filter.

Every setting is described in [docs/configuration.md](docs/configuration.md).

## Tips

We suggest the [Hack](https://github.com/source-foundry/Hack) font.

## Documentation

See [docs/README.md](docs/README.md) for architecture, commands, file locations and development notes. The project's task list is in [ROADMAP.md](ROADMAP.md).

## Help and bugs

- Chat with us on irc.libera.chat in `#rudechat`.
- Report bugs on the [issue tracker](https://github.com/ShrugShoulders/RudeChat/issues).

## License

GPL-3.0-only. See [LICENSE](LICENSE).
