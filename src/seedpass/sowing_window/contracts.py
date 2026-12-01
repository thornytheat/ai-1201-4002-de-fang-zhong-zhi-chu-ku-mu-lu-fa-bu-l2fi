from dataclasses import dataclass
from ..domain import InputError, integer, rows, terms, wording


@dataclass(frozen=True)
class Expansion:
    words: tuple[str, ...]
    intake_notes: tuple[str, ...]

    @classmethod
    def keep(cls, original, *messages):
        return cls(terms(original), messages)

    def extend(self, *words):
        return Expansion(tuple(dict.fromkeys((*self.words, *words))), self.intake_notes)


@dataclass(frozen=True)
class Window:
    start: int
    stop: int

    @classmethod
    def parse(cls, values, label):
        pair = rows(values, label, 2)
        if len(pair) != 2:
            raise InputError(f'{label}: expected two endpoints')
        left, right = (integer(value, label) for value in pair)
        if left >= right:
            raise InputError(f'{label}: start precedes stop')
        return cls(left, right)

    def intersects(self, other):
        return self.start < other.stop and other.start < self.stop

    def overlap(self, other):
        return max(0, min(self.stop, other.stop) - max(self.start, other.start))


def configured(frame, key):
    value = frame.data.get('config', {}).get(key, {})
    if not isinstance(value, dict):
        raise InputError(f'{key}: expected configuration mapping')
    return value


def cleaned_words(items, label):
    return tuple(word for item in rows(items, label, 24) for word in terms(wording(item, label, 100)))


@dataclass(frozen=True)
class QueryBudget:
    text_tokens: int
    expanded_tokens: int
    cross_zone: bool

    @classmethod
    def for_search(cls, frame):
        raw = configured(frame, 'query_budget')
        return cls(integer(raw.get('text_tokens', 100), 'max raw terms', 1, 200),
                   integer(raw.get('expanded_tokens', 180), 'max rewritten terms', 1, 400),
                   raw.get('cross_zone', True) is True)

    def enforce(self, query, expansion, original_count):
        if original_count > self.text_tokens:
            raise InputError('query has too many source terms')
        if len(expansion.words) > self.expanded_tokens:
            raise InputError('rewritten search exceeds term budget')
        zone = query.propagation_plan.get('zone','')
        if not self.cross_zone and zone and f'zone:{zone}' not in query.actor.roles:
            raise InputError('request zone is outside actor scope')


from ..domain import bounded_range, classified_labels, number, working_window


def operating_context(submitted):
    checked = dict(submitted)
    if 'window' in submitted:
        window = submitted['window']
        checked['window'] = working_window(window, 'window', 60, 604800)
    if 'grams' in submitted:
        grams = submitted['grams']
        checked['grams'] = integer(grams, 'grams', 1, 10000)
    if 'purpose' in submitted:
        purpose = submitted['purpose']
        checked['purpose'] = wording(purpose, 'purpose', 80)
    if 'accept_licenses' in submitted:
        accept_licenses = submitted['accept_licenses']
        checked['accept_licenses'] = classified_labels(accept_licenses, 'accept licenses', 24)
    if 'flex_seconds' in submitted:
        flex_seconds = submitted['flex_seconds']
        checked['flex_seconds'] = integer(flex_seconds, 'flex seconds', 0, 604800)
    if 'destination' in submitted:
        destination = submitted['destination']
        checked['destination'] = wording(destination, 'destination', 96)
    if 'maximum_transit' in submitted:
        maximum_transit = submitted['maximum_transit']
        checked['maximum_transit'] = integer(maximum_transit, 'maximum transit', 0, 259200)
    return checked
