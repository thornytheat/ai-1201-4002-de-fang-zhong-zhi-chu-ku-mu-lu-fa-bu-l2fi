from collections import namedtuple
from ..domain import InputError, AccessionPassport, integer, object_value, rows, wording


class Mutation(namedtuple('MutationTuple','key action recorded raw')):
    __slots__ = ()

    @classmethod
    def decode(cls, event):
        raw = object_value(event,'change envelope')
        payload = object_value(raw.get('record', {}),'record in change')
        verb = raw.get('action')
        if verb not in ['upsert','withdraw']:
            raise InputError('unknown publication action')
        identity = wording(raw.get('id',payload.get('id','')),'record reference',80)
        instant = integer(raw.get('at',payload.get('updated',0)),'change timestamp')
        if not identity:
            raise InputError('empty record reference')
        if verb=='withdraw':
            return cls(identity,verb,instant,payload)
        if payload.get('id') not in (None,identity):
            raise InputError('record id conflicts with change envelope')
        committed = dict(payload,id=identity,updated=instant)
        committed = validated_record(committed)
        return cls(identity,verb,instant,committed)


def catalogue(raw):
    normalized, refused = [], []
    incoming = enumerate(rows(raw,'incoming cards'),1)
    for ordinal, card in incoming:
        try:
            normalized.append(validated_record(card))
        except InputError as exc:
            refused.append('row {}: {}'.format(ordinal,exc))
    return normalized,refused


def patch_options(active, edit):
    def strip(key, value):
        return edit[key] if key in edit else active.get(key,value)
    flags = {category:rows(strip(category,[]),category) for category in
             ('rules','holds','signals','exposures','campaigns')}
    flags.update(config=object_value(strip('config',{}),'config'))
    return flags


from ..domain import bounded_range, classified_labels, number, working_window


def catalogue_metadata(submitted):
    checked = {key:value for key,value in submitted.items() if not key.startswith('_')}
    if 'origin' in submitted:
        origin = submitted['origin']
        checked['origin'] = wording(origin, 'origin', 120)
    if 'lot' in submitted:
        lot = submitted['lot']
        checked['lot'] = wording(lot, 'lot', 120)
    if 'viability_until' in submitted:
        viability_until = submitted['viability_until']
        checked['viability_until'] = integer(viability_until, 'viability until', 0, 4503599627370496)
    if 'grams' in submitted:
        grams = submitted['grams']
        checked['grams'] = integer(grams, 'grams', 0, 100000)
    if 'distribution' in submitted:
        distribution = submitted['distribution']
        checked['distribution'] = wording(distribution, 'distribution', 120)
    if 'baseline' in submitted:
        baseline = submitted['baseline']
        checked['baseline'] = number(baseline, 'baseline', -100, 100)
    if 'permitted_use' in submitted:
        permitted_use = submitted['permitted_use']
        checked['permitted_use'] = classified_labels(permitted_use, 'permitted use', 24)
    if 'release' in submitted:
        release = submitted['release']
        checked['release'] = wording(release, 'release', 128)
    if 'regions' in submitted:
        regions = submitted['regions']
        checked['regions'] = classified_labels(regions, 'regions', 32)
    if 'shipping_seconds' in submitted:
        shipping_seconds = submitted['shipping_seconds']
        checked['shipping_seconds'] = integer(shipping_seconds, 'shipping seconds', 0, 604800)
    return checked


def validated_record(raw):
    parsed = AccessionPassport.parse(raw)
    return dict(raw, **{'meta':catalogue_metadata(parsed.propagation_data)})
