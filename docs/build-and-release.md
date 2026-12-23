# Build and release

This page covers how RudeChat gets packaged and shipped. It reads the build files as they are on the `RudeChat4.2` branch. Where the files disagree with each other or don't say enough to decide, the page says so. For running the app from source, see [development.md](development.md).

## Build files at a glance

| File | Role |
| --- | --- |
| [`setup.py`](../setup.py) | Settings for the py2app macOS build, used only when it runs on macOS. |
| [`pyproject.toml`](../pyproject.toml) | Package metadata, the runtime dependencies, package data and the `rudechat` command. |
| [`Manifest.in`](../Manifest.in) | Include rules for source distributions. See the filename note below. |
| [`RudeChat.spec`](../RudeChat.spec) | PyInstaller spec file. Nothing in the repo calls it. |
| [`macBuild.sh`](../macBuild.sh) | Two-line helper that runs py2app and zips the result. |
| [`.github/workflows/build-installers.yml`](../.github/workflows/build-installers.yml) | CI that builds every installer. |

## Build targets

### pip install (from source)

The README gives this for Linux:

```sh
pip install .
```

After it finishes, `rudechat` starts the app. The command comes from `[project.scripts]` in `pyproject.toml`.

Dependencies are listed once, in `pyproject.toml`:

- `setup.py` adds none. It only carries the py2app settings.
- [`flake.nix`](../flake.nix) repeats the list under the nixpkgs names (`pythonDeps`), and the Alpine job in the workflow installs some of them from `apk` and the rest with pip. Add a new dependency to both as well.
- `pyinstaller` is a build tool, not a dependency. The workflow installs it next to the package.
- On macOS, `__main__.py` imports `objc`, which `pyobjc-core` provides. It is listed with the marker `sys_platform == 'darwin'`, so other systems skip it. Without it, a PyInstaller build starts and closes at once, because `--windowed` shows no error.

### macOS app with py2app

From the README:

```sh
pip3 install .
python3 setup.py py2app
```

[`macBuild.sh`](../macBuild.sh) does the same build and then runs `zip -yr dist/RudeChat.app.zip dist/RudeChat.app`. Because the zip command gets a path that starts with `dist/`, the archive stores that `dist/` prefix. The script assumes py2app writes `dist/RudeChat.app`. I didn't build it, so I can't confirm the name.

What `setup.py` configures for py2app:

- Entry script: `src/rudechat4/__main__.py`.
- Icon: `Resources/Icons/rude.icns`.
- Excludes `rubicon` and `setuptools`.
- Bundle ID `io.github.ShrugShoulders.rudechat`, with its versions read from `__version__`: `4.2.1-3` gives `CFBundleShortVersionString` `4.2.1` and `CFBundleVersion` `4.2.1.3`.
- `setup.py` passes `app`, `options` and `setup_requires` only on macOS, so there even a plain `pip install .` asks for py2app.

The README says the app isn't signed and that you may have to authorize it. Nothing in the repo signs or notarizes it.

### PyInstaller (CI builds)

CI doesn't use `RudeChat.spec`. Every job in the workflow writes a small launcher and calls PyInstaller with flags:

1. A one-line Python command writes `ci_entry.py`. The file calls `runpy.run_module("rudechat4", run_name="__main__")`, with the strings spelled out through `chr()` calls. It runs `rudechat4/__main__.py` as the main module.
2. PyInstaller runs with `--noconfirm --windowed --name rudechat --paths=src --collect-submodules=rudechat4 --collect-data=spellchecker`. The last flag bundles the spell-check dictionaries.
3. `--add-data` copies `src/rudechat4/Resources` and `src/rudechat4/DefaultConfig` into the bundle under `rudechat4/`.
4. The icon comes from `Resources/Icons`, and it varies by target: `rude.icns` on macOS, `rude.ico` on Windows, `rude_icon_round.png` on Linux.

Each job runs `pip install . pyinstaller` before PyInstaller, except the Alpine job. Which copy of `rudechat4` PyInstaller bundles, the one in `src` (from `--paths=src`) or the installed one, isn't stated in the workflow. They should be identical.

### PyInstaller (local, with RudeChat.spec)

[`RudeChat.spec`](../RudeChat.spec) is an older, hand-written alternative. It differs from the CI flags:

- It names the output `rudechat4`, not `rudechat`.
- It always uses `rude.ico` as the icon, which suits Windows only.
- It adds each `Resources` subfolder to `datas` one by one. If you add a new subfolder under `Resources`, add it here too.
- It also copies the `.py` files of `Client`, `GUI`, `Util` and `Components` in as data.
- It has no macOS `BUNDLE` step, so on a Mac it produces a plain folder, not a `.app`.

Nothing in the README, `macBuild.sh` or the workflow mentions it. The command would be `pyinstaller RudeChat.spec`.

### Linux, Windows and macOS installers from CI

The workflow in [`build-installers.yml`](../.github/workflows/build-installers.yml) is named "Build Cross-Platform Installers". It has six jobs:

| Job | Runs on | Python | Output |
| --- | --- | --- | --- |
| `build-standard` (matrix: macOS, Windows) | `macos-latest`, `windows-latest` | 3.13 from `actions/setup-python` | `.dmg`, Windows installer |
| `build-debian-ubuntu` | `ubuntu-latest` with a `python:3.13-bookworm` container | The image's own Python 3.13, built for the baseline x86-64 CPU | `.deb` |
| `build-fedora-rpm` | `ubuntu-latest` with a `fedora:latest` container | None. It packages the bundle from `build-debian-ubuntu` | `.rpm` |
| `build-arch-pkg` | `ubuntu-latest` with an `archlinux:latest` container | Arch's `python`, in a venv at `/opt/venv` | `.pkg.tar.zst` |
| `build-musl-alpine` | `ubuntu-latest` with an `alpine:latest` container | Alpine's `python3`, in a venv with system site packages | `.tar.gz` |
| `build-gentoo` | `ubuntu-latest` with a `gentoo/stage3:latest` container | Gentoo's `python3`, in a venv at `/opt/venv` | `.tar.gz` and a `-bin` `.ebuild` |
| `build-nix` | `ubuntu-latest` with Nix from `cachix/install-nix-action` | `python313Packages` from nixpkgs | None. It only checks that `nix build .#default` works and that the app starts |

**NixOS and Nix.** A PyInstaller bundle expects libraries under `/lib`, which NixOS doesn't have, so NixOS users build from source with [`flake.nix`](../flake.nix). `nix run github:ShrugShoulders/RudeChat` builds and starts the app. `nix develop` gives a shell with the dependencies and `PYTHONPATH` set to `src`. The flake builds the package from `pyproject.toml` with `buildPythonApplication` and wraps the Qt environment. nixpkgs provides the dependency versions, so a bump in `pyproject.toml` does not change them. `flake.lock` pins nixpkgs and should be committed; update it with `nix flake update`. The first `build-nix` run caught a real bug: `shutil.copytree` copied the read-only permissions of the Nix store onto `~/.config/rudechat`, so the app could not create its log file. `CopyConfigs` now copies contents only. The flake has not been built on a real NixOS machine yet. Check the `build-nix` job first, then a run on NixOS with Wayland and X11.

How each package is made:

- **macOS `.dmg`:** `hdiutil create` wraps `dist/rudechat.app` into `release/rudechat-macOS.dmg`. No signing step.
- **Smoke test:** in `build-standard`, `build-debian-ubuntu`, `build-fedora-rpm`, `build-arch-pkg`, `build-musl-alpine` and `build-gentoo`, after the PyInstaller step and before packaging, `.github/scripts/smoke_test.py` starts the bundled app with `QT_QPA_PLATFORM=offscreen`. The step fails if the app exits within 15 seconds and prints its output. A healthy app stays up on the first-run window. It checks imports, bundled data and Python start-up. It does not load the native window plugin, and it runs as root in the container jobs. The bundled app path comes from `smoke_binary` in the `build-standard` matrix, and is `dist/rudechat/rudechat` in the container jobs. `build-nix` runs the same script on `result/bin/rudechat`.
- **Minimum glibc:** after the smoke test, `build-debian-ubuntu` runs `.github/scripts/glibc_floor.py dist/rudechat 2.36`. It searches every file in the bundle for `GLIBC_x.y` version names, prints the newest one (the oldest glibc the bundle, and so the `.deb` and `.rpm`, runs on) and writes it to the job summary. It fails if that is newer than 2.36, the glibc of the Debian 12 build image. Once a run has shown the real value, lower the ceiling in the workflow to it, so a change that raises the minimum is stopped.
- **Fedora library check:** `build-fedora-rpm` installs only the libraries the `.rpm` lists under `Requires:`, then `.github/scripts/check_libs.py dist/rudechat` runs `ldd` over every program and library in the bundle, with the bundle's own folders on the search path, and fails on any `not found`, except for files named with `--optional` (the GTK theme plugin `libqgtk3.so`, which Qt skips when it can't load; the `.rpm` only lists `gtk3` under `Recommends:`). The Wayland libraries `libwayland-cursor` and `libwayland-egl` are in `Requires:`, so Qt's native Wayland plugin loads. A failure names the missing library and who needs it: add its package to `Requires:` (and the Debian dependencies). After that check the job installs Xvfb and runs the smoke test again with `SMOKE_QT_PLATFORM=xcb` under `xvfb-run`, which loads the real X11 plugin. The display server is installed last so its libraries can't hide a missing requirement.
- **Debian `Depends:`:** the `.deb` control file lists the runtime libraries the build job installs (EGL, GL, the xcb libraries, xkbcommon, dbus, fontconfig, freetype, glib, `libwayland-cursor0`, `libwayland-egl1`) and recommends `libgtk-3-0`, so a minimal Debian or Ubuntu install gets them. Nothing checks this list the way `check_libs.py` checks the `.rpm`, because the build job has all of them installed. When the Fedora check names a new library, add the Debian package for it here too.
- **Windows:** the job writes an Inno Setup script (`installer.iss`) and runs `iscc`. The script installs to `{autopf}\rudechat`, adds Start menu and desktop icons, and writes `release/rudechat-Windows-Setup.exe`. The workflow doesn't install Inno Setup, so it relies on `iscc` being on the runner already. I can't verify that from the repo.
- **Desktop file name:** every Linux package installs `rudechat.desktop`, and `__main__.py` calls `setDesktopFileName("rudechat")` and the notifier names `rudechat`. Keep the three the same: on Wayland the window's `app_id` is matched to that file for its icon and its dock entry. `tests/test_desktop_name.py` checks it.
- **Debian `.deb`:** it is built in its own job, in the `python:3.13-bookworm` container, and not on the runner's Python. The Python from `actions/setup-python` on `ubuntu-latest` is compiled for x86-64-v3 (BMI2 and AVX2), so a bundle made from it stops with "Illegal instruction" on CPUs older than Intel Haswell (2013). A tester found this on Ubuntu 24.04: the kernel log named `libpython3.13.so`, and `objdump` showed `rorx` at the faulting address. The container's Python is built for the plain x86-64 baseline, and its glibc (2.36) is older than the runner's (2.39), so the bundle also runs on older releases. The job installs the Qt/xcb libraries itself, because PyInstaller bundles only the libraries it finds at build time. The first run of this job is untested: check that the `.deb` installs and starts on Ubuntu, and try it on a CPU without AVX2 if you can. `dpkg-deb --build` packs the PyInstaller output into `/opt/rudechat`, links it as `/usr/local/bin/rudechat`, and adds a `.desktop` file and a 256 pixel icon. The control file declares `Architecture: amd64`, no dependencies, and `Maintainer: Your Name <you@example.com>`, which is a placeholder.
- **Fedora `.rpm`:** the job doesn't build its own bundle. It downloads the one `build-debian-ubuntu` made on Debian 12 (glibc 2.36), which that job keeps as the `bundle-linux-portable` artifact (a tarball, because an artifact zip loses file modes), checks that it starts on Fedora, and packages it. It used to build on `fedora:latest`, and a bundle linked to that Fedora's glibc (2.42 to 2.44 on Fedora 45) made RPM generate requirements such as `libc.so.6(GLIBC_2.43)` that Fedora 41 could not meet: "nothing provides libc.so.6(GLIBC_2.43)". The spec also sets `__requires_exclude_from` and `__provides_exclude_from` for `/opt/rudechat`, so nothing is generated from the bundled libraries and the package neither requires their versions nor provides `libQt6` and similar to other packages. Its explicit `Requires:` line names the system libraries it needs. The job writes the spec file by hand, with `%global debug_package %{nil}` and stripping disabled, and runs `rpmbuild -bb`. It copies `~/rpmbuild/RPMS/x86_64/*.rpm` to `release/rudechat-Fedora-x86_64.rpm`.
- **Arch package:** the job creates a `builder` user, writes a `PKGBUILD` and runs `makepkg -f`. The result is `release/rudechat-Arch-x86_64.pkg.tar.zst`.
- **Alpine musl tarball:** Alpine installs PyQt6 from its own packages (`py3-qt6`, plus `py3-requests`, `py3-tzlocal`, `py3-regex`, `py3-aiofiles`). Pip adds `irctokens`, `emoji`, `pyinstaller` and `pytz`, and installs RudeChat with `--no-deps`. The output is `release/rudechat-Linux-musl-x86_64.tar.gz`, which holds `dist/rudechat`.
- **Gentoo:** Gentoo has no binary package format that fits a PyInstaller bundle, so the job ships a tarball (`release/rudechat-Gentoo-x86_64.tar.gz`) and a `rudechat-bin-<version>.ebuild` (`4.2.1-r3` for version `4.2.1-3`). The ebuild declares the runtime libraries in `RDEPEND`, sets `RESTRICT="strip fetch"` and `QA_PREBUILT="*"`, and copies the bundle to `/opt/rudechat` with a `/usr/bin/rudechat` link. To use it, put both files in a local overlay, run `ebuild rudechat-bin-<version>.ebuild manifest`, and `emerge` it. The libraries come from the official Gentoo binary host (`--getbinpkg`) to avoid compiling Mesa and glib in CI. I haven't run this job yet, so check the first run, mainly the `emerge` atoms and `emerge-webrsync`.

On Linux runners the standard job first installs `libegl1`, `libxkbcommon-x11-0`, `libxcb-cursor0`, `libdbus-1-3` and `libasound2-dev`. The Fedora and Arch jobs install the matching packages for their distros. The Fedora job installs only the packages its `.rpm` requires (plus build tools), to run the smoke tests and the library check, since it builds nothing.

## What triggers CI

The `on:` block has two triggers:

- A push of a tag that matches `v*`.
- `workflow_dispatch`, which means a manual run from the Actions tab.

Pushes to branches and pull requests don't trigger a build. They run [`tests.yml`](../.github/workflows/tests.yml), which runs the test suite on Linux, macOS and Windows. The build workflow calls it too, and every build job waits for it to pass.

GitHub only shows the **Run workflow** button for workflow files that are on the default branch, `RudeChat4`. Until these files are merged there, start a build by pushing a tag.

## Artifacts

Every job uploads its `release/` output with `actions/upload-artifact@v4`:

| Artifact name | File inside |
| --- | --- |
| `installer-macos` | `rudechat-macOS.dmg` |
| `installer-windows` | `rudechat-Windows-Setup.exe` |
| `installer-debian-ubuntu` | `rudechat-Linux-amd64.deb` |
| `installer-fedora-rpm` | `rudechat-Fedora-x86_64.rpm` |
| `installer-arch-pkg` | `rudechat-Arch-x86_64.pkg.tar.zst` |
| `installer-linux-musl` | `rudechat-Linux-musl-x86_64.tar.gz` |
| `installer-gentoo` | `rudechat-Gentoo-x86_64.tar.gz`, `rudechat-bin-<version>.ebuild` |

On a tag build, once every build job has passed, the `release` job downloads these files and attaches them to a draft GitHub release for the tag. You write the notes and publish it. If a release for the tag already exists, the files are added to it, and files on a published release are never replaced. A manual run makes no release.

## Where the version is set

The version is typed once, in [`src/rudechat4/__init__.py`](../src/rudechat4/__init__.py):

```python
__version__ = "4.2.1-3"
```

That is version `4.2.1`, revision 3. Leave the `-3` off for a release with no revision. Everything else reads this line: `pyproject.toml`, `setup.py`, `flake.nix`, the app (including its CTCP replies) and the build workflow, through [`.github/scripts/version.py`](../.github/scripts/version.py).

Some formats don't allow `-` in a version, so they show the same release differently:

| Where | `4.2.1-3` appears as |
| --- | --- |
| Python package metadata | `4.2.1.post3` |
| `.rpm` and Arch | version `4.2.1`, release `3` |
| Gentoo ebuild | `4.2.1-r3` |
| macOS bundle (py2app) | `4.2.1`, build `4.2.1.3` |

## Making a release

The tag is `v` followed by the version, such as `v4.2.1-4`. A tag without the `v` doesn't start a build, and a tag that doesn't match the code fails it.

1. Push your branch and wait for the Tests workflow to pass.
2. Change `__version__`, commit and push.
3. Tag that commit and push the tag:

   ```bash
   git tag v4.2.1-4
   git push origin v4.2.1-4
   ```

4. Wait for the build in the Actions tab. It ends by making a draft release with every installer attached.
5. Open the draft on the Releases page, paste the release notes and publish it.

If you create the tag from GitHub's release page instead, set **Target** to the branch you are releasing. It defaults to `RudeChat4`.

If a build fails before you publish the release, fix the code, then delete the tag and make it again:

```bash
git tag -d v4.2.1-4
git push origin :refs/tags/v4.2.1-4
```

Don't move a tag that people may already have downloaded from. Release the next revision instead.
