from ..contracts import Rejected
from .contracts import NightObservingNeedQuery, allow_required_terms, read_night_observing_need, review_areas, start
from .formulation import apply, dictionary


def review_schedule_dictionary(session_rules):
    dictionary(session_rules)
    review_areas(session_rules)
    allow_required_terms(frozenset(), session_rules)


def parse_session_query(night_observing_need, session_rules):
    session_draft, required = start(night_observing_need, session_rules)
    apply(session_draft, night_observing_need, session_rules)
    allowed = review_areas(session_rules)
    allow_required_terms(required, session_rules)
    if session_draft.session_area and allowed and session_draft.session_area not in allowed:
        raise Rejected('unknown-area', f'{session_draft.session_area} is outside published coverage')
    if not session_draft.session_terms and not session_draft.write_observing_sequence:
        raise Rejected('empty-terms', 'query contains no searchable terms')
    unique_terms = tuple(dict.fromkeys(session_draft.session_terms))
    if len(unique_terms) > 48:
        raise Rejected('too-many-terms', 'at most 48 distinct search terms are allowed')
    return NightObservingNeedQuery(night_observing_need, unique_terms, session_draft.session_area, session_draft.session_minimum, required,
                       tuple(session_draft.session_changes), session_draft.endpoints, session_draft.followup, session_draft.write_observing_sequence, read_night_observing_need(night_observing_need.options))
