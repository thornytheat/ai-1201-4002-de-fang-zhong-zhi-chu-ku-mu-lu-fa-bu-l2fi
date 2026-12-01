from dataclasses import dataclass
from ..domain import InputError, integer, string_set
from .contracts import Instruction, identifier, integral


@dataclass(frozen=True)
class SeedPassport:
    origin: str
    lot: str
    tests_until: int
    grams: int
    license: str

    @classmethod
    def register(cls, record):
        arrival = identifier(record, 'origin')
        lot = identifier(record, 'lot')
        expires = integral(record, 'viability_until', 0, largest=2**52)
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
    for hit in selection.approved_lots:
        try:
            passport = SeedPassport.register(hit.record)
        except InputError:
            invalid += 1
            continue
        if passport.tests_until <= query.at or passport.grams < grams:
            invalid += 1
            continue
        if exports and passport.license not in exports:
            invalid += 1
            continue
        result.append({'id':hit.record.key, 'lot':passport.lot,'origin':passport.origin,
                       'grams':grams, 'approval':passport.license,'test_valid_before':passport.tests_until,
                       'passage':hit.passport_basis.get('quote','')})
    if not result:
        return Instruction.manual('refer-to-seed-bank', expired_or_incomplete=invalid)
    return Instruction('prepare-nursery-manifest', tuple(result), ('confirm-packet-weight',),
                       details={'alternatives':len(result),'requested_grams':grams})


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
