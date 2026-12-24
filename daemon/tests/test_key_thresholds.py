# SPDX-License-Identifier: GPL-2.0-or-later

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import dbus

from openrazer_daemon.dbus_services.dbus_methods import get_key_thresholds, set_key_thresholds
from openrazer_daemon.hardware.keyboards import RazerHuntsmanV2Analog


class ThresholdTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "key_thresholds"
        self.device = object.__new__(RazerHuntsmanV2Analog)
        self.device._is_closed = True
        self.device._device_path = directory.name
        self.device.logger = Mock()
        self.device.add_dbus_method = Mock()

    def test_feature_tracks_driver(self):
        for supported in (False, True):
            if supported:
                self.path.touch()
            self.device.methods_internal = []
            self.device.load_methods()
            for method in ('get_key_thresholds', 'set_key_thresholds'):
                self.assertEqual(method in self.device.methods_internal, supported)

    def test_binary_dbus(self):
        self.assertEqual((get_key_thresholds.in_sig, get_key_thresholds.out_sig), ('y', 'yy'))
        self.assertEqual(set_key_thresholds.in_sig, 'yyy')
        self.path.write_bytes(bytes(128))
        set_key_thresholds(self.device, dbus.Byte(31), dbus.Byte(143), dbus.Byte(111))
        self.assertEqual(self.path.read_bytes(), bytes(62) + bytes([143, 111]) + bytes(64))
        self.assertEqual(get_key_thresholds(self.device, dbus.Byte(31)), (143, 111))

    def test_reject_invalid_bounds_before_write(self):
        for pair in [(14, 5), (251, 5), (143, 4), (143, 134)]:
            with self.assertRaises(ValueError):
                set_key_thresholds(self.device, 31, *pair)

    def test_short_io(self):
        self.path.write_bytes(bytes(63))
        with self.assertRaises(OSError):
            get_key_thresholds(self.device, 31)
        with patch('os.pwrite', return_value=1), self.assertRaises(OSError):
            set_key_thresholds(self.device, 31, 143, 111)
