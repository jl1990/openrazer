# SPDX-License-Identifier: GPL-2.0-or-later

# Macro LED effect ID's
MACRO_LED_STATIC = 0x00
MACRO_LED_BLINK = 0x01

# Wave Directions
WAVE_RIGHT = 0x01
WAVE_LEFT = 0x02

# Wheel directions
WHEEL_RIGHT = 0x01
WHEEL_LEFT = 0x02

# Reactive
REACTIVE_500MS = 0x01
REACTIVE_1000MS = 0x02
REACTIVE_1500MS = 0x03
REACTIVE_2000MS = 0x04

# Starlight
STARLIGHT_FAST = 0x01
STARLIGHT_NORMAL = 0x02
STARLIGHT_SLOW = 0x03

# Ripple
RIPPLE_REFRESH_RATE = 0.05

# NOTE: These constants are deprecated. Use values from supported_poll_rates instead
POLL_8000HZ = 8000
POLL_4000HZ = 4000
POLL_2000HZ = 2000
POLL_1000HZ = 1000
POLL_500HZ = 500
POLL_250HZ = 250
POLL_125HZ = 125

# Physical AT-101 positions, not Linux keycodes or USB HID usages.
# https://github.com/janeblower/easyrazer/blob/master/crates/core/src/keymap.rs
HUNTSMAN_KEY_IDS = {
    'GRAVE': 1, **dict(zip('1234567890', range(2, 12))), 'MINUS': 12, 'EQUAL': 13,
    'BACKSPACE': 15, 'TAB': 16, **dict(zip('QWERTYUIOP', range(17, 27))),
    'LEFTBRACE': 27, 'RIGHTBRACE': 28, 'BACKSLASH': 29,
    **dict(zip('ASDFGHJKL', range(31, 40))), 'SEMICOLON': 40, 'APOSTROPHE': 41,
    'NON_US_POUND': 42, 'ENTER': 43, 'NON_US_BACKSLASH': 45,
    **dict(zip('ZXCVBNM', range(46, 53))), 'COMMA': 53, 'PERIOD': 54, 'SLASH': 55,
    'SPACE': 61,
}
