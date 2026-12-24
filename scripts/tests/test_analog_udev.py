# SPDX-License-Identifier: GPL-2.0-or-later
"""Both parent matches must be separate, udev cannot combine two ancestors."""
from pathlib import Path


def test_depth_stream_access_is_scoped():
    rules = (Path(__file__).resolve().parents[2] / "install_files/udev/99-razer.rules").read_text()
    depth = [line for line in rules.splitlines() if '.OPENRAZER_DEPTH' in line]
    assert len(depth) == 2
    assert 'SUBSYSTEM=="hidraw"' in depth[0] and 'KERNELS=="0003:1532:0266.*"' in depth[0]
    assert 'ENV{.OPENRAZER_DEPTH}="1"' in depth[0]
    assert 'ENV{.OPENRAZER_DEPTH}=="1"' in depth[1] and 'ATTRS{bInterfaceNumber}=="01"' in depth[1]
    assert 'GROUP="plugdev"' in depth[1] and 'MODE="0640"' in depth[1]
