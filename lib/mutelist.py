"""Persistent per-group mute list. Saved to data/mute/<bot-number>.json (atomic writes),
so mutes survive restarts. A muted person's messages are deleted until someone unmutes them.
"""
import json
import os
import re
from pathlib import Path

DIR = Path(__file__).resolve().parent.parent / "data" / "mute"
_CACHE = {}


def digits(jid):
    return re.sub(r"\D", "", str(jid or "").split("@")[0].split(":")[0])


def _file(phone):
    return DIR / f"{digits(phone) or 'unknown'}.json"


def _load(phone):
    key = digits(phone) or "unknown"
    if key not in _CACHE:
        try:
            _CACHE[key] = json.loads(_file(phone).read_text("utf-8"))
        except Exception:
            _CACHE[key] = {}
    return _CACHE[key]


def _save(phone, data):
    key = digits(phone) or "unknown"
    _CACHE[key] = data
    DIR.mkdir(parents=True, exist_ok=True)
    tmp = _file(phone).with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), "utf-8")
    os.replace(tmp, _file(phone))


def mute(phone, group_jid, *ids):
    clean = sorted({digits(i) for i in ids if digits(i)})
    if not clean:
        return False
    data = _load(phone)
    g = data.setdefault(group_jid, {})
    for rec in g.values():
        if set(rec.get("ids", [])) & set(clean):
            return False
    g[clean[0]] = {"ids": clean, "warned": False}
    _save(phone, data)
    return True


def unmute(phone, group_jid, *ids):
    clean = {digits(i) for i in ids if digits(i)}
    data = _load(phone)
    g = data.get(group_jid, {})
    hit = next((k for k, rec in g.items() if set(rec.get("ids", [])) & clean), None)
    if not hit:
        return False
    del g[hit]
    if not g:
        data.pop(group_jid, None)
    _save(phone, data)
    return True


def is_muted(phone, group_jid, *ids):
    clean = {digits(i) for i in ids if digits(i)}
    if not clean:
        return False
    g = _load(phone).get(group_jid, {})
    return any(set(rec.get("ids", [])) & clean for rec in g.values())


def warn_needed(phone, group_jid, *ids):
    """True the first time a muted person is caught in this group — then remembers not to warn again."""
    clean = {digits(i) for i in ids if digits(i)}
    data = _load(phone)
    g = data.get(group_jid, {})
    for rec in g.values():
        if set(rec.get("ids", [])) & clean:
            if rec.get("warned"):
                return False
            rec["warned"] = True
            _save(phone, data)
            return True
    return False
