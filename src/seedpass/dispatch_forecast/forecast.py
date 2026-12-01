"""Transport forecast and dispatch eligibility for a seed lot.

A single rule set is shared by the admission gate, the ranking stage and the final
manifest so that "the germination certificate has expired by the estimated arrival"
is evaluated identically everywhere.

Certificate semantics:
  * ``viability_until`` is the 芽率凭证 (germination certificate) expiry instant.
  * A lot without a parseable certificate is ``missing-viability-certificate``.
  * A lot whose certificate has already expired by the estimated arrival is
    ``certificate-expired-on-arrival`` and must never be issued.
  * A lot that still arrives within certificate validity but inside the
    near-expiry horizon is retained as a capped backup (临期批), never allowed to
    crowd out lots that dispatch on the original schedule.
"""

from dataclasses import dataclass

from ..domain import InputError, integer, wording

# Default horizon (seconds) inside which a still-valid certificate counts as 临期.
NEAR_EXPIRY_SECONDS = 3600
# Default maximum number of near-expiry backups retained in the candidate quota.
NEAR_EXPIRY_CAP = 1


def transit_of(passport):
    return integer(passport.get('shipping_seconds', 0), 'shipping seconds', 0, 604800)


def departure_of(plan, at):
    window = plan.get('preferred_window') or plan.get('window') or [at, at]
    start = integer(window[0], 'dispatch window start')
    return max(start, at)


def arrival_of(plan, passport, at):
    return departure_of(plan, at) + transit_of(passport)


def certificate_expiry(passport):
    """Return the certificate expiry instant, or None when no valid certificate."""
    raw = passport.get('viability_until')
    if raw is None:
        return None
    try:
        return integer(raw, 'viability until', 0, 2**52)
    except InputError:
        return None


def transport_document(passport, key, label):
    return wording(passport.get(key, ''), label, 120)


@dataclass(frozen=True)
class DispatchForecast:
    departure: int
    arrival: int
    transit_seconds: int
    certificate_until: int | None
    certificate_margin: int | None
    dispatchable: bool
    near_expiry: bool
    document_ready: bool

    @property
    def has_certificate(self):
        return self.certificate_until is not None

    def as_annex(self, lot):
        return {
            'lot': lot,
            'estimated_departure': self.departure,
            'estimated_arrival': self.arrival,
            'transit_seconds': self.transit_seconds,
            'certificate_valid_before': self.certificate_until,
            'window_at_delivery': None if self.certificate_margin is None else max(0, self.certificate_margin),
            'dispatchable': self.dispatchable,
            'near_expiry': self.near_expiry,
            'transport_document_ready': self.document_ready,
        }


def _documents_complete(passport):
    return bool(
        transport_document(passport, 'origin', 'origin')
        and transport_document(passport, 'lot', 'lot')
        and transport_document(passport, 'distribution', 'distribution license')
    )


def dispatch_verdict(plan, passport, at, near_expiry_seconds=NEAR_EXPIRY_SECONDS):
    """Evaluate hard dispatch eligibility.

    Returns ``(reason, forecast)``. ``reason`` is an empty string when the lot may
    enter the candidate pool; otherwise it is a stable rejection code.
    """
    transit = transit_of(passport)
    departure = departure_of(plan, at)
    arrival = departure + transit
    expiry = certificate_expiry(passport)
    documents_ready = _documents_complete(passport)
    margin = None if expiry is None else expiry - arrival

    if expiry is None:
        reason = 'missing-viability-certificate'
    elif expiry <= arrival:
        reason = 'certificate-expired-on-arrival'
    elif not documents_ready:
        reason = 'incomplete-transport-passport'
    else:
        reason = ''

    near_expiry = reason == '' and margin is not None and 0 <= margin <= near_expiry_seconds
    dispatchable = reason == ''
    forecast = DispatchForecast(
        departure=departure,
        arrival=arrival,
        transit_seconds=transit,
        certificate_until=expiry,
        certificate_margin=margin,
        dispatchable=dispatchable,
        near_expiry=near_expiry,
        document_ready=documents_ready,
    )
    return reason, forecast


def near_expiry_settings(config):
    """Read and validate the near-expiry retention policy from ranking config."""
    raw = config if isinstance(config, dict) else {}
    horizon = integer(raw.get('near_expiry_seconds', NEAR_EXPIRY_SECONDS),
                      'near expiry seconds', 0, 86400 * 30)
    cap = integer(raw.get('near_expiry_cap', NEAR_EXPIRY_CAP), 'near expiry cap', 0, 20)
    return horizon, cap
