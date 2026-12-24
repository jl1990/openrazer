# SPDX-License-Identifier: GPL-2.0-or-later
"""Public Python interface to daemon-owned analog profiles and sessions."""

import json

from openrazer_daemon.analog.spec import KEY_IDS, decode, key_names, normalize


class Analog:
    """Control one keyboard over D-Bus without opening its HID interface."""

    def __init__(self, interface):
        self._bus = interface

    def info(self) -> dict:
        """Return supported positions, remembered keys and restorable keys."""
        return json.loads(self._bus.getAnalogInfo())

    @staticmethod
    def key_id(key: str) -> int:
        """Map a physical US key name to its device position."""
        return KEY_IDS[key_names([key])[0]]

    def read(self, key: str) -> tuple[float, float]:
        """Get estimated press and release depths in mm at a physical US position."""
        return decode(*self._bus.getKeyThresholds(self.key_id(key)))

    def apply(self, keys: list[str], press: float | None = None,
              release: float | None = None, remember: bool = False) -> int:
        """Set a group in mm, retaining each omitted depth individually."""
        request = dict(keys=key_names(keys), press=press, release=release, remember=remember)
        return int(self._bus.applyAnalogThresholds(json.dumps(request, allow_nan=False)))

    def restore(self, keys: list[str]) -> int:
        """Restore original depths and forget overrides for these positions."""
        return int(self._bus.restoreAnalogThresholds(json.dumps(key_names(keys))))

    def start(self, options: dict) -> str:
        """Request a stick, drive or rapid session and return its identifier."""
        request = normalize(options)
        # Keep the original wire format when talking to a pre-curves daemon.
        for key, default in (('curve', 'linear'), ('statistics', False)):
            if request.get(key) == default:
                request.pop(key)
        return str(self._bus.startAnalog(json.dumps(request)))

    def status(self, *, summary=False) -> dict:
        """Return session state, selected key depths and aggregate diagnostics."""
        return json.loads(self._bus.getAnalogSummary() if summary else self._bus.getAnalogStatus())

    def stop(self, session: str) -> bool:
        """Stop the specified session only. Returns False for a stale identifier."""
        return bool(self._bus.stopAnalog(session))

    def rules(self) -> dict:
        """Get the mapping from executable basenames to session options."""
        return json.loads(self._bus.getAnalogRules())

    def set_rules(self, mapping: dict) -> None:
        """Replace application rules. An empty mapping disables automation."""
        self._bus.setAnalogRules(json.dumps(mapping, allow_nan=False))

    @staticmethod
    def validate_rules(mapping: dict) -> dict:
        """Normalize a portable profile without changing active rules."""
        from openrazer_daemon.analog.rules import validate_rules
        return validate_rules(mapping)

    def subscribe(self, callback, *, summary=False):
        """Subscribe to changes on a GLib-compatible loop. None means disconnect.

        Call status() after registering for an initial snapshot. Call the returned
        function to unsubscribe, including when a dialog is closed.
        """
        from openrazer.client.analog_events import Subscription
        import dbus
        subscription = Subscription(self._bus, callback, summary)
        if self._bus.bus_name != subscription.owner:
            # dbus-python proxies normally remain bound to the old unique owner.
            try:
                proxy = dbus.SessionBus().get_object(self._bus.requested_bus_name, self._bus.object_path)
                self._bus = dbus.Interface(proxy, 'razer.device.analog')
            except Exception:
                subscription.close()
                raise
        return subscription.close
