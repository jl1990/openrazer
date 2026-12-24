# SPDX-License-Identifier: GPL-2.0-or-later
"""Profile tests use an isolated config home and a regular file standing in for sysfs."""
import hashlib
import json
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from openrazer_daemon.analog import profiles
from openrazer_daemon.analog.profiles import Profiles


@pytest.fixture
def keyboard(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    control = tmp_path / "key_thresholds"
    control.write_bytes(bytes(62) + bytes([143, 111, 121, 82]) + bytes(62))
    return SimpleNamespace(
        serial="FAKE_KEYBOARD",
        get_device_mode=Mock(return_value="0:0"),
        get_driver_path=lambda name: str(tmp_path / name),
        pairs=lambda: tuple(control.read_bytes()[62:66]),
        reset=lambda: control.write_bytes(bytes(62) + bytes([143, 111, 121, 82]) + bytes(62)),
    )


def legacy(tmp_path, keyboard, pair):
    digest = hashlib.sha256(keyboard.serial.encode()).hexdigest()
    filename = tmp_path / "polychromatic" / "analog" / (digest + ".json")
    filename.parent.mkdir(parents=True)
    filename.write_text(json.dumps({"version": 1, "saved": {"A": pair}, "original": {"A": [2.678, 2.414]}}))
    return filename


def test_import_once_then_restore(keyboard, tmp_path):
    source = legacy(tmp_path, keyboard, [2.678, 2.0])
    original = source.read_bytes()
    store = Profiles(keyboard)
    dest = tmp_path / "openrazer" / "analog" / source.name
    assert dest.is_file() and dest.stat().st_mode & 0o077 == 0
    assert keyboard.serial not in str(dest) + dest.read_text()
    assert store.info() == {"remembered": ["A"], "restorable": ["A"]}
    assert store.reapply() == 1
    assert keyboard.pairs() == (143, 61, 121, 82)
    assert store.restore(["A"]) == 1
    assert keyboard.pairs() == (143, 111, 121, 82)
    assert source.read_bytes() == original
    assert Profiles(keyboard).reapply() == 0  # Empty profile must still prevent a second migration.


def test_temporary_and_persistent_are_separate(keyboard):
    store = Profiles(keyboard)
    assert store.apply(["A", "A", "S"], release=2.) == 2
    assert keyboard.pairs() == (143, 61, 121, 61)
    assert store.apply(["S"], release=2., remember=True) == 1
    assert store.info() == {"remembered": ["S"], "restorable": ["A", "S"]}
    keyboard.reset()
    assert store.reapply() == 2
    assert keyboard.pairs() == (143, 61, 121, 61)
    keyboard.reset()
    restored = Profiles(keyboard)
    assert restored.reapply() == 1
    assert keyboard.pairs() == (143, 111, 121, 61)
    assert restored.restore(["A", "S"]) == 1
    assert keyboard.pairs() == (143, 111, 121, 82)


def test_same_quantized_value_does_not_write(keyboard):
    store = Profiles(keyboard)
    store.apply(["A"], release=2., remember=True)
    with patch.object(profiles, "set_key_thresholds") as write:
        store.reapply()
        store.apply(["A"], release=2.002)
        write.assert_not_called()
    assert Profiles(keyboard).reapply() == 0


@pytest.mark.parametrize("pair", [[2.3, 2.5], [2.678, float('nan')], [2.0, False], [2.0], None])
def test_bad_import_never_writes(keyboard, tmp_path, pair):
    legacy(tmp_path, keyboard, pair)
    with pytest.raises(ValueError):
        Profiles(keyboard)
    assert not (tmp_path / "openrazer").exists()


def test_invalid_last_key_does_not_apply_first(keyboard):
    store = Profiles(keyboard)
    with patch.object(profiles, "set_key_thresholds") as write:
        with pytest.raises(ValueError):
            store.apply(["A", "S"], release=2.45)
        with pytest.raises(ValueError):
            store.apply(["A", "F1"], release=2.0)
        keyboard.get_device_mode.return_value = "3:0"
        with pytest.raises(RuntimeError):
            store.apply(["A"], release=2.0)
        write.assert_not_called()


def test_usb_failure_even_after_write_rolls_back(keyboard):
    store = Profiles(keyboard)
    real_write = profiles.set_key_thresholds

    def fail_after_write(device, key, press, release):
        real_write(device, key, press, release)
        if key == 32 and release == 61:
            raise OSError("readback failed")

    with patch.object(profiles, "set_key_thresholds", side_effect=fail_after_write), pytest.raises(OSError):
        store.apply(["A", "S"], release=2., remember=True)
    assert keyboard.pairs() == (143, 111, 121, 82)
    assert store.info() == {"remembered": [], "restorable": []}


def test_file_failure_preserves_previous_profile_and_hardware(keyboard, tmp_path):
    store = Profiles(keyboard)
    store.apply(["A"], release=2., remember=True)
    path = next((tmp_path / "openrazer" / "analog").iterdir())
    before = path.read_bytes()
    with patch("os.replace", side_effect=OSError("disk full")), pytest.raises(OSError):
        store.apply(["A", "S"], release=1.98, remember=True)
    assert keyboard.pairs() == (143, 61, 121, 82)
    assert store.info() == {"remembered": ["A"], "restorable": ["A"]}
    assert list(path.parent.iterdir()) == [path]
    assert path.read_bytes() == before


def test_generated_fallback_serial_is_session_only(keyboard):
    keyboard.serial = "UNKNOWN_15320266_0000"
    store = Profiles(keyboard)
    with pytest.raises(ValueError):
        store.apply(["A"], release=2.0, remember=True)
    assert store.apply(["A"], release=2.0) == 1
    assert store.restore(["A"]) == 1


def test_public_key_names_are_normalized(keyboard):
    store = Profiles(keyboard)
    assert store.apply(["a"], release=2.) == 1
    assert store.info()["restorable"] == ["A"]
    assert store.restore(["a"]) == 1
    with pytest.raises(ValueError):
        store.apply([], release=2.)


def test_separate_serials_never_share_profiles(keyboard):
    store = Profiles(keyboard)
    store.apply(["A"], release=2., remember=True)
    keyboard.serial = "ANOTHER_KEYBOARD"
    assert Profiles(keyboard).info() == {"remembered": [], "restorable": []}
