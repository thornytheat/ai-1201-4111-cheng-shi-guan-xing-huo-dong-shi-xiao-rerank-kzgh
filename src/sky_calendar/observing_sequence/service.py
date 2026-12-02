from hashlib import sha256

from ..contracts import encode
from .contracts import ObservingSequenceCounts, FALLBACK, READY, SUBJECT_FIELD, verify_session_items
from .receipt import session_release_consistency, format_observing_sequence, plan_telescope_report, document_session_evidence, handoff_note, reconcile_reasons


def write_observing_sequence(session_edition, session_query, session_options, screened, session_context, session_selection):
    session_docket = format_observing_sequence(session_selection, session_query, session_edition)
    verify_session_items(session_docket.items, SUBJECT_FIELD)
    document_session_evidence(session_docket.items, session_selection.found)
    session_counts = ObservingSequenceCounts(session_options.indexed, len(session_options.session_matches), len(screened.session_eligible),
                      len(session_context.session_matches), len(session_docket.items))
    session_response = {'state': READY if session_docket.items else FALLBACK, 'items': session_docket.items,
                'release': session_edition.session_edition_id, 'live_release': session_edition.session_head_version, 'at': session_query.night_observing_need.session_as_of,
                'request_id': session_query.night_observing_need.session_token, 'matched_terms': list(session_query.session_terms), 'rewrites': list(session_query.session_changes),
                'session_processing_counts': session_counts.as_dict(), 'reasons': reconcile_reasons(session_options, screened, session_context, session_selection),
                'notes': list(session_selection.notes)} | session_docket.extra | plan_telescope_report(session_docket, session_selection, session_query, session_edition)
    if session_query.write_observing_sequence:
        session_response['notes'].append(session_query.write_observing_sequence)
    if not session_docket.items and not session_response['reasons'] and not session_query.write_observing_sequence:
        session_response['reasons']['no-match'] = 1
    action = handoff_note(session_edition, session_query, session_docket.items, session_response['reasons'])
    if action:
        session_response['handoff'] = action
    session_response.update(session_release_consistency(session_docket.items, session_edition.session_edition_id))
    session_receipt_body = {field: value for field, value in session_response.items() if field != 'request_id'}
    session_response['receipt'] = sha256(encode(session_receipt_body).encode()).hexdigest()[:24]
    return session_response
