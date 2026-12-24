# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded in-memory session measurements. No file or device access."""

from openrazer_daemon.analog.spec import KEY_IDS, LIMITS, decode


class _Calibration:
    """Summarize eight separated full releases, retaining only extrema."""

    REQUIRED = 8

    def __init__(self, key):
        self.key = key
        self.cycles = self.peak = self.highest = 0
        self.lowest = 255
        self.last_release = None

    def update(self, value, now):
        if self.cycles >= self.REQUIRED:
            return
        self.peak = max(value, self.peak)
        # Reversals while still depressed and jitter at rest are not cycles.
        if value > 12:
            return
        peak, self.peak = self.peak, 0
        if peak < 80 or (self.last_release is not None and now - self.last_release < .080):
            return
        self.last_release = now
        self.cycles += 1
        self.lowest = min(self.lowest, peak)
        self.highest = max(self.highest, peak)

    def snapshot(self):
        result = dict(key=self.key, cycles=self.cycles, required=self.REQUIRED,
                      quality='collecting', press=None, release=None)
        if self.cycles == self.REQUIRED:
            if self.lowest < 128 or self.highest - self.lowest > 64:
                result['quality'] = 'unstable'
            else:
                # A heuristic, never a firmware calibration. Leave 30% headroom
                # on the weakest press and a wide hysteresis for typing.
                press = min(LIMITS['press'][0], round(self.lowest * .70))
                release = round(press * .425)
                down, up = decode(press, release)
                result.update(quality='ready', press=round(down, 3), release=round(up, 3))
        return result


class Diagnostics:
    """Track only selected positions. No timestamps leave the mapper."""

    def __init__(self, mapper):
        self.mapper = mapper
        selected = mapper.rapid_keys if mapper.mode == 'rapid' else mapper.controls
        self.names = {v: k for k, v in KEY_IDS.items() if v in selected}
        self.depths = {name: 0 for name in self.names.values()}
        self.calibration = _Calibration(self.names[mapper.calibrate]) if mapper.calibrate is not None else None
        self.samples = self.total_ns = self.max_ns = 0
        self.pressed = set()
        self.last = {}
        self.presses = self.fast_pairs = self.peak = self.reports = self.noise = 0

    def update(self, depths, held, now, elapsed_ns=0):
        if elapsed_ns > 0:
            self.samples += 1
            self.total_ns += elapsed_ns
            self.max_ns = max(self.max_ns, elapsed_ns)
        if self.calibration:
            self.calibration.update(depths.get(self.mapper.calibrate, 0), now)
        self.reports += 1
        noise = False
        for key, name in self.names.items():
            value = depths.get(key, 0)
            self.depths[name] = value
            self.peak = max(value, self.peak)
            noise |= 0 < value <= self.mapper.deadzone
            if not self.mapper.statistics:
                continue
            if self.mapper.mode == 'rapid' and not self.calibration:
                down = key in held
            else:
                down = self.mapper.digital_down(value, key in self.pressed)
            if not down:
                self.pressed.discard(key)
            elif key not in self.pressed:
                self.pressed.add(key)
                self.presses += 1
                if key in self.last and now - self.last[key] < .040:
                    self.fast_pairs += 1
                self.last[key] = now
        self.noise += int(noise)

    def snapshot(self):
        stats = dict(presses=self.presses, fast_pairs=self.fast_pairs, peak=self.peak,
                     reports=self.reports, noise=self.noise)
        result = dict(depths=self.depths.copy(), stats=stats)
        if self.samples:
            result['latency'] = dict(samples=self.samples, mean_us=round(self.total_ns / self.samples / 1000, 3),
                                     max_us=round(self.max_ns / 1000, 3))
        if self.calibration:
            result['calibration'] = self.calibration.snapshot()
        return result
