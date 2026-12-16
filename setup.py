"""Settings for the macOS app build (py2app).

The package's name, version, dependencies and entry point are all in pyproject.toml.
"""
import platform

from setuptools import setup

VERSION = '4.2.2'
APP = ['src/rudechat4/__main__.py']
OPTIONS = {
    'iconfile': 'src/rudechat4/Resources/Icons/rude.icns',
    'excludes': ['rubicon', 'setuptools'],
    'plist': {
        'CFBundleName': 'RudeChat',
        'CFBundleDisplayName': 'RudeChat',
        'CFBundleGetInfoString': 'RudeChat',
        'CFBundleIdentifier': 'io.github.ShrugShoulders.rudechat',
        'CFBundleVersion': VERSION,
        'CFBundleShortVersionString': VERSION,
        'CFBundleIconFile': 'rude.icns',
    }
}

if platform.system() == 'Darwin':
    setup(app=APP, options={'py2app': OPTIONS}, setup_requires=['py2app'])
else:
    setup()
