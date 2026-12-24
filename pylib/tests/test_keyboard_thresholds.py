# SPDX-License-Identifier: GPL-2.0-or-later

import unittest
from unittest.mock import Mock, call

from openrazer.client.constants import HUNTSMAN_KEY_IDS
from openrazer.client.devices.keyboard import RazerKeyboard


class ThresholdTests(unittest.TestCase):
    def setUp(self):
        self.keyboard = object.__new__(RazerKeyboard)
        self.keyboard._capabilities = {'key_thresholds': True}
        self.bus = Mock()
        self.keyboard._dbus_interfaces = {'key_thresholds': self.bus}

    def test_physical_positions(self):
        self.assertEqual([HUNTSMAN_KEY_IDS[k] for k in ('W', 'A', 'S', 'D', 'Z', 'SPACE')], [18, 31, 32, 33, 46, 61])
        self.assertEqual(len(set(HUNTSMAN_KEY_IDS.values())), len(HUNTSMAN_KEY_IDS))

    def test_roundtrip(self):
        for press in range(15, 251):
            for release in (5, press - 10):
                self.bus.getKeyThresholds.return_value = (press, release)
                pair = self.keyboard.get_key_thresholds('a')
                self.bus.getKeyThresholds.assert_called_with(31)
                self.keyboard.set_key_thresholds('A', *pair)
                self.bus.setKeyThresholds.assert_called_with(31, press, release)
        self.keyboard.set_key_thresholds('A', 2.68, 2.0)
        self.bus.setKeyThresholds.assert_called_with(31, 143, 61)

    def test_invalid_key_or_depth(self):
        for args in [('fn', 2.6, 2), ('A', 1.5, 1.5), ('W', 3.6, 2), ('S', 2, 1.99), ('A', float('nan'), 2)]:
            with self.assertRaises(ValueError):
                self.keyboard.set_key_thresholds(*args)
        self.bus.setKeyThresholds.assert_not_called()
        self.keyboard._capabilities = {}
        with self.assertRaises(NotImplementedError):
            self.keyboard.get_key_thresholds('A')

    def test_group_preflight(self):
        self.bus.getKeyThresholds.return_value = (143, 111)
        with self.assertRaises(ValueError):
            with self.keyboard.temporary_key_thresholds({'A': (2.68, 2), 'W': (2, 2)}):
                self.fail('unexpected write')
        self.bus.setKeyThresholds.assert_not_called()

    def test_group_restore_on_interruption(self):
        self.bus.getKeyThresholds.side_effect = [(143, 111), (150, 100)]
        with self.assertRaises(KeyboardInterrupt):
            with self.keyboard.temporary_key_thresholds({'A': (2.68, 2), 'S': (2.68, 2)}):
                raise KeyboardInterrupt
        self.assertEqual(self.bus.setKeyThresholds.call_args_list, [
            call(31, 143, 61), call(32, 143, 61), call(32, 150, 100), call(31, 143, 111)])

    def test_group_restore_on_partial_write(self):
        self.bus.getKeyThresholds.return_value = (143, 111)
        self.bus.setKeyThresholds.side_effect = [None, OSError, None, None]
        with self.assertRaises(OSError):
            with self.keyboard.temporary_key_thresholds({'A': (2.68, 2), 'S': (2.68, 2)}):
                self.fail('failed write')
        self.bus.setKeyThresholds.assert_called_with(31, 143, 111)


class ThresholdExampleTests(unittest.TestCase):
    def test_query_and_timed_restore(self):
        from examples import huntsman_thresholds
        from unittest.mock import patch
        keyboard = object.__new__(RazerKeyboard)
        keyboard._capabilities = {'key_thresholds': True}
        bus = Mock()
        bus.getKeyThresholds.return_value = (143, 111)
        keyboard._dbus_interfaces = {'key_thresholds': bus}
        with patch.object(huntsman_thresholds, 'DeviceManager') as manager, patch('builtins.print'), patch('time.sleep') as sleep:
            manager.return_value.devices = [keyboard]
            huntsman_thresholds.main(['A'])
            bus.setKeyThresholds.assert_not_called()
            huntsman_thresholds.main(['A', '--release', '2', '--seconds', '10'])
            sleep.assert_called_once_with(10)
            self.assertEqual(bus.setKeyThresholds.call_args_list, [call(31, 143, 61), call(31, 143, 111)])


def test_all_queries_each_key_once():
    from examples import huntsman_thresholds
    from unittest.mock import patch
    with patch.object(huntsman_thresholds, 'DeviceManager') as manager, patch('builtins.print'):
        device = Mock()
        device.get_key_thresholds.return_value = (2.68, 2.41)
        manager.return_value.devices = [device]
        huntsman_thresholds.main(['--all'])
        assert device.get_key_thresholds.call_count == len(huntsman_thresholds.HUNTSMAN_KEY_IDS)
        device.temporary_key_thresholds.assert_not_called()
