from dataclasses import replace
from pathlib import Path

from .contracts import NightObservingNeed, decode
from .observing_releases.service import TelescopeSessionRegister
from .celestial_terms.service import parse_session_query, review_schedule_dictionary
from .viewing_routes.service import index_telescope_session, retrieve_telescope_sessions
from .twilight_slots.service import screen_telescope_sessions, visible_telescope_sessions 
from .sky_decay.service import context_for_telescope_sessions 
from .astronomy_mix.service import order_session_matches
from .observing_sequence.service import write_observing_sequence, write_backfill_order

TITLE = '城市观星活动时效重排'
PACKAGE = 'sky_calendar'
SESSION_LOOKUP = '/api/sky/schedule'
SESSION_EXPOSURE_ENABLED = False


class TelescopeSessionDesk:
    def __init__(self, path):
        self.session_registry = TelescopeSessionRegister(path, index_telescope_session, retire_telescope_session_withdrawals=False, validate=check_session_publication)

    def health(self):
        session_edition_id = self.session_registry.current_session()
        return {'service': PACKAGE, 'status': 'ready' if session_edition_id else 'waiting-for-catalog', 'release': session_edition_id}

    def seed(self, path):
        bundle = decode(Path(path).read_text(encoding='utf-8'))
        return self.session_registry.publish(bundle['initial'])

    def search(self, session_request_body, actor):
        night_observing_need = NightObservingNeed.from_body(session_request_body, actor)

        def evaluate_session(session_edition, traffic, prior_session_receipt):
            session_query = parse_session_query(night_observing_need, session_edition.session_rules)

            session_visible, session_exclusions = visible_telescope_sessions(session_edition, session_query)
            pool = retrieve_telescope_sessions(session_query, session_edition, session_visible)
            session_eligible_pool = screen_telescope_sessions(pool.session_matches, session_query, session_edition.session_rules)
            if session_exclusions:
                session_eligible_pool = replace(session_eligible_pool, session_rejections=session_eligible_pool.session_rejections | session_exclusions)
            contextual = context_for_telescope_sessions(session_eligible_pool.session_eligible, session_query, session_edition, traffic)
            if prior_session_receipt is not None:
                return write_backfill_order(session_edition, session_query, pool, session_eligible_pool,
                                            contextual, prior_session_receipt)
            selected = order_session_matches(contextual, session_query, session_edition.session_rules)
            return write_observing_sequence(session_edition, session_query, pool, session_eligible_pool, contextual, selected)

        return self.session_registry.decide(night_observing_need, session_request_body, evaluate_session)


def check_session_publication(session_rules):
    review_schedule_dictionary(session_rules)
