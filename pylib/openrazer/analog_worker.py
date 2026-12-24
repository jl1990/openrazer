# SPDX-License-Identifier: GPL-2.0-or-later
"""Private OpenRazer mapper process. The daemon owns the control pipe."""
import contextlib
import fcntl
import json
import os
import select
import signal
import sys
import time

from openrazer.analog_hid import decode, discover, emergency, gamepad, guarded_session, keyboard_device, output
from openrazer.analog_mapping import Diagnostics, Mapping
from openrazer_daemon.analog.spec import normalize


class PipeWriter:
    """Drop a stale snapshot on backpressure rather than delay input events."""

    def __init__(self, fd):
        self.fd = fd
        os.set_blocking(fd, False)

    def __call__(self, payload):
        line = json.dumps(payload, separators=(',', ':')).encode('ascii') + b'\n'
        # Linux guarantees an atomic write for pipe messages up to PIPE_BUF.
        if len(line) > select.PIPE_BUF:
            raise ValueError('Oversized worker message')
        try:
            return os.write(self.fd, line) == len(line)
        except BlockingIOError:
            return False


class Telemetry:
    """Bound the IPC update frequency, including the final release after a burst."""

    def __init__(self, mapper, emit):
        self.diagnostics = Diagnostics(mapper)
        self.emit = emit
        self.dirty = False
        self.next_send = 0
        self.next_heartbeat = None

    def update(self, depths, held, now, elapsed_ns=0):
        self.diagnostics.update(depths, held, now, elapsed_ns)
        self.dirty = True
        self.flush(now)

    def flush(self, now):
        if self.dirty and now >= self.next_send:
            self.send_pending()
            self.next_send = now + 1 / 15
        elif self.next_heartbeat is not None:
            if now < self.next_heartbeat:
                return
            # Emit in the input loop itself, so a stalled mapper misses its pulse.
            self.emit({'heartbeat': True})
        self.next_heartbeat = now + .5

    def send_pending(self):
        if self.dirty:
            self.dirty = self.emit(self.diagnostics.snapshot()) is False


def run_input(fd, mapper, keyboard, pad, seconds, *, supervisor=None, telemetry=None):
    """Run until timeout, emergency chord, pipe closure or disconnect."""
    previous = mapper.update({})
    deadline = time.monotonic() + seconds
    inputs = [fd] if supervisor is None else [fd, supervisor]
    try:
        while True:
            now = time.monotonic()
            if now >= deadline:
                return
            timeout = min(deadline - now, .1)
            if telemetry:
                telemetry.flush(now)
                if telemetry.dirty:
                    timeout = min(timeout, max(0, telemetry.next_send - now))
            ready = select.select(inputs, [], [], timeout)[0]
            # After configuration, EOF or any control byte requests termination.
            if supervisor in ready:
                return
            if fd not in ready:
                continue
            report = os.read(fd, 64)
            if not report:
                raise RuntimeError('Keyboard disconnected')
            started_ns = time.perf_counter_ns()
            depths = decode(report)
            if depths is None:
                continue
            if emergency(depths):
                return
            current = mapper.update(depths)
            output(keyboard, pad, previous, current)
            previous = current
            if telemetry:
                elapsed_ns = time.perf_counter_ns() - started_ns
                telemetry.update(depths, current[0], time.monotonic(), elapsed_ns)
    finally:
        output(keyboard, pad, previous, mapper.update({}))
        if telemetry:
            telemetry.send_pending()


def serve(options, control_fd, emit):
    """Validate before opening the device. Never enter driver mode without a supervisor."""
    opts = normalize(options)
    mapper = Mapping.from_options(opts)
    mode, raw = discover()
    with contextlib.ExitStack() as stack:
        stream = stack.enter_context(raw.open('rb', buffering=0))
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        keyboard = stack.enter_context(keyboard_device())
        pad = None if mapper.mode == 'rapid' else stack.enter_context(gamepad())
        # Let the compositor discover the virtual devices and observe early cancellation.
        if select.select([control_fd], [], [], .5)[0]:
            return
        with guarded_session(mode):
            if emit({'ready': True}) is False:
                raise RuntimeError('Supervisor unavailable')
            run_input(stream.fileno(), mapper, keyboard, pad, opts['seconds'],
                      supervisor=control_fd, telemetry=Telemetry(mapper, emit))


def main():
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, signal.default_int_handler)
    emit = PipeWriter(sys.stdout.fileno())
    try:
        line = sys.stdin.buffer.readline(16384)
        if not line.endswith(b'\n'):
            raise ValueError('Missing configuration')
        serve(json.loads(line), sys.stdin.fileno(), emit)
        return 0
    except (KeyboardInterrupt, BrokenPipeError):
        return 0
    except Exception as exc:
        # Keep identifiers, host paths and raw input out of user-visible errors.
        errors = {PermissionError: 'Check the HID and uinput permissions',
                  BlockingIOError: 'Another reader is using the keyboard',
                  FileNotFoundError: 'Keyboard or uinput unavailable',
                  ValueError: 'Invalid analog configuration',
                  ModuleNotFoundError: 'Missing analog runtime dependencies'}
        with contextlib.suppress(BrokenPipeError):
            emit({'error': errors.get(type(exc), 'Analog session failed. Reconnect USB if typing stops.')})
        return 1


if __name__ == '__main__':
    sys.exit(main())
