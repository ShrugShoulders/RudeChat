import os
import pathlib
import subprocess
import sys
import unittest

from rudechat4 import __version__

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / ".github" / "scripts" / "version.py"


def run_script(**extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GITHUB_")}
    env.update(extra)
    return subprocess.run([sys.executable, str(SCRIPT)], env=env, capture_output=True, text=True)


class OneVersion(unittest.TestCase):

    def test_the_script_reads_the_version_the_app_reports(self):
        result = run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"VERSION={__version__}\n", result.stdout)

    def test_the_matching_tag_passes(self):
        result = run_script(GITHUB_REF_TYPE="tag", GITHUB_REF_NAME=f"v{__version__}")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_a_tag_that_does_not_match_fails(self):
        for tag in (__version__, "v0.0.1", f"v{__version__}-99"):
            with self.subTest(tag=tag):
                result = run_script(GITHUB_REF_TYPE="tag", GITHUB_REF_NAME=tag)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(f"v{__version__}", result.stderr)

    def test_a_branch_name_is_not_checked(self):
        result = run_script(GITHUB_REF_TYPE="branch", GITHUB_REF_NAME="RudeChat4.2")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_no_other_file_types_the_version_out(self):
        number = __version__.split("-")[0]
        for name in ("pyproject.toml", "setup.py", "flake.nix", ".github/workflows/build-installers.yml",
                     "src/rudechat4/__main__.py", "src/rudechat4/Client/client_ctcp.py"):
            with self.subTest(file=name):
                self.assertNotIn(number, (ROOT / name).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
