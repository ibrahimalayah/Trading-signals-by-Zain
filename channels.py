"""
The list of Telegram channels the board reads, saved in channels.json.
You add and remove channels on the website (Channels tab).
"""
import json
import re
import threading
import time

MAX_CHANNELS = 20
NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{3,31}$")


def clean_name(value):
    """'@name', 't.me/name', 'https://t.me/s/name' -> 'name' (or None if not a valid public name)."""
    v = (value or "").strip()
    for prefix in ("https://", "http://", "www.", "t.me/s/", "t.me/", "telegram.me/", "@"):
        if v.lower().startswith(prefix):
            v = v[len(prefix):]
    v = v.split("?")[0].strip("/")
    return v if NAME_RE.match(v) else None


class ChannelBook:
    def __init__(self, path, defaults):
        self.path = path
        self.lock = threading.Lock()
        self.version = 0            # goes up when channels are added/removed (reader reloads)
        self.items = []
        try:
            self.items = json.loads(path.read_text(encoding="utf-8")).get("channels", [])
        except Exception:
            for d in defaults:
                n = clean_name(d)
                if n and not self._find(n):
                    self.items.append(self._new(n))
            self._save()

    @staticmethod
    def _new(name):
        return {"name": name, "title": name, "followers": None, "kind": None, "joined": None,
                "scam": False, "verified": False, "status": "waiting", "error": "", "added_at": time.time()}

    def _find(self, name):
        return next((c for c in self.items if c["name"].lower() == name.lower()), None)

    def _save(self):
        try:
            self.path.write_text(json.dumps({"channels": self.items}, indent=1, ensure_ascii=False),
                                 encoding="utf-8")
        except OSError:
            pass

    def names(self):
        with self.lock:
            return [c["name"] for c in self.items]

    def list(self):
        with self.lock:
            return [dict(c) for c in self.items]

    def get(self, name):
        with self.lock:
            c = self._find(name or "")
            return dict(c) if c else None

    def add(self, value):
        """Returns (ok, message)."""
        name = clean_name(value)
        if not name:
            return False, "That isn't a public channel name. Use the name after t.me/ (e.g. Free_Nasdaqsignals_team)."
        with self.lock:
            if self._find(name):
                return False, "@%s is already in your list." % name
            if len(self.items) >= MAX_CHANNELS:
                return False, "You can follow up to %d channels. Remove one first." % MAX_CHANNELS
            self.items.append(self._new(name))
            self.version += 1
            self._save()
        return True, "Added @%s." % name

    def remove(self, name):
        with self.lock:
            c = self._find(name or "")
            if not c:
                return False, "Not in your list."
            self.items.remove(c)
            self.version += 1
            self._save()
        return True, "Removed @%s." % c["name"]

    def update(self, name, **info):
        """Store what Telegram told us about a channel (title, followers, status...)."""
        with self.lock:
            c = self._find(name)
            if c:
                c.update({k: v for k, v in info.items() if k in c})
                self._save()
