"""Shared transport forecast and dispatch eligibility arithmetic.

The gate (hard rejection), ranking (near-expiry retention) and manifest (issuance)
must all derive departure, arrival and viability expiry from the same rules, otherwise
a lot rejected in one stage could be re-admitted by another.
"""

from .forecast import (
    DispatchForecast,
    NEAR_EXPIRY_CAP,
    NEAR_EXPIRY_SECONDS,
    arrival_of,
    certificate_expiry,
    departure_of,
    dispatch_verdict,
    near_expiry_settings,
    transit_of,
)

__all__ = [
    'DispatchForecast',
    'NEAR_EXPIRY_CAP',
    'NEAR_EXPIRY_SECONDS',
    'arrival_of',
    'certificate_expiry',
    'departure_of',
    'dispatch_verdict',
    'near_expiry_settings',
    'transit_of',
]
