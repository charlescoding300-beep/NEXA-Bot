"""Girl-text voice for every Nexa reply (called by design() in index.py).
Add or change any line below, then restart the bot."""
import random
import re

FONT = "sans"      # "sans" = bold-italic sans letters, "plain" = normal letters

ANGRY = ["😤", "😒", "🙄", "😑", "😠", "🤨"]
SWEET = ["😊", "😍", "🥰", "😘", "😌", "🤗", "😇", "😉", "🥳", "😋", "😎", "😁", "🤩"]
SAD = ["🥺", "😔", "😢", "😞", "😟", "🥲", "😣", "😕"]
MOODS = {"angry": ANGRY, "sweet": SWEET, "sad": SAD}
NAMES = "Sweetheart|My Love|Darling|Honey|Angel|Princess|Baby|My Queen|Beloved|Sweetie|Lovebug|Sunshine|My Everything|Dearest|Precious|Cutie|Gorgeous|Beautiful|Lovely|Heartbeat|Cupcake|Muffin|Bunny|Peach|Cherry|Cookie|Dolly|Teddy|Bubbles|Pookie|Pumpkin|Marshmallow|Sweet Pea|Babycakes|Snugglebug|Dimples|Jellybean|Kitty|Coco|Blossom|My Happiness|My World|My Heart|Soulmate|My Treasure|My Blessing|My Jewel|Heartthrob|My Peace|My Favourite|My Forever|My Dream|My Smile|My Star|My Moon|My Flower|My Sunshine|My Sweet Girl|Queenie|Empress|Goddess|Lady Love|Miss Beautiful|Princessa|Bella|Belle|Diva|Duchess|Jewel|Rose|Fleur|Aphrodite|Starlight|Sweet Rose|Diamond|Ruby|Pearl|Serenity|Sugar|Sugarplum|Honeybun|Lovey|Boo|Boo Bear|Baby Doll|Sugar Lips|Sweet Angel|Pretty Girl|My Blossom|Little Star|Teddy Bear|Sweet Bunny|Honey Bee|Love Muffin|Miss Sunshine|Sweet Princess|Dream Girl|My Favourite Human|Babe|Bestie|Love Of My Life|Boo Boo Bear|Bae".split("|")
PETS = tuple(NAMES)

# (pattern on the reply text, mood, variants, keep the original lines under the sentence?)
RULES = [
    (r"REPLY TO A VIEW ONCE", "angry", ["reply to a view once message first, {p}", "i can't open what i can't see, reply to the view once", "you forgot to reply to the view once message"], False),
    (r"NOT A MOVING", "angry", ["that's not a moving video, send me a real one", "{p} that's a still pic, i need a video or a gif", "i see zero movement in that, try a video"], False),
    (r"REPLY TO AN IMAGE|REPLY TO A VIDEO|COULD NOT GET THE VIDEO", "angry", ["reply to a pic or video first, {p}", "you forgot to reply to the media, i can't read minds", "uhm reply to a picture or video first, it's not that hard"], False),
    (r"REPLY TO A USER", "angry", ["reply to someone or tag them, how am i supposed to know who you mean", "{p} who is this for? reply to them, tag them or type their number", "tag someone or reply to them first"], False),
    (r"ADD ONE PERSON", "angry", ["one person at a time, {p}", "i said one person at a time, i'm not a bus", "slow down, one person at a time"], False),
    (r"KICK MYSELF", "angry", ["me? kick myself? no way", "i'm not kicking myself, nice try"], False),
    (r"KICK AN ADMIN", "angry", ["i can't remove an admin, that's above my pay grade", "nope, they're an admin, i can't touch them"], False),
    (r"NOT IN THIS GROUP", "sad", ["that person isn't even in this group", "they're not in here, {p}"], False),
    (r"ALREADY HERE|ALREADY IN THIS GROUP", "sweet", ["they're already in here, {p}", "already in the group, you're late"], False),
    (r"NOT ON WHATSAPP", "angry", ["that number isn't even on whatsapp", "{p} that number doesn't exist on whatsapp"], False),
    (r"SAFETY LIMIT", "sad", ["whatsapp wants me to slow down, try again later", "too many adds, whatsapp says wait a bit"], True),
    (r"TOO LONG", "angry", ["that's way too long, keep it under 24 characters", "{p} shorter please, under 24 characters"], False),
    (r"TOO BIG|TOO HEAVY|FILE IS TOO", "sad", ["that file is way too big for me", "{p} that's too heavy, send something smaller", "too big, try a smaller one"], False),
    (r"TIMEOUT", "sad", ["that took forever and timed out, try again", "it timed out on me, try again {p}"], False),
    (r"NO SOUND|HAS NO AUDIO", "sweet", ["this video has no sound, it'll be a quiet one", "no audio in this one, {p}"], False),
    (r"STATIC IMAGE TO STICKER", "sweet", ["turning your pic into a sticker, give me a sec", "making your sticker, one sec {p}"], False),
    (r"MOVING VIDEO / GIF TO STICKER", "sweet", ["making your moving sticker, give me a sec", "turning your video into a sticker, hold on {p}"], False),
    (r"INSTALL IT", "sad", ["i'm missing a tool, the owner needs to install it"], True),
    (r"GROUP CLOSED|ONLY ADMINS CAN SEND", "sweet", ["okay, only admins can talk in here now", "group's closed, admins only {p}", "shhh, only admins can send now"], False),
    (r"GROUP OPENED|EVERYONE CAN SEND", "sweet", ["group's open, everyone can talk now", "okay everyone can send again, behave", "chat's open, go ahead and talk"], False),
    (r"PRIVATE MODE|OWNER AND SUDO ONLY", "sweet", ["private mode on, only the owner and sudo can use me now", "okay {p}, it's just the owner and sudo for me now"], False),
    (r"PUBLIC MODE|EVERYONE CAN USE THE BOT", "sweet", ["public mode on, everyone can use me", "okay i'm open to everyone now"], False),
    (r"ALREADY SUDO", "sweet", ["they're already sudo", "already sudo, {p}"], True),
    (r"NOT SUDO", "sad", ["they're not even sudo", "that one isn't sudo, {p}"], True),
    (r"SUDO ADDED", "sweet", ["added them as sudo", "they're sudo now, {p}"], True),
    (r"SUDO REMOVED", "sweet", ["removed their sudo", "okay they're not sudo anymore"], True),
    (r"(ANTILINK|ANTISPAM) DISABLED", "sweet", ["okay, turned it off", "it's off now, {p}"], False),
    (r"(ANTILINK|ANTISPAM) ENABLED", "sweet", ["turned it on", "it's on now, {p}"], True),
    (r"CURRENT PREFIX", "angry", ["tell me the new prefix too, {p}", "you forgot to type the new prefix"], True),
    (r"VIEW ONCE DECRYPTED|VIEW-ONCE OPENED", "sweet", ["opened it for you", "got it, here you go"], True),
    (r"COULD NOT|FAILED|REFUSED|UNAVAILABLE", "sad", ["that didn't work, try again in a bit", "ugh that failed, try again {p}", "couldn't do that one, try again later"], False),
]
USAGE = ["you did that wrong, here's how", "{p} not like that, do it like this", "wrong way, try it like this"]

def _mk(upper, lower):
    m = {}
    for i in range(26):
        m[chr(65 + i)] = chr(upper + i)
        m[chr(97 + i)] = chr(lower + i)
    return m


# 5 readable styles: sans bold, sans bold italic, sans italic, typewriter, serif bold italic
FONTS = [_mk(0x1D5D4, 0x1D5EE), _mk(0x1D63C, 0x1D656), _mk(0x1D608, 0x1D622), _mk(0x1D670, 0x1D68A), _mk(0x1D468, 0x1D482)]


def _font(text):
    if FONT != "sans":
        return text
    fm = random.choice(FONTS)
    out = []
    for tok in re.split(r"(\s+)", text):
        if re.fullmatch(r"[A-Za-z']+[.,!?]*", tok):
            tok = "".join(fm.get(c, c) for c in tok)
        out.append(tok)
    return "".join(out)


def _soft(s):
    s = str(s).strip()
    return s.lower() if s.isupper() else s


def _compose(sentence, mood, body):
    name = random.choice(PETS)
    if "{p}" in sentence:
        sentence = sentence.replace("{p}", name)
    else:
        sentence = sentence.rstrip(" .") + ", " + name
    faces = random.sample(MOODS[mood], k=random.choice((2, 3)))
    out = _font(sentence) + " " + "".join(faces)
    if body:
        out += "\n" + "\n".join(_soft(b) for b in body)
    return out


def girlify(title, lines=()):
    if isinstance(lines, str):
        lines = [lines]
    items = [x.strip() for l in lines for x in str(l).split("\n") if x.strip()]
    title = str(title or "").strip()
    text = (title + " " + " ".join(items)).upper()
    for pat, mood, variants, keep in RULES:
        if re.search(pat, text):
            return _compose(random.choice(variants), mood, items if keep else [])
    if any(re.match(r"(usage|example|use)\b", i, re.I) for i in items):
        return _compose(random.choice(USAGE), "angry", items)
    bad = re.search(r"ERROR|FAIL|DENIED|TIMEOUT|NOT |CANNOT|COULD NOT|INVALID|WRONG", text)
    base = " — ".join(_soft(i) for i in items) or _soft(title)
    if bad:
        return _compose(base, "angry", [])
    return _compose(_soft(title) if items else base, "sweet", items)


def viewonce_captions():
    sets = {
        "IMAGE": ["here's the picture you wanted, {p}", "opened that picture for you, {p}", "caught the pic before it vanished, {p}", "got the photo, {p}"],
        "VIDEO": ["here's the video you wanted, {p}", "opened that video for you, {p}", "caught the video before it vanished, {p}", "got the clip, {p}"],
        "AUDIO": ["here's the audio you wanted, {p}", "opened that audio for you, {p}", "got the audio, {p}"],
        "VOICE": ["here's the voice note you wanted, {p}", "opened that voice note for you, {p}", "got the voice note, {p}"],
    }
    return {k: _compose(random.choice(v2), "sweet", []) for k, v2 in sets.items()}
