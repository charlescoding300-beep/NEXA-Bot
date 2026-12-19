#!/usr/bin/env python3

import json
from dotenv import load_dotenv
import os
import random
import sqlite3
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# =====================================
# NEXA CHANNEL CONFIGURATION
# =====================================

BOT_NAME = "NEXA REACTION MONITOR"

CHANNEL_URL = (
    "https://whatsapp.com/channel/"
    "0029Vb8U73N1yT211FynJ01n"
)

PORT = 8787
load_dotenv(Path(__file__).with_name(".env"))
SECRET = os.getenv("NEXA_WEBHOOK_SECRET", "")

DB = Path(__file__).with_name("nexa_reactions.db")

# =====================================
# REACTION COLLECTION
# =====================================

EMOJIS = [
    "🇬🇧", "🇺🇲", "🖤", "🔥", "♥️", "🥺",
    "🤝", "🍻", "💍", "💌", "💕", "❤️‍🔥",
    "💋", "🗽"
]

PROFILES = {
    "romantic": [
        "🖤", "♥️", "🥺", "💍",
        "💌", "💕", "❤️‍🔥", "💋"
    ],

    "celebration": [
        "🇬🇧", "🇺🇲", "🔥", "🤝", "🍻"
    ],

    "support": [
        "🖤", "🥺", "🤝", "♥️", "💕"
    ],

    "travel": [
        "🇬🇧", "🇺🇲", "🔥", "🗽"
    ],

    "announcement": [
        "🇬🇧", "🇺🇲", "🖤", "🔥", "🤝"
    ],

    "general": EMOJIS
}

KEYWORDS = {
    "romantic": [
        "love", "baby", "wedding", "marriage",
        "heart", "kiss", "romantic", "forever"
    ],

    "celebration": [
        "birthday", "congratulations", "success",
        "celebrate", "party", "achievement"
    ],

    "support": [
        "sorry", "difficult", "thank", "proud",
        "together", "support", "appreciate"
    ],

    "travel": [
        "travel", "london", "britain", "america",
        "city", "journey", "united kingdom"
    ],

    "announcement": [
        "announcement", "update", "launch",
        "important", "news", "official"
    ]
}

# =====================================
# DATABASE
# =====================================

def initialise():
    with sqlite3.connect(DB) as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS posts (
                url TEXT PRIMARY KEY,
                content TEXT,
                mood TEXT,
                emojis TEXT,
                created_at TEXT
            )
        """)

# =====================================
# CONTENT ANALYSIS
# =====================================

def analyse(content):
    content = content.lower()

    scores = {}

    for mood, words in KEYWORDS.items():
        scores[mood] = sum(
            1 for word in words if word in content
        )

    best = max(scores, key=scores.get)

    if scores[best] == 0:
        return "general"

    return best


def choose_emojis(mood):
    available = PROFILES.get(mood, EMOJIS)

    amount = random.randint(
        1,
        min(3, len(available))
    )

    return random.sample(available, amount)


# =====================================
# POST STORAGE
# =====================================

def save_post(url, content, mood, emojis):

    with sqlite3.connect(DB) as con:

        cursor = con.execute("""
            INSERT OR IGNORE INTO posts
            (url, content, mood, emojis, created_at)
            VALUES (?, ?, ?, ?, ?)
        """, (
            url,
            content,
            mood,
            json.dumps(emojis, ensure_ascii=False),
            datetime.now(timezone.utc).isoformat()
        ))

        return cursor.rowcount == 1


# =====================================
# HTTP SERVER
# =====================================

class Handler(BaseHTTPRequestHandler):

    def send_json(self, status, data):

        raw = json.dumps(
            data,
            ensure_ascii=False
        ).encode()

        self.send_response(status)

        self.send_header(
            "Content-Type",
            "application/json; charset=utf-8"
        )

        self.send_header(
            "Content-Length",
            str(len(raw))
        )

        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):

        if self.path == "/health":

            return self.send_json(200, {
                "bot": BOT_NAME,
                "status": "online",
                "channel": CHANNEL_URL,
                "emoji_engine": "active",
                "monitor": "awaiting channel events"
            })

        return self.send_json(
            404,
            {"error": "Not found"}
        )

    def do_POST(self):

        if self.path != "/post":

            return self.send_json(
                404,
                {"error": "Unknown endpoint"}
            )

        if not SECRET:

            return self.send_json(
                503,
                {"error": "Webhook secret missing"}
            )

        supplied = self.headers.get(
            "X-Nexa-Secret", ""
        )

        if supplied != SECRET:

            return self.send_json(
                401,
                {"error": "Unauthorized"}
            )

        try:

            length = int(
                self.headers.get(
                    "Content-Length", "0"
                )
            )

            if length <= 0 or length > 1_000_000:
                raise ValueError("Invalid body size")

            data = json.loads(
                self.rfile.read(length)
            )

            # =================================
            # CHANNEL VERIFICATION
            # =================================

            channel = str(
                data.get("channel_url", "")
            ).strip().rstrip("/")

            if channel != CHANNEL_URL.rstrip("/"):

                return self.send_json(
                    403,
                    {"error": "Wrong channel"}
                )

            url = str(
                data.get("url", "")
            ).strip()

            content = str(
                data.get("text", "")
            ).strip()

            if not url.startswith(
                CHANNEL_URL.rstrip("/") + "/"
            ):
                raise ValueError(
                    "Post URL does not match target channel"
                )

            if not content:
                raise ValueError(
                    "Post text is required"
                )

            # =================================
            # REACTION ANALYSIS
            # =================================

            mood = analyse(content)

            emojis = choose_emojis(mood)

            if not save_post(
                url,
                content,
                mood,
                emojis
            ):

                return self.send_json(200, {
                    "duplicate": True,
                    "message": "Already processed"
                })

            print("\n========== NEW CHANNEL POST ==========")
            print("CHANNEL:", CHANNEL_URL)
            print("POST:", url)
            print("MOOD:", mood)
            print(
                "SUGGESTED REACTIONS:",
                " ".join(emojis)
            )
            print("======================================")

            return self.send_json(200, {
                "success": True,
                "channel": CHANNEL_URL,
                "mood": mood,
                "suggested_emojis": emojis
            })

        except (
            ValueError,
            TypeError,
            json.JSONDecodeError
        ) as error:

            return self.send_json(
                400,
                {"error": str(error)}
            )

        except Exception as error:

            return self.send_json(
                500,
                {"error": str(error)}
            )

    def log_message(self, *args):
        pass


# =====================================
# START NEXA
# =====================================

if __name__ == "__main__":

    initialise()

    if not SECRET:

        raise SystemExit(
            "ERROR: Set NEXA_WEBHOOK_SECRET first."
        )

    print("=" * 45)
    print("       NEXA REACTION MONITOR")
    print("=" * 45)
    print("CHANNEL:", CHANNEL_URL)
    print("PORT:", PORT)
    print("MOOD DETECTION: ACTIVE")
    print("RANDOM EMOJI ENGINE: ACTIVE")
    print("DATABASE:", DB)
    print("=" * 45)

    server = ThreadingHTTPServer(
        ("127.0.0.1", PORT),
        Handler
    )

    try:
        server.serve_forever()

    except KeyboardInterrupt:
        print("\nNEXA stopped.")

    finally:
        server.server_close()
