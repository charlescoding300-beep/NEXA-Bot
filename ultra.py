"""Speed patch for Nexa. Run inside ~/nexabot:  python ultra.py"""
import shutil
import sys
from pathlib import Path

HELPER = """// ULTRA: each session keeps its own group info; one shared fetch per group, never one per reply
async function groupInfo(S, jid) {
  const hit = S.groupCache.get(jid);
  if (hit?.participants) return hit;
  S.metaWait ||= new Map();
  if (!S.metaWait.has(jid)) {
    S.metaWait.set(jid, S.sock.groupMetadata(jid)
      .then(md => { S.groupCache.set(jid, md); return md; })
      .catch(() => undefined)
      .finally(() => S.metaWait.delete(jid)));
  }
  return S.metaWait.get(jid);
}

async function startSession("""

CHANGES = {
    "index.py": [
        ("max_size=2 ** 24, ping_interval=None)",
         "max_size=2 ** 24, ping_interval=None, compression=None)"),
    ],
    "driver.js": [
        ("new WebSocket(CORE);", "new WebSocket(CORE, { perMessageDeflate: false });"),
        ("async function startSession(", HELPER),
        ("cachedGroupMetadata: async jid => S.groupCache.get(jid)",
         "cachedGroupMetadata: async jid => groupInfo(S, jid)"),
        ("        emit({ type: 'status', session: id, state: 'connected',",
         "        sock.groupFetchAllParticipating?.().then(all => Object.values(all).forEach(putGroup)).catch(() => {});\n"
         "        emit({ type: 'status', session: id, state: 'connected',"),
    ],
}

result = {}
for name, changes in CHANGES.items():
    text = Path(name).read_text(encoding="utf-8")
    if "compression=None" in text or "ULTRA: each session" in text:
        sys.exit(f"{name} is already patched. Nothing changed.")
    for old, new in changes:
        if text.count(old) != 1:
            sys.exit(f"{name} is different from what I expected ({old!r}). Nothing changed.")
        text = text.replace(old, new)
    result[name] = text

for name, text in result.items():
    shutil.copy(name, name + ".before_ultra")
    Path(name).write_text(text, encoding="utf-8")
print("ULTRA patch applied. Restart the bot.")
