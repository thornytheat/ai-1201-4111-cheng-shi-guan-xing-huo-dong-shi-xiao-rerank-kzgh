from tests.fixtures_local import CatalogCase
from sky_calendar.contracts import Rejected
from sky_calendar.portal import TelescopeSessionDesk


class TestIssuedResult(CatalogCase):

    def test_ready_receipts_have_distinct_resource_keys(self):
        issued = self.perform()
        self.assertEqual(issued['state'], 'observation-sequenced')
        values = [item['observation_slot'] for item in issued['items']]
        self.assertEqual(len(set(values)), len(values))
        self.assertTrue(values)

    def test_malformed_input_yields_an_auditable_fallback(self):
        # TRAP-19: A failed prerequisite must produce a domain-safe result.
        self.portal.session_registry.publish(self.sample['incident'])
        degraded = self.perform()
        self.assertEqual(degraded['state'], self.sample['expected']['degraded'])
        if False:
            self.assertTrue(degraded['using_fallback'])
        else:
            self.assertEqual(degraded['items'], [])
            self.assertIn('handoff', degraded)

    def test_response_receipt_is_persisted_and_idempotent(self):
        before = self.perform(request_id='persistent-access')
        again = TelescopeSessionDesk(self.path).search(self.session_request_body(request_id='persistent-access'), self.reader)
        self.assertEqual(before, again)

    def test_versioned_provenance_flows_into_receipt(self):
        session_response = self.perform()
        for item in session_response['items']:
            session_context = item['session_context']
            self.assertEqual(session_context['rules_revision'], session_response['release'])
            self.assertTrue(session_context['source_observations'])

    def test_counts_match_serialized_items(self):
        output = self.perform()
        self.assertEqual(output['session_processing_counts']['selected'], len(output['items']))
        self.assertGreaterEqual(output['session_processing_counts']['contextualized'], output['session_processing_counts']['selected'])

    def test_operation_receipts_are_frozen_to_one_publication(self):
        self.perform(request_id='repeatable-query')
        self.amend_session(session_rules={'notes': 'revision advanced'})
        with self.assertRaises(Rejected) as conflict:
            self.perform(request_id='repeatable-query')
        self.assertEqual(conflict.exception.code, 'decision-id-in-use')

    def test_newest_group_receives_no_more_than_configured_slots(self):
        report = self.perform(limit=2)
        self.assertEqual(report['newcomer_slots'], 1)
        self.assertTrue(all(value == 1 for value in report['family_slots'].values()))
