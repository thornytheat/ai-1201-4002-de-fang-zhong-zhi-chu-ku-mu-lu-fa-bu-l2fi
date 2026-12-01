from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from seedpass.domain import GrowerIdentity, DispatchView, NurseryRevision, canonical
from seedpass.engine import SeedDesk, fixture_at, sample_actor
from seedpass.sowing_window.service import prepare
from seedpass.accession_editions.service import resolve
from seedpass.passport_passages.service import retrieve
from seedpass.grower_scope.service import filter_records
from seedpass.lot_confidence.service import rank


class CaseData(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture = Path(__file__).resolve().parents[1] / 'sample_data' / 'accession_passports.json'
        cls.demo = fixture_at(fixture)

    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.path = Path(scratch.name) / 'ops.sqlite'
        self.desk = SeedDesk(self.path, lambda:self.demo['clock'])
        self.desk.seed(self.demo)
        self.actor = sample_actor(self.demo)
        self.request = deepcopy(self.demo['request'])
        self.frame, _ = self.desk.store.frame(self.demo['clock'])
        self.query = prepare(self.request,self.actor,self.frame,self.demo['clock'])
        self.source = resolve(self.frame,self.query)
        self.admitted, self.denials = filter_records(self.query,self.source,self.frame)
        self.offers = retrieve(self.query,self.source,self.admitted,self.frame)
        self.choice = rank(self.query,self.offers,self.source,self.frame)

    def with_state(self, **settings):
        original = self.frame
        state = deepcopy(original.data)
        state.update(settings)
        return DispatchView(NurseryRevision(original.manifest_revision.cursor,original.manifest_revision.generation,original.manifest_revision.digest),state)

    def public_json(self, value):
        return canonical(value)
