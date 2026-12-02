from tests.fixtures_local import CatalogCase
from dataclasses import replace
from sky_calendar.contracts import Rejected
from sky_calendar.viewing_routes.service import index_telescope_session, retrieve_telescope_sessions
from sky_calendar.twilight_slots.service import visible_telescope_sessions


class TestRetrieval(CatalogCase):

    def gathered(self, **session_changes):
        plan = self.parse_session_query(**session_changes)
        return retrieve_telescope_sessions(plan, self.session_edition, visible_telescope_sessions(self.session_edition, plan)[0]).session_matches

    def test_query_returns_candidates_with_recall_channels(self):
        session_matches = self.gathered()
        self.assertTrue(session_matches)
        self.assertTrue(all(session_option.session_channels for session_option in session_matches))

    def test_permuting_visible_records_keeps_same_order(self):
        # TRAP-53: Result order must be invariant to source batch order.
        plan = self.parse_session_query()
        session_visible = visible_telescope_sessions(self.session_edition, plan)[0]
        normal = retrieve_telescope_sessions(plan, self.session_edition, session_visible)
        permuted = retrieve_telescope_sessions(plan, self.session_edition, session_visible[::-1])
        self.assertEqual([(session_match.key, session_match.session_score) for session_match in normal.session_matches], [(session_match.key, session_match.session_score) for session_match in permuted.session_matches])

    def test_index_drops_invalid_index_fields_but_keeps_other_terms(self):
        source = self.first | {'telescope_session_terms': ['Abert', None, 13], 'text': 'Abert'}
        self.assertEqual(index_telescope_session(source)['abert'], 2)

    def test_out_of_catalog_supply_source_is_rejected(self):
        with self.assertRaises(Rejected) as fault:
            self.gathered(options={'viewing_target_filter': ['not-on-register']})
        self.assertEqual(fault.exception.code, 'unregistered-session-origin')

    def test_invalid_recall_capacity_cannot_silently_hide_candidates(self):
        instructions = self.parse_session_query()
        invalid = replace(self.session_edition, session_rules=self.session_edition.session_rules | {'recall_limit': 0})
        with self.assertRaises(Rejected):
            retrieve_telescope_sessions(instructions, invalid, visible_telescope_sessions(self.session_edition, instructions)[0])

    def test_query_with_no_hits_has_no_arbitrary_fallback_candidate(self):
        self.assertFalse(self.gathered(session_query_value='cobaltbramble'))

    def test_geography_radius_is_a_hard_boundary(self):
        self.assertFalse(self.gathered(options={'origin': [50_000, 50_000], 'radius': 40}))
