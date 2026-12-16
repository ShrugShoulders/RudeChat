{
  description = "RudeChat, a Python IRC client built with PyQt6";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs = { self, nixpkgs }:
    let
      systems = [ "x86_64-linux" "aarch64-linux" ];
      version = builtins.head (builtins.match ''.*__version__ = "([^"]+)".*''
        (builtins.readFile ./src/rudechat4/__init__.py));

      forAll = f: nixpkgs.lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});

      # The nixpkgs names for the dependencies in pyproject.toml, for the package and the shell.
      pythonDeps = ps: with ps; [
        aiofiles
        certifi
        cryptography
        emoji
        irctokens
        pyqt6
        pytz
        pyspellchecker
        regex
        requests
        tzlocal
      ];
    in
    {
      packages = forAll (pkgs:
        let
          python = pkgs.python313Packages;
        in
        {
          default = python.buildPythonApplication {
            pname = "rudechat";
            inherit version;
            pyproject = true;
            src = ./.;

            build-system = [ python.setuptools python.wheel ];

            nativeBuildInputs = [
              pkgs.qt6.wrapQtAppsHook
              pkgs.copyDesktopItems
            ];
            buildInputs = [
              pkgs.qt6.qtbase
              pkgs.qt6.qtwayland
            ];

            # pyproject.toml gives no versions. nixpkgs pins its own.
            dependencies = pythonDeps python;

            # Python apps wrap the Qt environment into their own wrapper instead of the hook's.
            dontWrapQtApps = true;
            preFixup = ''
              makeWrapperArgs+=("''${qtWrapperArgs[@]}")
            '';

            desktopItems = [
              (pkgs.makeDesktopItem {
                name = "rudechat";
                desktopName = "RudeChat";
                comment = "IRC client";
                exec = "rudechat";
                icon = "rudechat";
                categories = [ "Network" "Chat" "InstantMessaging" ];
              })
            ];
            postInstall = ''
              install -Dm644 src/rudechat4/Resources/Icons/rude_icon_round.png \
                $out/share/icons/hicolor/256x256/apps/rudechat.png
            '';

            doCheck = false;

            meta = {
              description = "Python IRC client designed to be fast, portable, and fun";
              homepage = "https://github.com/ShrugShoulders/RudeChat";
              license = nixpkgs.lib.licenses.gpl3Only;
              mainProgram = "rudechat";
              platforms = systems;
            };
          };
        });

      devShells = forAll (pkgs: {
        default = pkgs.mkShell {
          packages = [
            (pkgs.python313.withPackages pythonDeps)
          ];
          shellHook = ''
            export PYTHONPATH="$PWD/src:$PYTHONPATH"
            export QT_PLUGIN_PATH="${pkgs.qt6.qtbase}/${pkgs.qt6.qtbase.qtPluginPrefix}:${pkgs.qt6.qtwayland}/${pkgs.qt6.qtbase.qtPluginPrefix}"
          '';
        };
      });
    };
}
