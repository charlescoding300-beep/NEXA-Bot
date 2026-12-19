import voice

name = "vvset"
aliases = ["vvword", "vvtrigger"]
category = "owner"
description = "Set a secret word: reply to a view-once with it and it opens quietly in your DM"
owner_only = True


def _norm(t):
    return str(t).replace("\ufe0f", "").strip().casefold()


async def run(ctx):
    word = ctx.text.strip()

    if not word:
        cur = ctx.settings.get("vv_trigger", "") or ""
        if cur:
            await ctx.send(voice._compose("your vv word right now is saved, {p}", "sweet", ["word: " + cur]))
        else:
            await ctx.send(voice._compose("you haven't set a vv word yet, {p}", "angry", ["type: " + ctx.prefix + "vvset <word or emoji>"]))
        return

    if _norm(word) in ("off", "clear", "reset", "remove"):
        ctx.settings.set("vv_trigger", "")
        await ctx.send(voice._compose("okay {p}, your vv word is cleared", "sweet", []))
        return

    if len(word) > 20:
        await ctx.send(voice._compose("that's way too long, keep it short, {p}", "angry", []))
        return

    taken = word.startswith(ctx.prefix) or ctx.core.lookup.get(ctx.core.clean(word)) is not None
    if taken:
        await ctx.send(voice._compose("that word is already a command, pick another one, {p}", "angry", []))
        return

    ctx.settings.set("vv_trigger", word)
    await ctx.send(voice._compose("done {p}, your vv word is saved", "sweet",
                                  ["word: " + word, "reply to any view once with it and i'll open it in your dm quietly"]))
