#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later

"""Read actuation and release thresholds or try a temporary adjustment on a Huntsman V2 Analog."""

import argparse
import signal
import time

from openrazer.client import DeviceManager
from openrazer.client.constants import HUNTSMAN_KEY_IDS


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, epilog="Do not change profiles or keyboard mode during a test.")
    parser.add_argument("keys", nargs="*", type=str.upper, metavar="KEY",
                        help="physical US key name, for example A, W or SPACE")
    parser.add_argument("--all", action="store_true", help="select the entire supported typing block")
    parser.add_argument("--press", type=float, help="press depth in mm (default: unchanged)")
    parser.add_argument("--release", type=float, help="release depth in mm (default: unchanged)")
    parser.add_argument("--seconds", type=int, default=60, help="temporary test duration, default 60")
    args = parser.parse_args(argv)
    if args.all == bool(args.keys) or any(k not in HUNTSMAN_KEY_IDS for k in args.keys):
        parser.error("Provide supported US key names or --all")
    if args.all:
        args.keys = list(HUNTSMAN_KEY_IDS)
    if args.seconds <= 0:
        parser.error("--seconds must be positive")
    devices = [d for d in DeviceManager().devices if d.has("key_thresholds")]
    if len(devices) != 1:
        parser.error("Connect exactly one compatible keyboard and check the loaded driver and daemon")
    device = devices[0]

    def show(key):
        press, release = device.get_key_thresholds(key)
        print(f"{key}  press {press:.3f} mm  release {release:.3f} mm", flush=True)
        return press, release

    current = {key: show(key) for key in args.keys}
    if args.press is None and args.release is None:
        return
    changes = {key: (press if args.press is None else args.press,
                     release if args.release is None else args.release) for key, (press, release) in current.items()}
    try:
        with device.temporary_key_thresholds(changes):
            print(f"Testing for {args.seconds} seconds. Press Ctrl+C to restore early.")
            for key in changes:
                show(key)
            time.sleep(args.seconds)
    except ValueError as exc:
        parser.error(str(exc))
    except KeyboardInterrupt:
        print()
    print("Current values after test:")
    for key in current:
        show(key)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    signal.signal(signal.SIGHUP, signal.default_int_handler)
    main()
