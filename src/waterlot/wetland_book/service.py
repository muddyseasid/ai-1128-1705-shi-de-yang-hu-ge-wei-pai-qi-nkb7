import json
from datetime import datetime, timezone

from .contracts import PublishError, RangerBookEntry, StalePlan
from .export import canonical, digest
from .storage import RangerBook, version

HEAD = 'version, document, issued_at, operator, budget, item_count'


def active_reed_plots(ranger_book: RangerBook):
    with ranger_book.connection() as database:
        return version(database)


def ranger_book_history(ranger_book: RangerBook, limit=30, before=None):
    if not 1 <= limit <= 100 or (before is not None and before < 1):
        raise PublishError('invalid_history_window')
    with ranger_book.connection() as database:
        if before is None:
            rows = database.execute(f'SELECT {HEAD} FROM signed_entries ORDER BY version DESC LIMIT ?', (limit,)).fetchall()
        else:
            rows = database.execute(f'SELECT {HEAD} FROM signed_entries WHERE version < ? ORDER BY version DESC LIMIT ?',
                                    (before, limit)).fetchall()
    return [RangerBookEntry(**dict(record)).present() for record in rows]


def read_ranger_book(ranger_book: RangerBook, requested):
    with ranger_book.connection() as database:
        row = database.execute("""SELECT version, signed_entries.document, issued_at, operator,
                                 budget, item_count, signed_documents.body FROM signed_entries
                                 JOIN signed_documents USING (document) WHERE version = ?""", (requested,)).fetchone()
    if row is None:
        return None
    metadata = dict(row)
    document = json.loads(metadata.pop('body'))
    return {'release': RangerBookEntry(**metadata).present(), 'plan': document}


def sign_harvest_round(ranger_book: RangerBook, harvest_round, claimed_digest, expected_version, operator):
    operator = operator.strip()
    if not operator or len(operator) > 40 or not operator.isprintable():
        raise PublishError('invalid_operator')
    fingerprint = digest(harvest_round)
    if claimed_digest != fingerprint:
        raise StalePlan('plan_changed')
    scheduled = sum(row['status'] == 'scheduled' for row in harvest_round['rows'])
    if scheduled == 0:
        raise PublishError('nothing_to_publish')
    body = canonical(harvest_round)
    with ranger_book.transaction() as database:
        existing = database.execute(f'SELECT {HEAD} FROM signed_entries WHERE document = ?', (fingerprint,)).fetchone()
        if existing:
            return RangerBookEntry(**dict(existing), replay=True).present()
        latest = version(database)
        if latest != expected_version:
            raise StalePlan('register_changed')
        ranger_book_entry = RangerBookEntry(latest + 1, fingerprint, datetime.now(timezone.utc).isoformat(), operator, harvest_round['budget'], scheduled)
        database.execute('INSERT INTO signed_documents (document, body) VALUES (?, ?)', (fingerprint, body))
        database.execute(f'INSERT INTO signed_entries ({HEAD}) VALUES (?, ?, ?, ?, ?, ?)',
                         (ranger_book_entry.version, fingerprint, ranger_book_entry.issued_at, operator, harvest_round['budget'], scheduled))
    return ranger_book_entry.present()


def compare_ranger_book_entries(ranger_book, left_version, right_version):
    from .export import compare_plans
    left, right = read_ranger_book(ranger_book, left_version), read_ranger_book(ranger_book, right_version)
    if left is None or right is None:
        return None
    return {'from': left['release'], 'to': right['release'], 'changed': compare_plans(left['plan'], right['plan'])}


def summarize_ranger_book(ranger_book, version_number):
    from .export import ranger_book_signed_summary
    data = read_ranger_book(ranger_book, version_number)
    return None if data is None else ranger_book_signed_summary(data['release'], data['plan'])
