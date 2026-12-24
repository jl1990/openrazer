# SPDX-License-Identifier: GPL-2.0-or-later
import json
from unittest.mock import Mock, patch

import pytest

from openrazer_daemon.analog.service import AnalogService
from openrazer_daemon.analog.worker import Worker


@pytest.fixture
def service(tmp_path):
    device = Mock(serial='TEST')
    device.get_device_mode.return_value = '0:0'
    device.get_driver_path.side_effect = lambda name: str(tmp_path / name)
    with patch('openrazer_daemon.analog.service.Profiles') as profiles, \
            patch('openrazer_daemon.analog.service.Rules') as rules, \
            patch('openrazer_daemon.analog.service.Worker') as worker:
        profiles.return_value.info.return_value = {'remembered': ['A'], 'restorable': ['A']}
        rules.return_value.get.return_value = {}
        rules.return_value.poll.return_value = None
        worker.return_value.poll.return_value = None
        worker.return_value.snapshot = {}
        worker.return_value.last_seen = 0
        s = AnalogService(device)
        yield s
        s.close()


def test_exclusive_and_stop_token(service):
    token = service.start({'mode': 'drive'})
    assert service.status()['active']
    with pytest.raises(RuntimeError):
        service.start({'mode': 'rapid'})
    assert not service.stop('stale')
    service.worker.stop.assert_not_called()
    assert service.stop(token)
    assert not service.status()['active']
    service.profiles.reapply.assert_called_once()
    assert not service.stop(token)


def test_exit_recovery(service):
    service.start({'mode': 'stick'})
    service.worker.snapshot = {'ready': True, 'stats': {'presses': 1}, 'depths': {'A': 44}}
    service.worker.poll.return_value = 1
    assert not service.tick()
    assert service.status()['error']
    assert service.status()['stats']['presses'] == 1
    assert not service.status()['depths']
    service.profiles.reapply.assert_called_once()


def test_no_autorestart_after_emergency(service):
    service.rules.poll.return_value = ('game', {'mode': 'stick'})
    service.check_rules()
    service.worker.poll.return_value = 0
    service.tick()
    service.check_rules()
    assert not service.status()['active']
    service.rules.poll.return_value = None
    service.check_rules()
    service.rules.poll.return_value = ('game', {'mode': 'stick'})
    service.check_rules()
    assert service.status()['active']
    service.rules.poll.return_value = None
    service.check_rules()
    assert not service.status()['active']


def test_manual_priority_and_suspend(service):
    token = service.start({'mode': 'rapid'})
    service.rules.poll.return_value = ('game', {'mode': 'drive'})
    service.check_rules()
    assert service.status()['session'] == token
    service.pause(True)
    service.check_rules()
    assert not service.status()['active']
    with pytest.raises(RuntimeError):
        service.start({'mode': 'rapid'})
    service.pause(False)
    service.recover()
    service.profiles.reapply.assert_called()


def test_detect_profile_change(service, tmp_path):
    profile = tmp_path / 'active_profile'
    profile.write_text('1')
    service.recover()
    service.maintain()
    service.profiles.reapply.assert_called_once()
    profile.write_text('2')
    service.maintain()
    assert service.profiles.reapply.call_count == 2


def test_recovery_retries_without_crashing(service):
    service.profiles.reapply.side_effect = [OSError('not ready'), None]
    service.recover()
    assert service.pending
    service.recover()
    assert not service.pending


def test_worker_parse_partial_frames():
    worker = Worker.__new__(Worker)
    worker.snapshot = {}
    worker.buffer = b''
    worker.feed(b'{"ready":true}\n{"sta')
    assert worker.snapshot == {'ready': True}
    worker.feed(b'ts":{"presses": 2}}\n')
    assert worker.snapshot['stats'] == {'presses': 2}
    with pytest.raises(ValueError):
        worker.feed(b'x'*70000)


def test_endpoints(service):
    from openrazer_daemon.dbus_services.dbus_methods import analog
    device = service.device
    device.analog_service = service
    assert 'A' in json.loads(analog.get_analog_info(device))['keys']
    token = analog.start_analog(device, '{"mode":"rapid"}')
    assert json.loads(analog.get_analog_status(device))['session'] == token
    with pytest.raises(RuntimeError):
        analog.apply_analog_thresholds(device, '{"keys":["A"],"release":2}')
    assert analog.stop_analog(device, token)
    analog.apply_analog_thresholds(device, '{"keys":["A"],"release":2}')
    service.profiles.apply.assert_called_once_with(keys=['A'], release=2)
    analog.restore_analog_thresholds(device, '["A"]')
    service.profiles.restore.assert_called_once_with(['A'])
    analog.set_analog_rules(device, '{}')
    assert json.loads(analog.get_analog_rules(device)) == {}
    with pytest.raises(ValueError):
        analog.start_analog(device, ' ' * 150000)


def test_profile_polling_unavailable_does_not_repeat_writes(service):
    with patch.object(service, '_profile_id', side_effect=OSError('unsupported')):
        service.recover()
        assert not service.pending
        service.maintain()
        service.profiles.reapply.assert_called_once()


def test_bounded_retries_after_profile_change(service, tmp_path):
    profile = tmp_path / 'active_profile'
    profile.write_text('1')
    service.recover()
    profile.write_text('2')
    service.profiles.reapply.side_effect = OSError('unavailable')
    for _ in range(7):
        service.maintain()
    assert service.profiles.reapply.call_count == 4
    assert service.status()['error']
    profile.write_text('3')
    service.profiles.reapply.side_effect = None
    service.maintain()
    assert not service.status()['error']


@pytest.mark.parametrize('manual_stop', [True, False])
def test_manual_exit_blocks_even_overlapping_auto_rules(service, manual_stop):
    token = service.start({'mode': 'rapid'})
    service.rules.poll.return_value = ('game', {'mode': 'drive'})
    service.check_rules()
    if manual_stop:
        service.stop(token)
    else:
        # Worker exits cleanly on emergency chord.
        service.worker.poll.return_value = 0
        service.tick()
    service.check_rules()
    assert not service.status()['active']
    service.rules.poll.return_value = ('another', {'mode': 'rapid'})
    service.check_rules()
    assert not service.status()['active']
    service.rules.poll.return_value = None
    service.check_rules()
    service.rules.poll.return_value = ('game', {'mode': 'drive'})
    service.check_rules()
    assert service.status()['owner'] == 'game'


def test_unrelated_future_application_and_auto_switch(service):
    service.stop(service.start({'mode': 'rapid'}))
    service.rules.poll.return_value = ('first', {'mode': 'stick'})
    service.check_rules()
    assert service.status()['owner'] == 'first'
    service.rules.poll.return_value = ('other', {'mode': 'drive'})
    service.check_rules()
    assert service.status()['owner'] == 'other'
    assert service.status()['mode'] == 'drive'


def test_suspend_reasons_and_usb_unplug(service):
    service.start({'mode': 'stick'})
    worker = service.worker
    service.pause(True, 'screen')
    service.pause(True, 'sleep')
    service.pause(False, 'screen')
    service.maintain()
    service.profiles.reapply.assert_not_called()
    worker.stop.assert_called_once()
    service.pause(False, 'sleep')
    service.maintain()
    service.profiles.reapply.assert_called_once()
    service.start({'mode': 'drive'})
    service.timer, service.monitor = 7, 8
    signal = service.sleep_signal = Mock()
    with patch('openrazer_daemon.analog.service.GLib.source_remove') as remove:
        service.close()
        service.close()
    assert sorted(c.args[0] for c in remove.call_args_list) == [7, 8]
    signal.remove.assert_called_once()
    service.profiles.reapply.assert_called_once()
    assert worker.stop.call_count == 2
    with pytest.raises(RuntimeError):
        service.start({'mode': 'rapid'})


def test_idle_worker_heartbeat_and_hang(service):
    service.on_change = Mock()
    with patch('openrazer_daemon.analog.service.time.monotonic') as clock:
        clock.return_value = 0
        service.start({'mode': 'rapid', 'seconds': 600})
        service.on_change.assert_called_once_with()
        worker = service.worker
        worker.snapshot = {'ready': True}
        for tick in range(1, 8):
            worker.last_seen = clock.return_value = tick / 2
            assert service.tick()
        assert service.on_change.call_count == 5  # start, ready and three countdown ticks
        clock.return_value += 2.1
        assert not service.tick()
        assert service.on_change.call_count == 6
        worker.stop.assert_called_once_with()
        assert 'respond' in service.status()['error']
        service.profiles.reapply.assert_called_once()


def test_preserve_final_stats_without_broadcasting_duplicates(service):
    service.on_change = Mock()
    token = service.start({'mode': 'rapid'})
    worker = service.worker
    worker.snapshot = {'ready': True, 'latency': {'samples': 10}, 'calibration': {'cycles': 2}}
    assert service.tick()
    worker.snapshot['calibration'] = {'cycles': 3}
    assert service.tick()
    assert service.tick()
    assert service.on_change.call_count == 3
    worker.stop.side_effect = lambda: worker.snapshot.update(calibration={'cycles': 4})
    assert service.stop(token)
    assert service.status()['calibration'] == {'cycles': 4}
    assert service.status()['latency'] == {'samples': 10}
    assert service.on_change.call_count == 4


def test_bad_notification_cannot_interrupt_watchdog(service):
    service.on_change = Mock(side_effect=RuntimeError('disconnected'))
    token = service.start({'mode': 'rapid'})
    assert service.stop(token)
    service.profiles.reapply.assert_called_once()


def test_heartbeat_not_published():
    worker = Worker.__new__(Worker)
    worker.snapshot = {}
    worker.buffer = b''
    with patch('openrazer_daemon.analog.worker.time.monotonic', return_value=7):
        worker.feed(b'{"heartbeat":true}\n')
    assert worker.snapshot == {}
    assert worker.last_seen == 7
    worker.feed(b'{"calibration":{"cycles":4},"latency":{"mean_us":22}}\n')
    assert worker.snapshot['calibration']['cycles'] == 4


def test_worker_final_drain_and_escalation():
    import subprocess
    worker = Worker.__new__(Worker)
    worker.snapshot = {}
    worker.buffer = b''
    child = worker.process = Mock()
    child.wait.side_effect = [subprocess.TimeoutExpired('worker', 1)] * 2 + [0]
    child.stdout.read.return_value = b'{"stats":{"presses":3}}\n'
    worker.stop()
    child.stdin.close.assert_called_once()
    child.terminate.assert_called_once()
    child.kill.assert_called_once()
    child.stdout.close.assert_called_once()
    assert worker.snapshot['stats'] == {'presses': 3}


def test_close_once_without_change_after_invalidation(service):
    assert set(service.info()['features']) >= {'calibration', 'curves', 'statistics', 'latency', 'signals', 'profiles'}
    service.start({'mode': 'drive'})
    service.on_close = Mock()
    service.on_change = Mock()
    service.close()
    service.close()
    service.on_close.assert_called_once_with()
    service.on_change.assert_not_called()


def test_stopped_mapper_releases_fake_board_via_guard(service, tmp_path):
    """Stop a real child inside the fake mode guard. No real device is opened."""
    import signal
    import subprocess
    import sys
    import time

    mode = tmp_path / 'device_mode'
    mode.write_bytes(bytes(2))
    program = """
import os, signal, sys
from pathlib import Path
from openrazer.analog_hid import guarded_session
sys.stdin.buffer.readline()
with guarded_session(Path(sys.argv[1])):
    print('{"ready":true}', flush=True)
    os.kill(os.getpid(), signal.SIGSTOP)
"""
    popen = subprocess.Popen

    def fake_mapper(args, **kwargs):
        return popen([sys.executable, '-c', program, str(mode)], **kwargs)

    with patch('openrazer_daemon.analog.service.Worker', Worker), \
            patch('openrazer_daemon.analog.worker.subprocess.Popen', fake_mapper):
        service.start({'mode': 'rapid', 'seconds': 600})
    child = service.worker.process
    try:
        until = time.monotonic() + 4
        while not service.status()['ready'] and time.monotonic() < until:
            assert service.tick()
            time.sleep(.01)
        assert service.status()['ready']
        assert mode.read_bytes() == bytes([3, 0])
        service.started = service.worker.last_seen = time.monotonic() - 3
        assert not service.tick()
        assert child.returncode == -signal.SIGKILL
        assert 'respond' in service.status()['error']
        until = time.monotonic() + 2
        while mode.read_bytes() != bytes(2) and time.monotonic() < until:
            time.sleep(.01)
        assert mode.read_bytes() == bytes(2)
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=2)
