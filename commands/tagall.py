name = "tagall"
category = "group"
description = "Tag every member of the group"
group_only = True
admin_only = True


async def run(ctx):
    meta = await ctx.group_meta()
    members = [p["id"] for p in (meta or {}).get("participants", []) if p.get("id")]
    if not members:
        await ctx.reply("ERROR", ["Could not get the group members. Try again."])
        return
    message = "" if ctx.text.lower() == "all" else ctx.text
    quote = "\n".join(f"> {line}" for line in message.split("\n")) if message else "> 𝙽𝙾 𝙲𝙾𝙽𝚃𝙴𝚇𝚃"
    tags = "\n".join("@" + jid.split("@")[0].split(":")[0] for jid in members)
    await ctx.react("👥")
    await ctx.send(f"*🏷️ 𝚃𝙰𝙶𝙶𝙸𝙽𝙶 𝙰𝙻𝙻 𝙼𝙴𝙼𝙱𝙴𝚁𝚂:*\n{quote}\n\n{tags}", mentions=members)
