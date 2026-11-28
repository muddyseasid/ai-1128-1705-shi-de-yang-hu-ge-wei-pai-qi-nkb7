import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from .contracts import WorkProgress

DISPATCH_LEDGER_SCHEMA = """
CREATE TABLE IF NOT EXISTS progress_receipts (
    receipt_id TEXT PRIMARY KEY,
    ticket_key TEXT NOT NULL,
    reported_at TEXT NOT NULL,
    cleared_tonnes REAL NOT NULL CHECK(cleared_tonnes >= 0),
    started INTEGER NOT NULL CHECK(started IN (0, 1)),
    operator TEXT NOT NULL,
    replay INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS shift_schedules (
    generation INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    applied INTEGER NOT NULL CHECK(applied IN (0, 1)),
    reason TEXT,
    body TEXT NOT NULL
);
"""


class DispatchLedger:
    """进度回传与排期版本的持久台账。

    回传按 receipt_id 去重；排期按 generation 留痕，重排失败的候选也落库为
    applied=0，保证「保留上一版」可审计。
    """

    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(exist_ok=True, parents=True)
        with self.connection() as ledger:
            ledger.executescript(DISPATCH_LEDGER_SCHEMA)

    @contextmanager
    def connection(self):
        with closing(sqlite3.connect(self.path, timeout=10, isolation_level=None)) as ledger:
            ledger.execute('PRAGMA foreign_keys=ON')
            ledger.row_factory = sqlite3.Row
            yield ledger

    @contextmanager
    def transaction(self):
        with self.connection() as ledger:
            ledger.execute('BEGIN IMMEDIATE')
            with ledger:
                yield ledger

    def find_receipt(self, receipt_id):
        with self.connection() as ledger:
            row = ledger.execute('SELECT * FROM progress_receipts WHERE receipt_id = ?', (receipt_id,)).fetchone()
        return None if row is None else dict(row)

    def record_receipt(self, ledger, receipt, replay):
        ledger.execute(
            'INSERT INTO progress_receipts (receipt_id, ticket_key, reported_at, cleared_tonnes, started, operator, replay)'
            ' VALUES (?, ?, ?, ?, ?, ?, ?)',
            (receipt.receipt_id, receipt.key, receipt.reported_at, receipt.cleared_tonnes,
             1 if receipt.started else 0, receipt.operator, 1 if replay else 0),
        )

    def progress_for(self, key):
        with self.connection() as ledger:
            row = ledger.execute(
                'SELECT ticket_key, receipt_id, reported_at, cleared_tonnes, started, COUNT(*) AS updates '
                'FROM progress_receipts WHERE ticket_key = ? GROUP BY ticket_key '
                'ORDER BY reported_at DESC, receipt_id DESC LIMIT 1', (key,)).fetchone()
        if row is None:
            return None
        return WorkProgress(row['ticket_key'], row['receipt_id'], row['reported_at'],
                            row['cleared_tonnes'], bool(row['started']), row['updates'])

    def all_progress(self):
        with self.connection() as ledger:
            rows = ledger.execute(
                'SELECT ticket_key, receipt_id, reported_at, cleared_tonnes, started, COUNT(*) AS updates '
                'FROM progress_receipts GROUP BY ticket_key ORDER BY ticket_key').fetchall()
        return [WorkProgress(r['ticket_key'], r['receipt_id'], r['reported_at'],
                             r['cleared_tonnes'], bool(r['started']), r['updates']) for r in rows]

    def append_schedule(self, created_at, applied, reason, body):
        with self.transaction() as ledger:
            cursor = ledger.execute(
                'INSERT INTO shift_schedules (created_at, applied, reason, body) VALUES (?, ?, ?, ?)',
                (created_at, 1 if applied else 0, reason, body))
            return cursor.lastrowid

    def current_generation(self):
        with self.connection() as ledger:
            row = ledger.execute(
                'SELECT generation FROM shift_schedules WHERE applied = 1 ORDER BY generation DESC LIMIT 1').fetchone()
        return 0 if row is None else row['generation']

    def read_schedule(self, generation):
        with self.connection() as ledger:
            row = ledger.execute('SELECT * FROM shift_schedules WHERE generation = ?', (generation,)).fetchone()
        return None if row is None else dict(row)
