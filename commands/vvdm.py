import logging
import voice
log = logging.getLogger("Nexa.VVDM")

name = "vvdm"
aliases = ["vvowner", "vvdm"]
category = "utility"
description = "Decrypt a view-once message and send it privately to the owner's DM"
owner_only = True
heavy = True

async def run(ctx):
    if not ctx.is_owner:
        return

    if not ctx.ev.get("quotedId"):
        await ctx.react("❌")
        return

    await ctx.react("⏳")

    try:
        res = await ctx.core.request(
            ctx._out({"type": "vvdm", "quotedId": ctx.ev.get("quotedId"), "captions": voice.viewonce_captions()}),
            timeout=90
        )
    except Exception as e:
        await ctx.react("❌")
        # Silently notify owner in DM
        await ctx.core.send({
            "type": "send",
            "session": ctx.session,
            "jid": f"{ctx.session}@s.whatsapp.net",
            "text": f"❌ VVDM failed\n{str(e)[:150]}"
        })
        return

    if res.get("ok"):
        await ctx.react("✅")
        data = res.get("data") or {}
        label = data.get("label") or "MEDIA"
        # Optional confirmation in the original chat (very short)
        # You can remove this line if you want zero message in the group
        # await ctx.reply(f"✅ Sent to your DM ({label})")
    else:
        await ctx.react("❌")
        error = res.get("error") or "Could not decrypt"
        await ctx.core.send({
            "type": "send",
            "session": ctx.session,
            "jid": f"{ctx.session}@s.whatsapp.net",
            "text": f"❌ VVDM Error\n{error}"
        })
