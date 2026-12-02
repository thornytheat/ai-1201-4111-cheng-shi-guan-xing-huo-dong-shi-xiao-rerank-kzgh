from tests.fixtures_local import CatalogCase
from sky_calendar.contracts import Rejected
from sky_calendar.portal import TelescopeSessionDesk


class TestReleaseLedger(CatalogCase):

    def test_publications_advance_and_retry_is_idempotent(self):
        options = {'settings': {'review_note': 'verified by steward'}}
        once = self.amend_session(**options)
        repeated = self.amend_session(**options)
        self.assertEqual(once, repeated)
        self.assertEqual(self.portal.session_registry.current_session(), 2)

    def test_operation_key_cannot_describe_two_amendments(self):
        self.amend_session(session_rules={'review_note': 'first'})
        with self.assertRaisesRegex(Rejected, r'[Oo]peration|identifier|token'):
            self.amend_session(session_rules={'review_note': 'changed'})

    def test_release_restores_previous_postings(self):
        # TRAP-54: A historical edition must pair records with its own index.
        key = self.first['id']
        cue = 'backdated-phrase'
        self.amend_session(upsert=[self.first | {'telescope_session_terms': [cue]}])
        self.assertIn(key, self.portal.session_registry.session_snapshot().postings[cue])
        self.assertNotIn(cue, self.portal.session_registry.session_snapshot(1).postings)
        restore = self.portal.session_registry.rollback({'base': 2, 'to': 1, 'operation_id': 'restore-postings'})
        self.assertEqual(restore['revision'], 3)
        self.assertNotIn(cue, self.portal.session_registry.session_snapshot().postings)

    def test_permanent_withdrawal_survives_rollback(self):
        key = self.first['id']
        self.amend_session(ban=[key])
        self.portal.session_registry.rollback({'base': 2, 'to': 1, 'operation_id': 'restore-others'})
        self.assertNotIn(key, {telescope_session['id'] for telescope_session in self.portal.session_registry.session_snapshot().telescope_session_records})
        self.assertNotIn(key, {telescope_session['id'] for telescope_session in self.portal.session_registry.session_snapshot(1).telescope_session_records})

    def test_two_writers_cannot_both_advance_same_base(self):
        from concurrent.futures import ThreadPoolExecutor

        def write(name):
            try:
                return self.amend_session(operation_id=name, session_rules={'revision_writer': name})['revision']
            except Rejected as error:
                return error.code

        with ThreadPoolExecutor(max_workers=2) as pool:
            session_observed = set(pool.map(write, ('publisher-a', 'publisher-b')))
        self.assertEqual(session_observed, {2, 'stale-base'})

    def test_new_process_recovers_same_release_data(self):
        self.amend_session(session_rules={'verified': True})
        session_window = TelescopeSessionDesk(self.path).session_registry.session_snapshot()
        self.assertEqual(session_window.session_edition_id, 2)
        self.assertIs(session_window.session_rules['verified'], True)

    def test_bad_amendment_rolls_back_atomically(self):
        item = self.first | {'telescope_session_terms': ['removed marker']}
        with self.assertRaises(Rejected):
            self.amend_session(upsert=[item], session_rules={'night_observing_need_aliases': {'part 420': 'no-model'}})
        self.assertEqual(self.portal.session_registry.current_session(), 1)
        self.assertNotIn('removed', self.portal.session_registry.session_snapshot().postings)
