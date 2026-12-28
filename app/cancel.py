"""Stopping background work. A token is shared by a job and every client process it starts."""
import threading


class Cancelled(Exception):
    """The user stopped the work, or the app is closing."""


class CancelToken:
    def __init__(self):
        self._lock = threading.Lock()
        self.cancelled = False
        self._attached = []

    def attach(self, handle):
        """`handle.close()` ends one running call. After cancel it is closed at once."""
        with self._lock:
            if not self.cancelled:
                self._attached.append(handle)
                return
        handle.close()

    def detach(self, handle):
        with self._lock:
            if handle in self._attached:
                self._attached.remove(handle)

    def cancel(self):
        with self._lock:
            self.cancelled = True
            handles, self._attached = self._attached, []
        for h in handles:
            h.close()
