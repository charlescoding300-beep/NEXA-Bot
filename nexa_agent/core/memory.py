import sqlite3
import json
from datetime import datetime
from nexa_agent.config import DATABASE

def connect():
    db = sqlite3.connect(DATABASE)
    db.row_factory = sqlite3.Row
    return db

def initialize():
    with connect() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS memory (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS actions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                action TEXT NOT NULL,
                payload TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)

def remember(role, content):
    with connect() as db:
        db.execute(
            "INSERT INTO memory(role,content,created_at) VALUES(?,?,?)",
            (role, content, datetime.now().isoformat())
        )

def history(limit=20):
    with connect() as db:
        rows = db.execute(
            "SELECT role,content FROM memory ORDER BY id DESC LIMIT ?",
            (limit,)
        ).fetchall()
    return list(reversed([dict(row) for row in rows]))

def log_action(action, payload, status="pending"):
    with connect() as db:
        db.execute(
            "INSERT INTO actions(action,payload,status,created_at) VALUES(?,?,?,?)",
            (action, json.dumps(payload), status, datetime.now().isoformat())
        )
