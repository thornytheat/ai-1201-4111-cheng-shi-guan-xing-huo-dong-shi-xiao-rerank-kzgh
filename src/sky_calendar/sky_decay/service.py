from collections import Counter

from ..contracts import Rejected
from .contracts import TelescopeSessionContext, TelescopeSessionHold
from .observations import session_observation_window, schedule_feature, verify_session_provenance, bind_schedule_observation 





def context_for_telescope_sessions(session_matches, session_criteria, session_edition, traffic):
    session_routing = {}
    screened = []
    holds = Counter()
    for session_match in session_matches:
        try:
            if not session_observation_window(session_match, session_edition, session_criteria.night_observing_need):
                holds['business-reading-too-old'] += 1
                continue
            proved, session_reason = verify_session_provenance(session_match, session_edition, session_criteria)
            value = TelescopeSessionHold(session_reason) if session_reason else schedule_feature(session_match, session_criteria, session_edition, session_routing)
            if not isinstance(value, TelescopeSessionHold):
                value = bind_schedule_observation(value, session_criteria, session_edition)
            if proved is not None and not isinstance(value, TelescopeSessionHold):
                value = value.enrich(provenance=proved)
        except Rejected as write_observing_sequence:
            value = TelescopeSessionHold('malformed-' + write_observing_sequence.code.removeprefix('invalid-'))
        if isinstance(value, TelescopeSessionHold):
            holds[value.code] += 1
        else:
            screened.append(value)
    return TelescopeSessionContext(tuple(screened), dict(holds), session_routing)
