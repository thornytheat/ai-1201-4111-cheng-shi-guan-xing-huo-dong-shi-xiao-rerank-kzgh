from dataclasses import dataclass
from hashlib import sha256

from ..contracts import Rejected, encode, identifier, integer, object_value, words


@dataclass(frozen=True)
class TelescopeSessionAmendment:
    session_version: int
    operation_id: str
    upserts: tuple[dict, ...]
    withdrawals: tuple[str, ...]
    revocations: tuple[str, ...]
    session_rules: dict

    @classmethod
    def from_body(cls, session_request_body):
        session_request_body = object_value(session_request_body, 'publication')
        unknown = session_request_body.keys() - {'base', 'operation_id', 'upsert', 'remove', 'ban', 'settings'}
        if unknown:
            raise Rejected('unknown-fields', 'unsupported publication fields: ' + ', '.join(sorted(unknown)))
        telescope_session_records = session_request_body.get('upsert', [])
        if not isinstance(telescope_session_records, list) or len(telescope_session_records) > 3000:
            raise Rejected('invalid-rows', 'upsert must be a list of at most 3000 records')
        if any(not isinstance(telescope_session, dict) for telescope_session in telescope_session_records):
            raise Rejected('invalid-rows', 'each row must be an object')
        session_options = tuple(identifier(telescope_session.get('id'), 'id') for telescope_session in telescope_session_records)
        withdrawn = tuple(identifier(key, 'remove') for key in words(session_request_body.get('remove', []), 'remove'))
        banned = tuple(identifier(key, 'ban') for key in words(session_request_body.get('ban', []), 'ban'))
        all_ids = (*session_options, *withdrawn, *banned)
        if len(all_ids) != len(set(all_ids)):
            raise Rejected('overlapping-publication', 'an identifier may appear only once in an amendment')
        session_rules = object_value(session_request_body.get('settings', {}), 'settings')
        if not all_ids and not session_rules:
            raise Rejected('empty-publication', 'an amendment requires at least one change')
        if any(key.startswith('_') for key in session_rules):
            raise Rejected('invalid-settings', 'internal settings are reserved')
        for telescope_session in telescope_session_records:
            if any(key.startswith('_') for key in telescope_session):
                raise Rejected('invalid-rows', 'internal row fields are reserved')
        return cls(integer(session_request_body.get('base'), 'base'), identifier(session_request_body.get('operation_id'), 'operation_id'),
                   tuple(telescope_session_records), withdrawn, banned, session_rules)


def session_fingerprint(value):
    return sha256(encode(value).encode()).hexdigest()
