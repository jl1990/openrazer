# SPDX-License-Identifier: GPL-2.0-or-later
"""Shared wire contract for the daemon, CLI, mapper and client. No hardware I/O."""

from math import isfinite

# Physical AT-101 positions, not Linux keycodes or USB HID usages.
# https://github.com/janeblower/easyrazer/blob/master/crates/core/src/keymap.rs
KEY_IDS = {
    'GRAVE': 1, **dict(zip('1234567890', range(2, 12))), 'MINUS': 12, 'EQUAL': 13,
    'BACKSPACE': 15, 'TAB': 16, **dict(zip('QWERTYUIOP', range(17, 27))),
    'LEFTBRACE': 27, 'RIGHTBRACE': 28, 'BACKSLASH': 29,
    **dict(zip('ASDFGHJKL', range(31, 40))), 'SEMICOLON': 40, 'APOSTROPHE': 41,
    'NON_US_POUND': 42, 'ENTER': 43, 'NON_US_BACKSLASH': 45,
    **dict(zip('ZXCVBNM', range(46, 53))), 'COMMA': 53, 'PERIOD': 54, 'SLASH': 55,
    'SPACE': 61,
}

MODES = ('stick', 'drive', 'rapid')
CURVES = ('linear', 'soft', 'sharp')
LIMITS = {
    # default, minimum, maximum
    'press': (143, 1, 255), 'release': (111, 0, 254), 'delta': (32, 1, 255),
    'deadzone': (12, 0, 254), 'seconds': (600, 1, 14400),
}


def encode(press_mm, release_mm):
    """Quantize estimated travel in millimetres to the board's hardware units."""
    for value in (press_mm, release_mm):
        if type(value) not in (int, float) or not 1.5 <= value <= 3.6 or not isfinite(value):
            raise ValueError('Invalid depth')
    press, release = (round((v - 1.5) * 255 / 2.1) for v in (press_mm, release_mm))
    if not 15 <= press <= 250 or not 5 <= release <= press - 10:
        raise ValueError('Press must be 1.62–3.56 mm and release at least 0.083 mm shallower')
    return press, release


def decode(press, release):
    return 1.5 + press * 2.1 / 255, 1.5 + release * 2.1 / 255


def key_names(names):
    if not isinstance(names, (list, tuple)) or not 1 <= len(names) <= len(KEY_IDS):
        raise ValueError('Expected a non-empty list of physical keys')
    if not all(isinstance(k, str) and k.upper() in KEY_IDS for k in names):
        raise ValueError('Unknown physical key')
    keys = [k.upper() for k in names]
    if len(set(keys)) != len(keys):
        raise ValueError('Keys must be distinct')
    return keys


def normalize(options):
    """Validate before changing keyboard mode, including requests from D-Bus."""
    if not isinstance(options, dict) or options.get('mode') not in MODES:
        raise ValueError('Expected analog mode stick, drive or rapid')
    if options.keys() - LIMITS.keys() - {'mode', 'controls', 'rapid_keys', 'curve', 'statistics', 'calibrate'}:
        raise ValueError('Unexpected mode setting')
    controls = key_names(options.get('controls', list('WASD')))
    if len(controls) != 4:
        raise ValueError('Select four controls')
    result = dict(mode=options['mode'], controls=controls, rapid_keys=key_names(options.get('rapid_keys', controls)))
    result['curve'] = options.get('curve', 'linear')
    if result['curve'] not in CURVES:
        raise ValueError('Unknown response curve')
    result['statistics'] = options.get('statistics', False)
    if type(result['statistics']) is not bool:
        raise ValueError('Expected boolean for statistics')
    if 'calibrate' in options:
        key, = key_names([options['calibrate']])
        if result['mode'] != 'rapid' or result['rapid_keys'] != [key]:
            raise ValueError('Calibration requires exactly one matching Rapid Trigger key')
        result['calibrate'] = key
    for field, (default, low, high) in LIMITS.items():
        value = options.get(field, default)
        if type(value) is not int or not low <= value <= high:
            raise ValueError(f'{field} must be an integer between {low} and {high}')
        result[field] = value
    if result['release'] >= result['press']:
        raise ValueError('Release must be shallower than actuation')
    return result
