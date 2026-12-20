"""Play a sound file on macOS, Windows and Linux, with the player each system already has.

``check_sound_file`` says whether a file can be played here, and ``play_sound_file`` plays it and waits until it
ends, so call it from a thread. Nothing here needs an extra package.
"""
import logging
import os
import shutil
import subprocess
import sys

# WAV plays everywhere. The others play where the system's player reads them: macOS plays all of these,
# Linux depends on the player found (``paplay`` and ``pw-play`` read WAV, OGG and FLAC, ``ffplay`` reads all).
SOUND_EXTENSIONS = ('.wav', '.mp3', '.ogg', '.flac', '.aiff', '.aif', '.m4a')
WINDOWS_EXTENSIONS = ('.wav',)

# Linux players in the order tried, with the arguments before the file name.
LINUX_PLAYERS = (
    ('paplay', []),
    ('pw-play', []),
    ('ffplay', ['-nodisp', '-autoexit', '-loglevel', 'quiet']),
    ('play', ['-q']),
    ('aplay', ['-q']),
)

FILE_FILTER = "Sound files (*.wav *.mp3 *.ogg *.flac *.aiff *.aif *.m4a);;All files (*)"
WINDOWS_FILE_FILTER = "WAV files (*.wav);;All files (*)"


def file_filter():
    """The file dialog's filter for this system."""
    return WINDOWS_FILE_FILTER if sys.platform == "win32" else FILE_FILTER


def check_sound_file(path):
    """Why ``path`` can't be used as a notification sound on this system, or None when it can."""
    path = (path or "").strip()
    if not path:
        return "No sound file is set."
    if not os.path.isfile(path):
        return f"The sound file {path} doesn't exist."
    allowed = WINDOWS_EXTENSIONS if sys.platform == "win32" else SOUND_EXTENSIONS
    extension = os.path.splitext(path)[1].lower()
    if extension not in allowed:
        kinds = ", ".join(allowed)
        return f"{extension or 'That file'} isn't a sound format this system plays. Use one of: {kinds}."
    return None


def linux_player(extension=""):
    """``(program, leading arguments)`` of the first player installed that reads ``extension``, or None."""
    for program, arguments in LINUX_PLAYERS:
        if program == "aplay" and extension not in (".wav", ""):
            continue
        if shutil.which(program):
            return program, arguments
    return None


def play_sound_file(path):
    """Play ``path`` and wait until it ends. Returns an error text, or None when it played."""
    problem = check_sound_file(path)
    if problem:
        return problem
    extension = os.path.splitext(path)[1].lower()
    try:
        if sys.platform == "win32":
            import winsound
            winsound.PlaySound(path, winsound.SND_FILENAME)
        elif sys.platform == "darwin":
            if not shutil.which("afplay"):
                return "afplay was not found."
            subprocess.run(["afplay", path], check=False)  # An argument list, no shell: spaces in the path are safe.
        else:
            player = linux_player(extension)
            if player is None:
                return "No sound player was found. Install pipewire-utils, pulseaudio-utils or ffmpeg."
            program, arguments = player
            subprocess.run([program, *arguments, path], check=False,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as e:
        logging.error(f"Could not play {path}: {e}")
        return str(e)
    return None
