"""Thread-reentrant CPU capacity slots for the supplemental recovery invocation.

The frozen caller and renderer both acquire the same slot. Nested acquisition
on one thread must consume only one slot; independent threads remain bounded.
No provider, model, layout, or content code is imported here.
"""
from __future__ import annotations

import threading


class ReentrantCapacityLimiter:
    def __init__(self, capacity=2):
        if not isinstance(capacity, int) or isinstance(capacity, bool) or capacity < 1:
            raise ValueError("CPU capacity must be a positive integer.")
        self.capacity = capacity
        self._slots = threading.BoundedSemaphore(capacity)
        self._local = threading.local()

    def acquire(self, blocking=True, timeout=None):
        if not blocking and timeout is not None:
            raise ValueError("Cannot specify a timeout for a nonblocking acquire.")
        depth = getattr(self._local, "depth", 0)
        if depth:
            self._local.depth = depth + 1
            return True
        acquired = self._slots.acquire(blocking=blocking, timeout=timeout)
        if acquired:
            self._local.depth = 1
        return acquired

    def release(self):
        depth = getattr(self._local, "depth", 0)
        if not depth:
            raise RuntimeError("Cannot release a CPU slot not owned by this thread.")
        self._local.depth = depth - 1
        if depth == 1:
            self._slots.release()

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.release()

