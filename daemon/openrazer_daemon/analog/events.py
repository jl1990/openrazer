# SPDX-License-Identifier: GPL-2.0-or-later
"""Unicast updates to subscribers only. Never broadcast selected key depths."""
import json
import logging

import dbus
import dbus.service

INTERFACE = 'razer.device.analog'
SIGNAL = 'StatusChanged'


def events_path(device_path):
    return device_path + '/analog'


def summary(state):
    result = {key: state.get(key) for key in ('active', 'ready', 'mode', 'error', 'owner', 'session')}
    result['calibrating'] = bool(state['active'] and state.get('options', {}).get('calibrate'))
    return result


class AnalogEvents(dbus.service.Object):
    def __init__(self, path, service):
        self.listeners = {}
        self.brief = set()
        self.previous = None
        self.service = service
        super().__init__(dbus.SessionBus(), events_path(path))
        service.on_change = self.changed
        service.on_close = self.close

    @dbus.service.method(INTERFACE, in_signature='b', out_signature='', sender_keyword='sender')
    def Subscribe(self, brief, sender=None):
        """Use the authenticated D-Bus sender, never a client-supplied destination."""
        if sender in self.listeners:
            return
        if len(self.listeners) >= 32:
            raise RuntimeError('Too many analog subscribers')

        def owner_changed(owner):
            if not owner:
                self._forget(sender)

        self.listeners[sender] = self.connection.watch_name_owner(sender, owner_changed)
        if brief:
            self.brief.add(sender)
            self.previous = None

    def _forget(self, sender):
        self.brief.discard(sender)
        watch = self.listeners.pop(sender, None)
        if watch:
            watch.cancel()

    def _send(self, destinations, state):
        if not destinations:
            return
        payload = json.dumps(state, allow_nan=False, separators=(',', ':'))
        for sender in tuple(destinations):
            msg = dbus.lowlevel.SignalMessage(self.__dbus_object_path__, INTERFACE, SIGNAL)
            msg.set_destination(sender)
            msg.append(payload, signature='s')
            try:
                self.connection.send_message(msg)
            except (dbus.DBusException, RuntimeError):
                logging.getLogger(__name__).debug('Lost analog subscriber')
                self._forget(sender)

    def changed(self):
        if not self.listeners:
            return
        state = self.service.status()
        self._send(self.listeners.keys() - self.brief, state)
        if self.brief:
            current = summary(state)
            if current != self.previous:
                self._send(self.brief, current)
                self.previous = current

    def close(self):
        self._send(self.listeners, None)
        for sender in tuple(self.listeners):
            self._forget(sender)
        self.remove_from_connection()
