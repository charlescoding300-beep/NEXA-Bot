name = "tag"
aliases = ["hidetag"]
category = "group"
description = "Silently tag everyone on any message or media"
group_only = True
admin_only = True


async def run(ctx):
    meta = await ctx.group_meta()
    members = [p["id"] for p in (meta or {}).get("participants", []) if p.get("id")]
    res = {"ok": False}
    if members:
        res = await ctx.request({"type": "hidetag", "mentions": members, "text": ctx.text})
    await ctx.react("🔪" if res.get("ok") else "❌")
