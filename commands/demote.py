import re

name = "demote"
aliases = ["rmadmin"]
category = "group"
description = "Remove a member's admin status (reply, @tag or type the number)"
group_only = True
admin_only = True        # group admins, plus the bot owner
bot_admin = True         # the bot must be a group admin


def digits(x):
    return re.sub(r"\D", "", str(x or "").split("@")[0].split(":")[0])


async def run(ctx):
    ids, _ = await ctx.core.access.person(ctx)
    if not ids:
        await ctx.reply("ERROR", ["REPLY TO A USER, TAG ONE OR TYPE A NUMBER"])
        return
    if ids & ctx.sess.me_ids:
        await ctx.reply("ERROR", ["I CANNOT DEMOTE MYSELF"])
        return
    meta = await ctx.group_meta(fresh=True)
    member = None
    for p in (meta or {}).get("participants", []):
        if {digits(p.get(k)) for k in ("id", "lid", "phone")} - {""} & ids:
            member = p
            break
    if not member:
        await ctx.reply("ERROR", ["THAT USER IS NOT IN THIS GROUP"])
        return
    if member.get("admin") == "superadmin":
        await ctx.reply("ERROR", ["I CANNOT DEMOTE THE GROUP OWNER"])
        return
    if not member.get("admin"):
        await ctx.reply("ERROR", ["THAT USER IS NOT AN ADMIN"])
        return
    try:
        await ctx.action("groupParticipantsUpdate", ctx.jid, [member["id"]], "demote")
    except Exception:
        await ctx.reply("ERROR", ["COULD NOT DEMOTE, TRY AGAIN"])
        return
    handle = member["id"].split("@")[0].split(":")[0]
    await ctx.send(f"*@{handle} 𝙳𝙴𝙼𝙾𝚃𝙴𝙳 𝙵𝚁𝙾𝙼 𝙰𝙳𝙼𝙸𝙽 ✅*", mentions=[member["id"]])
