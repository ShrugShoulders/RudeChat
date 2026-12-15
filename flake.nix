{
  description = "RudeChat, a Python IRC client built with PyQt6";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs = { self, nixpkgs }:
    let
      systems = [ "x86_64-linux" "aarch64-linux" ];
      forAll = f: nixpkgs.lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});
    in
    {
      packages = forAll (pkgs:
        let
          python = pkgs.python313Packages;
        in
        {
          default = python.buildPythonApplication {
            pname = "rudechat";
            version = "4.2.0";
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

            # The versions in pyproject.toml are lower bounds. nixpkgs pins its own.
            dependencies = with python; [
              aiofiles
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
            (pkgs.python313.withPackages (ps: with ps; [
              aiofiles cryptography emoji irctokens pyqt6 pyspellchecker pytz regex requests tzlocal
            ]))
          ];
          shellHook = ''
            export PYTHONPATH="$PWD/src:$PYTHONPATH"
            export QT_PLUGIN_PATH="${pkgs.qt6.qtbase}/${pkgs.qt6.qtbase.qtPluginPrefix}:${pkgs.qt6.qtwayland}/${pkgs.qt6.qtbase.qtPluginPrefix}"
          '';
        };
      });
    };
}
