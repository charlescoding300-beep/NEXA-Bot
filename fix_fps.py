import pathlib

# .sticker (commands/sticker.py)
p1 = pathlib.Path("commands/sticker.py")
s1 = p1.read_text()
old1 = "ANIM_TRIES = [(20, 62), (18, 52), (15, 42), (12, 32), (10, 22), (8, 12)]   # (fps, quality)"
new1 = "ANIM_TRIES = [(30, 55), (24, 45), (20, 36), (15, 28), (12, 20), (8, 12)]   # (fps, quality)"
assert s1.count(old1) == 1, "sticker.py anchor not found"
p1.write_text(s1.replace(old1, new1))

# .as (driver.js)
p2 = pathlib.Path("driver.js")
s2 = p2.read_text()
old2 = "for (const [fps, q] of [[20, 62], [18, 52], [15, 42], [12, 32], [10, 22], [8, 12]]) {"
new2 = "for (const [fps, q] of [[30, 55], [24, 45], [20, 36], [15, 28], [12, 20], [8, 12]]) {"
assert s2.count(old2) == 1, "driver.js anchor not found"
p2.write_text(s2.replace(old2, new2))

print("PATCHED both")
