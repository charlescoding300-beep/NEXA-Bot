import asyncio
import math
import os
import re
import tempfile
import unicodedata

name = "calc"
aliases = ["calculate", "calculator"]
category = "utility"
description = "Solve maths and get the answer as an image"

FUNCS = {
    "sqrt": math.sqrt, "cbrt": lambda v: math.copysign(abs(v) ** (1 / 3), v), "abs": abs,
    "sin": lambda v: math.sin(math.radians(v)), "cos": lambda v: math.cos(math.radians(v)),
    "tan": lambda v: math.tan(math.radians(v)), "asin": lambda v: math.degrees(math.asin(v)),
    "acos": lambda v: math.degrees(math.acos(v)), "atan": lambda v: math.degrees(math.atan(v)),
    "log": math.log10, "ln": math.log,
}
SUPER = "⁰¹²³⁴⁵⁶⁷⁸⁹"


def normalise(s):
    # powers like x² must be handled before NFKC turns ² into a plain 2
    s = re.sub(f"[{SUPER}]+", lambda m: "^" + "".join(str(SUPER.index(c)) for c in m.group()), s)
    s = s.replace("∛", " cbrt ").replace("√", " sqrt ")
    s = unicodedata.normalize("NFKC", s).lower()
    s = "".join(c for c in s if unicodedata.category(c) != "Cf")
    for chars, new in (("×✕✖⨯·∙⋅•", "*"), ("÷∕⁄", "/"), ("−–—‒➖", "-"), ("➕", "+")):
        s = re.sub(f"[{chars}]", new, s)
    s = s.replace("➗", "/").replace("**", "^").replace("π", " pi ")
    s = re.sub(r"(?<=\d),(?=\d{3}(\D|$))", "", s)           # 1,000 -> 1000
    s = re.sub(r"\bof\b", "*", s)                            # 10% of 200
    s = re.sub(r"(?<=[\d)\]}!%|\s])x(?=\s*[\d(√|.\[{ ])", "*", s)   # 2x3 / 2 x 3
    return s.strip().rstrip("=? ").strip()


def check(v):
    if isinstance(v, complex):
        raise ValueError("That has no real-number answer.")
    if isinstance(v, int) and v.bit_length() > 2000:
        raise ValueError("That number is too large.")
    if isinstance(v, float) and not math.isfinite(v):
        raise ValueError("That number is too large.")
    return v


class Parser:
    def __init__(self, s):
        pattern = r"\d+(?:\.\d*)?|\.\d+|[a-z]+|\S"
        self.t = re.findall(pattern, s)
        self.i = 0
        self.bars = 0

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else ""

    def take(self):
        tok = self.peek()
        self.i += 1
        return tok

    def expr(self):
        v = self.term()
        while self.peek() in ("+", "-"):
            op = self.take()
            start = self.i
            r = self.term()
            if self.t[self.i - 1] == "%" and self.i - start == 2:   # 200 + 10% = 220
                r = v * r
            v = check(v + r if op == "+" else v - r)
        return v

    def term(self):
        v = self.unary()
        while True:
            tok = self.peek()
            if tok in ("*", "/", "mod"):
                self.take()
                r = self.unary()
                if tok == "*":
                    v = v * r
                elif tok == "mod":
                    v = v % r
                elif isinstance(v, int) and isinstance(r, int) and r and v % r == 0:
                    v = v // r
                else:
                    v = v / r
            elif tok in ("(", "[", "{", "pi", "e") or tok in FUNCS or (tok == "|" and not self.bars):
                v = v * self.unary()                                # 2(3), 2π, 3√4
            else:
                return v
            check(v)

    def unary(self):
        if self.peek() == "-":
            self.take()
            return -self.unary()
        if self.peek() == "+":
            self.take()
            return self.unary()
        return self.power()

    def power(self):
        v = self.postfix()
        if self.peek() == "^":
            self.take()
            e = self.unary()
            if v and abs(e) * math.log2(abs(v) + 1) > 2000:
                raise ValueError("That power is too large.")
            v = check(v ** e)
        return v

    def postfix(self):
        v = self.atom()
        while self.peek() in ("!", "%"):
            if self.take() == "%":
                v = v / 100
            else:
                if v < 0 or v != int(v) or v > 170:
                    raise ValueError("Factorial needs a whole number from 0 to 170.")
                v = math.factorial(int(v))
        return v

    def atom(self):
        tok = self.take()
        if re.fullmatch(r"\d+(?:\.\d*)?|\.\d+", tok):
            return check(float(tok) if "." in tok else int(tok))
        if tok in ("pi", "e"):
            return getattr(math, tok)
        if tok in FUNCS:
            return check(FUNCS[tok](self.unary()))
        if tok in ("(", "[", "{"):
            close = {"(": ")", "[": "]", "{": "}"}[tok]
            saved, self.bars = self.bars, 0
            v = self.expr()
            self.bars = saved
            if self.peek() == close:
                self.take()
            elif self.peek():
                raise ValueError("Check your brackets.")
            return v
        if tok == "|":
            self.bars += 1
            v = self.expr()
            self.bars -= 1
            if self.take() != "|":
                raise ValueError("Close the | sign.")
            return abs(v)
        raise ValueError("I couldn't read that sum." if tok else "The sum is incomplete.")


def solve(text):
    s = normalise(text)
    if not s or len(s) > 200:
        raise ValueError("Send a sum of up to 200 characters.")
    p = Parser(s)
    try:
        v = p.expr()
    except ZeroDivisionError:
        raise ValueError("You can't divide by zero.")
    except (OverflowError, RecursionError):
        raise ValueError("That number is too large.")
    except ValueError as e:
        if str(e) == "math domain error":
            raise ValueError("That has no real-number answer.")
        raise
    if p.peek():
        raise ValueError(f"I don't understand '{p.peek()}'.")
    return show(v)


def show(v):
    if isinstance(v, int):
        s = str(v)
        return s if len(s) <= 18 else f"{v:.10e}"
    if abs(v) < 1e-12:
        return "0"
    return f"{v:.12g}"


def font(size):
    from PIL import ImageFont
    for path in ("/system/fonts/Roboto-Regular.ttf", "/system/fonts/DroidSans.ttf",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            pass
    return ImageFont.load_default(size)


def render(question, answer):
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (900, 600), "#101426")
    d = ImageDraw.Draw(img)
    d.text((50, 40), "NEXA CALCULATOR", font=font(40), fill="#ffffff")
    d.rounded_rectangle((40, 130, 860, 540), radius=36, fill="#1c2340")

    def right(y, text, size, colour):
        f = font(size)
        while size > 20 and d.textlength(text, font=f) > 740:
            size -= 4
            f = font(size)
        while len(text) > 4 and d.textlength(text, font=f) > 740:
            text = text[:-4] + "..."
        d.text((820 - d.textlength(text, font=f), y), text, font=f, fill=colour)

    right(190, question, 60, "#aab3d6")
    d.line((80, 310, 820, 310), fill="#3a456f", width=3)
    right(370, "= " + answer, 100, "#8fb4ff")
    fd, path = tempfile.mkstemp(suffix=".png", prefix="calc_")
    os.close(fd)
    img.save(path)
    return path


async def run(ctx):
    raw = ctx.text or ctx.quoted_text
    if not raw.strip():
        await ctx.reply("CALCULATOR", ["Example: calc 2+2", "Also: calc √16 + 5² × (3 ÷ 4)"])
        return
    try:
        answer = solve(raw)
    except ValueError as e:
        await ctx.reply("CALCULATOR", [str(e)])
        return
    question = " ".join(raw.split()).rstrip("=? ")
    try:
        path = await asyncio.to_thread(render, question, answer)
    except ImportError:                      # no Pillow installed: still answer in text
        await ctx.reply("CALCULATOR", [question, f"= {answer}"])
        return
    try:
        res = await ctx.request({"type": "send", "content": {"image": {"url": path}, "caption": f"= {answer}"}})
        if not res.get("ok"):
            await ctx.reply("CALCULATOR", [question, f"= {answer}"])
    finally:
        os.remove(path)
