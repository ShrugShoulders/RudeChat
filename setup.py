"""Settings for the macOS app build (py2app).

The package's name, version, dependencies and entry point are all in pyproject.toml.
"""
import pathlib
import platform
import re

from setuptools import setup

INIT = pathlib.Path(__file__).parent / 'src' / 'rudechat4' / '__init__.py'
VERSION, REVISION = re.search(r'^__version__ = "([\d.]+)(?:-(\d+))?"', INIT.read_text(), re.M).groups()
BUILD = f'{VERSION}.{REVISION}' if REVISION else VERSION  # macOS allows only digits and dots
APP = ['src/rudechat4/__main__.py']
OPTIONS = {
    'iconfile': 'src/rudechat4/Resources/Icons/rude.icns',
    'excludes': ['rubicon', 'setuptools'],
    'plist': {
        'CFBundleName': 'RudeChat',
        'CFBundleDisplayName': 'RudeChat',
        'CFBundleGetInfoString': 'RudeChat',
        'CFBundleIdentifier': 'io.github.ShrugShoulders.rudechat',
        'CFBundleVersion': BUILD,
        'CFBundleShortVersionString': VERSION,
        'CFBundleIconFile': 'rude.icns',
    }
}

if platform.system() == 'Darwin':
    setup(app=APP, options={'py2app': OPTIONS}, setup_requires=['py2app'])
else:
    setup()
