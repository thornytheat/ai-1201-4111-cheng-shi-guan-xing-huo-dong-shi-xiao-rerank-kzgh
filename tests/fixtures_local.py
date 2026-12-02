from tempfile import TemporaryDirectory
import json
from pathlib import Path
from unittest import TestCase

from sky_calendar.contracts import TelescopeSessionReader, NightObservingNeed
from sky_calendar.portal import TelescopeSessionDesk
from sky_calendar.celestial_terms.service import parse_session_query

SAMPLE = Path(__file__).resolve().parents[1] / 'sample_data' / 'field_catalog.json'


class CatalogCase(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'catalog.state'
        self.portal = TelescopeSessionDesk(self.path)
        self.sample = json.loads(SAMPLE.read_text(encoding='utf-8'))
        self.request = self.sample['request']
        self.session_as_of = self.request['at']
        self.reader = TelescopeSessionReader('default-reader', ('public',))
        self.portal.seed(SAMPLE)
        self.session_edition = self.portal.session_registry.session_snapshot()
        self.first = self.sample['initial']['upsert'][0]

    def session_request_body(self, **session_changes):
        original = dict(self.request)
        for external, internal in (('query', 'session_query_value'), ('at', 'session_as_of'), ('revision', 'session_edition_id')):
            if internal in session_changes:
                session_changes[external] = session_changes.pop(internal)
        if 'options' in session_changes:
            session_changes['options'] = original['options'] | session_changes['options']
        return original | session_changes

    def parse_session_query(self, **session_changes):
        return parse_session_query(NightObservingNeed.from_body(self.session_request_body(**session_changes), self.reader), self.session_edition.session_rules)

    def perform(self, **session_changes):
        return self.portal.search(self.session_request_body(**session_changes), self.reader)

    def amend_session(self, session_edition_id=1, **session_changes):
        if 'session_rules' in session_changes:
            session_changes['settings'] = session_changes.pop('session_rules')
        return self.portal.session_registry.publish({'base': session_edition_id, 'operation_id': f'change-{session_edition_id}'} | session_changes)

    def session_record(self, session_position=0):
        key = self.sample['initial']['upsert'][session_position]['id']
        return next(telescope_session for telescope_session in self.session_edition.telescope_session_records if telescope_session['id'] == key)
