"""ONE place that defines how EVERY Nexa reply looks.
Change this file and every command changes with it."""
import config


def _clean(text) -> str:
    # strip stray asterisks so bold can never double up or break (*text* only)
    return str(text).replace("*", "").strip()


def bold(text) -> str:
    t = _clean(text)
    return f"*{t}*" if t else ""


def build(title: str, lines=()) -> str:
    if isinstance(lines, str):
        lines = [lines]
    body = "\n".join(f"┃ {l}" for l in lines)
    return "\n".join([
        f"╭━━━〔 {config.BOT_NAME} 〕━━━⬣",
        f"┃ ✦ {bold(title)}",
        "┃",
        body,
        "╰━━━━━━━━━━━━━━━━⬣",
        f"> {config.COMPANY}",
    ])
