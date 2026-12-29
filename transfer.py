"""Bounded, cancellable media processing and streaming byte accounting."""
from __future__ import annotations

import subprocess
import threading
import time
from pathlib import Path


class Cancelled(Exception):
    pass


class Transfer:
    """Aggregate concurrent streams. Retrying replaces an asset's previous count."""

    def __init__(self, callback=None, stop=None):
        self.callback = callback
        self.stop = stop or threading.Event()
        self.lock = threading.Lock()
        self.total = 0
        self.sent = {}
        self.last = 0
        self.start = 0

    def check(self):
        if self.stop.is_set():
            raise Cancelled("Upload cancelled.")

    def begin(self, files):
        self.total = sum(path.stat().st_size for path in files)
        self.start = time.monotonic()
        self.sent.clear()

    def chunks(self, path: Path):
        self.check()
        sent = 0
        with path.open("rb") as handle:
            while data := handle.read(512 * 1024):
                self.check()
                yield data
                sent += len(data)
                if self.callback:
                    with self.lock:
                        self.sent[path] = sent
                        now = time.monotonic()
                        count = sum(self.sent.values())
                        if now - self.last >= .15 or count == self.total:
                            self.callback(count, self.total, count / max(.001, now - self.start))
                            self.last = now


def run_media(command, options, transfer=None):
    """Drain both pipes while allowing a cancelled job to terminate ffmpeg."""
    if not transfer:
        return subprocess.run(command, **options)
    transfer.check()
    kwargs = dict(options)
    timeout = kwargs.pop("timeout")
    kwargs.pop("capture_output")
    kwargs.pop("check")
    with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, **kwargs) as process:
        deadline = time.monotonic() + timeout
        try:
            while True:
                transfer.check()
                try:
                    stdout, stderr = process.communicate(timeout=.3)
                    return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)
                except subprocess.TimeoutExpired:
                    if time.monotonic() >= deadline:
                        raise
        except BaseException:
            process.kill()
            process.communicate()
            raise
