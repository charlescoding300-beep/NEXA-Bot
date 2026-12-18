name = "quotetest"
aliases = []
category = "owner"
description = "Test: three branded quote styles on a reply"
owner_only = True

CHANNEL = "https://whatsapp.com/channel/0029Vb8U73N1yT211FynJ01n"
BRAND = "ɴᴇxᴀ ʙᴏᴛ  ✦  ᴘᴏᴡᴇʀᴇᴅ ʙʏ ᴢᴇɴ-x"      # small-caps, shrunk look


async def _send(ctx, content, fake=None):
    payload = {"type": "send", "content": content}
    if fake:
        payload["fakeQuote"] = fake
    try:
        res = await ctx.request(payload)
        return "OK" if res.get("ok") is not False else "REFUSED"
    except Exception:
        return "FAILED"


async def run(ctx):
    a = await _send(ctx, {"text": "STYLE A: quote looks like a status"}, {"status": True, "text": BRAND})
    b = await _send(ctx, {"text": "STYLE B: quote is a branded line"}, {"status": False, "text": BRAND})
    c = await _send(ctx, {"text": "STYLE C: a card above the text, opens your channel",
                          "contextInfo": {"externalAdReply": {"title": "ɴᴇxᴀ ʙᴏᴛ  ✦", "body": "ᴘᴏᴡᴇʀᴇᴅ ʙʏ ᴢᴇɴ-x", "sourceUrl": CHANNEL,
                                                              "mediaType": 1, "renderLargerThumbnail": False, "showAdAttribution": False}}})
    await ctx.reply("QUOTE TEST", ["A: " + a, "B: " + b, "C: " + c])
