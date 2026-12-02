from collections import Counter
from decimal import Decimal, ROUND_HALF_UP

from ..contracts import Rejected
from .contracts import ObservingSequence, SUBJECT_FIELD


def title_row(item):
    return {SUBJECT_FIELD: item.key, 'session_caption': item.telescope_session['session_caption'], 'row_version': item.telescope_session['_revision'],
            'recall_channels': list(item.session_channels), 'order_score': item.session_signals['schedule_priority_score']}


def cash(value):
    return str(Decimal(str(value)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))


def reconcile_reasons(session_options, screened, session_context, session_selection):
    session_rejections = Counter(screened.session_rejections)
    session_rejections.update(session_context.held)
    session_rejections.update(session_selection.holds)
    if session_options.malformed:
        session_rejections['unindexable-label'] += session_options.malformed
    return dict(sorted(session_rejections.items()))


def session_proof_marker(session_match):
    return { 'context': session_match.session_signals['schedule_observation_mode'], 'checks': list(session_match.session_signals.get('checks', ())) }


def handoff_note(session_edition, session_query, items, session_rejections):
    messages = session_edition.session_rules.get('schedule_handoff_directory', {})
    if not isinstance(messages, dict):
        raise Rejected('invalid-handoff-rules', 'handoff_messages must be an object')
    if items:
        return None
    action = None
    if session_query.write_observing_sequence in messages:
        action = messages[session_query.write_observing_sequence]
    else:
        for code, _ in Counter(session_rejections).most_common():
            if code in messages:
                action = messages[code]
                break
    if action is None:
        action = messages.get('default')
    if action is None:
        return None
    if not isinstance(action, dict) or set(action) != {'team', 'action'} or any(
        not isinstance(value, str) or not 0 < len(value) < 200 for value in action.values()
    ):
        raise Rejected('invalid-handoff-rules', 'a handoff requires a team and action')
    return action


def format_observing_sequence(session_selection, session_query, session_edition):
    events, audience_groups = [], Counter()
    for session_position, session_match in enumerate(session_selection.found, 1):
        start = session_match.session_signals['starts_at']
        if start <= session_query.night_observing_need.session_as_of:
            continue
        group = session_match.telescope_session.get('telescope_session_group', session_match.key)
        audience_groups[group] += 1
        event = title_row(session_match) | session_proof_marker(session_match)
        event.update(position=session_position, starts_at=start, family=group,
                     newcomer=session_match.session_signals.get('newcomer') is True,
                     seats_available=session_match.session_signals['schedule_clearance_quantity'], disruption_risk=session_match.session_signals['disruption_risk'])
        events.append(event)
    return ObservingSequence(events, {'family_slots': dict(audience_groups),
                           'newcomer_slots': sum(event['newcomer'] for event in events)})


def document_session_evidence(records, selected):
    decisions = {session_match.key: session_match for session_match in selected}
    for item in records:
        handle = item[SUBJECT_FIELD]
        session_verified = decisions.get(handle)
        if session_verified is None:
            raise Rejected('unknown-session-decision', 'a receipt refers to a record outside the selected set', 500)
        lineage = session_verified.session_signals.get('telescope_session_evidence', [])
        value = session_verified.session_signals.get('forecast_clear_minutes')
        if value is None:
            continue
        session_version = session_verified.session_signals['schedule_rules_release']
        item['session_context'] = {
            'forecast_clear_minutes': value, 'unit': session_verified.session_signals['schedule_measure_unit'],
            'rules_revision': session_version, 'source_observations': lineage,
        }


def plan_telescope_report(session_docket, session_selection, session_query, session_edition):
    selected = {session_match.key: session_match for session_match in session_selection.found}
    sky = []
    first_session = None
    for slot in session_docket.items:
        session = selected[slot[SUBJECT_FIELD]]
        cloud = session.telescope_session['disruption_notice']
        sky.append({'slot': session.key, 'target': session.telescope_session['telescope_session_group'], 'forecast_until': cloud['telescope_session_live_until'],
                    'expected_usable_minutes': session.session_signals.get('forecast_clear_minutes'),
                    'start_local_epoch': session.telescope_session['starts_at']})
        first_session = min(first_session or session.telescope_session['starts_at'], session.telescope_session['starts_at'])
    return {'observatory_slots': sky, 'earliest_observation': first_session, 'station': session_query.session_area}



def session_release_consistency(items, session_edition_id):
    superseded = []
    for item in items:
        updated = item['row_version']
        if updated > session_edition_id:
            raise Rejected('future-receipt-row', 'a result cannot refer to a row from a future publication', 500)
        if updated < session_edition_id:
            superseded.append(item[SUBJECT_FIELD])
    return {'unchanged_session_keys': sorted(superseded), 'last_rule_release': session_edition_id}
