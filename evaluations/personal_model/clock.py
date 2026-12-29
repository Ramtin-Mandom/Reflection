"""The benchmark's own "now", set through the app's own clock (`app/clock.py`). The computer's clock is never touched.

Time still passes and order is kept: `pinned` shifts the app's clock so that it starts at the given moment. It applies to
the whole process, once, before any worker starts: never use it per thread, and never inside the running app.
"""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from app import clock

ZONE = "America/Edmonton"       # version 2 of the benchmark names its zone; the pinned days have one winter offset
OFFSET = timezone(timedelta(hours=-7), ZONE)


@contextmanager
def pinned(at, zone=None):
    """`at`: local time as ISO text, without a zone. `zone`: a tzinfo, or None for the zone of this computer."""
    if clock._source is not None:
        raise RuntimeError("the clock is already pinned")
    start = datetime.fromisoformat(at).replace(tzinfo=zone) if zone else datetime.fromisoformat(at).astimezone()
    began = datetime.now(timezone.utc)

    def source():
        return start + (datetime.now(timezone.utc) - began)

    with clock.use(source):
        yield


def today():
    """The app's own idea of today, to notice a day that changed during a run."""
    return clock.today().isoformat()
