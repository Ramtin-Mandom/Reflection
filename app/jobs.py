"""Background work: model calls, transcription and Slack.

Dedicated lanes each start one thread on demand. "chat" holds what the user waits for in the conversation, one job after the
other; "background" holds End session work, so a reply never queues behind a summary; "patterns" holds the longer
pattern review, so neither of them queues behind that. "voice" handles optional local playback. Results are posted to a
thread-safe queue that the UI thread drains; the UI only polls while a job is outstanding. Each job has a cancel
token; a cancelled job's late result is dropped and reported as cancelled.

A job may make independent provider calls at the same time with `run_all`. `CallSlots` allows at most two such
calls in flight across the app, and lets a waiting conversation call go before End session work.
"""
import queue
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

from app.cancel import CancelToken, Cancelled

LANES = ("chat", "background", "patterns", "voice")
MAX_CALLS = 2


class CallSlots:
    def __init__(self, limit=MAX_CALLS):
        self.limit, self.used, self.waiting = limit, 0, 0
        self._changed = threading.Condition()

    @contextmanager
    def hold(self, token, interactive=True):
        """One provider call. `interactive`: the user waits for it in the conversation."""
        with self._changed:
            self.waiting += interactive
            try:
                while self.used >= self.limit or (self.waiting and not interactive):
                    if token.cancelled:
                        raise Cancelled()
                    self._changed.wait(0.1)
                if token.cancelled:
                    raise Cancelled()
                self.used += 1
            finally:
                self.waiting -= interactive
                self._changed.notify_all()
        try:
            yield
        finally:
            with self._changed:
                self.used -= 1
                self._changed.notify_all()


def run_all(calls, limit=MAX_CALLS):
    """Runs independent calls ({key: function}) side by side. Returns {key: (result, exception)}; one that fails
    doesn't affect the others."""
    def attempt(fn):
        try:
            return fn(), None
        except Exception as e:  # noqa: BLE001 - handed to the caller, which decides per call
            return None, e

    if len(calls) < 2 or limit < 2:
        return {k: attempt(fn) for k, fn in calls.items()}
    with ThreadPoolExecutor(max_workers=min(limit, len(calls)), thread_name_prefix="provider-call") as pool:
        running = {k: pool.submit(attempt, fn) for k, fn in calls.items()}
        return {k: f.result() for k, f in running.items()}


class Jobs:
    def __init__(self):
        self._pools = {lane: ThreadPoolExecutor(max_workers=1, thread_name_prefix=f"{lane}-worker") for lane in LANES}
        self.slots = CallSlots()
        self.results = queue.Queue()
        self._pending = 0
        self._lock = threading.Lock()
        self._closed = False

    @property
    def pending(self):
        with self._lock:
            return self._pending

    def submit(self, fn, on_done, on_error, on_cancel=None, lane="chat"):
        """Runs fn(token) in the background. Exactly one callback later runs on the UI thread
        (via drain): on_done(result), on_error(exc) or on_cancel()."""
        token = CancelToken()
        with self._lock:
            if self._closed:
                raise RuntimeError("shutting down")
            self._pending += 1

        def run():
            try:
                result = fn(token)
                if token.cancelled:
                    self.results.put((on_cancel, ()))
                else:
                    self.results.put((on_done, (result,)))
            except Cancelled:
                self.results.put((on_cancel, ()))
            except Exception as e:  # reported to the UI as a bounded error
                if token.cancelled:
                    self.results.put((on_cancel, ()))
                else:
                    self.results.put((on_error, (e,)))

        self._pools[lane].submit(run)
        return token

    def post(self, callback, *args):
        """From a running job: runs callback(*args) on the UI thread at the next drain (used to save a
        provider conversation ID as soon as it is known). Does not count as a job."""
        self.results.put((callback, args, False))

    def drain(self):
        """Runs queued callbacks on the calling (UI) thread. Returns True while jobs remain."""
        while True:
            try:
                item = self.results.get_nowait()
            except queue.Empty:
                break
            cb, args = item[0], item[1]
            if len(item) == 2:
                with self._lock:
                    self._pending -= 1
            if cb is not None:
                cb(*args)
        return self.pending > 0

    def shutdown(self, tokens=()):
        with self._lock:
            self._closed = True
        for t in tokens:
            t.cancel()
        for pool in self._pools.values():
            pool.shutdown(wait=False, cancel_futures=True)
