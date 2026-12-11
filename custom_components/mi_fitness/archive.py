"""Local history archive. Cloud measurements retain their original timestamps."""
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path


class HistoryArchive:
    def __init__(self, path):
        self.path = Path(path)

    def _connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600)
        os.close(fd)
        conn = sqlite3.connect(self.path, timeout=15)
        conn.executescript('''CREATE TABLE IF NOT EXISTS samples (
            metric TEXT NOT NULL, ts REAL NOT NULL, updated REAL NOT NULL,
            value TEXT NOT NULL, PRIMARY KEY(metric, ts));
            CREATE TABLE IF NOT EXISTS coverage (
            metric TEXT NOT NULL, day INTEGER NOT NULL, PRIMARY KEY(metric, day));''')
        return conn

    def save(self, items, start, end, completed=(), day=None):
        with closing(self._connect()) as db, db:
            for row in items:
                ts = row.get('time')
                key = row.get('key')
                updated = row.get('update_time') or 0
                if not isinstance(key, str) or not isinstance(ts, (float, int)) or not start <= ts <= end:
                    continue
                if not isinstance(updated, (float, int)):
                    updated = 0
                db.execute('''INSERT INTO samples VALUES (?, ?, ?, ?)
                    ON CONFLICT(metric,ts) DO UPDATE SET updated=excluded.updated,value=excluded.value
                    WHERE excluded.updated >= samples.updated''', (key, ts, updated, json.dumps(row.get('value'))))
            if day is not None:
                db.executemany('INSERT OR IGNORE INTO coverage VALUES (?,?)', ((key,day) for key in completed))

    def pending(self, keys, first, last):
        with closing(self._connect()) as db:
            covered = set(db.execute('SELECT metric,day FROM coverage WHERE day BETWEEN ? AND ?', (first,last)))
        for day in range(last, first-1,-1):
            missing = [key for key in keys if (key,day) not in covered]
            if missing:
                return day, missing
        return None, []

    def summary(self, first, last):
        with closing(self._connect()) as db:
            counts = dict(db.execute('SELECT metric,count(*) FROM samples GROUP BY metric'))
            covered = db.execute('SELECT count(*) FROM coverage WHERE day BETWEEN ? AND ?', (first,last)).fetchone()[0]
        return counts, covered

    def read(self, metric, start, end):
        with closing(self._connect()) as db:
            return [{'key':metric,'time':ts,'update_time':updated,'value':json.loads(value)} for ts,updated,value in db.execute('SELECT ts,updated,value FROM samples WHERE metric=? AND ts>=? AND ts<=? ORDER BY ts',(metric,start,end))]
