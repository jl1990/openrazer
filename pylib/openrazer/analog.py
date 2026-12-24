# SPDX-License-Identifier: GPL-2.0-or-later
"""Opt-in Huntsman V2 Analog depth reader and virtual input profiles.

Protocol reference: github.com/Monkleys/OpenActuation/blob/main/docs/devices/razer-huntsman-v2-analog.md
"""
import argparse
import contextlib
import fcntl
import os
from pathlib import Path
import select
import signal
import time

from openrazer.client.constants import HUNTSMAN_KEY_IDS


def decode(report):
    """Report 07 on USB interface 1 is a padded snapshot of AT-101 depths."""
    if len(report) != 24 or report[0] != 7:
        return None
    return {key: depth for key, depth in zip(report[1::2], report[2::2]) if key and depth}


class Mapping:
    """Convert depth snapshots to held AT-101 positions and absolute axes."""

    def __init__(self, mode, controls=(18, 31, 32, 33), deadzone=12, press=143,
                 release=111, delta=32, rapid_keys=None):
        if mode not in ('stick', 'drive', 'rapid'):
            raise ValueError('Unknown profile')
        if len(controls) != 4 or len(set(controls)) != 4:
            raise ValueError('Choose four distinct controls: up, left, down, right')
        if not (0 <= deadzone < 255 and 0 <= release < press <= 255 and 1 <= delta <= 255):
            raise ValueError('Invalid depth, release must be below press, delta must be positive')
        self.mode, self.controls, self.deadzone = mode, controls, deadzone
        self.press, self.release, self.delta = press, release, delta
        self.rapid_keys = set(controls) if rapid_keys is None else set(rapid_keys)
        self.held = set()
        self.extreme = {}

    def update(self, depths):
        axes = {}
        if self.mode != 'rapid':
            def travel(key):
                return max(0, depths.get(key, 0) - self.deadzone) / (255 - self.deadzone)

            up, left, down, right = map(travel, self.controls)
            axes['X'] = round((right - left) * 32767)
            if self.mode == 'stick':
                axes['Y'] = round((down - up) * 32767)
            else:
                axes.update(Z=round(down * 255), RZ=round(up * 255))

        held = set()
        for key in depths.keys() | self.held | self.extreme.keys():
            if self.mode != 'rapid' and key in self.controls:
                continue
            depth = depths.get(key, 0)
            if depth == 0:
                self.extreme.pop(key, None)
                continue
            if self.mode == 'rapid' and key in self.rapid_keys:
                if key in self.held:
                    peak = max(self.extreme[key], depth)
                    active = depth > peak - self.delta
                    self.extreme[key] = peak if active else depth
                elif key in self.extreme:
                    low = min(self.extreme[key], depth)
                    active = depth >= low + self.delta
                    self.extreme[key] = depth if active else low
                else:
                    active = depth >= self.press
                    if active:
                        self.extreme[key] = depth
            else:
                active = depth > self.release if key in self.held else depth >= self.press
            if active:
                held.add(key)
        self.held = held
        return held, axes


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
            os.closerange(3, reader)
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


def linux_keys(positions):
    from evdev import ecodes
    return {getattr(ecodes, 'KEY_' + NAMES[p]) for p in positions if p in NAMES}


# Physical AT-101 positions on the full-size board. Fn is a firmware key.
NAMES = {value: key for key, value in HUNTSMAN_KEY_IDS.items()}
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


def run_input(fd, mapper, keyboard, pad, seconds):
    previous = mapper.update({})
    deadline = time.monotonic() + seconds
    try:
        while time.monotonic() < deadline:
            if not select.select([fd], [], [], 0.1)[0]:
                continue
            report = os.read(fd, 64)
            if not report:
                raise RuntimeError('Keyboard disconnected')
            depths = decode(report)
            if depths is None:
                continue
            if emergency(depths):
                break
            current = mapper.update(depths)
            output(keyboard, pad, previous, current)
            previous = current
    finally:
        output(keyboard, pad, previous, mapper.update({}))


def key_list(value):
    try:
        return tuple(HUNTSMAN_KEY_IDS[key.strip().upper()] for key in value.split(','))
    except KeyError as exc:
        raise argparse.ArgumentTypeError('Unknown key: ' + str(exc)) from exc


def main():
    parser = argparse.ArgumentParser(description='Huntsman V2 Analog. Left Ctrl + Left Alt + Esc exits.')
    parser.add_argument('mode', choices=['stick', 'drive', 'rapid', 'check'])
    parser.add_argument('--controls', type=key_list, default='W,A,S,D', help='up,left,down,right')
    parser.add_argument('--rapid-keys', type=key_list, help='comma separated, defaults to controls')
    parser.add_argument('--deadzone', type=int, default=12)
    parser.add_argument('--press', type=int, default=143)
    parser.add_argument('--release', type=int, default=111)
    parser.add_argument('--delta', type=int, default=32, help='Rapid Trigger travel, 1..255')
    parser.add_argument('--seconds', type=int, default=60, help='session limit in seconds (1..14400)')
    args = parser.parse_args()
    if not 1 <= args.seconds <= 14400:
        parser.error('Invalid session length')
    try:
        mode, raw = discover()
        if args.mode == 'check':
            print('Depth interface:', raw, 'readable:', os.access(raw, os.R_OK))
            print('uinput writable:', os.access('/dev/uinput', os.W_OK))
            print('Hardware mode:', mode.read_bytes() == bytes(2))
            return
        mapper = Mapping(args.mode, args.controls, args.deadzone, args.press, args.release,
                         args.delta, args.rapid_keys)
        from evdev import UInput, ecodes as codes
        with contextlib.ExitStack() as stack:
            stream = stack.enter_context(raw.open('rb', buffering=0))
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            keyboard = stack.enter_context(UInput({codes.EV_KEY: sorted(linux_keys(NAMES)), codes.EV_REP: []},
                                                  name='OpenRazer Analog Keyboard', bustype=codes.BUS_VIRTUAL))
            pad = None if args.mode == 'rapid' else stack.enter_context(gamepad())
            time.sleep(0.5)  # let the compositor discover both devices before changing mode
            print('Left Ctrl + Left Alt + Esc to exit. Reconnect USB if typing stops.', flush=True)
            with guarded_session(mode):
                run_input(stream.fileno(), mapper, keyboard, pad, args.seconds)
    except KeyboardInterrupt:
        return
    except (OSError, ValueError, RuntimeError, ImportError) as exc:
        parser.exit(1, str(exc) + '\n')


if __name__ == '__main__':
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, signal.default_int_handler)
    main()
