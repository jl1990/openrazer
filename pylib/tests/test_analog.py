# SPDX-License-Identifier: GPL-2.0-or-later
import pytest
from openrazer.analog import decode, Mapping, session, discover


def test_decode_snapshot():
    assert decode(bytes([7, 31, 120, 18, 220]) + bytes(19)) == {31: 120, 18: 220}
    assert decode(bytes([7]) + bytes(23)) == {}
    assert decode(bytes([4]) + bytes(23)) is None
    assert decode(bytes([7, 31])) is None


def test_joystick():
    m = Mapping('stick', deadzone=10)
    keys, axes = m.update({18: 255, 31: 128, 61: 180})
    assert keys == {61} and axes['Y'] == -32767 and -17000 < axes['X'] < -15000
    assert m.update({31: 123, 33: 123, 18: 10})[1] == {'X': 0, 'Y': 0}
    assert m.update({}) == (set(), {'X': 0, 'Y': 0})


def test_driving():
    m = Mapping('drive', deadzone=0, controls=(17, 18, 19, 20))
    assert m.update({17: 200, 19: 70, 20: 255})[1] == {'X': 32767, 'Z': 70, 'RZ': 200}
    assert m.update({})[1] == {'X': 0, 'Z': 0, 'RZ': 0}


def test_rapid_only_selected():
    m = Mapping('rapid', press=140, release=80, delta=30, rapid_keys={31})
    assert [m.update({31: v, 61: v})[0] for v in (120, 180, 160, 149, 179, 80, 0, 60)] == [
        set(), {31, 61}, {31, 61}, {61}, {31, 61}, set(), set(), set()]


@pytest.mark.parametrize('cfg', [dict(deadzone=255), dict(press=1), dict(delta=0),
                                 dict(controls=(31, 31, 31, 31)), dict(press=100, release=150)])
def test_invalid(cfg):
    with pytest.raises(ValueError):
        Mapping('stick', **cfg)


def test_restore(tmp_path):
    p = tmp_path / 'device_mode'
    p.write_bytes(bytes(2))
    with pytest.raises(RuntimeError):
        with session(p):
            assert p.read_bytes() == bytes([3, 0])
            raise RuntimeError
    assert p.read_bytes() == bytes(2)
    p.write_bytes(bytes([3, 0]))
    with pytest.raises(RuntimeError):
        with session(p):
            pytest.fail('must not take over active session')
    assert p.read_bytes() == bytes([3, 0])


def test_no_device(tmp_path):
    with pytest.raises(RuntimeError):
        discover(tmp_path)


def test_output():
    from openrazer.analog import linux_keys, output
    from evdev import ecodes as codes
    from unittest.mock import Mock, call
    keyboard, pad = Mock(), Mock()
    assert linux_keys({31, 110, 0xff}) == {codes.KEY_A, codes.KEY_ESC}
    output(keyboard, pad, ({31}, {'X': 123}), ({32}, {'X': 0}))
    assert keyboard.write.call_args_list == [call(codes.EV_KEY, codes.KEY_A, 0),
                                             call(codes.EV_KEY, codes.KEY_S, 1)]
    pad.write.assert_called_once_with(codes.EV_ABS, codes.ABS_X, 0)


def test_escape():
    from openrazer.analog import emergency
    assert emergency({58: 200, 60: 200, 110: 200})
    assert not emergency({110: 200})


def test_full_board():
    from openrazer.analog import linux_keys, NAMES
    assert len(linux_keys(NAMES)) >= 104


def test_reader_stops_on_chord_and_releases_keys():
    from unittest.mock import Mock, call
    from evdev import ecodes as codes
    from openrazer.analog import run_input
    import socket
    left, right = socket.socketpair(socket.AF_UNIX, socket.SOCK_DGRAM)
    with left, right:
        left.send(bytes([7, 31, 170]) + bytes(21))
        left.send(bytes([7, 58, 200, 60, 200, 110, 200]) + bytes(17))
        keyboard = Mock()
        run_input(right.fileno(), Mapping('rapid'), keyboard, None, 1)
        assert keyboard.write.call_args_list == [call(codes.EV_KEY, codes.KEY_A, 1),
                                                 call(codes.EV_KEY, codes.KEY_A, 0)]


def test_recover_on_crash(tmp_path):
    import os
    import time
    from openrazer.analog import guarded_session
    mode = tmp_path / 'device_mode'
    mode.write_bytes(bytes(2))
    pid = os.fork()
    if not pid:
        with guarded_session(mode):
            os._exit(15)
    assert os.waitpid(pid, 0)[1] == 15 << 8
    for _ in range(100):
        if mode.read_bytes() == bytes(2):
            return
        time.sleep(0.01)
    pytest.fail('guard did not restore hardware mode')
