import pathlib
p = pathlib.Path("driver.js")
src = p.read_text()

reps = [
    ("await run('ffmpeg', ['-y', '-v', 'error', '-i', msg.path, '-t', '8', '-an',",
     "await run('ffmpeg', ['-y', '-v', 'error', '-i', msg.path, '-t', '20', '-an',"),
    ("await run('ffmpeg', ['-y', '-v', 'error', '-i', msg.path, '-t', '8', '-vn',",
     "await run('ffmpeg', ['-y', '-v', 'error', '-i', msg.path, '-t', '20', '-vn',"),
    ("if (d > 0) seconds = Math.max(1, Math.min(8, Math.round(d)));",
     "if (d > 0) seconds = Math.max(1, Math.min(20, Math.round(d)));"),
]

for old, new in reps:
    assert src.count(old) == 1, f"anchor not found: {old[:50]}..."
    src = src.replace(old, new)

p.write_text(src)
print("PATCHED — .as video/audio/sticker length now synced at 20 seconds")
