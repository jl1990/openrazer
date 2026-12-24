# SPDX-License-Identifier: GPL-2.0-or-later
"""Simulate the complete depth stream, including daemon death, without hardware."""
import contextlib
import os
import socket
from unittest.mock import Mock, call

import pytest
from evdev import ecodes as codes

from openrazer import analog, analog_worker as worker
from openrazer.analog_mapping import Mapping, Diagnostics


def test_private_metrics_and_rearm():
    mapper = Mapping("stick", statistics=True)
    stats = Diagnostics(mapper)
    for t, depths in [(0, {31: 140, 61: 255}), (.01, {31: 170}), (.02, {31: 130}),
                      (.025, {31: 145}), (.03, {31: 5}), (.035, {31: 175})]:
        stats.update(depths, mapper.update(depths)[0], t)
    assert stats.snapshot() == {
        "depths": {"W": 0, "A": 175, "S": 0, "D": 0},
        "stats": {"presses": 2, "fast_pairs": 1, "reports": 6, "peak": 175, "noise": 1},
    }


def test_rapid_metrics_follow_actual_key_and_filter_unselected():
    mapper = Mapping("rapid", rapid_keys={31}, delta=10, statistics=True)
    stats = Diagnostics(mapper)
    for t, value in enumerate((180, 168, 179)):
        depths = {31: value, 18: 255}
        stats.update(depths, mapper.update(depths)[0], t)
    assert stats.snapshot()["stats"]["presses"] == 2
    assert stats.snapshot()["depths"] == {"A": 179}


def test_rate_limit_and_delayed_release():
    writes = []
    telemetry = worker.Telemetry(Mapping("stick"), writes.append)
    telemetry.update({31: 170}, set(), 0)
    telemetry.update({}, set(), .01)
    assert len(writes) == 1
    assert writes[0]["depths"]["A"] == 170
    telemetry.flush(.07)
    assert len(writes) == 2
    assert writes[1]["depths"]["A"] == 0
    for i in range(71, 1000):
        telemetry.update({31: i % 256}, set(), i / 1000)
    assert len(writes) <= 15


def test_full_pipe_never_blocks():
    r, w = os.pipe()
    try:
        sink = worker.PipeWriter(w)
        assert not os.get_blocking(w)
        with pytest.raises(BlockingIOError):
            while True:
                os.write(w, bytes(512))
        assert not sink({"depths": {}})
    finally:
        os.close(w)
        os.close(r)


def test_control_eof_releases_held_key():
    r, w = os.pipe()
    left, right = socket.socketpair(socket.AF_UNIX, socket.SOCK_DGRAM)
    keyboard = Mock()
    left.send(bytes([7, 31, 170]) + bytes(21))
    def release_parent():
        if keyboard.syn.call_count == 1:
            os.close(w)
    keyboard.syn.side_effect = release_parent
    try:
        with left, right:
            worker.run_input(right.fileno(), Mapping("rapid"), keyboard, None, 2, supervisor=r)
        assert keyboard.write.call_args_list == [call(codes.EV_KEY, codes.KEY_A, 1),
                                                 call(codes.EV_KEY, codes.KEY_A, 0)]
    finally:
        os.close(r)


def test_worker_session_with_fake_transport(tmp_path, monkeypatch):
    mode = tmp_path / "device_mode"
    mode.write_bytes(bytes(2))
    raw = tmp_path / "fake"
    raw.write_bytes(bytes([7, 58, 200, 60, 200, 110, 200]) + bytes(17))
    monkeypatch.setattr(worker, "discover", lambda: (mode, raw))
    monkeypatch.setattr(worker, "keyboard_device", lambda: contextlib.nullcontext(Mock()))
    seen = []
    r, w = os.pipe()
    try:
        worker.serve({"mode": "rapid", "seconds": 2}, r,
                     lambda payload: seen.append((payload, mode.read_bytes())))
    finally:
        os.close(r)
        os.close(w)
    assert seen == [({"ready": True}, bytes([3, 0]))]
    assert mode.read_bytes() == bytes(2)


def test_cli_stops_only_its_session(monkeypatch):
    api = Mock()
    api.start.return_value = "mine"
    api.status.side_effect = [dict(session="mine", active=True, error=""), KeyboardInterrupt]
    monkeypatch.setattr(analog, "service", lambda: api)
    analog.main(["drive", "--controls", "q,w,e,r"])
    assert api.start.call_args.args[0]["controls"] == ["Q", "W", "E", "R"]
    api.stop.assert_called_once_with("mine")


def test_cli_does_not_stop_replacement(monkeypatch):
    api = Mock()
    api.start.return_value = "mine"
    api.status.return_value = dict(session="other", active=True, error="")
    monkeypatch.setattr(analog, "service", lambda: api)
    analog.main(["stick"])
    api.stop.assert_not_called()


def test_no_fallback_to_unmanaged_mode(monkeypatch):
    monkeypatch.setattr(analog, "service", Mock(side_effect=RuntimeError("unsupported")))
    monkeypatch.setattr(worker, "serve", Mock(side_effect=AssertionError))
    with pytest.raises(SystemExit) as exc:
        analog.main(["rapid"])
    assert exc.value.code == 1


def test_worker_bad_options_no_hardware_access(monkeypatch):
    monkeypatch.setattr(worker, "discover", Mock(side_effect=AssertionError))
    with pytest.raises(ValueError):
        worker.serve({"mode": "wrong"}, 0, Mock())


def test_torn_report_keeps_past_snapshot_until_release():
    keyboard = Mock()
    left, right = socket.socketpair(socket.AF_UNIX, socket.SOCK_DGRAM)
    with left, right:
        for report in [bytes([7, 31, 170]) + bytes(21), bytes([7]), bytes([7, 31, 160]) + bytes(21),
                       bytes([7]) + bytes(23), bytes([7, 58, 200, 60, 200, 110, 200]) + bytes(17)]:
            left.send(report)
        worker.run_input(right.fileno(), Mapping('rapid'), keyboard, None, 1)
    assert keyboard.write.call_args_list == [call(codes.EV_KEY, codes.KEY_A, 1),
                                             call(codes.EV_KEY, codes.KEY_A, 0)]


def test_bad_request_keeps_details_private():
    import subprocess
    import sys
    result = subprocess.run([sys.executable, '-m', 'openrazer.analog_worker'],
                            input=b'{"mode":"private-value"}\n', capture_output=True, timeout=5)
    assert result.returncode == 1
    assert b'private-value' not in result.stdout + result.stderr
    assert b'"error":' in result.stdout


def test_cli_rejects_bad_options_before_connect(monkeypatch):
    connect = Mock()
    monkeypatch.setattr(analog, 'service', connect)
    with pytest.raises(SystemExit) as exc:
        analog.main(['stick', '--controls', 'w,w,s,d'])
    assert exc.value.code == 1
    connect.assert_not_called()


def test_after_failure_no_redundant_stop(monkeypatch, capsys):
    api = Mock()
    api.start.return_value = 'mine'
    api.status.return_value = dict(session='', active=False, error='Failed worker')
    monkeypatch.setattr(analog, 'service', lambda: api)
    with pytest.raises(SystemExit):
        analog.main(['rapid'])
    assert 'Failed worker' in capsys.readouterr().err
    api.stop.assert_not_called()


def test_cli_interrupt_does_not_mask_original_error(monkeypatch):
    api = Mock()
    api.start.return_value = 'mine'
    api.status.side_effect = KeyboardInterrupt
    api.stop.side_effect = RuntimeError('lost bus')
    monkeypatch.setattr(analog, 'service', lambda: api)
    analog.main(['rapid'])
    api.stop.assert_called_once_with('mine')


def test_idle_no_key_heartbeat_from_event_loop(monkeypatch):
    from unittest.mock import patch
    frames = []
    mapper = Mapping("rapid")
    telemetry = worker.Telemetry(mapper, frames.append)
    with patch.object(worker.time, 'monotonic', side_effect=[0, 0, .1, .6, .7, 1.2, 1.3, 2.1]), \
            patch.object(worker.select, 'select', return_value=([], [], [])):
        worker.run_input(5, mapper, Mock(), None, 2, telemetry=telemetry)
    assert frames == [{'heartbeat': True}] * 2


def test_unplug_releases_axes_and_emits_pending_diagnostics(monkeypatch):
    mapper = Mapping("stick")
    frames = []
    telemetry = worker.Telemetry(mapper, frames.append)
    keyboard, pad = Mock(), Mock()
    reports = iter([bytes([7, 31, 170]) + bytes(21), bytes([7, 31, 222]) + bytes(21), b''])
    monkeypatch.setattr(worker.select, 'select', lambda *args: ([5], [], []))
    monkeypatch.setattr(worker.os, 'read', lambda *args: next(reports))
    with pytest.raises(RuntimeError, match='disconnected'):
        worker.run_input(5, mapper, keyboard, pad, 2, telemetry=telemetry)
    assert pad.write.call_args == call(codes.EV_ABS, codes.ABS_X, 0)
    assert frames[-1]['depths']['A'] == 222
    assert frames[-1]['latency']['samples'] == 2


def test_cli_curves_and_opt_in_stats(monkeypatch, capsys):
    api = Mock()
    api.start.return_value = 'mine'
    api.status.return_value = dict(session='', active=False, error='',
                                   stats=dict(presses=8, fast_pairs=1),
                                   latency=dict(samples=21, mean_us=8, max_us=24))
    monkeypatch.setattr(analog, 'service', lambda: api)
    analog.main(['drive', '--curve', 'soft', '--statistics'])
    assert api.start.call_args.args[0]['curve'] == 'soft'
    assert api.start.call_args.args[0]['statistics']
    report = capsys.readouterr().out
    assert '8 presses' in report and '1 fast pairs' in report and '24' in report
    analog.main(['rapid'])
    assert 'fast pairs' not in capsys.readouterr().out
