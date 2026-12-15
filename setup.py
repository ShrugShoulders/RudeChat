from setuptools import setup, find_namespace_packages
import platform

PKGS = [
    'rudechat4',
    'rudechat4.Client',
    'rudechat4.Components',
    'rudechat4.GUI',
    'rudechat4.Util'
]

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

def isMac():
    return platform.system() == 'Darwin'

setup(
    packages = find_namespace_packages(where='src'),
    package_dir={"": "src"},
    include_package_data=True,
    python_requires='>=3.13',
    scripts=["src/rudechat4/__main__.py"],
    install_requires=[
        'pytz',
        'pyspellchecker',
        'cryptography',
        'regex',
        'irctokens',
        'aiofiles',
        'tzlocal',
        'emoji',
        'PyQt6',
        'requests',
        'pyobjc-core; sys_platform == "darwin"',
    ],
    classifiers=[
        "Programming Language :: Python :: 3",
        "Programming Language :: Python :: 3.13",
        "License :: OSI Approved :: GNU General Public License v3 (GPLv3)",
        "Operating System :: OS Independent",
    ],
    entry_points={
        'console_scripts': [
            'rudechat=rudechat4.__main__:__main__',
        ],
    },
    app = ['src/rudechat4/__main__.py'] if isMac() else [],
    data_files = [],
    options = {'py2app': OPTIONS} if isMac() else {},
    setup_requires = ['py2app'] if isMac() else []
)