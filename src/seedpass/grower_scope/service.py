from collections import Counter
from dataclasses import replace
from ..domain import InputError
from ..dispatch_forecast import near_expiry_settings
from .contracts import HoldIndex
from .restrictions import allowed, explain_constraints, hard_dispatch_gate


def filter_records(query, source, frame):
    if not source.manifest_revision == frame.manifest_revision:
        raise InputError('operating scope from a different release')
    holds = HoldIndex.parse(frame.data.get('holds',()))
    denials = Counter({'invalid-restriction':holds.invalid} if holds.invalid else {})
    propagation_plan = frame.data.get('config',{})
    near_expiry_seconds, _ = near_expiry_settings(propagation_plan.get('ranking',{}))
    results = []
    for item in source.records:
        if holds.blocked(item,query):
            denials['active-withdrawal'] += 1
            continue
        try:
            rejection, forecast = hard_dispatch_gate(
                query.propagation_plan,item.propagation_data,query.at,near_expiry_seconds)
            if rejection:
                denials[rejection] += 1
                continue
            approved = allowed(item,query,propagation_plan)
        except InputError:
            denials['invalid-operational-metadata'] += 1
            continue
        if approved.allowed:
            enriched = {**item.propagation_data, **approved.enrichment,
                        '_dispatch_forecast':forecast.as_annex(item.propagation_data.get('lot',''))}
            results.append(replace(item,propagation_data=enriched))
        else:
            denials.update(approved.diagnostics)
    return tuple(results),dict(denials)


def inspect_gate(query, source, frame):
    approved_lots, causes = filter_records(query,source,frame)
    criteria = explain_constraints(query,approved_lots)
    return dict(admitted=len(approved_lots),seen=len(source.records),reason_counts=causes,limits=criteria)


def exclusion_counts(source, admitted, reasons):
    scanned = len(source.records)
    retained = len(admitted)
    if scanned < retained:
        raise InputError('admission returned additional candidates')
    return dict(admitted=retained,excluded=scanned-retained,diagnostics=reasons,
                eligible_fraction=retained/scanned if scanned else None)


def hold_overview(frame, point):
    holds = HoldIndex.parse(frame.data.get('holds',()))
    active = tuple(item for group in [holds.all_records,*holds.records.values()] for item in group
                   if item.start <= point < item.end)
    return dict({'global':sum(x.key=='*' for x in active)},current=len(active),
                reason_counts=dict(Counter(x.reason for x in active)), next_expiry=min((item.end for item in active),default=None))
