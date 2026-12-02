import copy

from tests.fixtures_local import CatalogCase, SAMPLE
from sky_calendar.contracts import Rejected, TelescopeSessionReader
from sky_calendar.portal import TelescopeSessionDesk


class BackfillCase(CatalogCase):
    """补位单测试的公共装置。"""

    def setUp(self):
        super().setUp()
        # 让原单能同时容纳两场 central-series，贴近「双筒场与原场同排」的真实回执。
        settings = dict(self.sample['initial']['settings'], max_family=2)
        self.portal.session_registry.publish({'base': 1, 'operation_id': 'allow-two-per-family',
                                              'settings': settings})
        self.club = TelescopeSessionReader('club-a', ('public',))
        self.other_club = TelescopeSessionReader('club-b', ('public',))

    def original(self, **changes):
        request = self.session_request_body(request_id='original-order', limit=3, **changes)
        return self.portal.search(request, self.club)

    def reschedule(self, previous, request_id='backfill-order', reader=None, **changes):
        request = self.session_request_body(request_id=request_id, previous=previous, **changes)
        return self.portal.search(request, self.club if reader is None else reader)

    def variant(self, new_id, family, start, caption):
        row = copy.deepcopy(self.first)
        row.update(id=new_id, telescope_session_group=family, session_caption=caption, starts_at=start,
                   registration_closes=self.request['at'] + 5400, telescope_session_live_until=1796121600)
        return row

    def shut_crater_leave_only_replacement(self, replacement_start=1796106600, extra=()):
        closed = next(item for item in self.sample['initial']['upsert'] if item['id'] == 'crater-night') | {
            'session_state': 'paused'}
        replacement = self.variant('crater-alt', 'crater-night', replacement_start, 'Moon Viewing · 月坑替场')
        base = self.portal.session_registry.current_session()
        self.portal.session_registry.publish({'base': base, 'operation_id': f'crater-closure-{base}',
                                              'upsert': [closed, replacement, *extra]})
        return replacement


class TestBackfillOrder(BackfillCase):
    """补位单：凭已发回执重新推荐场次。"""

    def test_receipt_is_required_and_belongs_to_the_same_team(self):
        self.original()
        with self.assertRaises(Rejected) as unknown:
            self.reschedule('never-issued')
        self.assertEqual(unknown.exception.code, 'unknown-receipt')

        with self.assertRaises(Rejected) as foreign:
            self.reschedule('original-order', request_id='stolen-by-other-club', reader=self.other_club)
        self.assertEqual(foreign.exception.code, 'receipt-not-owned')
        self.assertEqual(foreign.exception.status, 403)

    def test_sessions_that_start_together_never_share_one_order(self):
        self.original()
        self.shut_crater_leave_only_replacement()
        issued = self.reschedule('original-order')
        starts = [item['starts_at'] for item in issued['items']]
        self.assertEqual(len(starts), len(set(starts)))
        self.assertNotIn('crater-alt', {item['observation_slot'] for item in issued['items']})

    def test_keeping_binoculars_moves_the_theme_to_another_session(self):
        self.original()
        self.shut_crater_leave_only_replacement(
            extra=[self.variant('planet-room', 'planet-watch', 1796107800, 'Planet Watch · 行星观测')])
        issued = self.reschedule('original-order')
        slots = [item['observation_slot'] for item in issued['items']]
        self.assertIn('moon-hill-b', slots)
        self.assertIn('planet-room', slots)

        report = issued['backfill']
        self.assertEqual(report['original_request_id'], 'original-order')
        self.assertIn('moon-hill-b', report['retained'])
        entry = next(result for result in report['results'] if result['original_slot'] == 'crater-night')
        self.assertEqual(entry['status'], 'rescheduled')
        self.assertEqual(entry['entry_slot'], 'planet-room')

    def test_keeping_the_crater_session_moves_the_other_session(self):
        before = self.original()
        # 双筒场报名已截止，只剩月坑替场可保；另一场必须改排，且不能与替场同开场。
        binoc = next(item for item in self.sample['initial']['upsert'] if item['id'] == 'moon-hill-b') | {
            'registration_closes': self.request['at'] - 1}
        self.portal.session_registry.publish({'base': 2, 'operation_id': 'binoc-closes', 'upsert': [binoc]})
        self.shut_crater_leave_only_replacement(
            replacement_start=1796106600,
            extra=[self.variant('moon-late', 'central-series', 1796107800, 'Moon Viewing · 晚场双筒')])

        issued = self.reschedule('original-order')
        picked = {item['observation_slot'] for item in issued['items']}
        self.assertIn('crater-alt', picked)
        self.assertIn('moon-late', picked)
        starts = [item['starts_at'] for item in issued['items']]
        self.assertEqual(len(starts), len(set(starts)))

        entry = next(result for result in issued['backfill']['results']
                     if result['original_slot'] == 'crater-night')
        self.assertEqual((entry['status'], entry['entry_slot']), ('rescheduled', 'crater-alt'))
        moved = next(result for result in issued['backfill']['results']
                     if result['original_slot'] == 'moon-hill-b')
        self.assertEqual((moved['status'], moved['entry_slot']), ('rescheduled', 'moon-late'))

    def test_a_still_bookable_original_beats_a_colliding_replacement(self):
        self.original()
        self.shut_crater_leave_only_replacement()
        issued = self.reschedule('original-order')
        picked = {item['observation_slot'] for item in issued['items']}
        # 双筒场仍可报名：保留原场，而不是把它的开场时间让给月坑替场。
        self.assertIn('moon-hill-b', picked)
        self.assertNotIn('crater-alt', picked)

    def test_every_original_session_has_its_own_reschedule_result(self):
        before = self.original()
        self.shut_crater_leave_only_replacement()
        issued = self.reschedule('original-order')
        report = issued['backfill']
        originals = [item['observation_slot'] for item in before['items']]
        self.assertEqual([result['original_slot'] for result in report['results']], originals)
        self.assertEqual(len(report['results']), len(originals))

        outcomes = {result['status'] for result in report['results']}
        self.assertTrue(outcomes <= {'retained', 'rescheduled', 'unfilled'})
        for result in report['results']:
            self.assertIn(result['original_slot'],
                          report['retained'] + report['rescheduled'] + report['unfilled'])

    def test_retry_after_catalog_update_reuses_the_same_backfill_order(self):
        self.original()
        self.shut_crater_leave_only_replacement()
        first = self.reschedule('original-order')

        self.portal.session_registry.publish({'base': 3, 'operation_id': 'catalog-moves',
                                              'settings': {'review_note': 'later catalogue update'}})
        again = self.reschedule('original-order')
        self.assertEqual(first, again)
        self.assertEqual(again['release'], first['release'])

    def test_a_retry_is_still_one_order_not_a_second_one(self):
        self.original()
        self.shut_crater_leave_only_replacement()
        first = self.reschedule('original-order')
        self.reschedule('original-order')
        self.assertEqual(self.portal.session_registry.current_session(), 3)
        self.assertEqual(first['release'], 3)

    def test_reordered_receipt_key_is_also_accepted(self):
        before = self.original()
        self.shut_crater_leave_only_replacement()
        by_receipt = self.reschedule(before['receipt'], request_id='by-receipt')
        by_request = self.reschedule('original-order', request_id='by-request')
        self.assertEqual(by_receipt['backfill']['results'], by_request['backfill']['results'])

    def test_retrying_a_reschedule_under_another_team_is_refused(self):
        self.original()
        self.shut_crater_leave_only_replacement()
        request = self.session_request_body(request_id='shared-token', previous='original-order')
        self.portal.search(request, self.club)
        with self.assertRaises(Rejected) as reused:
            self.portal.search(request, self.other_club)
        self.assertEqual(reused.exception.code, 'receipt-not-owned')


class TestBackfillOrderShapes(BackfillCase):
    """补位单在极端形状下的表现。"""

    def test_empty_original_receipt_yields_an_empty_backfill(self):
        self.portal.session_registry.publish(dict(self.sample['incident'], base=2,
                                                  operation_id='incident-before-original'))
        empty = self.portal.search(self.session_request_body(request_id='blank-order'), self.club)
        self.assertEqual(empty['items'], [])

        issued = self.reschedule('blank-order')
        self.assertEqual(issued['state'], 'check-cloud-cover')
        self.assertEqual(issued['items'], [])
        self.assertEqual(issued['backfill']['results'], [])

    def test_order_capacity_is_named_when_limit_cannot_hold_every_original(self):
        before = self.original()
        issued = self.reschedule('original-order', limit=1)
        self.assertEqual(len(issued['items']), 1)
        statuses = {result['original_slot']: (result['status'], result['reason'])
                    for result in issued['backfill']['results']}
        self.assertEqual(len(statuses), len(before['items']))
        self.assertIn(('unfilled', 'order-capacity'), statuses.values())

    def test_items_carry_their_own_reschedule_marker(self):
        self.original()
        self.shut_crater_leave_only_replacement()
        issued = self.reschedule('original-order')
        markers = {item['observation_slot']: (item['original_slot'], item['backfill_status'])
                   for item in issued['items']}
        for result in issued['backfill']['results']:
            if result['entry_slot'] is not None:
                self.assertEqual(markers[result['entry_slot']],
                                 (result['original_slot'], result['status']))
