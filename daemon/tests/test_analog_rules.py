# SPDX-License-Identifier: GPL-2.0-or-later
"""Rule evaluation uses synthetic process and configuration directories only."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from openrazer_daemon.analog import rules


class RuleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        self.proc = home / "proc"
        self.proc.mkdir()
        for override in (patch.dict(os.environ, XDG_CONFIG_HOME=str(home / "config")),
                         patch.object(rules, "_PROC", self.proc)):
            override.start()
            self.addCleanup(override.stop)
        self.rules = rules.Rules("test-device")

    def process(self, pid, path, comm=""):
        folder = self.proc / str(pid)
        folder.mkdir()
        (folder / "exe").symlink_to(path)
        (folder / "comm").write_text(comm + "\n", encoding="utf-8")
        return folder

    def test_disabled_never_scans(self):
        with patch.object(rules, "_running", side_effect=AssertionError):
            self.assertIsNone(self.rules.poll())

    def test_exact_native_and_disappearance(self):
        self.rules.set({"game": {"mode": "stick"}})
        self.process(11, "/opt/game.bin", "game")
        self.process(12, "/opt/Game")
        self.assertIsNone(self.rules.poll())
        folder = self.process(13, "/other/game")
        self.assertEqual(self.rules.poll(), ("game", self.rules.get()["game"]))
        (folder / "exe").unlink()
        self.assertIsNone(self.rules.poll())

    def test_proton_comm_and_precedence(self):
        self.rules.set({"zgame": {"mode": "rapid"}, "Race.exe": {"mode": "drive"}})
        self.process(22, "/opt/games/zgame")
        self.process(23, "/usr/bin/wine64-preloader", "Race.exe")
        self.assertEqual(self.rules.poll()[0], "Race.exe")
        self.assertEqual(rules.Rules("test-device").poll()[0], "Race.exe")
        self.rules.set({})
        self.assertIsNone(rules.Rules("test-device").poll())

    def test_different_uid_is_ignored(self):
        self.process(40, "/opt/game", "game.exe")
        self.rules.set({"game": {"mode": "rapid"}, "game.exe": {"mode": "drive"}})
        with patch.object(os, "getuid", return_value=os.getuid() + 1):
            self.assertIsNone(self.rules.poll())

    def test_atomic_private_per_device(self):
        self.rules.set({"game": {"mode": "stick"}})
        path = self.rules.path
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertNotIn("test-device", str(path))
        self.assertNotIn("test-device", path.read_text())
        self.assertEqual(rules.Rules("another-device").get(), {})
        old = self.rules.get()
        with patch.object(os, "replace", side_effect=OSError), self.assertRaises(OSError):
            self.rules.set({})
        self.assertEqual(old, self.rules.get())
        self.assertEqual(old, rules.Rules("test-device").get())

    def test_no_aliasing_or_partial_updates(self):
        mapping = {"game": {"mode": "drive"}}
        self.rules.set(mapping)
        mapping["game"]["mode"] = "rapid"
        self.rules.get()["game"]["controls"].clear()
        self.process(19, "/opt/game")
        name, options = self.rules.poll()
        self.assertEqual((name, options["mode"]), ("game", "drive"))
        self.assertEqual(len(options["controls"]), 4)
        options.clear()
        before = self.rules.get()
        for invalid in ("", " ", "..", "./foo", "a*b", "?.exe", "a\x00b", "x\ny", "a\\b", "a"*256):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.rules.set({"other": {"mode": "drive"}, invalid: {"mode": "stick"}})
        for invalid in ([], {"a": None}, {"a": {"mode": "typo"}}):
            with self.assertRaises(ValueError):
                self.rules.set(invalid)
        self.assertEqual(before, self.rules.get())
        self.assertEqual(before["game"]["mode"], "drive")

    def test_malformed_storage_preserved(self):
        self.rules.set({"game": {"mode": "stick"}})
        for bad in ("{", json.dumps({"version": 42, "rules": {}}), "false",
                    json.dumps({"version": True, "rules": {"game": {"mode": "drive"}}})):
            self.rules.path.write_text(bad)
            with self.assertLogs(level="WARNING"):
                self.assertEqual(rules.Rules("test-device").get(), {})
            self.assertEqual(self.rules.path.read_text(), bad)
