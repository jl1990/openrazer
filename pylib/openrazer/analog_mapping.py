# SPDX-License-Identifier: GPL-2.0-or-later
"""Pure translation of analog depth reports to virtual axes and key states."""
from openrazer_daemon.analog.spec import KEY_IDS, LIMITS, MODES
from openrazer.analog_diagnostics import Diagnostics

__all__ = ['Diagnostics', 'Mapping']


def _response_table(deadzone, curve):
    """Apply the curve after removing the dead zone, once per session."""
    linear = tuple(max(0, v - deadzone) / (255 - deadzone) for v in range(256))
    if curve == 'linear':
        return linear
    if curve == 'soft':
        return tuple(v * v for v in linear)
    if curve == 'sharp':
        return tuple(v * (2 - v) for v in linear)
    raise ValueError('Unknown response curve')


class Mapping:
    """Convert depth snapshots to held AT-101 positions and absolute axes."""

    @classmethod
    def from_options(cls, options):
        """Translate normalized physical names to AT-101 positions once."""
        return cls(options['mode'], tuple(KEY_IDS[k] for k in options['controls']),
                   options['deadzone'], options['press'], options['release'], options['delta'],
                   {KEY_IDS[k] for k in options['rapid_keys']}, curve=options['curve'],
                   statistics=options['statistics'], calibrate=options.get('calibrate'))

    def __init__(self, mode, controls=tuple(KEY_IDS[k] for k in 'WASD'), deadzone=LIMITS['deadzone'][0],
                 press=LIMITS['press'][0], release=LIMITS['release'][0], delta=LIMITS['delta'][0], rapid_keys=None,
                 *, curve='linear', statistics=False, calibrate=None):
        if mode not in MODES:
            raise ValueError('Unknown profile')
        if len(controls) != 4 or len(set(controls)) != 4:
            raise ValueError('Choose four distinct controls: up, left, down, right')
        if not (0 <= deadzone < 255 and 0 <= release < press <= 255 and 1 <= delta <= 255):
            raise ValueError('Invalid depth, release must be below press, delta must be positive')
        self.mode, self.controls, self.deadzone = mode, controls, deadzone
        self.press, self.release, self.delta = press, release, delta
        self.rapid_keys = set(controls) if rapid_keys is None else set(rapid_keys)
        self.statistics = statistics
        self.calibrate = KEY_IDS[calibrate] if calibrate is not None else None
        self.travel = _response_table(deadzone, curve)
        self.held = set()
        self.extreme = {}

    def digital_down(self, depth, held):
        """One hysteresis rule for typing and observable axis activations."""
        return depth > self.release if held else depth >= self.press

    def update(self, depths):
        axes = {}
        if self.mode != 'rapid':
            up, left, down, right = (self.travel[depths.get(key, 0)] for key in self.controls)
            axes['X'] = round((right - left) * 32767)
            if self.mode == 'stick':
                axes['Y'] = round((down - up) * 32767)
            else:
                axes.update(Z=round(down * 255), RZ=round(up * 255))

        held = set()
        # Absent keys are released in a snapshot, including Rapid Trigger latches.
        for key in self.extreme.keys() - depths.keys():
            del self.extreme[key]
        for key, depth in depths.items():
            if key == self.calibrate or (self.mode != 'rapid' and key in self.controls):
                continue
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
                active = self.digital_down(depth, key in self.held)
            if active:
                held.add(key)
        self.held = held
        return held, axes
