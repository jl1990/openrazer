# SPDX-License-Identifier: GPL-2.0-or-later
from unittest.mock import Mock
import json
import pytest
from openrazer.client.analog import Analog


def test_public_client():
    bus = Mock()
    api = Analog(bus)
    bus.getAnalogInfo.return_value = '{"keys":["A"]}'
    assert api.info()['keys'] == ['A']
    bus.getKeyThresholds.return_value = (143,111)
    assert round(api.read('a')[0], 3) == 2.678
    bus.applyAnalogThresholds.return_value = 1
    assert api.apply(['A'], release=2, remember=True) == 1
    data = json.loads(bus.applyAnalogThresholds.call_args.args[0])
    assert data == dict(keys=['A'], release=2, press=None, remember=True)
    bus.startAnalog.return_value = '123'
    assert api.start({'mode':'drive'}) == '123'
    assert json.loads(bus.startAnalog.call_args.args[0])['controls'] == list('WASD')
    bus.getAnalogStatus.return_value = '{"session":"123"}'
    assert api.status()['session'] == '123'
    assert api.stop('123')
    bus.stopAnalog.assert_called_once_with('123')
    bus.getAnalogRules.return_value = '{}'
    assert api.rules() == {}
    api.set_rules({})
    bus.setAnalogRules.assert_called_once_with('{}')
    with pytest.raises(ValueError):
        api.start({'mode':'bad'})


def test_legacy_keyboard_detection():
    from openrazer.client.devices.keyboard import RazerKeyboard

    keyboard = object.__new__(RazerKeyboard)
    keyboard._capabilities = {'key_thresholds': True}
    keyboard._dbus_interfaces = {'key_thresholds': Mock()}
    with pytest.raises(NotImplementedError):
        _ = keyboard.analog
    keyboard._capabilities['analog_service'] = True
    bus = keyboard._dbus_interfaces['key_thresholds']
    bus.restoreAnalogThresholds.return_value = 2
    assert keyboard.analog.restore(['a', 's']) == 2
    assert json.loads(bus.restoreAnalogThresholds.call_args.args[0]) == ['A', 'S']
    bus.stopAnalog.return_value = False
    assert not keyboard.analog.stop('stale')


def test_bad_keys_and_nan_cannot_reach_dbus():
    bus = Mock()
    api = Analog(bus)
    with pytest.raises(ValueError):
        api.read('FN')
    with pytest.raises(ValueError):
        api.apply(['FN'], press=2.5)
    with pytest.raises(ValueError):
        api.apply(['A'], release=float('nan'))
    with pytest.raises(ValueError):
        api.restore([])
    assert not bus.mock_calls


def test_portable_rules_share_daemon_validation():
    from openrazer_daemon.analog.rules import validate_rules
    source = {'game.exe': {'mode': 'drive'}}
    assert Analog.validate_rules(source) == validate_rules(source)
    with pytest.raises(ValueError):
        Analog.validate_rules({'game': {'mode': 'rapid', 'rapid_keys': ['A'], 'calibrate': 'A'}})


def test_default_wire_options_remain_compatible_with_analog2():
    bus = Mock()
    Analog(bus).start({'mode': 'stick'})
    assert set(json.loads(bus.startAnalog.call_args.args[0])) == {
        'mode', 'controls', 'rapid_keys', 'press', 'release', 'delta', 'deadzone', 'seconds'}


def test_tray_reads_minimal_initial_state():
    bus = Mock()
    bus.getAnalogSummary.return_value = '{"active":false}'
    assert Analog(bus).status(summary=True) == {'active': False}
    bus.getAnalogStatus.assert_not_called()


def test_subscription_recovers_stale_proxy_after_daemon_restart():
    from unittest.mock import patch
    old = Mock(bus_name=':1.10', requested_bus_name='org.razer', object_path='/fake')
    api = Analog(old)
    with patch('openrazer.client.analog_events.Subscription') as subscription, \
            patch('dbus.SessionBus') as bus, patch('dbus.Interface') as interface:
        subscription.return_value.owner = ':1.11'
        interface.return_value.getAnalogStatus.return_value = '{"active":false}'
        api.subscribe(Mock())
        assert not api.status()['active']
        bus.return_value.get_object.assert_called_once_with('org.razer', '/fake')
        old.getAnalogStatus.assert_not_called()
