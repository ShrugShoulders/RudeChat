"""The name the app gives the desktop must be the name of the .desktop file the packages install."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def declared_name():
    source = (ROOT / "src" / "rudechat4" / "__main__.py").read_text(encoding="utf-8")
    return re.search(r'setDesktopFileName\("([^"]+)"\)', source).group(1)


class DesktopName(unittest.TestCase):
    def test_every_package_installs_the_file_the_app_names(self):
        workflow = ROOT / ".github" / "workflows" / "build-installers.yml"
        files = re.findall(r"share/applications/([\w.-]+\.desktop)", workflow.read_text(encoding="utf-8"))
        self.assertTrue(files, "no .desktop file found in the workflow")
        self.assertEqual(set(files), {f"{declared_name()}.desktop"})

    def test_the_nix_package_uses_the_same_name(self):
        flake = (ROOT / "flake.nix").read_text(encoding="utf-8")
        self.assertIn(f'name = "{declared_name()}";', flake)

    def test_the_notification_names_the_same_entry(self):
        source = (ROOT / "src" / "rudechat4" / "GUI" / "desktop_notify.py").read_text(encoding="utf-8")
        self.assertIn(f'"desktop-entry": "{declared_name()}"', source)


if __name__ == "__main__":
    unittest.main()
