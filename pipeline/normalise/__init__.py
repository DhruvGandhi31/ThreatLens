"""Indicator normalisation: canonical text forms for dedupe and correlation.

Nothing here fetches a URL, resolves a host or opens a connection.
"""

from ingestion.adapters.base import IndicatorType
from pipeline.normalise.hashes import normalise_hash
from pipeline.normalise.hosts import normalise_domain, normalise_ip
from pipeline.normalise.models import NormalisationError, NormalisedIndicator
from pipeline.normalise.urls import normalise_url


def normalise(kind: IndicatorType, raw: str) -> NormalisedIndicator:
    if kind is IndicatorType.URL:
        return normalise_url(raw)
    if kind is IndicatorType.DOMAIN:
        return normalise_domain(raw)
    if kind is IndicatorType.IP:
        return normalise_ip(raw)
    return normalise_hash(kind, raw)


__all__ = ["NormalisationError", "NormalisedIndicator", "normalise"]
