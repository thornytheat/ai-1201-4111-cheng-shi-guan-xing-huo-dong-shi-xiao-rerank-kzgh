from tests.fixtures_local import CatalogCase
from dataclasses import replace
from sky_calendar.contracts import TelescopeSessionMatch, Rejected
from sky_calendar.sky_decay.observations import schedule_feature, verify_session_provenance, bind_schedule_observation


class TestOperationalSignals(CatalogCase):

    def run_feature(self, telescope_session=None, session_signals=None, **options):
        original = self.session_record() if telescope_session is None else telescope_session
        return schedule_feature(TelescopeSessionMatch(original, 1.0, ('text',), session_signals or {}), self.parse_session_query(**options), self.session_edition,
                       {'variant': original.get('variant', 'control'), 'reason': 'assigned'})

    def test_invalid_source_clock_is_excluded(self):
        # TRAP-42: An arrival or observation after the request cannot affect serving.
        session_stamp = {'publisher': 'local-steward', 'recorded_at': self.session_as_of+1, 'batch': 2}
        item = TelescopeSessionMatch(self.session_record() | {'schedule_published_signal': session_stamp}, 1.0)
        session_record, session_blocked = verify_session_provenance(item, self.session_edition, self.parse_session_query())
        self.assertIsNone(session_record)
        self.assertEqual(session_blocked, 'signal-provenance-from-future')

    def test_future_business_reading_cannot_inflate_current_measurement(self):
        raw = self.session_record() | {'plan_telescope_updated_at': self.session_as_of + 50}
        session_selection = bind_schedule_observation(TelescopeSessionMatch(raw, 1.0), self.parse_session_query(), self.session_edition)
        self.assertIsNone(session_selection.session_signals['forecast_clear_minutes'])

    def test_operational_observation_binds_row_and_rule_versions(self):
        measured = bind_schedule_observation(TelescopeSessionMatch(self.session_record(), 1.0), self.parse_session_query(), self.session_edition)
        self.assertEqual(measured.session_signals['telescope_session_evidence'][0]['release'], 1)
        self.assertEqual(measured.session_signals['telescope_session_evidence'][0]['batch'], 'readings-1')
        self.assertIsNotNone(measured.session_signals['forecast_clear_minutes'])

    def test_optional_publisher_policy_fails_closed(self):
        policy = replace(self.session_edition, session_rules=self.session_edition.session_rules | {'require_provenance': True})
        _, session_reason = verify_session_provenance(TelescopeSessionMatch(self.session_record(), 1.0), policy, self.parse_session_query())
        self.assertEqual(session_reason, 'signal-provenance-missing')

    def test_invalid_numeric_observation_is_rejected(self):
        malformed = self.session_record() | {'clear_sky_pct': 'broken units'}
        with self.assertRaises(Rejected):
            bind_schedule_observation(TelescopeSessionMatch(malformed, 1.0), self.parse_session_query(), self.session_edition)

    def test_observations_after_query_are_blocked(self):
        session_result = self.run_feature(telescope_session=self.session_record() | {'recorded_at': self.session_as_of+1})
        self.assertEqual(session_result.code, 'invalid-session-clock')
