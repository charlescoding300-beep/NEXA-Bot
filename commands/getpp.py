import re

name = "getpp"
aliases = ["pp", "profilepic", "profile"]
category = "utility"
description = "Get a user's profile picture (reply, @tag or type the number)"


def digits(x):
    return re.sub(r"\D", "", str(x or "").split("@")[0].split(":")[0])


async def run(ctx):
    ids, jid = await ctx.core.access.person(ctx)
    if not ids:
        await ctx.reply("ERROR", ["REPLY TO A USER, TAG ONE OR TYPE A NUMBER"])
        return

    target = jid
    if ctx.is_group:
        meta = await ctx.group_meta(fresh=True)
        for p in (meta or {}).get("participants", []):
            if {digits(p.get(k)) for k in ("id", "lid", "phone")} - {""} & ids:
                target = p["id"]
                break

    try:
        url = await ctx.action("profilePictureUrl", target, "image")
    except Exception:
        await ctx.reply("ERROR", ["THIS USER HAS NO PROFILE PICTURE"])
        return
    if not url:
        await ctx.reply("ERROR", ["THIS USER HAS NO PROFILE PICTURE"])
        return

    handle = target.split("@")[0].split(":")[0]
    await ctx.core.request(ctx._out({
        "type": "send", "jid": ctx.jid,
        "content": {
            "image": {"url": url},
            "caption": f"✅ *PROFILE PICTURE*\n👤 @{handle}",
            "mentions": [target],
        },
    }))
