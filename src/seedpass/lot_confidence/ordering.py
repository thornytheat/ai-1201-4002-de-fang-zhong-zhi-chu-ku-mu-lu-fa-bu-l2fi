from dataclasses import replace
from ..domain import InputError, number
from ..dispatch_forecast import dispatch_verdict, near_expiry_settings
from .contracts import Selection, sigmoid


def read_features(record, config):
    propagation_data = record.propagation_data
    source = 'stable-baseline'
    raw = propagation_data.get('baseline', config.get('baseline', .4))
    if 'signal' in propagation_data and propagation_data.get('signal_compatible', True):
        raw = propagation_data['signal']
        source = f'schema-{propagation_data["signal_schema"]}'
    low = number(config.get('supported_min', -10), 'calibration lower')
    high = number(config.get('supported_max', 10), 'calibration upper', low)
    value = number(raw, 'observed signal')
    if not low <= value <= high:
        raise InputError('unseen signal range')
    pivot = number(config.get('pivot', 0), 'calibration intercept')
    temperature = number(config.get('temperature', 1), 'temperature', .001, 1000)
    return sigmoid((value-pivot)/temperature), source


def is_near_expiry(hit):
    forecast = hit.record.propagation_data.get('_dispatch_forecast')
    return bool(forecast and forecast.get('near_expiry'))


def reserve_near_expiry(scored, limit, cap):
    """Keep on-schedule lots first; retain only ``cap`` near-expiry backups.

    Near-expiry (临期) lots occupy the remaining quota after every on-schedule lot
    has been offered, so they can never crowd out a lot that ships on the original
    schedule.
    """
    regular = [option for option in scored if not is_near_expiry(option)]
    expiring = [option for option in scored if is_near_expiry(option)]
    picked_regular = regular[:limit]
    spare = max(0, limit - len(picked_regular))
    picked_expiring = expiring[:min(cap, spare)]
    dropped = len(expiring) - len(picked_expiring)
    chosen = sorted(picked_regular + picked_expiring,
                    key=lambda option: (-option.score, option.record.key))
    return chosen, dropped


def choose(query, offers, source, tune, config):
    floor = number(config.get('probability_floor', .15), 'probability floor', 0, 1)
    scored = []
    exclusions = {'out-of-domain':0,'below-confidence':0,'near-expiry-capped':0}
    for hit in offers:
        try:
            estimated, origin = read_features(hit.record, config)
        except InputError:
            exclusions['out-of-domain'] += 1
            continue
        if estimated < floor:
            exclusions['below-confidence'] += 1
            continue
        recall, recent = tune.values(hit, query)
        weight = .67*estimated + .23*recall/(1+recall) + .1*recent
        signals = hit.passport_basis | {'calibrated_probability':round(estimated, 6),'feature_source':origin}
        scored.append(replace(hit, score=weight, passport_basis=signals))
    if not scored:
        return Selection.absent('no-reliable-feature', exclusions=exclusions)
    _, near_expiry_cap = near_expiry_settings(config)
    ordering, dropped = reserve_near_expiry(scored, query.limit, near_expiry_cap)
    exclusions['near-expiry-capped'] = dropped
    return Selection(tuple(ordering), {'exclusions':exclusions})


def decision_metrics(query, selected, tuning):
    sources = {}
    confidence = []
    for item in selected.approved_lots:
        origin = item.passport_basis['feature_source']
        probability = item.passport_basis['calibrated_probability']
        confidence.append(probability)
        sources[origin] = sources.get(origin,0)+1
    count = len(confidence)
    return {'source_counts':sources,'average_confidence':round(sum(confidence)/count,6) if count else None,
            'confidence_range':[min(confidence),max(confidence)] if count else [],
            'fallback_used':sources.get('stable-baseline',0)>0}




def final_policy(query, chosen):
    amount = query.propagation_plan.get('grams',25)
    mass = {}
    issued = []
    closing = []
    for candidate in chosen.approved_lots:
        passport = candidate.record.propagation_data
        stored = passport.get('_dispatch_forecast')
        if stored is None:
            # Defensive path: recompute from the shared rules if the gate data is absent.
            _, forecast = dispatch_verdict(query.propagation_plan, passport, query.at)
            stored = forecast.as_annex(passport.get('lot',''))
        arrival = stored['estimated_arrival']
        ready = bool(stored['dispatchable']) and amount <= passport.get('grams',0)
        lot = passport.get('lot','')
        if ready:
            by_origin = passport.get('origin','')
            mass[by_origin] = mass.get(by_origin,0)+amount
            if stored['certificate_valid_before'] is not None:
                closing.append(stored['certificate_valid_before'])
        annex = {'estimated_arrival':arrival,
                 'window_at_delivery':stored['window_at_delivery'],
                 'dispatchable':ready,
                 'near_expiry':stored['near_expiry'],
                 'lot':lot}
        issued.append(replace(candidate,passport_basis=candidate.passport_basis | {'dispatch_forecast':annex}))
    return replace(chosen,approved_lots=tuple(issued),lot_summary=chosen.lot_summary | {
        'projected_weight_by_origin':mass,'earliest_live_dispatch_deadline':min(closing,default=None)})
