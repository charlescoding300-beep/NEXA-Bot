"""Telegram look for Nexa: every reply is a boxed 'card' (title, note box, table, folding details)
plus coloured inline buttons. Cards are sent as Telegram Rich Messages; if Telegram refuses the rich
format, the same card is sent as a classic boxed message (note box + monospace table)."""
import html

import config


class Code(str):
    """A table value shown in monospace (tap to copy)."""


def esc(x):
    return html.escape(str(x), quote=False)


def btn(text, data=None, copy=None, url=None, style=None):
    """style: 'primary' (blue) | 'success' (green) | 'danger' (red)."""
    b = {"text": text}
    if copy is not None:
        b["copy_text"] = {"text": str(copy)}       # one tap copies it to the clipboard
    elif url:
        b["url"] = url
    else:
        b["callback_data"] = (data or "noop")[:64]
    if style:
        b["style"] = style
    return b


def strip_style(rows):
    return [[{k: v for k, v in b.items() if k != "style"} for b in row] for row in rows]


def _ascii_table(headers, rows):
    cells = [[str(c) for c in r] for r in rows]
    heads = [str(h) for h in headers]
    widths = [max(len(heads[i]), *(len(r[i]) for r in cells)) if cells else len(heads[i]) for i in range(len(heads))]
    def line(l, m, r):
        return l + m.join("─" * (w + 2) for w in widths) + r
    def row(vals):
        return "│" + "│".join(f" {v.ljust(w)} " for v, w in zip(vals, widths)) + "│"
    out = [line("┌", "┬", "┐"), row(heads), line("├", "┼", "┤")]
    out += [row(r) for r in cells]
    out.append(line("└", "┴", "┘"))
    return "\n".join(out)


class Card:
    def __init__(self, title, intro=None, headers=None, rows=None, details=None, icon="🎛"):
        self.title, self.intro, self.icon = title, intro, icon
        self.headers = headers or ("Item", "Value")
        self.rows = rows or []
        self.details = details or []             # [(summary, text), ...] folds open on tap

    @property
    def head(self):
        return f"{self.icon} {config.BOT_NAME} — {self.title}"

    def rich(self):
        p = [f"<h1>{esc(self.head)}</h1>"]
        if self.intro:
            p.append(f"<blockquote>{esc(self.intro)}</blockquote>")
        if self.rows:
            t = ["<table bordered striped>", "<tr>" + "".join(f"<th>{esc(h)}</th>" for h in self.headers) + "</tr>"]
            for r in self.rows:
                t.append("<tr>" + "".join(
                    f"<td><code>{esc(c)}</code></td>" if isinstance(c, Code) else f"<td>{esc(c)}</td>" for c in r) + "</tr>")
            t.append("</table>")
            p.append("".join(t))
        for summary, text in self.details:
            body = "".join(f"<p>{esc(l)}</p>" for l in str(text).split("\n") if l.strip())
            p.append(f"<details><summary>{esc(summary)}</summary>{body}</details>")
        p.append(f"<p><i>{esc(config.COMPANY)}</i></p>")
        return "\n".join(p)

    def classic(self):
        out = [f"<b>{esc(self.head)}</b>"]
        if self.intro:
            out.append(f"<blockquote>{esc(self.intro)}</blockquote>")
        if self.rows:
            out.append(f"<pre>{esc(_ascii_table(self.headers, self.rows))}</pre>")
        for summary, text in self.details:
            out.append(f"<blockquote expandable><b>{esc(summary)}</b>\n{esc(text)}</blockquote>")
        out.append(f"<i>{esc(config.COMPANY)}</i>")
        return "\n".join(out)
