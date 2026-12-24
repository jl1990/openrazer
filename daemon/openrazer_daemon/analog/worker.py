# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded, nonblocking status pipe. Closing stdin stops the mapper."""
import json
import os
import subprocess
import sys
import time


class Worker:
    def __init__(self, options):
        self.last_seen = time.monotonic()
        self.snapshot = {}
        self.buffer = b''
        self.process = subprocess.Popen(
            [sys.executable, '-m', 'openrazer.analog_worker'],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
        try:
            os.set_blocking(self.process.stdout.fileno(), False)
            self.process.stdin.write(json.dumps(options).encode() + b'\n')
        except Exception:
            self.stop()
            raise

    def feed(self, chunk):
        lines = (self.buffer + chunk).split(b'\n')
        self.buffer = lines.pop()
        if len(self.buffer) > 65536:
            raise ValueError('Oversized worker message')
        for line in lines:
            message = json.loads(line)
            if message == {'heartbeat': True}:
                self.last_seen = time.monotonic()
                continue
            if (not isinstance(message, dict) or not message
                    or message.keys() - {'ready', 'stats', 'depths', 'error', 'calibration', 'latency'}):
                raise ValueError('Invalid worker message')
            self.snapshot.update(message)
            self.last_seen = time.monotonic()

    def _drain(self):
        data = self.process.stdout.read(65536)
        if data:
            self.feed(data)

    def poll(self):
        code = self.process.poll()
        self._drain()
        return code

    def stop(self):
        child = self.process
        child.stdin.close()
        try:
            child.wait(timeout=.8)
        except subprocess.TimeoutExpired:
            child.terminate()
            try:
                child.wait(timeout=.5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
        finally:
            try:
                # A final sample can arrive between requesting stop and child exit.
                self._drain()
            finally:
                child.stdout.close()
