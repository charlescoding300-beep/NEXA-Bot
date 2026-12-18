import re

# Maps A-Z / a-z onto the "mathematical monospace" Unicode range (the bot's established look),
# leaving links/@tags untouched. Standalone on purpose: does not import or alter index.py.
_UP = {chr(c): chr(0x1D670 + c - 0x41) for c in range(0x41, 0x5B)}    # A-Z
_LOW = {chr(c): chr(0x1D68A + c - 0x61) for c in range(0x61, 0x7B)}   # a-z
_MAP = {**_UP, **_LOW}

_SKIP = re.compile(r'(https?://\S+|www\.\S+|chat\.whatsapp\.com/\S+|@\S+)', re.IGNORECASE)


def mono(text):
    out, pos = [], 0
    for m in _SKIP.finditer(text):
        out.append(_convert(text[pos:m.start()]))
        out.append(m.group(0))
        pos = m.end()
    out.append(_convert(text[pos:]))
    return "".join(out)


def _convert(s):
    return "".join(_MAP.get(ch, ch) for ch in s)
