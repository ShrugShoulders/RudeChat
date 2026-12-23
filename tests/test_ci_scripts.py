"""The CI helper scripts in .github/scripts: the glibc floor and the missing-library check."""
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent.parent / ".github" / "scripts"


def load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


glibc_floor = load("glibc_floor")
check_libs = load("check_libs")


class Bundle(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)

    def elf(self, name, body):
        path = os.path.join(self.folder, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(b"\x7fELF" + body)
        return path

    def run_script(self, module, *args):
        with mock.patch.object(sys, "argv", ["script", *args]), mock.patch("builtins.print") as shown:
            code = module.main()
        return code, "\n".join(str(call.args[0]) for call in shown.call_args_list if call.args)


class GlibcFloor(Bundle):
    def test_the_newest_version_in_the_bundle_is_reported(self):
        self.elf("a.so", b"\0GLIBC_2.17\0GLIBC_2.34\0GLIBC_PRIVATE\0")
        self.elf("lib/b.so", b"\0GLIBC_2.28\0GLIBC_2.35.1\0")
        code, text = self.run_script(glibc_floor, self.folder)
        self.assertEqual(code, 0)
        self.assertIn("glibc 2.35.1 or newer", text)
        self.assertIn("b.so", text)

    def test_versions_compare_as_numbers_not_text(self):
        self.elf("a.so", b"\0GLIBC_2.9\0GLIBC_2.17\0")
        self.assertIn("glibc 2.17 or newer", self.run_script(glibc_floor, self.folder)[1])

    def test_a_ceiling_below_the_newest_version_fails(self):
        self.elf("a.so", b"\0GLIBC_2.38\0")
        self.assertEqual(self.run_script(glibc_floor, self.folder, "2.36")[0], 1)
        self.assertEqual(self.run_script(glibc_floor, self.folder, "2.38")[0], 0)

    def test_files_that_are_not_programs_are_ignored(self):
        with open(os.path.join(self.folder, "notes.txt"), "wb") as handle:
            handle.write(b"GLIBC_2.99")
        self.elf("a.so", b"\0GLIBC_2.17\0")
        self.assertIn("glibc 2.17 or newer", self.run_script(glibc_floor, self.folder)[1])

    def test_a_folder_with_no_versions_fails(self):
        self.elf("a.so", b"nothing here")
        self.assertEqual(self.run_script(glibc_floor, self.folder)[0], 1)


class CheckLibs(Bundle):
    def ldd(self, outputs):
        def run(command, **kwargs):
            return subprocess.CompletedProcess(command, 0, outputs.get(os.path.basename(command[1]), ""), "")
        return mock.patch.object(check_libs.subprocess, "run", side_effect=run)

    def test_a_library_that_is_not_found_is_reported_with_who_needs_it(self):
        self.elf("lib/libqxcb.so", b"")
        self.elf("app", b"")
        with self.ldd({"libqxcb.so": "\tlibxcb-cursor.so.0 => not found\n\tlibc.so.6 => /lib/libc.so.6 (0x1)\n"}):
            code, text = self.run_script(check_libs, self.folder)
        self.assertEqual(code, 1)
        self.assertIn("libxcb-cursor.so.0", text)
        self.assertIn("libqxcb.so", text)
        self.assertNotIn("libc.so.6", text)

    def test_an_optional_plugin_may_miss_libraries(self):
        self.elf("plugins/libqgtk3.so", b"")
        self.elf("app", b"")
        with self.ldd({"libqgtk3.so": "\tlibgtk-3.so.0 => not found\n"}):
            code, text = self.run_script(check_libs, self.folder, "--optional", "libqgtk3.so")
            self.assertEqual(code, 0)
            self.assertIn("(optional) libgtk-3.so.0", text)
            self.assertEqual(self.run_script(check_libs, self.folder)[0], 1)  # Without the option it still fails

    def test_a_bundle_with_everything_passes(self):
        self.elf("app", b"")
        with self.ldd({"app": "\tlibc.so.6 => /lib/libc.so.6 (0x1)\n"}):
            self.assertEqual(self.run_script(check_libs, self.folder)[0], 0)

    def test_the_bundles_own_library_folders_are_on_the_search_path(self):
        self.elf("lib/libone.so.1", b"")
        self.elf("app", b"")
        with self.ldd({}) as run:
            self.run_script(check_libs, self.folder)
        paths = run.call_args.kwargs["env"]["LD_LIBRARY_PATH"].split(os.pathsep)
        self.assertIn(os.path.join(os.path.realpath(self.folder), "lib"), [os.path.realpath(p) for p in paths])


if __name__ == "__main__":
    unittest.main()


class PackageRequirements(unittest.TestCase):
    """The .deb and the .rpm must name the system libraries the bundle links to."""
    WORKFLOW = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "build-installers.yml").read_text(encoding="utf-8")

    def test_the_deb_depends_on_the_libraries_the_build_installs(self):
        control = next(line for line in self.WORKFLOW.splitlines() if line.strip().startswith("Depends: libegl1"))
        for package in ("libegl1", "libgl1", "libxkbcommon-x11-0", "libxcb-cursor0", "libdbus-1-3", "libfontconfig1",
                        "libfreetype6", "libglib2.0-0", "libwayland-cursor0", "libwayland-egl1"):
            self.assertIn(package, control)

    def test_the_rpm_requires_the_wayland_libraries(self):
        requires = next(line for line in self.WORKFLOW.splitlines() if line.strip().startswith("Requires:       mesa-libGL"))
        self.assertIn("libwayland-cursor", requires)
        self.assertIn("libwayland-egl", requires)
