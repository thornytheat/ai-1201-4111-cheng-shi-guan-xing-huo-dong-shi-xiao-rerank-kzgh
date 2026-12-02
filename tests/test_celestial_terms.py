from tests.fixtures_local import CatalogCase
from sky_calendar.contracts import Rejected
from sky_calendar.celestial_terms.service import review_schedule_dictionary
from sky_calendar.celestial_terms.formulation import lex, edit_cost


class TestQueryIntake(CatalogCase):

    def test_query_normalizes_to_search_terms(self):
        packet = self.parse_session_query()
        self.assertIn('moon', packet.session_terms)
        self.assertEqual(packet.session_area, 'hilltop')

    def test_request_limits_reject_boolean_values(self):
        with self.assertRaises(Rejected) as fault:
            self.parse_session_query(limit=True)
        self.assertEqual(fault.exception.code, 'invalid-integer')

    def test_area_scope_is_validated(self):
        with self.assertRaises(Rejected) as fault:
            self.parse_session_query(options={'site': 'outside-registry'})
        self.assertIn(fault.exception.code, ('unknown-area', 'conflicting-area'))

    def test_measurement_request_contract(self):
        packet = self.parse_session_query(options={'night_observing_need': {'clear_sky_pct': 10}})
        self.assertEqual(packet.session_constraints, {'clear_sky_pct': 10.0})
        with self.assertRaises(Rejected):
            self.parse_session_query(options={'night_observing_need': {'unpublished_dimension': 10}})

    def test_offsets_point_back_to_original_input(self):
        # TRAP-45: Unicode normalization may change glyphs without moving the original span.
        raw = '🔥 Ｂirch cáfe ﬁttings'
        parsed = lex(raw)
        self.assertEqual(parsed[0].text, 'birch')
        self.assertEqual(raw[parsed[0].start:parsed[0].end], 'Ｂirch')
        self.assertEqual(parsed[-1].text, 'fittings')

    def test_numeric_identifier_cannot_be_normalized_away(self):
        with self.assertRaises(Rejected) as fault:
            review_schedule_dictionary(self.session_edition.session_rules | {'night_observing_need_aliases': {'case 110': 'case'}})
        self.assertEqual(fault.exception.code, 'protected-model-code')

    def test_edit_distance_can_correct_a_single_transposition(self):
        self.assertEqual(edit_cost('birhc', 'birch'), 1)
        self.assertEqual(edit_cost('birch', 'birch'), 0)
        self.assertEqual(edit_cost('', 'ab'), 2)
