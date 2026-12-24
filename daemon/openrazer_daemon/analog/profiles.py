# SPDX-License-Identifier: GPL-2.0-or-later
"""Per-device threshold transactions in RAM, with optional per-user persistence."""

import hashlib
import json
import os
import tempfile
from contextlib import ExitStack
from pathlib import Path
from typing import NamedTuple

from openrazer_daemon.dbus_services.dbus_methods.chroma_keyboard import get_key_thresholds, set_key_thresholds

from .spec import KEY_IDS, decode, encode, key_names


def config_root():
    home = os.environ.get("XDG_CONFIG_HOME")
    base = Path(home) if home and os.path.isabs(home) else Path.home() / ".config"
    return base / "openrazer" / "analog"


def serial_hash(serial):
    """Match legacy filenames. Generated serials can change after a replug."""
    if not serial or serial.startswith("UNKNOWN_"):
        raise ValueError("A stable serial number is required to remember settings")
    return hashlib.sha256(serial.encode("utf-8")).hexdigest()


def save_json(path, data):
    """Publish a complete file with owner-only permissions, or keep the previous one."""
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8", delete=False) as tmp:
        try:
            json.dump(data, tmp, allow_nan=False, sort_keys=True, indent=2)
            tmp.flush()
            os.fsync(tmp.fileno())
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


class _Entry(NamedTuple):
    # Store quantized pairs so comparisons, partial edits and rollback are exact.
    original: tuple
    current: tuple
    remember: bool


def _pair(values):
    if not isinstance(values, (tuple, list)) or len(values) != 2:
        raise ValueError("Invalid keyboard threshold pair")
    return encode(*values)


def _keys(keys):
    # Profiles are sets of positions. Axis mappings, in contrast, require unique keys.
    if isinstance(keys, (list, tuple)) and all(isinstance(k, str) for k in keys):
        keys = list(dict.fromkeys(k.upper() for k in keys))
    return key_names(keys)


def _load(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    if (not isinstance(data, dict) or type(data.get("version")) is not int or data["version"] != 1
            or not isinstance(data.get("saved"), dict) or not isinstance(data.get("original"), dict)
            or data["saved"].keys() != data["original"].keys() or data["saved"].keys() - KEY_IDS.keys()):
        raise ValueError("Invalid keyboard threshold profile")
    return {key: _Entry(_pair(data["original"][key]), _pair(data["saved"][key]), True)
            for key in data["saved"]}


def _document(entries):
    saved = {k: v for k, v in entries.items() if v.remember}
    return {"version": 1,
            "saved": {k: decode(*v.current) for k, v in saved.items()},
            "original": {k: decode(*v.original) for k, v in saved.items()}}


class Profiles:
    """One working profile per attached keyboard, owned by the daemon."""

    def __init__(self, device):
        self.device = device
        self._entries = {}
        self._path = None
        try:
            name = serial_hash(device.serial) + ".json"
        except ValueError:
            return

        self._path = config_root() / name
        legacy = self._path.parents[2] / "polychromatic" / "analog" / name
        if self._path.exists():
            self._entries = _load(self._path)
        elif legacy.is_file():
            self._entries = _load(legacy)
            # Never remove the old profile. Even an empty new profile takes precedence.
            save_json(self._path, _document(self._entries))

    def info(self):
        return {"remembered": sorted(k for k, v in self._entries.items() if v.remember),
                "restorable": sorted(self._entries)}

    def _read(self, keys):
        if keys and self.device.get_device_mode() != "0:0":
            raise RuntimeError("Return to hardware mode before applying thresholds")
        pairs = {}
        for key in keys:
            pair = get_key_thresholds(self.device, KEY_IDS[key])
            if encode(*decode(*pair)) != pair:
                raise ValueError("Original thresholds cannot be restored safely")
            pairs[key] = pair
        return pairs

    def _commit(self, before, entries):
        """Apply a validated batch. On failure roll back even the last attempted transfer."""
        with ExitStack() as undo:
            for key, current in before.items():
                target = entries[key].current if key in entries else self._entries[key].original
                if current != target:
                    undo.callback(set_key_thresholds, self.device, KEY_IDS[key], *current)
                    set_key_thresholds(self.device, KEY_IDS[key], *target)
            if entries is not self._entries:
                doc = _document(entries)
                if doc != _document(self._entries):
                    save_json(self._path, doc)
            self._entries = entries
            undo.pop_all()
        return len(before)

    def apply(self, keys, press=None, release=None, remember=False):
        if type(remember) is not bool or (remember and self._path is None):
            raise ValueError("Invalid persistence request")
        before = self._read(_keys(keys))
        entries = self._entries.copy()
        for key, pair in before.items():
            down, up = decode(*pair)
            current = encode(down if press is None else press, up if release is None else release)
            original = entries[key].original if key in entries else pair
            entries[key] = _Entry(original, current, remember)
        return self._commit(before, entries)

    def restore(self, keys):
        before = self._read([key for key in _keys(keys) if key in self._entries])
        return self._commit(before, {k: v for k, v in self._entries.items() if k not in before})

    def reapply(self):
        """Restore both saved and session-specific RAM edits after a mode change."""
        return self._commit(self._read(self._entries), self._entries)
