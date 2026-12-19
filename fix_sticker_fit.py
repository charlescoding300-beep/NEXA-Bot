import pathlib
p = pathlib.Path("commands/sticker.py")
src = p.read_text()
old = '''def fit(flags):
    return (f"scale={SIZE}:{SIZE}:force_original_aspect_ratio=decrease:flags={flags},"
            f"format=rgba,pad={SIZE}:{SIZE}:(ow-iw)/2:(oh-ih)/2:color=0x00000000,format=yuva420p")'''
new = '''def fit(flags):
    return (f"scale={SIZE}:{SIZE}:force_original_aspect_ratio=increase:flags={flags},"
            f"crop={SIZE}:{SIZE},format=yuva420p")'''
assert src.count(old) == 1, "anchor not found"
p.write_text(src.replace(old, new))
print("PATCHED")
