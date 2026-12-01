from collections import defaultdict
from dataclasses import dataclass
from typing import NamedTuple
from ..domain import InputError, integer, object_value, string_set, wording


class Admission(NamedTuple):
    key: str
    diagnostics: tuple[str, ...]
    enrichment: dict | None

    @classmethod
    def deny(cls, key, *errors):
        return cls(key,errors,None)

    @classmethod
    def permit(cls, key, **completion):
        return cls(key,(),completion)

    @property
    def allowed(self):
        return self.enrichment is not None


@dataclass(frozen=True)
class Restriction:
    key: str
    zones: frozenset
    origins: frozenset
    destinations: frozenset
    start: int
    end: int
    reason: str

    @classmethod
    def from_row(cls, restriction):
        data = object_value(restriction,'conditional block')
        chosen = wording(data.get('id',''),'hold target',80)
        if not chosen:
            raise InputError('target missing for restriction')
        span = tuple(integer(data.get(edge,0),edge) for edge in ('begin','until'))
        if span[1] <= span[0]:
            raise InputError('open close endpoints must be increasing')
        restricted_zones = string_set(data.get('zones',[]),'restriction region')
        stopped_origins = string_set(data.get('origins',[]),'origin shipment hold')
        stopped_destinations = string_set(data.get('destinations',[]),'destination shipment hold')
        note = wording(data.get('reason','unavailable'),'restriction justification',120)
        return cls(chosen,restricted_zones,stopped_origins,stopped_destinations,*span,note)

    def applies(self, asset, inquiry):
        if self.key not in ('*',asset.key) or not self.start<=inquiry.at<self.end:
            return False
        plan = inquiry.propagation_plan
        location = plan.get('zone','')
        if self.zones and location not in self.zones:
            return False
        origin = wording(asset.propagation_data.get('origin',''),'lot origin',120)
        if self.origins and origin not in self.origins:
            return False
        # Destination/收货地 holds only engage when the loan order names a destination.
        destination = wording(plan.get('destination', location),'delivery destination',96)
        if self.destinations and (not destination or destination not in self.destinations):
            return False
        return True


class HoldIndex:
    def __init__(self, keyed, global_holds, rejected):
        self.records = keyed
        self.all_records = tuple(global_holds)
        self.invalid = rejected

    @classmethod
    def parse(cls, submitted):
        table = defaultdict(list)
        failed = 0
        for block in submitted:
            try:
                section = Restriction.from_row(block)
            except InputError:
                failed += 1
            else:
                table[section.key].append(section)
        all_reservations = table.pop('*',[])
        return cls(dict(table),all_reservations,failed)

    def blocked(self, asset, inquiry):
        check = self.all_records + tuple(self.records.get(asset.key,()))
        crossing = filter(lambda lock:lock.applies(asset,inquiry),check)
        return tuple(sorted({event.reason for event in crossing}))
