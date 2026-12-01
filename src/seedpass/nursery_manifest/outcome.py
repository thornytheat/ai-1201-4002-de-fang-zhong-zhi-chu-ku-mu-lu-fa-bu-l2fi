from dataclasses import dataclass
from ..domain import InputError, integer, string_set
from ..dispatch_forecast import arrival_of, certificate_expiry
from .contracts import Instruction, identifier, integral


@dataclass(frozen=True)
class SeedPassport:
    origin: str
    lot: str
    tests_until: int | None
    grams: int
    license: str

    @classmethod
    def register(cls, record):
        arrival = identifier(record, 'origin')
        lot = identifier(record, 'lot')
        expires = certificate_expiry(record.propagation_data)
        reserve = integral(record, 'grams', 0)
        license = identifier(record, 'distribution')
        if not (lot and arrival and license):
            raise InputError('incomplete distribution passport')
        return cls(arrival, lot, expires, reserve, license)


def issue(query, selection):
    grams = integer(query.propagation_plan.get('grams', 25), 'grams requested', 1, 10000)
    exports = string_set(query.propagation_plan.get('accept_licenses', []), 'acceptable distribution forms')
    result = []
    invalid = 0
    expired_on_arrival = 0
    for hit in selection.approved_lots:
        try:
            passport = SeedPassport.register(hit.record)
        except InputError:
            invalid += 1
            continue
        if passport.tests_until is None:
            invalid += 1
            continue
        arrival = arrival_of(query.propagation_plan, hit.record.propagation_data, query.at)
        # The certificate must still be valid at the estimated arrival, not just at issue time.
        if passport.tests_until <= arrival:
            expired_on_arrival += 1
            continue
        if passport.grams < grams:
            invalid += 1
            continue
        if exports and passport.license not in exports:
            invalid += 1
            continue
        result.append({'id':hit.record.key, 'lot':passport.lot,'origin':passport.origin,
                       'grams':grams, 'approval':passport.license,'test_valid_before':passport.tests_until,
                       'estimated_arrival':arrival,
                       'passage':hit.passport_basis.get('quote','')})
    if not result:
        return Instruction.manual('refer-to-seed-bank', expired_or_incomplete=invalid,
                                  expired_on_arrival=expired_on_arrival)
    return Instruction('prepare-nursery-manifest', tuple(result), ('confirm-packet-weight',),
                       details={'alternatives':len(result),'requested_grams':grams,
                                'rejected_expired_on_arrival':expired_on_arrival})


def checks_for(instruction):
    queues = {}
    accepted = set()
    expires = []
    for packet in instruction.items:
        pair = (packet['origin'], packet['lot'])
        if pair in accepted:
            continue
        accepted.add(pair)
        queues.setdefault(packet['approval'],[]).append(packet['lot'])
        expires.append(packet['test_valid_before'])
    return {'groups_by_approval':queues, 'first_viability_deadline':min(expires,default=None),
            'unique_lots':len(accepted)}




def ops_check(brief, items):
    region = brief.get('destination','')
    pickup = brief.get('window',[0,0])
    handover = []
    for pack in items:
        expiry = pack['test_valid_before']
        until = min(expiry,pickup[1]) if pickup[1] else expiry
        earliest = pickup[0]
        handover.append({'batch':pack['lot'],'available_window':[earliest,max(earliest,until)],
                         'labelling':pack['origin'],'mass_g':pack['grams'],
                         'transport_license':pack['approval']})
    return {'nursery_destination':region,'handover_windows':handover,'manifest_grams':sum(x['mass_g'] for x in handover)}
