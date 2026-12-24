# SPDX-License-Identifier: GPL-2.0-or-later
"""Simulate independent key travel cycles and axis response without hardware."""

import pytest

from openrazer.analog_mapping import Diagnostics, Mapping
from openrazer_daemon.analog.spec import KEY_IDS, encode, normalize


def session(**options):
    mapper = Mapping.from_options(normalize(options))
    metrics = Diagnostics(mapper)

    def send(depths, when, elapsed_ns=0):
        held, axes = mapper.update(depths)
        metrics.update(depths, held, when, elapsed_ns)
        return held, axes

    return send, metrics


def test_new_features_default_to_linear_without_press_counting_or_timestamps():
    options = normalize({'mode': 'stick'})
    assert options['statistics'] is False
    assert options['curve'] == 'linear'
    assert 'calibrate' not in options
    send, metrics = session(**options)
    for t, depth in enumerate([190, 0, 170]):
        send({31: depth}, t * .01)
    assert metrics.snapshot()['stats']['presses'] == metrics.snapshot()['stats']['fast_pairs'] == 0
    assert not metrics.last and not metrics.pressed
    assert 'calibration' not in metrics.snapshot()


@pytest.mark.parametrize('bad', [
    {'statistics': 1}, {'statistics': 'false'}, {'curve': 'random'}, {'curve': []},
    {'calibrate': 'A'}, {'calibrate': 'A', 'rapid_keys': ['A', 'B']},
    {'calibrate': 'A', 'rapid_keys': ['B']}, {'calibrate': None, 'rapid_keys': ['A']},
    {'calibrate': 'A', 'mode': 'drive', 'rapid_keys': ['A']},
])
def test_bad_options_rejected_before_hardware(bad):
    with pytest.raises(ValueError):
        normalize({'mode': 'rapid', **bad})


@pytest.mark.parametrize('mode', ['stick', 'drive'])
def test_response_lut_monotonic_and_symmetric(mode):
    axes = {}
    for curve in ('soft', 'linear', 'sharp'):
        mapper = Mapping.from_options(normalize(dict(mode=mode, curve=curve, deadzone=10)))
        travel = [mapper.update({KEY_IDS['D']: depth})[1]['X'] for depth in range(256)]
        assert travel == sorted(travel)
        assert travel[:11] == [0] * 11
        assert travel[-1] == 32767
        assert mapper.update({KEY_IDS['A']: 160})[1]['X'] == -travel[160]
        assert mapper.update({KEY_IDS['D']: 160, KEY_IDS['A']: 160})[1]['X'] == 0
        axes[curve] = mapper.update({KEY_IDS['S']: 160})[1]['Y' if mode == 'stick' else 'Z']
        if mode == 'drive':
            assert mapper.update({KEY_IDS['W']: 160})[1]['RZ'] == axes[curve]
    assert 0 < axes['soft'] < axes['linear'] < axes['sharp']


def test_latency_is_aggregated_without_history_or_overcounting_unmeasured_reports():
    send, metrics = session(mode='drive')
    send({}, 0)
    assert 'latency' not in metrics.snapshot()
    send({}, 1, 1500)
    send({}, 2, 2300)
    assert metrics.snapshot()['latency'] == {'samples': 2, 'mean_us': 1.9, 'max_us': 2.3}


def test_opt_in_statistics_only_count_selected_keys():
    send, metrics = session(mode='stick', statistics=True)
    for i, depth in enumerate([191, 0, 188, 0]):
        send({31: depth, 61: depth}, i * .01)
    stats = metrics.snapshot()['stats']
    assert (stats['presses'], stats['fast_pairs']) == (2, 1)
    assert list(metrics.last) == [31]


def calibration(peaks):
    send, metrics = session(mode='rapid', calibrate='a', rapid_keys=['A'])
    for i, depth in enumerate(peaks):
        # The target key must never type into the focused application.
        held, _ = send({31: depth, 61: 230}, i)
        assert held == {61}
        send({31: depth - 30}, i + .01)
        send({31: depth}, i + .02)
        send({}, i + .1)
    return metrics.snapshot()['calibration']


def test_calibration_rejects_noise_and_incomplete_cycles():
    send, metrics = session(mode='rapid', calibrate='A', rapid_keys=['a'])
    for i, depth in enumerate([0, 10, 0, 200, 190, 160, 120, 115, 145, 190]):
        send({31: depth}, i)
    progress = metrics.snapshot()['calibration']
    assert progress == dict(key='A', cycles=0, required=8, quality='collecting', press=None, release=None)
    send({}, 11)
    send({31: 180}, 11.01)
    send({}, 11.02)
    assert metrics.snapshot()['calibration']['cycles'] == 1


@pytest.mark.parametrize('peaks', [[220, 125] * 4, [95] * 8])
def test_inconsistent_or_shallow_cycles_do_not_produce_thresholds(peaks):
    result = calibration(peaks)
    assert result['quality'] == 'unstable'
    assert result['press'] is result['release'] is None


def test_calibration_is_bounded_and_adapts_to_individual_press_depth():
    weak = calibration([175] * 8)
    strong = calibration([250] * 8)
    assert weak['quality'] == strong['quality'] == 'ready'
    assert weak['press'] < strong['press']
    for result in (weak, strong):
        press, release = encode(result['press'], result['release'])
        assert release <= 61 and press <= 143
        assert press - release >= 40
    assert calibration([175] * 8 + [255] * 100) == weak


def test_typing_and_observed_thresholds_share_hysteresis_at_boundaries():
    send, metrics = session(mode='stick', statistics=True)
    for i, depth in enumerate([142, 143, 143, 112, 111, 111, 112, 143, 0]):
        held, _ = send({31: depth, 61: depth}, i)
        assert (61 in held) == (31 in metrics.pressed)
    assert metrics.snapshot()['stats']['presses'] == 2
