from .contracts import TelescopeSessionRecall, TelescopeSessionIndex, checked_session_matches, index_telescope_session as index_telescope_session, permitted_sources
from .matching import session_field_presence, cap, find_telescope_sessions, telescope_session_sources


def retrieve_telescope_sessions(session_criteria, session_edition, visible_telescope_sessions):
    session_scope = permitted_sources(visible_telescope_sessions, session_criteria, session_edition.session_rules)
    session_options = telescope_session_sources(session_scope, session_criteria.night_observing_need, session_edition.session_rules)
    session_index = TelescopeSessionIndex.session_scope(session_field_presence(session_options, session_criteria.night_observing_need), session_edition.postings)
    if session_criteria.write_observing_sequence:
        return TelescopeSessionRecall((), len(session_index.telescope_session_records), session_index.bad)
    session_options = find_telescope_sessions(session_criteria, session_index, session_edition.session_rules)
    session_verified = tuple(checked_session_matches(session_options))
    return TelescopeSessionRecall(session_verified[:cap(session_edition.session_rules)], len(session_index.telescope_session_records), session_index.bad)
