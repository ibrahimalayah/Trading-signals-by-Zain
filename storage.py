"""
Where the board keeps its data (signals, trades, results, channel list).

On your Mac:  plain files in the project folder (signals.json, trades.json, ...).
Online:       a Render Key Value store (set REDIS_URL), because free online servers
              lose their files on every restart or update.

Each piece of data is a `Blob` that behaves like a small text file:
  blob.read_text()  -> the saved text (FileNotFoundError if nothing saved yet)
  blob.write_text(text)
If the Key Value store is unreachable, it falls back to a local file so nothing crashes.
"""
import os
import threading
from pathlib import Path

_client = None
_client_lock = threading.Lock()
KEY_PREFIX = "signal-board:"


def _redis():
    """The Key Value client, or None when REDIS_URL isn't set."""
    global _client
    url = (os.getenv("REDIS_URL") or "").strip()
    if not url:
        return None
    with _client_lock:
        if _client is None:
            import redis
            _client = redis.from_url(url, socket_timeout=5, socket_connect_timeout=5, decode_responses=True)
        return _client


def backend_name():
    return "Render Key Value" if _redis() is not None else "files"


class Blob:
    def __init__(self, folder, name):
        self.name = name
        self.path = Path(folder) / name

    def read_text(self, encoding="utf-8"):
        r = _redis()
        if r is not None:
            try:
                value = r.get(KEY_PREFIX + self.name)
            except Exception as e:
                print("  Storage: Key Value not reachable (%s) — using a local file" % type(e).__name__)
                return self.path.read_text(encoding=encoding)
            if value is None:
                raise FileNotFoundError(self.name)
            return value
        return self.path.read_text(encoding=encoding)

    def write_text(self, data, encoding="utf-8"):
        r = _redis()
        if r is not None:
            try:
                r.set(KEY_PREFIX + self.name, data)
                return len(data)
            except Exception as e:
                print("  Storage: Key Value not reachable (%s) — saving to a local file" % type(e).__name__)
        return self.path.write_text(data, encoding=encoding)
