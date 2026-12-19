import pathlib

# 1) duration -> 20s on the real driver.js call
p1 = pathlib.Path("driver.js")
s1 = p1.read_text()
old1 = """          await sendSound(sock, msg.jid, {
            filePath: msg.path, useVideoAudio: true, fit: 'cover',
            packName: msg.pack || 'NEXA', publisher: msg.author || '', emojis: ['🔊'],
          });"""
new1 = """          await sendSound(sock, msg.jid, {
            filePath: msg.path, useVideoAudio: true, fit: 'cover',
            packName: msg.pack || 'NEXA', publisher: msg.author || '', emojis: ['🔊'],
            durationSec: 20, maxDurationSec: 20,
          });"""
assert s1.count(old1) == 1, "driver.js anchor not found"
p1.write_text(s1.replace(old1, new1))

# 2) fps -> raised ladder on the installed wa-sound-sticker package itself (not exposed as an option)
p2 = pathlib.Path("node_modules/wa-sound-sticker/src/media.js")
s2 = p2.read_text()
old2 = """    const presets = [
      [512, 15, 72],
      [512, 12, 55],
      [384, 12, 50],
      [320, 10, 40],
      [256, 8, 30],
    ];"""
new2 = """    const presets = [
      [512, 24, 72],
      [512, 20, 55],
      [384, 18, 50],
      [320, 15, 40],
      [256, 12, 30],
    ];"""
assert s2.count(old2) == 1, "media.js anchor not found"
p2.write_text(s2.replace(old2, new2))

print("PATCHED both")
