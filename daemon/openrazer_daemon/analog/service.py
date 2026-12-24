# SPDX-License-Identifier: GPL-2.0-or-later
"""One supervised analog session per attached keyboard."""
import logging
import time
import uuid
from pathlib import Path

import dbus
from gi.repository import GLib

from .profiles import Profiles
from .rules import Rules
from .spec import KEY_IDS, normalize
from .worker import Worker

_LOG = logging.getLogger(__name__)
_RESTORE_ERROR = 'Could not restore keyboard thresholds'
_ATTEMPTS = 3
_WATCHDOG_SECONDS = 2
_FEATURES = ('calibration', 'curves', 'statistics', 'latency', 'signals', 'profiles')
_IO_ERRORS = (OSError, ValueError, RuntimeError, IndexError)


class AnalogService:
    def __init__(self, device):
        self.device = device
        self.profiles = Profiles(device)
        self.rules = Rules(device.serial)
        self.worker = self.owner = self.match = None
        self.rules_blocked = False
        self.on_change = self.on_close = lambda: None
        self._last_status = None
        self.session = self.error = ''
        self.options = {}
        self.snapshot = {}
        self.paused = set()
        self.pending = _ATTEMPTS
        self.profile = None
        self.monitor = self.timer = self.sleep_signal = None

    def attach(self):
        try:
            self.sleep_signal = dbus.SystemBus().add_signal_receiver(
                lambda value: self.pause(value, 'sleep'), signal_name='PrepareForSleep',
                dbus_interface='org.freedesktop.login1.Manager', bus_name='org.freedesktop.login1',
                path='/org/freedesktop/login1')
        except dbus.DBusException:
            _LOG.warning('Sleep notifications unavailable')
        self.timer = GLib.timeout_add_seconds(3, self.maintain)
        self.recover()

    def info(self):
        return dict(self.profiles.info(), keys=list(KEY_IDS), positions=KEY_IDS, features=list(_FEATURES))

    @staticmethod
    def _notify(callback):
        try:
            callback()
        except Exception:
            # Disconnecting clients must not disable the session watchdog.
            _LOG.warning('Unable to deliver analog notification')

    def _publish(self):
        if 'closed' in self.paused:
            return
        state = self.status()
        if state != self._last_status:
            self._last_status = state
            self._notify(self.on_change)

    def require_idle(self):
        if self.worker or self.paused:
            raise RuntimeError('Keyboard busy or suspended')

    def start(self, options, owner=None):
        self.require_idle()
        options = normalize(options)
        if self.device.get_device_mode() != '0:0':
            raise RuntimeError('Return to hardware mode first')
        self.worker = Worker(options)
        self.snapshot = {}
        self.error = ''
        self.options = options
        self.started = time.monotonic()
        self.owner = owner
        self.session = uuid.uuid4().hex
        if self.timer:
            self.monitor = GLib.timeout_add(60, self.tick)
        self._publish()
        return self.session

    def status(self):
        active = self.worker is not None
        remaining = max(0, self.options['seconds'] - int(time.monotonic() - self.started)) if active else 0
        return dict(active=active, ready=active and self.snapshot.get('ready', False),
                    mode=self.options.get('mode'), options=self.options, session=self.session,
                    owner=self.owner, remaining=remaining, error=self.error,
                    depths=self.snapshot.get('depths', {}) if active else {},
                    stats=self.snapshot.get('stats', {}),
                    calibration=self.snapshot.get('calibration', {}),
                    latency=self.snapshot.get('latency', {}))

    def stop(self, session):
        return self._stop(session, rule_switch=False)

    def _stop(self, session, *, rule_switch):
        if not self.worker or session != self.session:
            return False
        if self.monitor:
            GLib.source_remove(self.monitor)
            self.monitor = None
        try:
            self.worker.stop()
        except _IO_ERRORS:
            self.error = 'Could not stop analog worker cleanly'
        self.snapshot = self.worker.snapshot
        self.worker = self.owner = None
        self.session = ''
        self.snapshot.pop('depths', None)
        self.pending = _ATTEMPTS
        if not self.paused:
            self.recover()
        if not rule_switch and 'closed' not in self.paused:
            # Manual sessions do not poll rules. Latch all current matches,
            # including any lower-priority rules hidden by the active game.
            self.rules_blocked = True
            try:
                self.rules_blocked = self.rules.poll() is not None
            except _IO_ERRORS:
                _LOG.warning('Unable to check application rules after stop')
            self.match = None
        self._publish()
        return True

    def tick(self):
        if not self.worker:
            return False
        try:
            code = self.worker.poll()
            self.snapshot = self.worker.snapshot
            now = time.monotonic()
            ready = self.snapshot.get('ready')
            timeout = self.options['seconds'] + 6 if ready else 5
            if code is not None:
                if code != 0:
                    self.error = self.snapshot.get('error', 'Analog worker stopped unexpectedly')
            elif ready and now - max(self.started, self.worker.last_seen) >= _WATCHDOG_SECONDS:
                self.error = 'Analog worker stopped responding'
            elif now - self.started >= timeout:
                self.error = 'Analog worker timed out'
            else:
                self._publish()
                return True
        except _IO_ERRORS:
            self.error = 'Invalid worker response'
        self.monitor = None
        self.stop(self.session)
        return False

    def check_rules(self):
        if self.paused or (self.worker and not self.owner):
            return
        match = self.rules.poll()
        if self.rules_blocked:
            # A change in the winning process is not proof every game exited.
            self.rules_blocked = match is not None
            return
        if self.match == match:
            return
        self.match = match
        if self.owner:
            self._stop(self.session, rule_switch=True)
        if match:
            self.start(match[1], owner=match[0])

    def pause(self, value, reason='screen'):
        if value:
            self.paused.add(reason)
            self.stop(self.session)
        else:
            self.paused.discard(reason)
            self.pending = _ATTEMPTS

    def _profile_id(self):
        path = Path(self.device.get_driver_path('active_profile'))
        try:
            return int(path.read_text())
        except FileNotFoundError:
            return None

    def _current_profile(self):
        # A transient USB failure should not trigger a batch or block app rules.
        try:
            return self._profile_id()
        except (OSError, ValueError):
            return self.profile

    def recover(self):
        if self.worker or self.paused:
            return
        self.profile = self._current_profile()
        try:
            self.profiles.reapply()
            self.pending = 0
            if self.error == _RESTORE_ERROR:
                self.error = ''
        except _IO_ERRORS:
            self.pending = max(0, self.pending - 1)
            if not self.pending:
                self.error = _RESTORE_ERROR
                _LOG.warning(self.error)

    def maintain(self):
        if self.paused:
            return True
        previous_error = self.error
        try:
            if not self.worker:
                if self.pending:
                    self.recover()
                elif self.profiles.info()['restorable'] and self.profile != self._current_profile():
                    self.pending = _ATTEMPTS
                    self.recover()
            if not self.pending:
                self.check_rules()
        except _IO_ERRORS:
            self.error = 'Could not check the keyboard or start the application profile'
        if self.error != previous_error:
            self._publish()
        return True

    def close(self):
        if 'closed' in self.paused:
            return
        self.paused.add('closed')
        self._notify(self.on_close)
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = None
        if self.sleep_signal:
            self.sleep_signal.remove()
            self.sleep_signal = None
        self.stop(self.session)
