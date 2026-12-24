# SPDX-License-Identifier: GPL-2.0-or-later
"""Opt-in analog profiles selected by exact process basename for this user."""

from copy import deepcopy
import json
import logging
import os
from pathlib import Path

from .profiles import config_root, save_json, serial_hash
from .spec import normalize


_PROC = Path("/proc")
_LOG = logging.getLogger(__name__)


def _running(names):
    """Keep only matching names. Never inspect arguments, environment or windows."""
    uid = os.getuid()
    matches = set()
    wine_names = {name for name in names if name.lower().endswith(".exe")}
    try:
        entries = os.scandir(_PROC)
    except OSError:
        return matches
    with entries:
        for entry in entries:
            if not entry.name.isdecimal():
                continue
            try:
                if entry.stat(follow_symlinks=False).st_uid != uid:
                    continue
                process = Path(entry.path)
                exe = os.path.basename(os.readlink(process / "exe"))
                if exe in names:
                    matches.add(exe)
                # Wine often exposes its loader as exe, the game as comm.
                # Never interpret a truncated comm as a prefix match.
                if wine_names:
                    name = os.fsdecode((process / "comm").read_bytes().removesuffix(b"\n"))
                    if name in wine_names:
                        matches.add(name)
            except OSError:
                # A process can exit or become inaccessible between any two reads.
                continue
            if len(matches) == len(names):
                break
    return matches


def validate_rules(mapping):
    if not isinstance(mapping, dict) or len(mapping) > 128:
        raise ValueError("Expected at most 128 application profiles")
    result = {}
    for name, options in mapping.items():
        if (not isinstance(name, str) or not name or not name.isprintable()
                or name != name.strip() or name in (".", "..") or len(os.fsencode(name)) > 255
                or any(c in name for c in "/\\*?[]")):
            raise ValueError("Use an executable basename without paths or wildcards")
        if not isinstance(options, dict):
            raise ValueError("Expected analog profile options")
        if 'calibrate' in options:
            raise ValueError("Calibration is only available in a manual session")
        result[name] = normalize(options)
    return result


class Rules:
    """A missing or invalid file must never switch the keyboard to analog mode."""

    def __init__(self, serial):
        self.path = config_root() / (serial_hash(serial) + ".rules.json")
        self._rules = {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or type(data.get("version")) is not int or data["version"] != 1:
                raise ValueError("Unsupported application profile format")
            self._rules = validate_rules(data.get("rules"))
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError, RecursionError):
            _LOG.warning("Could not load analog application profiles. Automatic switching disabled.")

    def get(self):
        return deepcopy(self._rules)

    def set(self, mapping):
        new = validate_rules(mapping)
        save_json(self.path, {"version": 1, "rules": new})
        self._rules = new

    def poll(self):
        """Use consistent priority independent of PID order and JSON serialization."""
        if not self._rules:
            return None
        name = min(_running(self._rules), default=None)
        return (name, deepcopy(self._rules[name])) if name else None
