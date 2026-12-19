from pathlib import Path

p = Path("driver.js")
s = p.read_text()

needle = "const chatJid = m.key.remoteJid;"

if needle not in s:
    raise SystemExit("ERROR: Event handler location not found.")

backup = Path("driver.js.nexa-probe-backup")

if not backup.exists():
    backup.write_text(s)
    print("Original driver backed up.")

if "NEXA_CHANNEL_PROBE" in s:
    print("Probe already installed.")
else:
    replacement = """const chatJid = m.key.remoteJid;

        if (chatJid?.endsWith('@newsletter')) {
          emit({
            type: 'NEXA_CHANNEL_PROBE',
            session: id,
            jid: chatJid,
            messageId: m.key.id,
            text: textOf(m),
            timestamp: ts
          });
        }
"""

    p.write_text(s.replace(needle, replacement, 1))
    print("Channel probe installed successfully.")

print("Driver:", p.resolve())
