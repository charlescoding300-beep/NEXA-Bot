import pathlib
p = pathlib.Path("commands/as.py")
src = p.read_text()

old1 = "timeout = 180"
new1 = "timeout = 260"
assert src.count(old1) == 1, "module timeout anchor not found"
src = src.replace(old1, new1)

old2 = '''            res = await ctx.core.request(ctx._out({"type": "soundsticker", "path": mp4, "jid": ctx.jid,
                                     "pack": st.PACK_NAME, "author": st.PACK_AUTHOR}), timeout=90)'''
new2 = '''            res = await ctx.core.request(ctx._out({"type": "soundsticker", "path": mp4, "jid": ctx.jid,
                                     "pack": st.PACK_NAME, "author": st.PACK_AUTHOR}), timeout=240)'''
assert src.count(old2) == 1, "request timeout anchor not found"
src = src.replace(old2, new2)

p.write_text(src)
print("PATCHED — .as now waits up to 240s for the real sticker before giving up and falling back")
