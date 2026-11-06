"""Cross-process request pacer for rate-limited APIs.

Parallel sweeps run as separate processes. Each one backing off on its own
after a 429 wastes most of the key's capacity: in the first parallel Luminal
sweep 84% of call time was spent in backoff and the processes averaged ~8
requests/min against a limit near 80. The pacer makes all processes draw
request slots from one shared schedule kept in a small state file, so the
aggregate rate sits just under the limit instead of oscillating around it.

Rate control is AIMD: every success nudges the rate up by ``step``, every 429
cuts it by ``backoff`` and pauses the whole schedule. It converges on whatever
limit the key actually has, so a raised limit is picked up automatically
(``max_rpm`` is the ceiling).

The pacer only changes *when* a request is sent, never what is sent, so it has
no effect on prompts, responses or measurements.
"""
from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

if os.name == "nt":
    import msvcrt
else:
    import fcntl


@dataclass
class SharedPacer:
    path: Path
    rpm: float = 60.0              # starting rate, requests per minute
    min_rpm: float = 5.0
    max_rpm: float = 600.0
    step: float = 0.05             # additive increase per success (+1 rpm per 20 calls)
    backoff: float = 0.7           # multiplicative decrease per 429
    pause_s: float = 5.0           # global pause after a 429 with no Retry-After
    cut_cooldown_s: float = 10.0   # at most one rate cut per window
    _tlock: Any = field(default_factory=threading.Lock, repr=False)

    def __post_init__(self) -> None:
        self.path = Path(self.path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lockfile = self.path.with_suffix(self.path.suffix + ".lock")

    # ---------------------------------------------------------- file locking
    # An OS byte-range lock on a lock file that is never deleted. The earlier
    # create/delete lock file failed on Windows: the delete is refused while
    # anything (e.g. an antivirus scan of the new file) holds a handle, so every
    # caller waited out a stale-lock timeout and throughput fell to ~4 rpm. The
    # OS releases these locks itself if the holding process dies.
    def _acquire_lock(self) -> None:
        self._fh = open(self._lockfile, "a+b")
        if os.name == "nt":
            while True:
                try:
                    self._fh.seek(0)
                    msvcrt.locking(self._fh.fileno(), msvcrt.LK_NBLCK, 1)
                    return
                except OSError:
                    time.sleep(0.002)
        else:
            fcntl.flock(self._fh.fileno(), fcntl.LOCK_EX)

    def _release_lock(self) -> None:
        try:
            if os.name == "nt":
                self._fh.seek(0)
                msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
        finally:
            self._fh.close()

    def _write(self, text: str) -> None:
        for i in range(50):                     # transient Windows sharing violations
            try:
                self.path.write_text(text, encoding="utf-8")
                return
            except PermissionError:
                time.sleep(0.01 * (i + 1))
        self.path.write_text(text, encoding="utf-8")

    def _read(self) -> dict:
        for i in range(50):
            try:
                return json.loads(self.path.read_text(encoding="utf-8"))
            except (FileNotFoundError, json.JSONDecodeError):
                return {}
            except PermissionError:
                time.sleep(0.01 * (i + 1))
        return {}

    def _update(self, fn) -> Any:
        """Run ``fn(state) -> result`` atomically across threads and processes."""
        with self._tlock:
            self._acquire_lock()
            try:
                st = self._read()
                st.setdefault("next", 0.0)
                st.setdefault("rpm", self.rpm)
                st["rpm"] = min(self.max_rpm, max(self.min_rpm, float(st["rpm"])))
                out = fn(st)
                # Written in place: every reader holds the lock, so no one can
                # see a half-written file. Renaming a temp file over it fails on
                # Windows while another process still has a handle open.
                self._write(json.dumps(st))
                return out
            finally:
                self._release_lock()

    # ---------------------------------------------------------- public API
    def acquire(self) -> float:
        """Block until this caller's slot. Returns seconds waited."""
        def take(st: dict) -> float:
            now = time.time()
            slot = max(now, float(st["next"]))
            st["next"] = slot + 60.0 / st["rpm"]
            return slot
        slot = self._update(take)
        wait = max(0.0, slot - time.time())
        if wait:
            time.sleep(wait)
        return wait

    def on_success(self) -> None:
        def up(st: dict) -> None:
            st["rpm"] = min(self.max_rpm, st["rpm"] + self.step)
        self._update(up)

    def on_throttle(self, retry_after: float | None = None) -> None:
        def down(st: dict) -> None:
            now = time.time()
            # One overload produces a 429 in every process at once; cutting once
            # per process would collapse the rate (0.7**6 = 12%). Cut at most
            # once per cooldown window; every 429 still extends the pause.
            if now - float(st.get("last_cut", 0.0)) >= self.cut_cooldown_s:
                st["rpm"] = max(self.min_rpm, st["rpm"] * self.backoff)
                st["last_cut"] = now
            pause = retry_after if retry_after is not None else self.pause_s
            st["next"] = max(float(st["next"]), time.time() + pause)
        self._update(down)

    def current_rpm(self) -> float:
        return self._update(lambda st: st["rpm"])
