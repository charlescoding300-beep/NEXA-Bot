"""Per-session settings (own prefix, mode, owners...). Saved to data/settings/<number>.json."""
import json
import os
from pathlib import Path

DIR = Path(__file__).resolve().parent.parent / "data" / "settings"


class Settings:
    def __init__(self, number, defaults=None):
        self.path = DIR / f"{number}.json"
        self.data = dict(defaults or {})
        try:
            self.data.update(json.loads(self.path.read_text("utf-8")))
        except Exception:
            pass

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value
        self._save()

    def all(self):
        return dict(self.data)

    def _save(self):
        DIR.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), "utf-8")
        os.replace(tmp, self.path)          # atomic: never a half-written file

    def wipe(self):
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass
