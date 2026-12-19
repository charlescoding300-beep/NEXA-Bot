import pathlib
p = pathlib.Path("driver.js")
src = p.read_text()

start1 = "  if (msg.type === 'soundsticker') {   // video -> animated sticker with its own audio glued on (tap-to-play)"
end1 = "  if (msg.type === 'media') {   // download the replied-to image/video/gif to a temp file (sticker, OCR)"
assert src.count(start1) == 1 and src.count(end1) == 1
s1, e1 = src.find(start1), src.find(end1)
assert 0 <= s1 < e1
src = src[:s1] + src[e1:]

start2 = "function patchSoundStickerProto(proto) {"
end2 = "const ACTION_BLOCKED = new Set(['end', 'logout']);"
assert src.count(start2) == 1 and src.count(end2) == 1
s2, e2 = src.find(start2), src.find(end2)
assert 0 <= s2 < e2
src = src[:s2] + src[e2:]

p.write_text(src)
print("REMOVED — duplicate handler and its helper function gone, only the real wa-sound-sticker handler remains")
