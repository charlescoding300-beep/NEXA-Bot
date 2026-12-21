name = "getgcpp"
aliases = ["gcpp", "groupicon"]
category = "group"
description = "Get this group's own profile picture (owner or admin only)"
group_only = True
admin_only = True        # group admins, plus the bot owner


async def run(ctx):
    try:
        url = await ctx.action("profilePictureUrl", ctx.jid, "image")
    except Exception:
        await ctx.reply("ERROR", ["THIS GROUP HAS NO PROFILE PICTURE"])
        return
    if not url:
        await ctx.reply("ERROR", ["THIS GROUP HAS NO PROFILE PICTURE"])
        return
    await ctx.core.request(ctx._out({
        "type": "send", "jid": ctx.jid,
        "content": {"image": {"url": url}, "caption": "✅ *GROUP PROFILE PICTURE*"},
    }))
