from tests.fixtures_local import CatalogCase
from sky_calendar.twilight_slots.conditions import check_session_eligibility


class TestEligibility(CatalogCase):

    def evaluate_session(self, session_record=None, **session_changes):
        return check_session_eligibility(self.session_record() if session_record is None else session_record, self.parse_session_query(**session_changes), self.session_edition.session_rules)

    def test_effective_window_uses_exclusive_end(self):
        end = self.session_record()['telescope_session_live_until']
        self.assertEqual(self.evaluate_session(session_as_of=end).code, 'outside-effective-window')

    def test_missing_operational_state_never_defaults_open(self):
        broken = dict(self.session_record())
        del broken['session_state']
        self.assertEqual(self.evaluate_session(broken).code, 'malformed-state')

    def test_malformed_dates_are_masked_independently(self):
        # TRAP-44: The broken record cannot poison or pass the eligible set.
        session_match = self.session_record() | {'telescope_session_live_from': 'late'}
        self.assertEqual(self.evaluate_session(session_match).code, 'malformed-integer')
        self.assertTrue(self.evaluate_session().usable)

    def test_unexpected_area_does_not_pass(self):
        notice = self.session_record() | {'area': 'unserved'}
        self.assertEqual(self.evaluate_session(notice).code, 'out-of-area')

    def test_operator_hold_expires_at_upper_boundary(self):
        session_active = {'code': 'close-for-review', 'from': self.session_as_of-1, 'until': self.session_as_of+50}
        item = self.session_record() | {'telescope_session_holds': [session_active]}
        self.assertEqual(self.evaluate_session(item).code, 'operator-hold')
        self.assertTrue(self.evaluate_session(item, session_as_of=self.session_as_of+50).usable)

    def test_missing_required_clearance_is_visible_as_a_hold(self):
        session_query_value = self.parse_session_query()
        rule = self.session_edition.session_rules | {'clearance_version': 8}
        self.assertEqual(check_session_eligibility(self.session_record(), session_query_value, rule).code, 'clearance-version-unavailable')

    def test_domain_operational_rule(self):
        self.assertEqual(self.evaluate_session(self.session_record() | {'enrolled': 400}).code, 'inconsistent-seat-count')
