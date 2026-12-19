import pathlib
p = pathlib.Path("driver.js")
src = p.read_text()
old = "const SCALE = 'scale=512:512:force_original_aspect_ratio=decrease:flags=bicubic,format=rgba,pad=512:512:(ow-iw)/2:(oh-ih)/2:color=0x00000000,format=yuva420p';"
new = "const SCALE = 'scale=512:512:force_original_aspect_ratio=increase:flags=bicubic,crop=512:512,format=yuva420p';"
assert src.count(old) == 1, "anchor not found"
p.write_text(src.replace(old, new))
print("PATCHED")
