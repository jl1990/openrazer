# SPDX-License-Identifier: GPL-2.0-or-later
"""Command-line client for the OpenRazer analog service."""
import argparse
from contextlib import suppress
import os
import signal
import time

# Keep the original module's public adapter and mapping imports available.
from openrazer.analog_hid import (NAMES, decode, discover, emergency, gamepad,
                                 guarded_session, linux_keys, output, session)
from openrazer.analog_mapping import Mapping
from openrazer.analog_worker import run_input
from openrazer_daemon.analog.spec import CURVES, KEY_IDS, LIMITS, MODES, normalize

__all__ = ['NAMES', 'decode', 'discover', 'emergency', 'gamepad', 'guarded_session',
           'linux_keys', 'output', 'session', 'Mapping', 'run_input', 'key_list', 'main']


def _key_names(value):
    return [key.strip().upper() for key in value.split(',')]


def key_list(value):
    try:
        return tuple(KEY_IDS[key] for key in _key_names(value))
    except KeyError as exc:
        raise argparse.ArgumentTypeError('Unknown key: ' + str(exc)) from exc


def service():
    from openrazer.client import DeviceManager
    devices = [d for d in DeviceManager().devices if d.has('analog_service')]
    if len(devices) != 1:
        raise RuntimeError('Expected exactly one keyboard with OpenRazer analog service support')
    return devices[0].analog


def run_session(api, options):
    token = api.start(options)
    try:
        print('Left Ctrl + Left Alt + Esc to exit. Reconnect USB if typing stops.', flush=True)
        while True:
            state = api.status()
            if state['session'] != token or not state['active']:
                break
            time.sleep(.25)
    except BaseException:
        # A stale token cannot terminate a replacement session. Preserve the
        # original error if the daemon disappeared in the meantime.
        with suppress(Exception):
            api.stop(token)
        raise
    if state['session'] not in ('', token):
        return
    if state['error']:
        raise RuntimeError(state['error'])
    if options.get('statistics') and state.get('stats'):
        print('{presses} presses, {fast_pairs} fast pairs (<40 ms)'.format(**state['stats']))
    if state.get('latency'):
        print('Processing ({samples} samples): mean {mean_us} µs, max {max_us} µs'.format(**state['latency']))


def main(argv=None):
    parser = argparse.ArgumentParser(description='Huntsman V2 Analog. Left Ctrl + Left Alt + Esc exits.')
    parser.add_argument('mode', choices=(*MODES, 'check'))
    parser.add_argument('--curve', choices=CURVES, help='response curve for analog axes')
    parser.add_argument('--statistics', action='store_true', help='count fast pairs for this session')
    parser.add_argument('--controls', type=_key_names, default='W,A,S,D', help='up,left,down,right')
    parser.add_argument('--rapid-keys', type=_key_names, help='comma separated, defaults to controls')
    parser.add_argument('--deadzone', type=int, default=LIMITS['deadzone'][0])
    parser.add_argument('--press', type=int, default=LIMITS['press'][0])
    parser.add_argument('--release', type=int, default=LIMITS['release'][0])
    parser.add_argument('--delta', type=int, default=LIMITS['delta'][0], help='Rapid Trigger travel, 1..255')
    parser.add_argument('--seconds', type=int, default=60, help='session limit in seconds (1..14400)')
    args = parser.parse_args(argv)
    try:
        if args.mode == 'check':
            mode, raw = discover()
            print('Depth interface:', raw, 'readable:', os.access(raw, os.R_OK))
            print('uinput writable:', os.access('/dev/uinput', os.W_OK))
            print('Hardware mode:', mode.read_bytes() == bytes(2))
            return
        options = normalize({k: v for k, v in vars(args).items() if v is not None})
        run_session(service(), options)
    except KeyboardInterrupt:
        return
    except Exception as exc:
        parser.exit(1, str(exc) + '\n')


if __name__ == '__main__':
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, signal.default_int_handler)
    main()
