from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from seedpass.domain import AccessionPassport, GrowerIdentity, NurseryRevision, DispatchView
from seedpass.engine import SeedDesk
from seedpass.dispatch_forecast import (
    dispatch_verdict,
    near_expiry_settings,
    arrival_of,
    certificate_expiry,
)
from seedpass.grower_scope.service import filter_records
from seedpass.grower_scope.contracts import HoldIndex, Restriction
from seedpass.lot_confidence.service import rank
from tests.runtime_data import CaseData


AT = 12000


def passport(key, **overrides):
    base = {
        'origin': 'East conservation plot',
        'lot': key,
        'viability_until': 20000,
        'grams': 300,
        'distribution': 'local-grower',
        'baseline': 1.0,
        'shipping_seconds': 0,
    }
    base.update(overrides)
    return AccessionPassport(
        key=key, label=f'Passport {key}', group='grain', begin=9600, until=30000,
        updated=9950, text='millet spring dispatchable seed lot', tags=(),
        roles=frozenset(), propagation_data=base,
    )


def plan(**overrides):
    base = {
        'zone': '',
        'destination': '',
        'grams': 50,
        'preferred_window': [AT, AT + 3000],
        'window': [AT, AT + 3000],
    }
    base.update(overrides)
    return base


class TestForecastRules(CaseData):
    def test_certificate_expired_by_arrival_is_rejected(self):
        # Expires before the estimated arrival even though transit is positive.
        lot = passport('late', viability_until=AT + 100, shipping_seconds=200)
        reason, forecast = dispatch_verdict(plan(), lot.propagation_data, AT)
        self.assertEqual(reason, 'certificate-expired-on-arrival')
        self.assertFalse(forecast.dispatchable)
        self.assertEqual(forecast.arrival, AT + 200)
        self.assertLess(forecast.certificate_margin, 0)

    def test_certificate_valid_at_issue_but_expired_at_arrival_is_rejected(self):
        # Still valid now (AT), but not after the haul.
        lot = passport('borderline', viability_until=AT + 50, shipping_seconds=500)
        reason, _ = dispatch_verdict(plan(), lot.propagation_data, AT)
        self.assertEqual(reason, 'certificate-expired-on-arrival')

    def test_missing_certificate_is_rejected(self):
        lot = passport('nocert')
        data = dict(lot.propagation_data)
        del data['viability_until']
        reason, forecast = dispatch_verdict(plan(), data, AT)
        self.assertEqual(reason, 'missing-viability-certificate')
        self.assertIsNone(forecast.certificate_until)
        self.assertIsNone(certificate_expiry(data))

    def test_incomplete_transport_passport_is_rejected(self):
        lot = passport('nodoc', distribution='')
        reason, forecast = dispatch_verdict(plan(), lot.propagation_data, AT)
        self.assertEqual(reason, 'incomplete-transport-passport')
        self.assertFalse(forecast.document_ready)

    def test_near_expiry_lot_is_flagged_but_kept(self):
        lot = passport('freshish', viability_until=AT + 200, shipping_seconds=0)
        reason, forecast = dispatch_verdict(plan(), lot.propagation_data, AT, near_expiry_seconds=500)
        self.assertEqual(reason, '')
        self.assertTrue(forecast.near_expiry)
        self.assertTrue(forecast.dispatchable)

    def test_regular_lot_is_not_flagged_near_expiry(self):
        lot = passport('regular', viability_until=AT + 5000)
        reason, forecast = dispatch_verdict(plan(), lot.propagation_data, AT, near_expiry_seconds=500)
        self.assertEqual(reason, '')
        self.assertFalse(forecast.near_expiry)

    def test_arrival_uses_departure_plus_transit(self):
        lot = passport('haul', shipping_seconds=900)
        self.assertEqual(arrival_of(plan(), lot.propagation_data, AT), AT + 900)

    def test_near_expiry_settings_validated(self):
        horizon, cap = near_expiry_settings({'near_expiry_seconds': 120, 'near_expiry_cap': 2})
        self.assertEqual((horizon, cap), (120, 2))
        horizon, cap = near_expiry_settings({})
        self.assertGreaterEqual(horizon, 0)
        self.assertGreaterEqual(cap, 0)


class TestHardGate(CaseData):
    def _frame_with(self, records, ranking=None, holds=()):
        data = deepcopy(self.frame.data)
        data['records'] = [
            {
                'id': r.key, 'label': r.label, 'group': r.group, 'text': r.text,
                'tags': list(r.tags), 'roles': list(r.roles), 'begin': r.begin,
                'until': r.until, 'updated': r.updated, 'meta': r.propagation_data,
            }
            for r in records
        ]
        data['holds'] = list(holds)
        data['config'] = dict(data.get('config', {}))
        data['config']['ranking'] = ranking or {}
        return DispatchView(
            NurseryRevision(self.frame.manifest_revision.cursor,
                            self.frame.manifest_revision.generation,
                            self.frame.manifest_revision.digest),
            data,
        )

    def test_expired_on_arrival_never_consumes_candidate_slot(self):
        compliant = passport('ok-1', viability_until=30000)
        expired = passport('dead-1', viability_until=AT + 10, shipping_seconds=500)
        frame = self._frame_with([compliant, expired])
        source = replace(self.source, records=(compliant, expired))
        query = replace(self.query, at=AT, propagation_plan=plan())
        admitted, denials = filter_records(query, source, frame)
        self.assertEqual([r.key for r in admitted], ['ok-1'])
        self.assertEqual(denials.get('certificate-expired-on-arrival'), 1)

    def test_no_compliant_lot_does_not_fabricate_candidate(self):
        expired = passport('dead-2', viability_until=AT + 10, shipping_seconds=500)
        no_cert = passport('no-2')
        del no_cert.propagation_data['viability_until']
        frame = self._frame_with([expired, no_cert])
        source = replace(self.source, records=(expired, no_cert))
        query = replace(self.query, at=AT, propagation_plan=plan())
        admitted, denials = filter_records(query, source, frame)
        self.assertEqual(admitted, ())
        self.assertEqual(denials.get('certificate-expired-on-arrival'), 1)
        self.assertEqual(denials.get('missing-viability-certificate'), 1)

    def test_origin_shipment_hold_blocks_matching_lot(self):
        lot = passport('orig-hold', origin='Quarry county')
        hold = {'id': '*', 'begin': AT - 10, 'until': AT + 1000,
                'origins': ['Quarry county'], 'reason': 'origin shipment hold'}
        frame = self._frame_with([lot], holds=[hold])
        source = replace(self.source, records=(lot,))
        query = replace(self.query, at=AT, propagation_plan=plan())
        admitted, denials = filter_records(query, source, frame)
        self.assertEqual(admitted, ())
        self.assertEqual(denials.get('active-withdrawal'), 1)

    def test_origin_hold_does_not_touch_other_origins(self):
        lot = passport('orig-ok', origin='Safe county')
        hold = {'id': '*', 'begin': AT - 10, 'until': AT + 1000,
                'origins': ['Quarry county'], 'reason': 'origin shipment hold'}
        frame = self._frame_with([lot], holds=[hold])
        source = replace(self.source, records=(lot,))
        query = replace(self.query, at=AT, propagation_plan=plan())
        admitted, _ = filter_records(query, source, frame)
        self.assertEqual([r.key for r in admitted], ['orig-ok'])

    def test_destination_hold_engages_only_when_destination_named(self):
        lot = passport('dest-lot')
        hold = {'id': '*', 'begin': AT - 10, 'until': AT + 1000,
                'destinations': ['Riverside'], 'reason': 'destination closed'}
        index = HoldIndex.parse([hold])
        restriction = index.all_records[0]
        named = replace(self.query, at=AT, propagation_plan=plan(destination='Riverside'))
        blank = replace(self.query, at=AT, propagation_plan=plan(destination=''))
        self.assertTrue(restriction.applies(lot, named))
        self.assertFalse(restriction.applies(lot, blank))

    def test_zone_destination_hold_blocks_dispatch(self):
        lot = passport('zone-lot')
        hold = {'id': '*', 'begin': AT - 10, 'until': AT + 1000,
                'zones': ['north-片区'], 'reason': '片区停发'}
        frame = self._frame_with([lot], holds=[hold])
        source = replace(self.source, records=(lot,))
        query = replace(self.query, at=AT, propagation_plan=plan(zone='north-片区'))
        admitted, denials = filter_records(query, source, frame)
        self.assertEqual(admitted, ())
        self.assertEqual(denials.get('active-withdrawal'), 1)


class TestNearExpiryRetention(CaseData):
    def _ranked(self, records, limit, ranking):
        frame = self._frame(records, ranking)
        source = replace(self.source, records=tuple(records))
        query = replace(self.query, at=AT, limit=limit, propagation_plan=plan())
        # Bypass retrieval text matching by feeding the admitted records directly.
        admitted, _ = filter_records(query, source, frame)
        from seedpass.passport_passages.service import retrieve
        offers = retrieve(query, source, admitted, frame)
        return rank(query, offers, source, frame)

    def _frame(self, records, ranking):
        data = deepcopy(self.frame.data)
        data['records'] = [
            {
                'id': r.key, 'label': r.label, 'group': r.group, 'text': r.text,
                'tags': list(r.tags), 'roles': list(r.roles), 'begin': r.begin,
                'until': r.until, 'updated': r.updated, 'meta': r.propagation_data,
            }
            for r in records
        ]
        data['config'] = dict(data.get('config', {}))
        data['config']['ranking'] = ranking
        return DispatchView(
            NurseryRevision(self.frame.manifest_revision.cursor,
                            self.frame.manifest_revision.generation,
                            self.frame.manifest_revision.digest),
            data,
        )

    def test_near_expiry_backups_cannot_crowd_out_regular_lots(self):
        # Two on-schedule lots and two near-expiry lots; cap allows one backup.
        regular = [passport(f'reg-{i}', viability_until=AT + 8000, baseline=2.0) for i in range(2)]
        expiring = [passport(f'exp-{i}', viability_until=AT + 100, baseline=5.0) for i in range(2)]
        ranking = {'near_expiry_seconds': 500, 'near_expiry_cap': 1}
        choice = self._ranked(regular + expiring, limit=3, ranking=ranking)
        keys = [item.record.key for item in choice.approved_lots]
        self.assertIn('reg-0', keys)
        self.assertIn('reg-1', keys)
        # Only one of the two (higher-scoring) near-expiry backups is retained.
        self.assertEqual(len([k for k in keys if k.startswith('exp-')]), 1)
        self.assertEqual(choice.lot_summary['exclusions']['near-expiry-capped'], 1)

    def test_zero_cap_drops_all_near_expiry_when_regular_lots_fill_quota(self):
        regular = [passport(f'reg-{i}', viability_until=AT + 8000, baseline=2.0) for i in range(3)]
        expiring = passport('exp-x', viability_until=AT + 100, baseline=6.0)
        ranking = {'near_expiry_seconds': 500, 'near_expiry_cap': 0}
        choice = self._ranked(regular + [expiring], limit=3, ranking=ranking)
        keys = [item.record.key for item in choice.approved_lots]
        self.assertNotIn('exp-x', keys)
        self.assertEqual(len(keys), 3)

    def test_near_expiry_lot_still_used_when_no_regular_alternative(self):
        expiring = passport('only-option', viability_until=AT + 100, baseline=1.0)
        ranking = {'near_expiry_seconds': 500, 'near_expiry_cap': 1}
        choice = self._ranked([expiring], limit=3, ranking=ranking)
        keys = [item.record.key for item in choice.approved_lots]
        self.assertEqual(keys, ['only-option'])


def _record(key, viability=20000, origin='East plot', dist='local-grower',
            roles=('grower',), transit=0, grams=300):
    meta = {'origin': origin, 'lot': key, 'grams': grams, 'distribution': dist,
            'baseline': 1.0, 'shipping_seconds': transit,
            'permitted_use': ['spring-nursery']}
    if viability is not None:
        meta['viability_until'] = viability
    return {'id': key, 'label': key, 'group': 'grain',
            'text': 'millet spring dispatchable seed lot', 'tags': [], 'roles': list(roles),
            'begin': 9600, 'until': 30000, 'updated': 9950, 'meta': meta}


class TestDispatchWorkflow(CaseData):
    def _desk(self, records, holds=(), config=None):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        desk = SeedDesk(Path(directory.name) / 'work.sqlite', lambda: AT)
        patch = {'records': records, 'config': config or {}, 'holds': list(holds)}
        desk.publish({'expected_cursor': 0, 'effective': 9600, 'patch': patch})
        return desk

    def _request(self, destination='Riverside', zone=''):
        return {'text': 'millet spring',
                'context': {'window': [AT, AT + 3000], 'purpose': 'spring-nursery',
                            'grams': 50, 'accept_licenses': ['local-grower'],
                            'destination': destination, 'zone': zone},
                'limit': 4}

    def test_compliant_match_prevents_manual_review_despite_junk_candidates(self):
        records = [_record(f'dead-{i}', viability=11000, transit=500) for i in range(8)]
        records += [_record(f'nocert-{i}', viability=None) for i in range(3)]
        records.append(_record('good-1', viability=30000))
        desk = self._desk(records)
        actor = GrowerIdentity('desk', frozenset({'grower'}), True)
        outcome = desk.decide(self._request(), actor)
        self.assertEqual(outcome['status'], 'prepare-nursery-manifest')
        self.assertEqual([item['id'] for item in outcome['items']], ['good-1'])
        self.assertEqual(outcome['exclusions']['certificate-expired-on-arrival'], 8)
        self.assertEqual(outcome['exclusions']['missing-viability-certificate'], 3)

    def test_all_expired_or_uncertified_falls_back_to_manual(self):
        records = [_record('dead-a', viability=11000, transit=500),
                   _record('nocert-a', viability=None)]
        desk = self._desk(records)
        actor = GrowerIdentity('desk', frozenset({'grower'}), True)
        outcome = desk.decide(self._request(), actor)
        self.assertEqual(outcome['status'], 'manual-review')
        self.assertEqual(outcome['items'], [])

    def test_destination_hold_blocks_otherwise_compliant_dispatch(self):
        records = [_record('good-2', viability=30000)]
        hold = {'id': '*', 'begin': 11000, 'until': 14000,
                'destinations': ['Riverside'], 'reason': 'destination closed'}
        desk = self._desk(records, holds=[hold])
        actor = GrowerIdentity('desk', frozenset({'grower'}), True)
        blocked = desk.decide(self._request(destination='Riverside'), actor)
        self.assertEqual(blocked['status'], 'manual-review')
        # Removing the destination from the loan order lifts the destination hold.
        allowed = desk.decide(self._request(destination=''), actor)
        self.assertEqual(allowed['status'], 'prepare-nursery-manifest')

    def test_origin_hold_blocks_cross_county_loan_manifest(self):
        records = [_record('quarry-lot', viability=30000, origin='Quarry county')]
        hold = {'id': '*', 'begin': 11000, 'until': 14000,
                'origins': ['Quarry county'], 'reason': 'origin shipment hold'}
        desk = self._desk(records, holds=[hold])
        actor = GrowerIdentity('desk', frozenset({'grower'}), True)
        outcome = desk.decide(self._request(destination='Other county'), actor)
        self.assertEqual(outcome['status'], 'manual-review')
        self.assertEqual(outcome['exclusions'].get('active-withdrawal'), 1)

    def test_issued_manifest_carries_arrival_and_certificate_fields(self):
        records = [_record('good-3', viability=30000, transit=600)]
        desk = self._desk(records)
        actor = GrowerIdentity('desk', frozenset({'grower'}), True)
        outcome = desk.decide(self._request(destination=''), actor)
        self.assertEqual(outcome['status'], 'prepare-nursery-manifest')
        item = outcome['items'][0]
        self.assertEqual(item['estimated_arrival'], AT + 600)
        self.assertEqual(item['test_valid_before'], 30000)
