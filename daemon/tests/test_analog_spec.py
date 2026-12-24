# SPDX-License-Identifier: GPL-2.0-or-later
import pytest
from openrazer_daemon.analog.spec import KEY_IDS, decode, encode, normalize


def test_round_trip():
    for press in range(15, 251):
        for release in (5, press - 10):
            assert encode(*decode(press, release)) == (press, release)
    assert KEY_IDS['A'] == 31
    assert len(set(KEY_IDS.values())) == 53


@pytest.mark.parametrize('bad', [
    {}, [], {'mode': 'unknown'}, {'mode': 'rapid', 'press': True}, {'mode': 'drive', 'seconds': 0},
    {'mode': 'stick', 'controls': 'WASD'}, {'mode': 'rapid', 'rapid_keys': []},
    {'mode': 'drive', 'controls': ['W', 'A', 'S', 'A']}, {'mode': 'drive', 'unknown': 1},
    {'mode': 'rapid', 'delta': 0}, {'mode': 'rapid', 'release': 180},
    {'mode': 'rapid', 'rapid_keys': ['INVALID']}, {'mode': 'stick', 'seconds': 14401},
])
def test_bad_options(bad):
    with pytest.raises(ValueError):
        normalize(bad)


def test_options_do_not_mutate_input():
    input_options = dict(mode='rapid', controls=list('ijkl'))
    out = normalize(input_options)
    assert out['controls'] == out['rapid_keys'] == list('IJKL')
    assert out == normalize(out)
    assert input_options == dict(mode='rapid', controls=list('ijkl'))
