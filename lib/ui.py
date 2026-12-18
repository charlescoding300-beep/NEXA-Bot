"""Terminal look for Nexa: bold, coloured boxes. The right side is left open on purpose,
so emoji (which are double width) can never break the frame."""
import os
import shutil
import sys
import time

COLOR = sys.stdout.isatty() and "NO_COLOR" not in os.environ

KINDS = {                      # kind -> (ANSI colour, icon)
    "info": ("36", "ℹ️ "), "ok": ("32", "✅"), "warn": ("33", "⚠️ "), "err": ("31", "❌"),
    "pair": ("35", "📱"), "cmd": ("34", "⚡"), "net": ("36", "🌐"), "sys": ("37", "⚙️ "), "ping": ("32", "💓"),
}


def paint(code, text):
    return f"\x1b[{code}m{text}\x1b[0m" if COLOR else str(text)


def width():
    try:
        return max(46, min(72, shutil.get_terminal_size((72, 20)).columns - 1))
    except Exception:
        return 66


def _clip(s, n):
    s = str(s).replace("\n", " ")
    return s if len(s) <= n else s[: n - 1] + "…"


def kv(pairs):
    """[("Number", "+234"), ("Total", 3)] -> aligned 'Key   : value' lines."""
    pairs = [(str(k), v) for k, v in pairs if v is not None]
    pad = max((len(k) for k, _ in pairs), default=0)
    return [f"{k.ljust(pad)} : {v}" for k, v in pairs]


def box(kind, title, lines=()):
    code, icon = KINDS.get(kind, KINDS["info"])
    w = width()
    head = f"─ {time.strftime('%I:%M:%S %p')} ─ {icon} {(str(title) if kind == 'cmd' else str(title).upper())} "
    out = [paint("1;" + code, "╭" + head + "─" * max(2, w - len(head) - 1))]
    for line in lines:
        out.append(paint("1;" + code, "│ ") + paint("1", _clip(line, w - 3)))
    out.append(paint("1;" + code, "╰" + "─" * (w - 1)))
    print("\n".join(out), flush=True)


def info(title, lines=()): box("info", title, lines)
def ok(title, lines=()): box("ok", title, lines)
def warn(title, lines=()): box("warn", title, lines)
def err(title, lines=()): box("err", title, lines)
def pair(title, lines=()): box("pair", title, lines)
def cmd(title, lines=()): box("cmd", title, lines)
def net(title, lines=()): box("net", title, lines)
def sysmsg(title, lines=()): box("sys", title, lines)
def ping(title, lines=()): box("ping", title, lines)


LOGO = [
    "███╗   ██╗███████╗██╗  ██╗ █████╗ ",
    "████╗  ██║██╔════╝╚██╗██╔╝██╔══██╗",
    "██╔██╗ ██║█████╗   ╚███╔╝ ███████║",
    "██║╚██╗██║██╔══╝   ██╔██╗ ██╔══██║",
    "██║ ╚████║███████╗██╔╝ ██╗██║  ██║",
    "╚═╝  ╚═══╝╚══════╝╚═╝  ╚═╝╚═╝  ╚═╝",
]


def banner(subtitle, lines=()):
    inner = 44
    def row(text="", color="1;36"):
        return paint("1;36", "║ ") + paint(color, str(text).ljust(inner)) + paint("1;36", " ║")
    out = [paint("1;36", "╔" + "═" * (inner + 2) + "╗"), row()]
    out += [row("   " + l) for l in LOGO]
    out += [row(), row(subtitle, "1;37")]
    out += [row(l, "37") for l in lines]
    out += [row(), paint("1;36", "╚" + "═" * (inner + 2) + "╝")]
    print("\n".join(out), flush=True)
