# SPDX-License-Identifier: GPL-2.0-or-later
"""Analog D-Bus methods. Only normalized options cross the worker boundary."""
import json

from openrazer_daemon.dbus_services import endpoint
from openrazer_daemon.analog.events import INTERFACE as _INTERFACE, summary


def _parse(payload):
    if len(payload) > 131072:
        raise ValueError('Oversized analog request')
    return json.loads(payload)


def _service(device):
    if device.analog_service is None:
        raise RuntimeError('Analog service unavailable. Check the OpenRazer profile and daemon log.')
    return device.analog_service


@endpoint(_INTERFACE, 'getAnalogInfo', out_sig='s')
def get_analog_info(self):
    return json.dumps(_service(self).info())


@endpoint(_INTERFACE, 'applyAnalogThresholds', in_sig='s', out_sig='u')
def apply_analog_thresholds(self, payload):
    service = _service(self)
    service.require_idle()
    data = _parse(payload)
    if not isinstance(data, dict) or 'keys' not in data or data.keys() - {'keys', 'press', 'release', 'remember'}:
        raise ValueError('Invalid threshold request')
    return service.profiles.apply(**data)


@endpoint(_INTERFACE, 'restoreAnalogThresholds', in_sig='s', out_sig='u')
def restore_analog_thresholds(self, payload):
    service = _service(self)
    service.require_idle()
    return service.profiles.restore(_parse(payload))


@endpoint(_INTERFACE, 'getAnalogStatus', out_sig='s')
def get_analog_status(self):
    return json.dumps(_service(self).status())


@endpoint(_INTERFACE, 'getAnalogSummary', out_sig='s')
def get_analog_summary(self):
    return json.dumps(summary(_service(self).status()))


@endpoint(_INTERFACE, 'startAnalog', in_sig='s', out_sig='s')
def start_analog(self, payload):
    return _service(self).start(_parse(payload))


@endpoint(_INTERFACE, 'stopAnalog', in_sig='s', out_sig='b')
def stop_analog(self, session):
    return _service(self).stop(session)


@endpoint(_INTERFACE, 'getAnalogRules', out_sig='s')
def get_analog_rules(self):
    return json.dumps(_service(self).rules.get())


@endpoint(_INTERFACE, 'setAnalogRules', in_sig='s')
def set_analog_rules(self, payload):
    _service(self).rules.set(_parse(payload))


__all__ = [name for name, method in globals().items() if getattr(method, 'endpoint', False)]
