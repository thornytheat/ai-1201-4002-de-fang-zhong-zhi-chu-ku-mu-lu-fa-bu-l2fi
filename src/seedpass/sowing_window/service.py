from dataclasses import replace
from ..domain import InputError, make_query, tokens
from .contracts import QueryBudget, operating_context
from .interpretation import diagnostics, interpret


def prepare(raw, actor, frame, now, hint=''):
    original = make_query(raw,actor,now,context_transform=operating_context)
    expansion, profile = interpret(original,frame,hint)
    offsets = tuple((part.start,part.end) for part in tokens(original.text))
    limits = QueryBudget.for_search(frame)
    limits.enforce(original,expansion,len(offsets))
    return replace(original,propagation_plan={**profile,'_source_spans':[list(offset) for offset in offsets]},
                   seed_keywords=expansion.words,intake_notes=expansion.intake_notes)


def inspect(raw, actor, frame, now):
    packet = prepare(raw,actor,frame,now)
    detail = diagnostics(packet,frame)
    return dict({'notes':packet.intake_notes},search_terms=packet.seed_keywords,source_spans=packet.propagation_plan['_source_spans'],
                requested_at=packet.at,edition_digest=frame.manifest_revision.digest,interpretation=detail)


def preflight(raw, actor, frame, now, hint=''):
    normalized = prepare(raw,actor,frame,now,hint)
    constraints = diagnostics(normalized,frame)
    if constraints.get('fits_question_budget') is False:
        raise InputError('too many topic groups')
    return normalized
