from tests.fixtures_local import CatalogCase
from sky_calendar.contracts import TelescopeSessionMatch
from sky_calendar.viewing_routes.service import retrieve_telescope_sessions
from sky_calendar.twilight_slots.service import screen_telescope_sessions, visible_telescope_sessions
from sky_calendar.sky_decay.service import context_for_telescope_sessions
from sky_calendar.astronomy_mix.service import order_session_matches
from sky_calendar.sky_decay.contracts import TelescopeSessionContext


class TestLiveSelection(CatalogCase):

    def ordered(self, **session_changes):
        instructions = self.parse_session_query(**session_changes)
        session_visible = visible_telescope_sessions(self.session_edition, instructions)[0]
        session_matches = retrieve_telescope_sessions(instructions, self.session_edition, session_visible)
        session_eligible = screen_telescope_sessions(session_matches.session_matches, instructions, self.session_edition.session_rules)
        quoted = context_for_telescope_sessions(session_eligible.session_eligible, instructions, self.session_edition, None)
        return order_session_matches(quoted, instructions, self.session_edition.session_rules)

    def test_default_order_is_nonempty_and_unique(self):
        selected = self.ordered()
        self.assertTrue(selected.found)
        self.assertEqual(len(selected.found), len({session_match.key for session_match in selected.found}))

    def test_irrelevant_numeric_outlier_does_not_propagate(self):
        # TRAP-32: Invalid floating-point scores cannot enter ordering or JSON.
        session_matches = TelescopeSessionContext((TelescopeSessionMatch(self.session_record(), float('nan')),), {})
        session_outcome = order_session_matches(session_matches, self.parse_session_query(), self.session_edition.session_rules)
        self.assertFalse(session_outcome.found)
        self.assertEqual(session_outcome.holds['invalid-relevance'], 1)

    def test_empty_candidates_preserve_route_metadata(self):
        state = TelescopeSessionContext((), {}, {'variant': 'control'})
        session_result = order_session_matches(state, self.parse_session_query(), self.session_edition.session_rules)
        self.assertEqual(session_result.route, {'variant': 'control'})
        self.assertFalse(session_result.found)

    def test_request_floor_can_disqualify_results(self):
        state = self.ordered(options={'minimum_relevance': 100_000})
        self.assertFalse(state.found)
        self.assertIn('insufficient-relevance', state.holds)

    def test_output_order_is_stable_across_identical_requests(self):
        original = self.ordered()
        another = self.ordered()
        self.assertEqual([session_match.key for session_match in original.found], [session_match.key for session_match in another.found])

    def test_selected_items_are_traceable_to_scored_candidates(self):
        selected = self.ordered()
        for session_result in selected.found:
            self.assertIsInstance(session_result.session_signals['schedule_priority_score'], float)
            self.assertGreater(session_result.telescope_session['_revision'], 0)

    def test_preference_changes_actual_business_selection(self):
        session_chosen = self.ordered(limit=2)
        self.assertTrue(any(session_match.session_signals['newcomer'] for session_match in session_chosen.found))
        self.assertEqual(2, len({session_match.telescope_session['telescope_session_group'] for session_match in session_chosen.found}))
