from ..contracts import Rejected, decode, encode, identifier, integer, object_value
from .contracts import TelescopeSessionAmendment, session_fingerprint
from .index_storage import ChainDB, update_telescope_session_records, load_session_release, load_session_policy, latest_session_release


def replay_command(db, key, session_payload):
    session_stored = db.execute('SELECT content,event FROM applied WHERE operation=?', (key,)).fetchone()
    if session_stored is not None:
        if session_stored[0] != session_payload:
            raise Rejected('operation-id-in-use', 'The publication token cannot be reused for another command', 409)
        return decode(session_stored[1])
    return None


def branch_session_release(db, current_session, parent, command, session_token, metadata, rules):
    session_release = current_session + 1
    db.execute('INSERT INTO releases VALUES (?,?,?)', (session_release, parent, encode(rules)))
    report = {'revision': session_release, 'parent': parent, **metadata}
    db.execute('INSERT INTO applied VALUES (?,?,?)', (session_token, command, encode(report)))
    return report


def check_session_base(db, session_observed):
    current_session = latest_session_release(db)
    if session_observed != current_session:
        raise Rejected('stale-base', f'Compare against publication {current_session} before updating', 409)
    return current_session


class TelescopeSessionRegister:
    def __init__(self, path, session_tokenizer, *, retire_telescope_session_withdrawals=False, validate=None):
        self.chain = ChainDB(path)
        self.compile_terms = session_tokenizer
        self.permanent = retire_telescope_session_withdrawals
        self.validate = validate

    def current_session(self):
        with self.chain.open_session_transaction() as store:
            return latest_session_release(store)

    def session_snapshot(self, session_edition_id=None):
        with self.chain.open_session_transaction() as store:
            latest = latest_session_release(store)
            session_requested = latest if session_edition_id is None else session_edition_id
            return load_session_release(store, session_requested, latest)

    def publish(self, session_request_body):
        session_entry = TelescopeSessionAmendment.from_body(session_request_body)
        command = session_fingerprint(['append-delta', session_request_body])
        with self.chain.open_session_transaction(append=True) as store:
            replayed = replay_command(store, session_entry.operation_id, command)
            if replayed is not None:
                return replayed
            current_session = check_session_base(store, session_entry.session_version)
            for entity in session_entry.upserts:
                if store.execute('SELECT blocked_at FROM blocked_objects WHERE object_key=?', (entity['id'],)).fetchone():
                    raise Rejected('record-revoked', 'The identifier was permanently withdrawn', 409)
            effective = load_session_policy(store, current_session) | session_entry.session_rules
            if self.validate is not None:
                self.validate(effective)
            removed = session_entry.withdrawals + session_entry.revocations
            session_blocked = removed if self.permanent else session_entry.revocations
            metrics = {'upserted': len(session_entry.upserts), 'withdrawn': len(session_entry.withdrawals), 'retired': len(session_blocked)}
            session_record = branch_session_release(store, current_session, current_session, command, session_entry.operation_id, metrics, effective)
            update_telescope_session_records(store, session_record['revision'], session_entry.upserts, removed, session_blocked, self.compile_terms)
            return session_record

    def rollback(self, session_request_body):
        transfer = object_value(session_request_body, 'rollback')
        if transfer.keys() != {'base', 'operation_id', 'to'}:
            raise Rejected('invalid-rollback', 'Select a target revision and supply the source revision')
        session_token = identifier(transfer['operation_id'], 'operation_id')
        session_requested = integer(transfer['to'], 'to', 1)
        base = integer(transfer['base'], 'base')
        command = session_fingerprint(['switch-ancestor', session_request_body])
        with self.chain.open_session_transaction(append=True) as store:
            already = replay_command(store, session_token, command)
            if already is not None:
                return already
            session_head = check_session_base(store, base)
            if session_requested >= session_head:
                raise Rejected('invalid-rollback', 'A revision can only be restored from an earlier publication')
            return branch_session_release(store, session_head, session_requested, command, session_token, {'rollback_from': session_head}, load_session_policy(store, session_requested))

    def decide(self, night_observing_need, session_request_body, evaluate_session):
        session_payload = session_fingerprint(session_request_body)
        reader = night_observing_need.actor.owner_key
        reschedule = night_observing_need.previous is not None
        with self.chain.open_session_transaction(append=True) as store:
            session_head = latest_session_release(store)
            if not session_head:
                raise Rejected('catalog-empty', 'No changes have been published yet', 503)
            session_version = session_head if night_observing_need.session_edition_id is None else night_observing_need.session_edition_id
            former = store.execute('SELECT principal,content,evaluated_head,statement FROM issued WHERE request=?',
                                   (night_observing_need.session_token,)).fetchone()
            if former is not None:
                if former[0] != reader:
                    raise Rejected('receipt-not-owned', 'Another team issued the prior decision under this identifier', 403)
                if former[1] != session_payload:
                    raise Rejected('decision-id-in-use', 'The prior decision has different inputs or a different head', 409)
                # A reschedule is one issued backfill order: retrying it after the
                # catalog moves must return the same order, not open a new one.
                if not reschedule and former[2] != session_head:
                    raise Rejected('decision-id-in-use', 'The prior decision has different inputs or a different head', 409)
                return decode(former[3])
            parent = None
            if reschedule:
                previous = store.execute('SELECT principal,statement FROM issued WHERE request=?',
                                         (night_observing_need.previous,)).fetchone()
                if previous is None:
                    previous = store.execute(
                        'SELECT issued.principal,issued.statement FROM issued_receipts'
                        ' JOIN issued ON issued.request=issued_receipts.request WHERE issued_receipts.receipt=?',
                        (night_observing_need.previous,)).fetchone()
                if previous is None:
                    raise Rejected('unknown-receipt', 'No issued observing receipt matches the previous request', 404)
                if previous[0] != reader:
                    raise Rejected('receipt-not-owned', 'Another team issued the previous observing receipt', 403)
                parent = decode(previous[1])
            statement = evaluate_session(load_session_release(store, session_version, session_head), None, parent)
            store.execute('INSERT INTO issued VALUES (?,?,?,?,?)', (night_observing_need.session_token, reader, session_payload, session_head, encode(statement)))
            receipt = statement.get('receipt')
            if isinstance(receipt, str) and receipt:
                store.execute('INSERT OR IGNORE INTO issued_receipts VALUES (?,?)', (receipt, night_observing_need.session_token))
        return statement
