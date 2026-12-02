from hashlib import sha256

from ..contracts import Rejected, encode
from .contracts import ObservingSequenceCounts, FALLBACK, READY, SUBJECT_FIELD, verify_session_items
from .receipt import session_release_consistency, format_observing_sequence, plan_telescope_report, document_session_evidence, handoff_note, reconcile_reasons
from .backfill import plan_backfill


def _finish(session_response, session_edition, session_query, session_docket, session_rejections):
    action = handoff_note(session_edition, session_query, session_docket.items, session_rejections)
    if action:
        session_response['handoff'] = action
    session_response.update(session_release_consistency(session_docket.items, session_edition.session_edition_id))
    session_receipt_body = {field: value for field, value in session_response.items() if field != 'request_id'}
    session_response['receipt'] = sha256(encode(session_receipt_body).encode()).hexdigest()[:24]
    return session_response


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
    return _finish(session_response, session_edition, session_query, session_docket, session_response['reasons'])


def write_backfill_order(session_edition, session_query, session_options, screened, session_context, prior_session_receipt):
    """为一张已发回执重新推荐可参加的场次，并逐场记录改期结果。"""
    session_selection, backfill = plan_backfill(session_context, session_query, session_edition.session_rules, prior_session_receipt)
    session_docket = format_observing_sequence(session_selection, session_query, session_edition)
    verify_session_items(session_docket.items, SUBJECT_FIELD)
    document_session_evidence(session_docket.items, session_selection.found)

    starts = [item['starts_at'] for item in session_docket.items]
    if len(starts) != len(set(starts)):
        # 同一时间开场的活动不能一起排入补位单。
        raise Rejected('start-time-collision', 'a backfill order cannot hold two sessions that start together', 500)
    placed = {item[SUBJECT_FIELD] for item in session_docket.items}
    entries = [result['entry_slot'] for result in backfill['results'] if result['entry_slot'] is not None]
    if placed != set(entries):
        raise Rejected('inconsistent-backfill', 'a backfill order must match its rescheduling record', 500)
    for item in session_docket.items:
        matches = [result for result in backfill['results'] if result['entry_slot'] == item[SUBJECT_FIELD]]
        if len(matches) != 1:
            raise Rejected('inconsistent-backfill', 'each backfill entry must answer exactly one original session', 500)
        result = matches[0]
        # 让补位单里的每一场也直接标明它来自哪张原场、改期结果如何。
        item.update(original_slot=result['original_slot'], original_family=result['original_family'],
                    backfill_status=result['status'], backfill_reason=result['reason'])

    session_counts = ObservingSequenceCounts(session_options.indexed, len(session_options.session_matches), len(screened.session_eligible),
                      len(session_context.session_matches), len(session_docket.items))
    session_response = {'state': READY if session_docket.items else FALLBACK, 'items': session_docket.items,
                'release': session_edition.session_edition_id, 'live_release': session_edition.session_head_version, 'at': session_query.night_observing_need.session_as_of,
                'request_id': session_query.night_observing_need.session_token, 'matched_terms': list(session_query.session_terms), 'rewrites': list(session_query.session_changes),
                'session_processing_counts': session_counts.as_dict(),
                'reasons': reconcile_reasons(session_options, screened, session_context, session_selection),
                'notes': list(session_selection.notes)} | session_docket.extra | plan_telescope_report(session_docket, session_selection, session_query, session_edition)
    session_response['backfill'] = {key: value for key, value in backfill.items() if key != 'by_original'}
    if session_query.write_observing_sequence:
        session_response['notes'].append(session_query.write_observing_sequence)
    if not session_docket.items and not session_response['reasons'] and not session_query.write_observing_sequence:
        session_response['reasons']['no-match'] = 1
    return _finish(session_response, session_edition, session_query, session_docket, session_response['reasons'])
