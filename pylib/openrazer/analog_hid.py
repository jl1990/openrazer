# SPDX-License-Identifier: GPL-2.0-or-later
"""Huntsman V2 Analog USB layout and Linux input adapter.

Protocol: github.com/Monkleys/OpenActuation/blob/main/docs/devices/razer-huntsman-v2-analog.md
"""
import contextlib
from functools import lru_cache
import os
from pathlib import Path
import signal

from openrazer_daemon.analog.spec import KEY_IDS


def decode(report):
    """Report 07 on USB interface 1 is a padded snapshot of AT-101 depths."""
    if len(report) != 24 or report[0] != 7:
        return None
    return {key: depth for key, depth in zip(report[1::2], report[2::2]) if key and depth}


def discover(root=Path('/sys/bus/hid/devices')):
    """Pair interfaces by physical USB parent. Never guess between keyboards."""
    pairs = []
    devices = [p.resolve() for p in root.glob('0003:1532:0266.*')]
    for control in devices:
        if not (control / 'device_mode').exists():
            continue
        for stream in devices:
            if stream.parent.parent != control.parent.parent or not stream.parent.name.endswith(':1.1'):
                continue
            for node in stream.glob('hidraw/hidraw*'):
                pairs.append((control / 'device_mode', Path('/dev') / node.name))
    if len(pairs) != 1:
        raise RuntimeError('Expected exactly one Huntsman V2 Analog with razerkbd')
    return pairs[0]


@contextlib.contextmanager
def session(mode):
    """Never take over a keyboard already in driver mode."""
    if mode.read_bytes() != bytes(2):
        raise RuntimeError('Keyboard not in hardware mode')
    try:
        mode.write_bytes(bytes([3, 0]))
        if mode.read_bytes() != bytes([3, 0]):
            raise RuntimeError('Could not enter analog mode')
        yield
    finally:
        mode.write_bytes(bytes(2))
        if mode.read_bytes() != bytes(2):
            raise RuntimeError('Reconnect the keyboard to restore typing')


@contextlib.contextmanager
def guarded_session(mode):
    """A separate process can still restore typing if the mapper is killed."""
    if mode.read_bytes() != bytes(2):
        raise RuntimeError('Keyboard not in hardware mode')
    reader, writer = os.pipe()
    pid = os.fork()
    if pid == 0:
        try:
            for sig in (signal.SIGINT, signal.SIGHUP, signal.SIGTERM):
                signal.signal(sig, signal.SIG_IGN)
            os.close(writer)
            # Do not keep the virtual keyboard or the HID stream alive on a crash.
            os.closerange(0, reader)
            os.closerange(reader + 1, os.sysconf('SC_OPEN_MAX'))
            if not os.read(reader, 1) and mode.read_bytes() == bytes([3, 0]):
                mode.write_bytes(bytes(2))
        finally:
            os._exit(0)
    os.close(reader)
    try:
        with session(mode):
            yield
        os.write(writer, b'1')
    finally:
        os.close(writer)
        os.waitpid(pid, 0)


@lru_cache(maxsize=1)
def _linux_map():
    from evdev import ecodes
    return {key: getattr(ecodes, 'KEY_' + name) for key, name in NAMES.items()}


def linux_keys(positions):
    table = _linux_map()
    return {table[p] for p in positions if p in table}


# Physical AT-101 positions on the full-size board. Fn is a firmware key.
NAMES = {value: key for key, value in KEY_IDS.items()}
NAMES.update({
    30: 'CAPSLOCK', 42: 'BACKSLASH', 44: 'LEFTSHIFT', 45: '102ND', 54: 'DOT',
    57: 'RIGHTSHIFT', 58: 'LEFTCTRL', 60: 'LEFTALT', 62: 'RIGHTALT', 64: 'RIGHTCTRL',
    75: 'INSERT', 76: 'DELETE', 79: 'LEFT', 80: 'HOME', 81: 'END', 83: 'UP', 84: 'DOWN',
    85: 'PAGEUP', 86: 'PAGEDOWN', 89: 'RIGHT', 90: 'NUMLOCK', 91: 'KP7', 92: 'KP4',
    93: 'KP1', 95: 'KPSLASH', 96: 'KP8', 97: 'KP5', 98: 'KP2', 99: 'KP0',
    100: 'KPASTERISK', 101: 'KP9', 102: 'KP6', 103: 'KP3', 104: 'KPDOT',
    105: 'KPMINUS', 106: 'KPPLUS', 108: 'KPENTER', 110: 'ESC', 124: 'SYSRQ',
    125: 'SCROLLLOCK', 126: 'PAUSE', 127: 'LEFTMETA', 128: 'RIGHTMETA', 129: 'COMPOSE',
})
NAMES.update({111 + n: 'F' + str(n) for n in range(1, 13)})


def emergency(depths):
    return all(depths.get(key, 0) >= 48 for key in (58, 60, 110))


def output(keyboard, pad, previous, current):
    from evdev import ecodes as codes
    if previous[0] != current[0]:
        old, new = linux_keys(previous[0]), linux_keys(current[0])
        modifiers = {codes.KEY_LEFTCTRL, codes.KEY_RIGHTCTRL, codes.KEY_LEFTALT, codes.KEY_RIGHTALT,
                     codes.KEY_LEFTSHIFT, codes.KEY_RIGHTSHIFT, codes.KEY_LEFTMETA, codes.KEY_RIGHTMETA}
        for key in sorted(old - new, key=modifiers.__contains__):
            keyboard.write(codes.EV_KEY, key, 0)
        for key in sorted(new - old, key=modifiers.__contains__, reverse=True):
            keyboard.write(codes.EV_KEY, key, 1)
        if old != new:
            keyboard.syn()
    if pad and previous[1] != current[1]:
        for axis, value in current[1].items():
            if previous[1].get(axis) != value:
                pad.write(codes.EV_ABS, getattr(codes, 'ABS_' + axis), value)
        pad.syn()


def gamepad():
    from evdev import AbsInfo, UInput, ecodes as codes
    axes = [(axis, AbsInfo(0, -32767, 32767, 0, 0, 0)) for axis in (codes.ABS_X, codes.ABS_Y)]
    axes.extend((axis, AbsInfo(0, 0, 255, 0, 0, 0)) for axis in (codes.ABS_Z, codes.ABS_RZ))
    return UInput({codes.EV_ABS: axes, codes.EV_KEY: [codes.BTN_SOUTH, codes.BTN_EAST]},
                  name='OpenRazer Analog Controller', bustype=codes.BUS_VIRTUAL)


def keyboard_device():
    from evdev import UInput, ecodes
    return UInput({ecodes.EV_KEY: sorted(linux_keys(NAMES)), ecodes.EV_REP: []},
                  name='OpenRazer Analog Keyboard', bustype=ecodes.BUS_VIRTUAL)
