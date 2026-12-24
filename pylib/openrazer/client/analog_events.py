# SPDX-License-Identifier: GPL-2.0-or-later
"""One private connection per UI listener. No process-wide main loop changes."""
import json

import dbus
from dbus.mainloop.glib import DBusGMainLoop

from openrazer_daemon.analog.events import INTERFACE, SIGNAL, events_path


class Subscription:
    def __init__(self, interface, callback, summary):
        self.callback = callback
        self.bus = dbus.SessionBus(private=True, mainloop=DBusGMainLoop())
        path = events_path(interface.object_path)
        try:
            self.owner = self.bus.get_name_owner(interface.requested_bus_name)
            self.bus.add_signal_receiver(self._status, signal_name=SIGNAL, dbus_interface=INTERFACE,
                                         bus_name=self.owner, path=path)
            self.bus.watch_name_owner(self.owner, self._owner_changed)
            proxy = self.bus.get_object(self.owner, path, introspect=False)
            dbus.Interface(proxy, INTERFACE).Subscribe(summary, timeout=2)
        except Exception:
            self.close()
            raise

    def _owner_changed(self, owner):
        if not owner:
            self._status('null')

    def _status(self, payload):
        callback = self.callback
        if callback is not None:
            state = json.loads(payload)
            if state is None:
                self.close()
            callback(state)

    def close(self):
        if self.bus is not None:
            bus, self.bus = self.bus, None
            self.callback = None
            bus.close()
