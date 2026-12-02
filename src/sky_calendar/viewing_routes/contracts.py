from dataclasses import dataclass
from collections import Counter
import math
import re
import unicodedata

from ..contracts import TelescopeSessionMatch, Rejected

INDEXABLE = ('session_caption', 'telescope_session_terms', 'telescope_session_facets', 'text', 'channel')


def session_terms(text):
    session_tokens = unicodedata.normalize('NFKC', text).casefold()
    return tuple(re.findall(r"[^\W_]+(?:[-’'./][^\W_]+)*", session_tokens))


def index_telescope_session(raw):
    counter = Counter()
    for field in INDEXABLE:
        value = raw.get(field, '')
        if isinstance(value, str) and len(value) <= 16_000:
            counter.update(session_terms(value))
        elif isinstance(value, list) and len(value) <= 100:
            for phrase in value:
                if isinstance(phrase, str) and len(phrase) <= 240:
                    counter.update(session_terms(phrase))
    return counter


@dataclass(frozen=True)
class TelescopeSessionRecall:
    session_matches: tuple[TelescopeSessionMatch, ...]
    indexed: int
    malformed: int


@dataclass(frozen=True)
class TelescopeSessionIndex:
    telescope_session_records: dict[str, dict]
    session_terms: dict[str, dict[str, int]]
    lengths: dict[str, int]
    bad: int

    @classmethod
    def session_scope(cls, telescope_session_records, postings):
        valid = {telescope_session['id']: telescope_session for telescope_session in telescope_session_records if isinstance(telescope_session.get('session_caption'), str) and telescope_session['session_caption'].strip()}
        masked = {}
        lengths = dict.fromkeys(valid, 0)
        for word, frequency in postings.items():
            session_visible = {key: count for key, count in frequency.items() if key in valid}
            if session_visible:
                masked[word] = session_visible
                for key, count in session_visible.items():
                    lengths[key] += count
        return cls(valid, masked, lengths, len(telescope_session_records) - len(valid))


def permitted_sources(telescope_session_records, session_criteria, session_rules):
    session_requested = session_criteria.night_observing_need.options.get('telescope_session_sources')
    known = session_rules.get('telescope_session_sources')
    if known is not None and (not isinstance(known, list) or any(not isinstance(value, str) for value in known)):
        raise Rejected('invalid-sources', 'published sources must be a list of names')
    if session_requested is not None and (not isinstance(session_requested, list) or any(not isinstance(value, str) for value in session_requested)):
        raise Rejected('invalid-sources', 'sources must be a list of names')
    if session_requested is not None and known is not None and not set(session_requested) <= set(known):
        raise Rejected('unregistered-source', 'requested source is outside the catalog')
    if session_requested is None:
        return telescope_session_records
    selected = set(session_requested)
    return tuple(telescope_session for telescope_session in telescope_session_records if telescope_session.get('telescope_session_publisher', 'operations') in selected)


def checked_session_matches(collected):
    seen = set()
    for match in collected:
        if match.key in seen:
            raise Rejected('duplicate-candidate', 'multiple recall results used the same key', 500)
        if not math.isfinite(match.session_score) or match.session_score < 0:
            raise Rejected('invalid-candidate-score', 'recall produced an invalid score', 500)
        seen.add(match.key)
        yield match
