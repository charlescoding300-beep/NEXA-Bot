"""Applies the community pairing fix to Baileys 7.0.0-rc14, by itself, at every start (safe to repeat).

Why: WhatsApp changed how new devices register (July 2026) and no published Baileys release handles it yet.
Step 1  the community patch (handles WhatsApp's new 'companion_reg_refresh' notification)
Step 2  Baileys invents the 8-letter code itself and never waited for WhatsApp to accept it;
        now it waits, so a dead code is never shown (you get WhatsApp's real error instead)."""
import json
import shutil
import subprocess
import urllib.request
from pathlib import Path

URL = ("https://raw.githubusercontent.com/AlmogCohen/evolution-api/"
       "e4dca1d51b0ec34d4d410c3b3f96859e1a9a2a2a/patches/baileys+7.0.0-rc14.patch")
MARK = "/* nexa: hello confirmed by WhatsApp */"


def targets(root: Path):
    """Every installed Baileys 7.0.0-rc14 copy (any alias name, e.g. node_modules/baileys-v7)."""
    nm = root / "node_modules"
    found = []
    for pj in list(nm.glob("*/package.json")) + list(nm.glob("@*/*/package.json")):
        try:
            j = json.loads(pj.read_text())
        except Exception:
            continue
        if "baileys" in j.get("name", "").lower() and j.get("version") == "7.0.0-rc14":
            found.append(pj.parent)
    return found


def apply(root: Path):
    """Returns a list of (folder, what happened). Raises RuntimeError with a plain message if it cannot continue."""
    out = []
    todo = targets(root)
    if not todo:
        return [("-", "no Baileys 7.0.0-rc14 installed (npm install baileys-v7@npm:@whiskeysockets/baileys@7.0.0-rc14)")]
    patch_file = root / "baileys-rc14-pairing.patch"
    for t in todo:
        sock = t / "lib" / "Socket" / "socket.js"
        text = sock.read_text()
        if "companion_reg_refresh" not in text:                       # step 1
            if not patch_file.exists():
                try:
                    patch_file.write_bytes(urllib.request.urlopen(URL, timeout=40).read())
                except Exception as e:
                    raise RuntimeError(f"could not download the pairing patch ({e})")
            if b"companion_reg_refresh" not in patch_file.read_bytes():
                patch_file.unlink()
                raise RuntimeError("the downloaded pairing patch is not the expected file")
            if not shutil.which("patch"):
                raise RuntimeError("the 'patch' tool is missing: install it with  pkg install patch  (Termux)  or  apt install patch")
            cmd = ["patch", "-p3", "-d", str(t), "-i", str(patch_file.resolve())]
            dry = subprocess.run(cmd + ["--dry-run"], capture_output=True, text=True)
            if dry.returncode != 0:
                raise RuntimeError(f"the patch does not fit {t.name}: {dry.stdout.strip()} {dry.stderr.strip()}")
            subprocess.run(cmd, check=True, capture_output=True)
            out.append((t.name, "pairing fix applied"))
            text = sock.read_text()
        if MARK not in text:                                          # step 2
            i = text.find("const requestPairingCode")
            j = text.find("await sendNode({", i) if i >= 0 else -1
            if j < 0 or text.find("link_code_companion_reg", j) - j > 400:
                raise RuntimeError(f"could not find the pairing request in {t.name} (different version?)")
            sock.write_text(text[:j] + MARK + " await query({" + text[j + len("await sendNode({"):])
            out.append((t.name, "code confirmation applied"))
        if not out or out[-1][0] != t.name:
            out.append((t.name, "already fixed"))
    return out
