"""Durable write-fence metadata; book values remain exclusively in memory."""

from contextlib import closing
from pathlib import Path
import sqlite3
from threading import RLock


class FenceRegistry:
    def __init__(self, path, cache):
        self.path = str(path)
        self.cache = cache
        self.lock = RLock()
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as conn, conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS fences (
                token TEXT PRIMARY KEY, item_id INTEGER NOT NULL,
                active INTEGER NOT NULL CHECK(active IN (0,1))
            )""")
            for token, item_id in conn.execute("SELECT token,item_id FROM fences WHERE active=1"):
                if cache is not None:
                    cache.begin_write(item_id, token)

    def _connect(self):
        return sqlite3.connect(self.path, timeout=10)

    def change(self, item_id, token, begin):
        """Persist before acknowledgement; ended tokens cannot be reopened."""
        with self.lock:
            with closing(self._connect()) as conn, conn:
                row = conn.execute("SELECT item_id,active FROM fences WHERE token=?", (token,)).fetchone()
                if row and row[0] != item_id:
                    raise ValueError("fence_token_conflict")
                if begin:
                    if row and not row[1]:
                        return "ended"
                    conn.execute("INSERT OR IGNORE INTO fences VALUES (?,?,1)", (token,item_id))
                else:
                    conn.execute("INSERT INTO fences VALUES (?,?,0) ON CONFLICT(token) DO UPDATE SET active=0",
                                 (token,item_id))
            if self.cache is not None:
                if begin:
                    self.cache.begin_write(item_id, token)
                else:
                    self.cache.end_write(item_id, token)
            return "active" if begin else "ended"
