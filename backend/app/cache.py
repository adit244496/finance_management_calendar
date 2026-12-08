"""Short-lived memory of expensive read-only results (Dashboard AMC / PPM summary, the live status strip).

* A result is reused for up to TTL seconds for the same key (user, projects, day …).
* Any successful save anywhere (POST / PUT / PATCH / DELETE) forgets everything at once (see bump(), called from
  app.after_request), so nobody sees stale figures after a change.
* Identical requests that arrive while the first is still being worked out wait for it instead of repeating the
  work (repeated tab clicks, two people opening the Dashboard, the development double-render) - in one process,
  Python works out heavy results one at a time, so repeats made every other request wait.
* Per process: with several app copies (Azure scale-out) another copy's save is seen within TTL seconds.
"""
import threading
import time

TTL = 60
MAX_ENTRIES = 400
_lock = threading.Lock()
_store = {}      # (key, version) -> (created, value)
_inflight = {}   # (key, version) -> Event
_version = 0
_enabled = True


def bump():
    """Forget every remembered result (a save happened)."""
    global _version
    with _lock:
        _version += 1
        _store.clear()


def set_enabled(on: bool):
    global _enabled
    _enabled = on
    bump()


def remember(key, fn, ttl=TTL):
    """fn() for this key, or the remembered result if it is recent enough."""
    if not _enabled:
        return fn()
    with _lock:
        k = (key, _version)
        hit = _store.get(k)
        if hit and time.monotonic() - hit[0] < ttl:
            return hit[1]
        ev = _inflight.get(k)
        owner = ev is None
        if owner:
            ev = _inflight[k] = threading.Event()
    if not owner:
        ev.wait(60)
        with _lock:
            hit = _store.get(k)
        return hit[1] if hit else fn()
    try:
        value = fn()
        with _lock:
            if k[1] == _version:   # not saved over meanwhile
                if len(_store) >= MAX_ENTRIES:
                    for old in sorted(_store, key=lambda x: _store[x][0])[: MAX_ENTRIES // 4]:
                        _store.pop(old, None)
                _store[k] = (time.monotonic(), value)
        return value
    finally:
        with _lock:
            _inflight.pop(k, None)
        ev.set()
