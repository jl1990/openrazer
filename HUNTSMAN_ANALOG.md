# Huntsman V2 Analog on Linux

Experimental support for the USB Huntsman V2 Analog (1532:0266). This fork targets Linux with OpenRazer, python3-evdev and uinput. The packaged commands below use the active desktop user. Nothing starts a mapper at login.

## Typing and double presses

Run `openrazer-thresholds A` to read A, or `openrazer-thresholds --all` for the supported typing block. Key names identify physical US positions irrespective of the selected language. Estimated distances in mm use 1.5 + 2.1 × raw / 255.

Try `openrazer-thresholds A --release 2.0 --seconds 60` to increase the return distance on a board whose press and release values are 2.68 and 2.41 mm. The program does a readback and restores the original values on normal exit, Ctrl+C, HUP or TERM. Test a single key before trying a group. Avoid concurrent profile or mode changes. Reconnecting the keyboard reloads its saved profile. No flash writes are used.

For programmatic use, check `device.has("key_thresholds")`, call `device.get_key_thresholds("A")` or use `with device.temporary_key_thresholds({"A": (2.68, 2.0)}):`. The direct setter changes the working copy until it is replaced. D-Bus exposes getKeyThresholds and setKeyThresholds on razer.device.analog. The binary key_thresholds sysfs attribute accepts exactly two bytes (press and release) at offset twice the AT-101 position. Only normal-layer keyboard assignments in RAM are writable. Press is 15–250, release is 5 to press minus 10.

## Analog sessions

Use `openrazer-analog check` first. The device must be in hardware mode. Access is required to the depth interface, device_mode and /dev/uinput. The installed udev rule allows plugdev members to read the keyboard's interface 1 raw HID reports, which can include keystrokes. Only grant group membership to trusted users.

| Command | Behavior |
| --- | --- |
| `openrazer-analog stick --controls W,A,S,D --deadzone 12` | Left/right on ABS_X and forward/back on ABS_Y |
| `openrazer-analog drive --controls W,A,S,D --deadzone 8` | Steering on ABS_X, brake on ABS_Z, throttle on ABS_RZ |
| `openrazer-analog rapid --rapid-keys W,A,S,D --press 143 --release 111 --delta 32` | First press at 143, then release and retrigger after a 32-step reversal on selected keys |

Controls are ordered up, left, down, right. Depths are raw 0–255. Other keys use fixed software press and release thresholds. Game bindings may need manual axis assignment. The controller exposes axes only for gameplay. Some games ignore mixed keyboard and gamepad input. Firmware Fn shortcuts, lighting and custom key remaps may differ in this mode.

Start with a short session. The default is 60 seconds. Use `--seconds 600` for ten minutes. Exit with **left Ctrl + left Alt + Esc** or Ctrl+C in the terminal. The board stops typing directly in analog mode. A virtual keyboard provides normal keys and the process keeps no keystroke log. A separate guard restores hardware mode if the mapper exits unexpectedly. Reconnect USB if typing stops. A mode change may discard temporary threshold settings. Never run this concurrently with other analog readers or during a threshold trial.

## Tests

From the repository root, run

```sh
PYTHONPATH=.:daemon:pylib python3 -m pytest -q daemon/tests/test_key_thresholds.py pylib/tests/test_keyboard_thresholds.py pylib/tests/test_analog.py scripts/tests/test_analog_udev.py
cc -std=gnu11 -Wall -Wextra -Werror scripts/tests/test_key_thresholds.c -o /tmp/openrazer-threshold-test
/tmp/openrazer-threshold-test
```

Protocol references include [EasyRazer](https://github.com/janeblower/easyrazer/blob/master/docs/en/devices/huntsman-v2-analog/protocol.md) for RAM assignments and [OpenActuation](https://github.com/Monkleys/OpenActuation/blob/main/docs/devices/razer-huntsman-v2-analog.md) for the depth report and AT-101 positions. These are independent community projects. No vendor calibration or factory reset is performed.

## Rebuilding the local Ubuntu packages

Upstream master at d2ef6275 still declares version 3.12.1. Build from a disposable copy so the DKMS module and the .debs are versioned together, ahead of the installed 3.12.5 stable packages. Install the build dependencies listed in debian/control first. Use Bash from this checkout and increment the local suffix for each new build.

```bash
set -eu
build=$(mktemp -d)
mkdir "$build/openrazer"
git ls-files -co --exclude-standard -z | tar --null -T - -cf - | tar -xf - -C "$build/openrazer"
cd "$build/openrazer"
version=3.12.5+git20261208.d2ef6275.analog1
sed -i "1s/(3.12.1) noble/($version) resolute/" debian/changelog
sed -i "s/3\\.12\\.1/$version/g" Makefile install_files/dkms/dkms.conf driver/razercommon.h daemon/setup.py daemon/openrazer_daemon/daemon.py pylib/setup.py pylib/openrazer/client/device_manager.py
dpkg-buildpackage -us -uc -b
ls "$build"/*.deb
```

This base removes the legacy macro API and razer_urls. Back up the matching official packages before changing an existing installation. After upgrading all four packages, reboot to load all updated modules, or reload the keyboard module and restart the user daemon if testing just the keyboard.
