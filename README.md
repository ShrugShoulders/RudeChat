# RudeChat

A Python IRC client with a PyQt6 GUI, built to be fast, portable, and fun.

![The RudeChat main window in the RudeChat Dark theme](docs/screenshots/main-window.png)
![The Appearance settings with a preview of the chosen theme](docs/screenshots/theme-preview.png)

## Features

- Connect to several IRC servers at once, with per-channel history.
- SASL (PLAIN, EXTERNAL and SCRAM), NickServ and ZNC support.
- IRCv3 capabilities, including server-time, multi-prefix and userhost-in-names.
- Pop-out windows, friends list, auto-away and CTCP replies.
- DCC file transfers and chats, with resume, a transfers window and safe defaults (see [docs/dcc.md](docs/dcc.md)).
- IRC colors, emoji, ASCII art macros and fortunes.
- Optional pronoun filter that rewrites gendered pronouns in your messages, per channel.

## Install

**Get the installer for your system from the [Releases page](https://github.com/ShrugShoulders/RudeChat/releases).** Pick the file that matches your platform from the table below. You don't need Python for any of these, because each one bundles it.

| Platform | File | How to install |
| --- | --- | --- |
| Windows | `rudechat-Windows-Setup.exe` | [Windows](#windows) |
| macOS | `rudechat-macOS.dmg` | [macOS](#macos) |
| Debian, Ubuntu, Mint | `rudechat-Linux-amd64.deb` | [Debian and Ubuntu](#debian-ubuntu-and-mint) |
| Fedora, RHEL | `rudechat-Fedora-x86_64.rpm` | [Fedora](#fedora-and-rhel) |
| Arch, Manjaro, EndeavourOS | `rudechat-Arch-x86_64.pkg.tar.zst` | [Arch](#arch-manjaro-and-endeavouros) |
| Alpine and other musl systems | `rudechat-Linux-musl-x86_64.tar.gz` | [Alpine](#alpine-and-other-musl-systems) |
| Gentoo | `rudechat-Gentoo-x86_64.tar.gz` and `rudechat-bin-<version>.ebuild` | [Gentoo](#gentoo) |
| NixOS and Nix | None. Build from the flake. | [NixOS](#nixos-and-nix) |
| Anything else | None. Build from source. | [Build from source](#build-from-source) |

The packages are built for x86_64 (amd64).

### Windows

Run `rudechat-Windows-Setup.exe`. It installs to Program Files and adds Start menu and desktop shortcuts.

### macOS

Open `rudechat-macOS.dmg` and drag the app to Applications. The app isn't signed yet, so macOS may block it the first time. Open System Settings, go to Privacy & Security, and choose to open RudeChat anyway.

### Debian, Ubuntu and Mint

```sh
sudo apt install ./rudechat-Linux-amd64.deb
```

It installs to `/opt/rudechat` and adds a `rudechat` command and a menu entry.

### Fedora and RHEL

```sh
sudo dnf install ./rudechat-Fedora-x86_64.rpm
```

Run `rudechat` from a terminal or open it from the applications menu. To remove it, run `sudo dnf remove rudechat`.

### Arch, Manjaro and EndeavourOS

```sh
sudo pacman -U ./rudechat-Arch-x86_64.pkg.tar.zst
```

### Alpine and other musl systems

The tarball targets musl libc. It expects PyQt6 from your system packages, so install it first on Alpine:

```sh
sudo apk add py3-qt6
tar -xzf rudechat-Linux-musl-x86_64.tar.gz
./rudechat/rudechat
```

### Gentoo

Gentoo gets a prebuilt `-bin` ebuild. It needs a local overlay, and it needs the tarball in your distfiles directory, because the ebuild can't download it. You need `app-eselect/eselect-repository` for the first step.

```sh
sudo eselect repository create localrepo
sudo mkdir -p /var/db/repos/localrepo/net-irc/rudechat-bin
sudo cp rudechat-bin-*.ebuild /var/db/repos/localrepo/net-irc/rudechat-bin/
sudo cp rudechat-Gentoo-x86_64.tar.gz /var/cache/distfiles/
cd /var/db/repos/localrepo/net-irc/rudechat-bin
sudo ebuild rudechat-bin-*.ebuild manifest
echo 'net-irc/rudechat-bin ~amd64' | sudo tee -a /etc/portage/package.accept_keywords/rudechat
sudo emerge --ask net-irc/rudechat-bin
```

### NixOS and Nix

A prebuilt bundle won't run on NixOS, because it expects libraries under `/lib`. Build from the flake in this repo instead. You need flakes turned on (`experimental-features = nix-command flakes`).

Run it once without installing:

```sh
nix run github:ShrugShoulders/RudeChat
```

Or work from a clone, with a shell that has every dependency:

```sh
git clone https://github.com/ShrugShoulders/RudeChat.git
cd RudeChat
nix develop
python -m rudechat4
```

To install it on NixOS, add the flake as an input in your system flake and put its package in your packages:

```nix
{
  inputs.rudechat.url = "github:ShrugShoulders/RudeChat";

  outputs = { nixpkgs, rudechat, ... }: {
    nixosConfigurations.myhost = nixpkgs.lib.nixosSystem {
      system = "x86_64-linux";
      modules = [
        ({ pkgs, ... }: {
          environment.systemPackages = [ rudechat.packages.${pkgs.system}.default ];
        })
      ];
    };
  };
}
```

The flake supports `x86_64-linux` and `aarch64-linux`.

### Build from source

Use this on any system without an installer, or if you'd rather run the code directly. You need Python 3.13 or newer. On Fedora, Debian, Ubuntu and similar systems, check `python3 --version` first. If it's older than 3.13, install a newer one with your package manager, `pyenv` or `uv`.

```sh
git clone https://github.com/ShrugShoulders/RudeChat.git
cd RudeChat
python3 -m venv .venv
. .venv/bin/activate
pip install .
rudechat
```

On Linux, Qt needs a few system libraries. If the app fails to start with a message about the `xcb` platform plugin, install these:

| Distribution | Packages |
| --- | --- |
| Debian, Ubuntu | `libegl1 libxkbcommon-x11-0 libxcb-cursor0 libdbus-1-3` |
| Fedora | `mesa-libEGL libxkbcommon-x11 xcb-util-cursor dbus-libs` |
| Arch | `libglvnd libxkbcommon-x11 xcb-util-cursor dbus` |

**macOS app:**

```sh
pip3 install .
python3 setup.py py2app
```

If the command finishes with `Done!`, the app is in the `dist` folder. If not, [open an issue](https://github.com/ShrugShoulders/RudeChat/issues).

For how the installers are built, see [docs/build-and-release.md](docs/build-and-release.md).

## Configuration

Settings are kept in `~/.config/rudechat/settings.json`. Edit them using the menus at the top of the app (on macOS they're in the bar at the top of your screen). Settings from 4.2 and earlier are converted the first time you start.

Every setting is described in [docs/configuration.md](docs/configuration.md). Type `/help` in the app for the list of commands.

## Tips

We suggest the [Hack](https://github.com/source-foundry/Hack) font.

## Documentation

See [docs/README.md](docs/README.md) for architecture, commands, file locations and development notes. The project's task list is in [ROADMAP.md](ROADMAP.md).

## Troubleshooting

### "Illegal instruction (core dumped)" when starting

A compiled library used a CPU instruction your processor doesn't have. This happens on CPUs without AVX2 and BMI2 (before Intel Haswell, 2013, or some low-power chips) and on virtual machines that hide the host's CPU features. Python code can't cause it, so there's no Python error. Debian/Ubuntu `.deb` files before this was fixed bundled a Python built for Haswell or newer, so they crashed at start-up on older CPUs. Use a `.deb` from a release newer than 4.2.0-7, or run from source.

1. Check the CPU: `lscpu | grep -o -w -E "sse4_2|avx|avx2"`. If `avx2` is missing, that is the likely cause.
2. In a virtual machine, set the CPU type to "host" (or "host-passthrough") so the guest sees the real CPU.
3. If you run from source, install an older PyQt6 into the same environment, for example `python -m pip install "PyQt6==6.6.*" "PyQt6-Qt6==6.6.*"`, and try older versions until one runs.
4. Run `rudechat` from a terminal and include what it prints in your bug report. RudeChat turns on Python's fault handler, so the output shows which line was running when it crashed. Also include `lscpu | grep "Model name"` and how you installed it (the `.deb`, or pip).

### Emoji show as blanks or empty boxes on Linux

RudeChat draws emoji with an emoji font installed on your system. It tries Twemoji Mozilla, EmojiOne Color and JoyPixels first, then Noto Color Emoji, then the black-and-white Noto Emoji. If the font it picks is missing or its files hold no glyphs, emoji come out blank. A Fedora 45 test machine had Noto emoji files with no data in them, and that was the cause.

1. List the emoji fonts: `fc-list | grep -i emoji`. If nothing prints, install one (`fonts-noto-color-emoji` on Debian and Ubuntu, `google-noto-color-emoji-fonts` on Fedora).
2. If a font is listed but emoji are still blank, check that its file is not empty: `ls -l` the path `fc-list` printed. A file of a few bytes, or one that never changes size after a reinstall, is broken.
3. Install Twemoji Mozilla (for example `dnf search twemoji` on Fedora) and run `fc-cache -f`. RudeChat prefers it to Noto Color Emoji, so it is used even while the Noto font is still installed.
4. If it still fails, disable the other emoji fonts in your system's font manager so only a working one is left.
5. Restart RudeChat. The emoji font is looked up once at start-up. If none is found at all, `RudeChat4.log` has the line "No emoji font was found".

## Help and bugs

- Chat with us on irc.libera.chat in `#rudechat`.
- Report bugs on the [issue tracker](https://github.com/ShrugShoulders/RudeChat/issues).

## License

GPL-3.0-only. See [LICENSE](LICENSE).

The bundled Hack font (`src/rudechat4/Resources/Fonts`) is copyright 2018 Source Foundry Authors, under the MIT licence, and is based on DejaVu and Bitstream Vera Sans Mono. Its licence is in `src/rudechat4/Resources/Fonts/LICENSE-Hack.md`.
