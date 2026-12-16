#!/usr/bin/env python3
"""Copies the default config files into the user's config folder on first run."""
import os
import shutil

from rudechat4.global_variables import G_CONFIG_DIR, G_SOURCE_DIR

def CopyConfigs():
    """Seed the config folder with the files from DefaultConfig.

        Copies ``DefaultConfig/`` into ``G_CONFIG_DIR`` only when that folder is
        empty, so existing user configs are never overwritten. The destination
        folder must already exist; ``os.listdir`` raises if it doesn't.

        Files are copied without their permission bits. ``shutil.copytree`` would copy
        them, and when the package is read-only (the Nix store is) the config folder would
        become read-only too, so the app could not write its log or any other file there.
    """
    source_dir = G_SOURCE_DIR + "/DefaultConfig"
    dest_dir = G_CONFIG_DIR

    if len(os.listdir(dest_dir)) == 0:
        for folder, _, files in os.walk(source_dir):
            target = os.path.join(dest_dir, os.path.relpath(folder, source_dir))
            os.makedirs(target, exist_ok=True)
            for name in files:
                shutil.copyfile(os.path.join(folder, name), os.path.join(target, name))