"""Everyone who ever opened the Telegram bot: their Telegram ID, name, language, first/last seen, bans.
Saved in data/telegram_users.json so the owner can see who is who."""
import json
import os
import time
from pathlib import Path

FILE = Path(__file__).resolve().parent.parent / "data" / "telegram_users.json"


def display_name(u):
    return ("@" + u["username"]) if u.get("username") else (u.get("first_name") or str(u.get("id")))


def ago(ts):
    s = max(0, int(time.time() - (ts or 0)))
    if s < 60: return "just now"
    if s < 3600: return f"{s // 60} min ago"
    if s < 86400: return f"{s // 3600} h ago"
    return f"{s // 86400} d ago"


class Users:
    def __init__(self):
        self.data, self.dirty = {}, False
        try:
            self.data = json.loads(FILE.read_text("utf-8"))
        except Exception:
            pass

    def touch(self, u):
        """Record a Telegram user dict. Returns True the first time we ever see them."""
        uid, now = str(u["id"]), int(time.time())
        rec = self.data.get(uid)
        new = rec is None
        if new:
            rec = self.data[uid] = {"first_seen": now, "pairs": 0, "banned": False}
        rec.update(name=display_name(u), username=u.get("username") or "", first_name=u.get("first_name") or "",
                   lang=u.get("language_code") or "", last_seen=now)
        self.dirty = True
        return new

    def get(self, uid):
        return self.data.get(str(uid))

    def banned(self, uid):
        return bool((self.get(uid) or {}).get("banned"))

    def set_banned(self, uid, value):
        if self.get(uid) is None:
            return False
        self.data[str(uid)]["banned"] = bool(value)
        self.dirty = True
        return True

    def bump_pairs(self, uid):
        if self.get(uid) is not None:
            self.data[str(uid)]["pairs"] = self.data[str(uid)].get("pairs", 0) + 1
            self.dirty = True

    def save(self):
        if not self.dirty:
            return
        FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=1, ensure_ascii=False), "utf-8")
        os.replace(tmp, FILE)
        self.dirty = False
