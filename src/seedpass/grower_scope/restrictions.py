from ..domain import InputError, integer, string_set, wording
from ..dispatch_forecast import dispatch_verdict
from .contracts import Admission


def allowed(record, query, config):
    roles = query.actor.roles
    additional = string_set(record.propagation_data.get('all_roles', []), 'mandatory scope')
    excluded = string_set(record.propagation_data.get('deny_roles', []), 'excluded scope')
    if excluded & roles or not additional <= roles:
        return Admission.deny(record.key, 'scope-excluded')
    restricted_until = integer(record.propagation_data.get('embargo_until', 0), 'embargo')
    if restricted_until > query.at:
        return Admission.deny(record.key, 'embargo-active')
    distribution = string_set(record.propagation_data.get('regions', []), 'territories')
    requested = wording(query.propagation_plan.get('zone', ''), 'delivery region', 64)
    if distribution and requested not in distribution:
        return Admission.deny(record.key, 'region-excluded')
    permitted_use = string_set(record.propagation_data.get('permitted_use', []), 'released use')
    use = wording(query.propagation_plan.get('purpose', ''), 'requested use', 80)
    if permitted_use and use not in permitted_use:
        return Admission.deny(record.key, 'purpose-excluded')
    release = record.propagation_data.get('release', '')
    if record.propagation_data.get('requires_release') and not wording(release, 'release id', 128):
        return Admission.deny(record.key, 'release-not-signed')
    return Admission.permit(record.key, authorized_use=use)


def explain_constraints(query, records):
    releases = set()
    intents = set()
    for record in records:
        release = record.propagation_data.get('release')
        if isinstance(release,str) and release:
            releases.add(release)
        try:
            intents.update(string_set(record.propagation_data.get('permitted_use',[]),'approved purpose'))
        except InputError:
            continue
    earliest_expiry = min((rec.until for rec in records),default=None)
    return {'current_releases':len(releases),'earliest_expiry':earliest_expiry,
            'permitted_purposes':sorted(intents), 'effective_roles':len(query.actor.roles)}




def extra_gate(brief, accession):
    transit = accession.get('shipping_seconds',0)
    fastest = brief.get('maximum_transit',259200)
    if transit > fastest:
        return 'arrival-past-transplanting-window'
    if accession.get('grams',0) < brief.get('grams',25):
        return 'propagation-quantity-unavailable'
    return ''


def hard_dispatch_gate(brief, accession, at, near_expiry_seconds):
    """Hard rejection before a lot may occupy any retrieval/ranking slot.

    Operational quantity/transit constraints are enforced first; the shared
    transport forecast then rejects lots whose germination certificate is missing
    or already expired by the estimated arrival.
    """
    reason = extra_gate(brief, accession)
    if reason:
        return reason, None
    return dispatch_verdict(brief, accession, at, near_expiry_seconds)
