"""Tiny SQLite store for the Discord bot: running rounds, games already used per server, and the leaderboard."""
import json
import random
import sqlite3
import threading


class BotStore:
    def __init__(self, path):
        self.lock = threading.Lock()
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS rounds(channel_id INTEGER PRIMARY KEY, state TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS used(scope_id INTEGER NOT NULL, game INTEGER NOT NULL, PRIMARY KEY(scope_id, game));
            CREATE TABLE IF NOT EXISTS scores(scope_id INTEGER NOT NULL, user_id INTEGER NOT NULL, name TEXT NOT NULL,
                                              wins INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(scope_id, user_id));
        """)
        self.db.commit()

    def get_round(self, channel_id):
        with self.lock:
            r = self.db.execute("SELECT state FROM rounds WHERE channel_id=?", (channel_id,)).fetchone()
        return json.loads(r[0]) if r else None

    def save_round(self, channel_id, state):
        with self.lock:
            self.db.execute("INSERT INTO rounds(channel_id,state) VALUES(?,?) "
                            "ON CONFLICT(channel_id) DO UPDATE SET state=excluded.state",
                            (channel_id, json.dumps(state)))
            self.db.commit()

    def end_round(self, channel_id):
        with self.lock:
            self.db.execute("DELETE FROM rounds WHERE channel_id=?", (channel_id,))
            self.db.commit()

    def pick_game(self, scope_id, all_ids):
        """A random game this server has not played yet; when all have been played, start over."""
        with self.lock:
            used = {r[0] for r in self.db.execute("SELECT game FROM used WHERE scope_id=?", (scope_id,))}
            fresh = [g for g in all_ids if g not in used]
            if not fresh:
                self.db.execute("DELETE FROM used WHERE scope_id=?", (scope_id,))
                fresh = list(all_ids)
            g = random.choice(fresh)
            self.db.execute("INSERT OR IGNORE INTO used(scope_id,game) VALUES(?,?)", (scope_id, g))
            self.db.commit()
        return g

    def add_win(self, scope_id, user_id, name):
        with self.lock:
            self.db.execute("INSERT INTO scores(scope_id,user_id,name,wins) VALUES(?,?,?,1) "
                            "ON CONFLICT(scope_id,user_id) DO UPDATE SET wins=wins+1, name=excluded.name",
                            (scope_id, user_id, name))
            self.db.commit()

    def top(self, scope_id, n=10):
        with self.lock:
            return self.db.execute("SELECT name,wins FROM scores WHERE scope_id=? ORDER BY wins DESC, name LIMIT ?",
                                   (scope_id, n)).fetchall()
