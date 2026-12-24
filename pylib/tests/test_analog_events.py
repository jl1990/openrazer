# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise the actual signal transport, always on a fresh isolated session bus."""
import subprocess
import sys
from pathlib import Path


def test_private_events():
    subprocess.run(['dbus-run-session', '--', sys.executable, str(Path(__file__))],
                   check=True, timeout=15)


def server():
    import dbus
    import dbus.service
    from dbus.mainloop.glib import DBusGMainLoop
    from gi.repository import GLib
    from unittest.mock import Mock
    from openrazer_daemon.analog.events import AnalogEvents

    DBusGMainLoop(set_as_default=True)
    bus = dbus.SessionBus()
    name = dbus.service.BusName('org.razer', bus)
    service = Mock()
    service.status.return_value = {'active': True, 'remaining': 3, 'options': {'calibrate':'A'}}
    events = AnalogEvents('/fake', service)
    loop = GLib.MainLoop()

    class Control(dbus.service.Object):
        @dbus.service.method('test.analog', in_signature='', out_signature='')
        def update(self):
            service.on_change()

        @dbus.service.method('test.analog', in_signature='', out_signature='')
        def close(self):
            service.on_close()

        @dbus.service.method('test.analog', in_signature='', out_signature='u')
        def count(self):
            return len(events.listeners)

    control = Control(bus, '/control')
    print('ready', flush=True)
    loop.run()


def client():
    import dbus
    from dbus.mainloop.glib import DBusGMainLoop
    from gi.repository import GLib
    from openrazer.client.analog import Analog

    DBusGMainLoop(set_as_default=True)
    bus = dbus.SessionBus()
    remote = dbus.Interface(bus.get_object('org.razer', '/control'), 'test.analog')
    api = Analog(dbus.Interface(bus.get_object('org.razer', '/fake', introspect=False),
                                'razer.device.analog'))
    seen = []
    leaked = []
    bus.add_signal_receiver(lambda payload: leaked.append(payload), signal_name='StatusChanged',
                            dbus_interface='razer.device.analog')
    loop = GLib.MainLoop()

    def pump():
        GLib.timeout_add(100, lambda: loop.quit())
        loop.run()

    summaries = []
    end = api.subscribe(summaries.append, summary=True)
    stop = api.subscribe(seen.append)
    remote.update()
    remote.update()
    pump()
    assert seen[-1]['remaining'] == 3 and not leaked
    assert len(summaries) == 1
    assert summaries[0]['calibrating'] and 'options' not in summaries[0] and 'remaining' not in summaries[0]
    end()
    pump()
    assert remote.count() == 1
    stop()
    stop()
    pump()
    assert remote.count() == 0
    before = len(seen)
    remote.update()
    pump()
    assert len(seen) == before
    stop = api.subscribe(seen.append)
    remote.close()
    pump()
    assert seen[-1] is None
    stop()


if __name__ == '__main__':
    if len(sys.argv) > 1:
        server()
    else:
        with subprocess.Popen([sys.executable, __file__, 'server'], stdout=subprocess.PIPE) as child:
            try:
                assert child.stdout.readline().strip() == b'ready'
                client()
            finally:
                child.terminate()
